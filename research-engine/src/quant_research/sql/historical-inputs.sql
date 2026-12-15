-- Historical cross-section of one score date, from the P4 research collections (V035-V039), in
-- the contract of scoring-inputs.sql: the same JSON rows, reasons and selection rules. The
-- members (one row per security, with its price line and primary class) come from Python as
-- :members. What differs from production, by design:
--   * availability: a SEC value is known from its filing's acceptance (availableAt = observedAt =
--     accepted_at); a bar from its close + 16 minutes (available_at); retrieval times are kept
--     in the collections and never used here;
--   * the profile follows the ASSIGNED-SIC of the latest filing's header (V038) under the
--     request's profile mapping; without a matching rule, the collector's own SIC rule;
--   * the sector is the GICS sector of the latest month-end known at the cutoff (V039);
--   * no production review (input_reviews), quality issue or FR Y-9C fact exists in the past:
--     reviewed common equity and share-class links are absent, a BANK has no regulatory anchor;
--   * outstanding shares are linked to the security only when its issuer has one security in
--     the cross-section, the collector's single-class rule;
--   * facts come from filings filed after :filedFrom (production collects from 2022).
WITH
p AS (SELECT CAST(:scoreDate AS date) score_date, CAST(:marketCutoff AS timestamptz) market_cutoff,
    CAST(:knowledgeCutoff AS timestamptz) knowledge_cutoff, CAST(:filedFrom AS date) filed_from),
members AS MATERIALIZED (
    SELECT * FROM jsonb_to_recordset(CAST(:members AS jsonb)) AS m(instrument_id uuid,
        issuer_id uuid, cik varchar, line_id integer, symbol varchar, in_sp500 boolean,
        in_nasdaq boolean, primary_class boolean, basis_factor numeric, last_session date)
),
issuers AS MATERIALIZED (SELECT DISTINCT issuer_id, cik FROM members),
sessions AS MATERIALIZED (
    SELECT s.session_date, row_number() OVER (ORDER BY s.session_date DESC) n
    FROM research.price_sessions s CROSS JOIN p
    WHERE s.collection_id=:prices AND s.session_date<=p.score_date
      AND s.closes_at<=p.market_cutoff
    ORDER BY s.session_date DESC LIMIT 253
),
validation AS (
    SELECT ARRAY_REMOVE(ARRAY[
        CASE WHEN NOT EXISTS (SELECT 1 FROM research.price_sessions s CROSS JOIN p
            WHERE s.collection_id=:prices AND s.session_date=p.score_date
              AND s.closes_at=p.market_cutoff) THEN 'INVALID_SIGNAL_CLOSE' END,
        CASE WHEN EXISTS (SELECT 1 FROM unnest(CAST(:requiredMetrics AS text[])) m
            WHERE NOT EXISTS (SELECT 1 FROM fundamentals.metric_definitions d WHERE d.metric_code=m))
            THEN 'UNKNOWN_REQUIRED_METRIC' END
    ],NULL) errors
),
filings AS MATERIALIZED (
    SELECT l.*, i.issuer_id,
        md5('research-sec-filing:'||l.collection_id||':'||l.cik||':'||l.accession)::uuid filing_id
    FROM research.sec_filings l JOIN issuers i USING(cik) CROSS JOIN p
    WHERE l.collection_id=:sec AND l.accepted_at<=p.knowledge_cutoff
      AND l.fiscal_period_end<=p.score_date AND l.filed_date>=p.filed_from
),
-- The profile of an issuer: the SIC its latest filing's header assigned, under the mapping.
latest_filings AS (
    SELECT DISTINCT ON (i.issuer_id) i.issuer_id, f.cik, f.accession, h.assigned_sic sic,
        EXISTS (SELECT 1 FROM research.sec_facts x WHERE x.collection_id=f.collection_id
            AND x.cik=f.cik AND x.accession=f.accession AND x.quality_state='VALID') mapped
    FROM research.sec_filings f JOIN issuers i USING(cik) CROSS JOIN p
    LEFT JOIN research.sec_filing_headers h ON h.collection_id=:headers
        AND h.sec_collection_id=f.collection_id AND h.cik=f.cik AND h.accession=f.accession
    WHERE f.collection_id=:sec AND f.accepted_at<=p.knowledge_cutoff
    ORDER BY i.issuer_id, f.accepted_at DESC, f.accession DESC
),
filing_profiles AS (
    SELECT l.issuer_id, l.sic,
        CASE WHEN NOT l.mapped THEN 'MODEL_NOT_SUPPORTED'
            WHEN l.sic IS NULL OR CAST(l.sic AS integer) BETWEEN 6000 AND 6999
                THEN 'MODEL_NOT_SUPPORTED' ELSE 'FACTS_AVAILABLE' END status,
        CASE WHEN NOT l.mapped THEN 'NO_MAPPED_FACTS'
            WHEN l.sic IS NULL THEN 'MISSING_BUSINESS_CLASSIFICATION'
            WHEN l.sic='6798' THEN 'NO_VALIDATED_FFO_AFFO_RECONCILIATION'
            WHEN CAST(l.sic AS integer) BETWEEN 6300 AND 6399
                THEN 'NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS'
            WHEN CAST(l.sic AS integer) BETWEEN 6000 AND 6999
                THEN 'REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR'
            ELSE 'Factor coverage must be checked at the score cutoff' END reason,
        CASE WHEN l.sic IS NULL THEN 'UNKNOWN' WHEN l.sic='6798' THEN 'EQUITY_REIT'
            WHEN CAST(l.sic AS integer) BETWEEN 6300 AND 6399 THEN 'INSURER'
            WHEN CAST(l.sic AS integer) BETWEEN 6000 AND 6999 THEN 'FINANCIAL'
            ELSE 'GENERAL' END collector_profile, l.cik
    FROM latest_filings l
),
-- As mapped_profiles in production; without FR Y-9C facts a BANK has no regulatory anchor.
mapped_profiles AS (
    SELECT fp.issuer_id, m.model_profile profile,
        CASE WHEN m.model_profile='GENERAL' THEN fp.status ELSE 'MODEL_NOT_SUPPORTED' END status,
        CASE WHEN m.model_profile='GENERAL' THEN fp.reason
            WHEN m.model_profile='BANK' THEN 'MISSING_REGULATORY_ANCHOR'
            ELSE m.unsupported_reason END reason
    FROM filing_profiles fp
    CROSS JOIN LATERAL (
        SELECT r.model_profile, r.unsupported_reason FROM reference.profile_mapping_rules r
        WHERE r.profile_mapping_version_id=CAST(:profileMapping AS uuid)
          AND (r.cik=fp.cik OR (r.cik IS NULL AND fp.sic ~ '^[0-9]{4}$'
              AND CAST(fp.sic AS integer) BETWEEN r.sic_from AND r.sic_to))
        ORDER BY r.cik IS NULL, r.sic_to-r.sic_from, r.sic_from LIMIT 1
    ) m
),
profiles_effective AS (
    SELECT DISTINCT ON (issuer_id) issuer_id, profile, status, reason FROM (
        SELECT issuer_id, profile, status, reason, 0 preference FROM mapped_profiles
        UNION ALL
        SELECT issuer_id, collector_profile, status, reason, 1 FROM filing_profiles
    ) candidates ORDER BY issuer_id, preference
),
-- The sector of the latest month-end known at the cutoff; a member that left the index before
-- that month-end keeps the sector of its last month-end in the collection.
sectors AS (
    SELECT DISTINCT ON (i.issuer_id) i.issuer_id, s.sector mapped_sector FROM issuers i
    JOIN research.member_sectors s ON s.collection_id=:sectors AND s.month_end<=:sectorMonth
        AND s.cik=i.cik
    ORDER BY i.issuer_id, s.month_end DESC
),
fact_revisions AS (
    SELECT f.*, l.issuer_id, l.filing_id, l.filed_date, l.accepted_at, l.accepted_at available_at,
        l.accepted_at observed_at, d.unit canonical_unit,
        md5('research-sec-fact:'||f.collection_id||':'||f.cik||':'||f.accession||':'
            ||f.source_fact_hash)::uuid fact_id,
        md5('research-sec-source:'||l.source_sha256)::uuid source_artifact_id,
        dense_rank() OVER (PARTITION BY f.cik,f.metric_code,f.period_start,f.period_end,f.unit
            ORDER BY l.accepted_at DESC) revision_rank
    FROM research.sec_facts f JOIN filings l USING(collection_id, cik, accession)
    JOIN fundamentals.metric_definitions d USING(metric_code) CROSS JOIN p
    WHERE f.collection_id=:sec AND f.period_end<=p.score_date
),
preferred_facts AS (
    SELECT *, min(priority) OVER (PARTITION BY issuer_id,metric_code,period_start,period_end) best
    FROM fact_revisions WHERE revision_rank=1 AND unit=canonical_unit
),
fact_groups AS (
    SELECT f.*,
        min(numeric_value) OVER fact_period minimum_value,
        max(numeric_value) OVER fact_period maximum_value,
        bool_and(quality_state='VALID') OVER fact_period all_valid
    FROM preferred_facts f WHERE priority=best
    WINDOW fact_period AS (PARTITION BY issuer_id,metric_code,period_start,period_end)
),
facts AS MATERIALIZED (
    SELECT DISTINCT ON (issuer_id,metric_code,period_start,period_end) *
    FROM fact_groups WHERE minimum_value=maximum_value AND all_valid
    ORDER BY issuer_id,metric_code,period_start,period_end,fact_id
),
fact_bundles AS (
    SELECT issuer_id,
        array_agg(DISTINCT metric_code) FILTER (WHERE filed_date>=p.score_date-180) recent_metrics,
        jsonb_agg(jsonb_build_object(
        'factId',fact_id,'filingId',filing_id,'metric',metric_code,'start',period_start,'end',period_end,
        'value',numeric_value,'unit',canonical_unit,'availableAt',available_at,'observedAt',observed_at,
        'filedDate',filed_date,'sourceArtifactId',source_artifact_id,
        'mappingVersion',CAST(:mapping AS text),'parserVersion',CAST(:parser AS text))
        ORDER BY metric_code,period_end DESC,period_start) facts
    FROM facts CROSS JOIN p GROUP BY issuer_id
),
filing_recency AS (
    SELECT issuer_id,bool_or(filed_date>=p.score_date-180) recent
    FROM filings CROSS JOIN p GROUP BY issuer_id
),
shares_ranked AS (
    SELECT m.instrument_id,f.fact_id,f.numeric_value,f.period_end,
        row_number() OVER (PARTITION BY m.instrument_id
            ORDER BY f.period_end DESC,f.available_at DESC,f.fact_id) r
    FROM members m JOIN facts f ON f.issuer_id=m.issuer_id
    WHERE f.metric_code='SHARES_OUTSTANDING'
      AND (SELECT count(*) FROM members x WHERE x.issuer_id=m.issuer_id)=1
),
bars AS MATERIALIZED (
    SELECT m.instrument_id,b.session_date,b.symbol,b.close,b.volume,s.n,
        b.close*b.adjustment_factor/m.basis_factor adjusted_close
    FROM members m JOIN research.price_bars b ON b.collection_id=:prices AND b.line_id=m.line_id
    JOIN sessions s USING(session_date) CROSS JOIN p
    WHERE b.available_at<=p.knowledge_cutoff
),
prices AS (
    SELECT instrument_id,
        max(close) FILTER (WHERE mode='RAW' AND n=1) raw_close,
        max(adjusted_close) FILTER (WHERE mode='SPLIT_DIVIDEND' AND n=1) adjusted_close,
        max(adjusted_close) FILTER (WHERE mode='SPLIT_DIVIDEND' AND n=22) momentum_recent,
        max(adjusted_close) FILTER (WHERE mode='SPLIT_DIVIDEND' AND n=253) momentum_old,
        max(symbol) FILTER (WHERE mode='RAW' AND n=1) symbol,
        count(*) FILTER (WHERE mode='SPLIT_DIVIDEND' AND n<=252) history_count,
        count(*) FILTER (WHERE mode='RAW' AND n<=20) liquidity_count,
        percentile_cont(0.5) WITHIN GROUP (ORDER BY (close*volume)::double precision)
            FILTER (WHERE mode='RAW' AND n<=20) median_dollar_volume,
        jsonb_agg(jsonb_build_object('date',session_date,'mode',mode,
            'observationKey','research-price:'||CAST(:prices AS text)||':'||instrument_id||':'
                ||session_date||':'||mode,
            'sourceArtifactId',md5('research-price-collection:'||CAST(:prices AS text))::uuid)
            ORDER BY session_date,mode) FILTER (WHERE (mode='RAW' AND n<=20)
                OR (mode='SPLIT_DIVIDEND' AND n IN (1,22,253))) lineage
    FROM bars CROSS JOIN (VALUES ('RAW'),('SPLIT_DIVIDEND')) modes(mode)
    GROUP BY instrument_id
),
rows AS (
    SELECT i.instrument_id, jsonb_build_object(
        'instrumentId',i.instrument_id,'issuerId',i.issuer_id,'symbol',coalesce(v.symbol,i.symbol),
        'inSp500',i.in_sp500,'inNasdaq100',i.in_nasdaq,'primaryClass',i.primary_class,
        'profile',coalesce(pr.profile,'UNKNOWN'),'sector',c.mapped_sector,'peerGroup',
            CASE WHEN pr.profile='GENERAL' THEN c.mapped_sector END,
        'rawClose',v.raw_close,'adjustedClose',v.adjusted_close,'momentumRecent',v.momentum_recent,
        'momentumOld',v.momentum_old,'historyCount',coalesce(v.history_count,0),
        'liquidityCount',coalesce(v.liquidity_count,0),'medianDollarVolume',v.median_dollar_volume,
        'sharesOutstanding',sh.numeric_value,'shareFactId',sh.fact_id,
        'facts',coalesce(f.facts,'[]'::jsonb),'priceLineage',coalesce(v.lineage,'[]'::jsonb),
        'reasons',(
            SELECT coalesce(jsonb_agg(jsonb_build_object('code',code,'detail',detail)),'[]'::jsonb)
            FROM (VALUES
                (CASE WHEN i.last_session<p.score_date THEN 'INACTIVE_OR_UNSUPPORTED_SECURITY' END,
                 CASE WHEN i.last_session<p.score_date THEN 'DELISTED:'||(i.last_session+1) END),
                (CASE WHEN NOT i.primary_class THEN 'NON_PRIMARY_SHARE_CLASS' END,NULL),
                (CASE WHEN coalesce(v.symbol,i.symbol) IS NULL THEN 'MISSING_EFFECTIVE_SYMBOL' END,NULL),
                (CASE WHEN c.mapped_sector IS NULL THEN 'MISSING_SECTOR' END,NULL),
                (CASE WHEN pr.profile IS NULL OR pr.profile NOT IN ('GENERAL','BANK') OR
                    (pr.status IS DISTINCT FROM 'FACTS_AVAILABLE' AND NOT
                        (pr.reason='NO_MAPPED_FACTS' AND coalesce('TOTAL_ASSETS'=ANY(f.recent_metrics),false)))
                    THEN 'MODEL_NOT_SUPPORTED' END,pr.reason),
                (CASE WHEN v.raw_close IS NULL OR v.adjusted_close IS NULL THEN 'MISSING_SCORE_DATE_PRICE' END,NULL),
                (CASE WHEN v.adjusted_close<5 THEN 'PRICE_BELOW_MINIMUM' END,NULL),
                (CASE WHEN coalesce(v.history_count,0)<252 OR (SELECT count(*) FROM sessions)<253
                    THEN 'INSUFFICIENT_PRICE_HISTORY' END,NULL),
                (CASE WHEN v.momentum_recent IS NULL OR v.momentum_old IS NULL THEN 'MISSING_MOMENTUM_BOUNDARY' END,NULL),
                (CASE WHEN coalesce(v.liquidity_count,0)<20 THEN 'INCOMPLETE_LIQUIDITY_WINDOW' END,NULL),
                (CASE WHEN v.median_dollar_volume<5000000 THEN 'ILLIQUID' END,NULL),
                (CASE WHEN sh.numeric_value IS NULL OR sh.numeric_value<=0 THEN 'MISSING_INSTRUMENT_SHARES' END,NULL),
                (CASE WHEN sh.period_end<p.score_date-180 THEN 'STALE_SHARES' END,NULL),
                (CASE WHEN NOT coalesce(fr.recent,false) THEN 'STALE_OR_MISSING_FILING' END,NULL)
            ) reasons(code,detail) WHERE code IS NOT NULL
        ) || (
            SELECT coalesce(jsonb_agg(jsonb_build_object('code','MISSING_REQUIRED_METRIC','detail',m)),'[]'::jsonb)
            FROM unnest(CAST(:requiredMetrics AS text[])) m
            WHERE NOT (m=ANY(coalesce(f.recent_metrics,ARRAY[]::varchar[])))
        )
    ) data
    FROM members i CROSS JOIN p
    LEFT JOIN sectors c ON c.issuer_id=i.issuer_id
    LEFT JOIN profiles_effective pr ON pr.issuer_id=i.issuer_id
    LEFT JOIN fact_bundles f ON f.issuer_id=i.issuer_id
    LEFT JOIN filing_recency fr ON fr.issuer_id=i.issuer_id
    LEFT JOIN shares_ranked sh ON sh.instrument_id=i.instrument_id AND sh.r=1
    LEFT JOIN prices v ON v.instrument_id=i.instrument_id
)
SELECT jsonb_build_object('errors',to_jsonb(validation.errors),
    'inputs',coalesce((SELECT jsonb_agg(data ORDER BY instrument_id) FROM rows),'[]'::jsonb))::text
FROM validation
