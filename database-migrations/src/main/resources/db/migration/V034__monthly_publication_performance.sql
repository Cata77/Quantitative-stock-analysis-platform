-- Forward performance of the monthly publications (ROADMAP M). One implementation, read by the
-- Python report (quant_research.publication.performance) and the web backend.
--
-- For every month end, the final published primary run on the month's last XNYS session (latest
-- knowledge cutoff) is held from the close of the first session closing after its cutoff to the
-- close of the last session of the following month. Returns use the adjusted (split and dividend)
-- closes of the run's adjusted dataset, from one vintage: among the vintages with a bar at entry,
-- the one reaching furthest towards the exit (then the latest vintage). A month whose exit is not
-- collected yet is PARTIAL to the latest common session and stays out of the cumulative figures.
-- Groups: equal-weighted returns of all ranked (eligible) instruments with both prices, of the top
-- and bottom fifth by published rank (at least one instrument), and the rank information
-- coefficient (Spearman: Pearson correlation of rank positions and average-tied return ranks).
-- Metrics need at least 10 priced instruments, the coefficient at least 3. Returns are gross.
CREATE FUNCTION research.monthly_performance()
RETURNS TABLE(score_run_id UUID, score_date DATE, model_version TEXT, knowledge_cutoff TIMESTAMPTZ,
    entry_session DATE, exit_session DATE, evaluated_exit DATE, status TEXT, vintage DATE,
    ranked INTEGER, without_prices INTEGER, instruments INTEGER, group_size INTEGER,
    all_return DOUBLE PRECISION, top_return DOUBLE PRECISION, bottom_return DOUBLE PRECISION,
    rank_ic DOUBLE PRECISION, cumulative_all DOUBLE PRECISION, cumulative_top DOUBLE PRECISION,
    cumulative_bottom DOUBLE PRECISION)
LANGUAGE sql STABLE AS $$
WITH month_end AS (
    SELECT max(t.session_date) AS session_date FROM reference.trading_sessions t
    WHERE t.exchange_mic='XNYS' AND NOT t.holiday GROUP BY date_trunc('month', t.session_date)
), runs AS (
    SELECT DISTINCT ON (r.as_of_date) r.score_run_id, r.as_of_date, r.knowledge_cutoff,
        m.semantic_version::text AS model_version,
        (r.request->'inputs'->>'adjustedDataset')::uuid AS dataset
    FROM research.scoring_runs r JOIN research.model_versions m USING(model_version_id)
    JOIN month_end e ON e.session_date=r.as_of_date
    WHERE r.state='PUBLISHED' AND r.candidate='primary' AND r.published_at IS NOT NULL
    ORDER BY r.as_of_date, r.knowledge_cutoff DESC
), periods AS (
    SELECT r.*,
        (SELECT min(t.session_date) FROM reference.trading_sessions t
         WHERE t.exchange_mic='XNYS' AND NOT t.holiday AND t.closes_at>r.knowledge_cutoff) AS entry,
        (SELECT max(t.session_date) FROM reference.trading_sessions t
         WHERE t.exchange_mic='XNYS' AND NOT t.holiday
           AND date_trunc('month', t.session_date)=date_trunc('month', r.as_of_date)+interval '1 month'
        ) AS exit
    FROM runs r
), chosen AS (
    SELECT p.*, v.vintage, v.last_session
    FROM periods p LEFT JOIN LATERAL (
        SELECT o.adjustment_as_of AS vintage, max(o.session_date) AS last_session
        FROM market_data.daily_bar_observations o
        WHERE o.dataset_id=p.dataset AND o.adjustment_mode='SPLIT_DIVIDEND'
          AND o.session_date BETWEEN p.entry AND p.exit
          AND o.adjustment_as_of IN (SELECT DISTINCT e.adjustment_as_of
              FROM market_data.daily_bar_observations e
              WHERE e.dataset_id=p.dataset AND e.adjustment_mode='SPLIT_DIVIDEND'
                AND e.session_date=p.entry)
        GROUP BY o.adjustment_as_of ORDER BY 2 DESC, 1 DESC LIMIT 1) v ON true
), started AS (
    SELECT * FROM chosen c WHERE c.vintage IS NOT NULL AND c.last_session>c.entry
), priced AS (
    SELECT c.score_run_id, s.ordinal_rank,
        (SELECT o.close FROM market_data.daily_bar_observations o
         WHERE o.dataset_id=c.dataset AND o.adjustment_mode='SPLIT_DIVIDEND'
           AND o.adjustment_as_of=c.vintage AND o.instrument_id=s.instrument_id
           AND o.session_date=c.entry AND o.quality_state='VALID'
         ORDER BY o.observed_at DESC LIMIT 1) AS start_close,
        (SELECT o.close FROM market_data.daily_bar_observations o
         WHERE o.dataset_id=c.dataset AND o.adjustment_mode='SPLIT_DIVIDEND'
           AND o.adjustment_as_of=c.vintage AND o.instrument_id=s.instrument_id
           AND o.session_date=c.last_session AND o.quality_state='VALID'
         ORDER BY o.observed_at DESC LIMIT 1) AS end_close
    FROM started c JOIN research.stock_scores s ON s.score_run_id=c.score_run_id AND s.eligible
), counts AS (
    SELECT p.score_run_id, count(*)::int AS ranked,
        count(*) FILTER (WHERE p.start_close IS NULL OR p.end_close IS NULL)::int AS without_prices
    FROM priced p GROUP BY p.score_run_id
), returns AS (
    SELECT p.score_run_id, (p.end_close/p.start_close-1)::double precision AS ret,
        row_number() OVER (PARTITION BY p.score_run_id ORDER BY p.ordinal_rank) AS position,
        count(*) OVER (PARTITION BY p.score_run_id) AS n
    FROM priced p WHERE p.start_close IS NOT NULL AND p.end_close IS NOT NULL
), ranked_returns AS (
    SELECT x.*, greatest(1, floor(x.n*0.2))::int AS size,
        rank() OVER (PARTITION BY x.score_run_id ORDER BY x.ret)
          + (count(*) OVER (PARTITION BY x.score_run_id, x.ret) - 1) / 2.0 AS ret_rank
    FROM returns x
), metrics AS (
    SELECT g.score_run_id, count(*)::int AS instruments, max(g.size) AS size,
        avg(g.ret) AS all_return,
        avg(g.ret) FILTER (WHERE g.position<=g.size) AS top_return,
        avg(g.ret) FILTER (WHERE g.position>g.n-g.size) AS bottom_return,
        corr((-g.position)::double precision, g.ret_rank::double precision) AS rank_ic
    FROM ranked_returns g GROUP BY g.score_run_id
), months AS (
    SELECT c.score_run_id, c.as_of_date, c.model_version, c.knowledge_cutoff, c.entry, c.exit,
        CASE WHEN c.vintage IS NOT NULL AND c.last_session>c.entry THEN c.last_session END AS evaluated,
        CASE WHEN c.entry IS NULL OR c.exit IS NULL OR c.vintage IS NULL OR c.last_session<=c.entry
                THEN 'NOT_STARTED'
             WHEN c.last_session=c.exit THEN 'COMPLETE' ELSE 'PARTIAL' END AS status,
        c.vintage, k.ranked, k.without_prices,
        m.instruments, CASE WHEN m.instruments>=10 THEN m.size END AS size,
        CASE WHEN m.instruments>=10 THEN m.all_return END AS all_return,
        CASE WHEN m.instruments>=10 THEN m.top_return END AS top_return,
        CASE WHEN m.instruments>=10 THEN m.bottom_return END AS bottom_return,
        CASE WHEN m.instruments>=10 THEN m.rank_ic END AS rank_ic
    FROM chosen c LEFT JOIN counts k USING(score_run_id) LEFT JOIN metrics m USING(score_run_id)
)
SELECT x.score_run_id, x.as_of_date, x.model_version, x.knowledge_cutoff, x.entry, x.exit,
    x.evaluated, x.status, x.vintage, x.ranked, x.without_prices, x.instruments, x.size,
    x.all_return, x.top_return, x.bottom_return, x.rank_ic,
    exp(sum(ln(1+x.all_return)) FILTER (WHERE x.status='COMPLETE' AND x.all_return IS NOT NULL)
        OVER (ORDER BY x.as_of_date))-1,
    exp(sum(ln(1+x.top_return)) FILTER (WHERE x.status='COMPLETE' AND x.top_return IS NOT NULL)
        OVER (ORDER BY x.as_of_date))-1,
    exp(sum(ln(1+x.bottom_return)) FILTER (WHERE x.status='COMPLETE' AND x.bottom_return IS NOT NULL)
        OVER (ORDER BY x.as_of_date))-1
FROM months x ORDER BY x.as_of_date
$$;
-- R__security_grants grants every function only when it changes; grant this one explicitly.
REVOKE EXECUTE ON FUNCTION research.monthly_performance() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION research.monthly_performance() TO quant_web,quant_scoring,quant_research;
