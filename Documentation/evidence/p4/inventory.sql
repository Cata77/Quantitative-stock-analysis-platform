-- P4 data inventory (read-only). Run with psql against the local database; see README.md.
-- 1. Providers, universe snapshots, calendar, instruments, price vintages
\echo '== providers / datasets'
SELECT p.code provider, d.code dataset, d.version, d.active, left(coalesce(d.license_notes,p.license_notes,''),90) license
FROM operations.datasets d JOIN operations.data_providers p USING(provider_id) ORDER BY 1,2;
\echo '== universe snapshots'
SELECT u.code, s.effective_date, s.import_mode, s.research_bias_label, s.completeness_status,
  s.expected_member_count exp, s.imported_member_count imp, left(s.source,40) source
FROM reference.universe_snapshots s JOIN reference.universes u USING(universe_id) ORDER BY 1,2;
\echo '== trading sessions'
SELECT exchange_mic, min(session_date), max(session_date), count(*) FILTER (WHERE NOT holiday) sessions
FROM reference.trading_sessions GROUP BY 1;
\echo '== instruments'
SELECT active, count(*), min(valid_from), max(valid_to) FROM reference.instruments GROUP BY 1;
\echo '== price datasets by mode and vintage (latest 6 vintages + raw)'
SELECT d.code, o.adjustment_mode, o.adjustment_as_of, count(*) rows, count(DISTINCT o.instrument_id) instr,
  min(o.session_date), max(o.session_date)
FROM market_data.daily_bar_observations o JOIN operations.datasets d USING(dataset_id)
GROUP BY 1,2,3 ORDER BY 2, 3 DESC NULLS FIRST;

-- 2. SEC filings and facts, FR Y-9C, corporate actions, symbols
\echo '== SEC filings by mapping version'
SELECT mapping_version, count(*) filings, count(DISTINCT issuer_id) issuers, min(filed_date), max(filed_date),
  min(fiscal_period_end) min_period, count(*) FILTER (WHERE amends_accession IS NOT NULL OR form LIKE '%/A') amendments
FROM fundamentals.filings GROUP BY 1 ORDER BY 1;
\echo '== SEC filings per year (mapping sec-us-gaap-v3)'
SELECT extract(year FROM filed_date)::int yr, count(*) filings, count(DISTINCT issuer_id) issuers,
  count(*) FILTER (WHERE form IN ('10-K','10-K/A')) k, count(*) FILTER (WHERE form IN ('10-Q','10-Q/A')) q
FROM fundamentals.filings WHERE mapping_version='sec-us-gaap-v3' GROUP BY 1 ORDER BY 1;
\echo '== SEC facts (v3): range and restatements'
SELECT count(*) facts, count(DISTINCT issuer_id) issuers, min(period_end), max(period_end),
  min(available_at)::date first_available, max(available_at)::date last_available
FROM fundamentals.fundamental_facts WHERE mapping_version='sec-us-gaap-v3';
WITH k AS (SELECT issuer_id, metric_code, period_start, period_end, count(DISTINCT filing_id) n,
             count(DISTINCT numeric_value) vals
           FROM fundamentals.fundamental_facts WHERE mapping_version='sec-us-gaap-v3'
           GROUP BY 1,2,3,4)
SELECT count(*) keys, count(*) FILTER (WHERE n>1) reported_in_several_filings,
  count(*) FILTER (WHERE vals>1) value_changed_later FROM k;
\echo '== FR Y-9C'
SELECT mapping_version, count(*) facts, count(DISTINCT regulated_entity_id) entities, min(period_end), max(period_end)
FROM fundamentals.regulatory_facts GROUP BY 1;
\echo '== corporate actions'
SELECT action_type, count(*), count(DISTINCT instrument_id) instr, min(ex_date), max(ex_date), min(effective_date), max(effective_date)
FROM market_data.corporate_actions GROUP BY 1 ORDER BY 2 DESC;
\echo '== symbols with history / inactive instruments'
SELECT count(*) symbols, count(*) FILTER (WHERE effective_to IS NOT NULL) closed, min(effective_from) FROM reference.instrument_symbols;
SELECT i.instrument_id, s.symbol, i.valid_from, i.valid_to FROM reference.instruments i
  JOIN reference.instrument_symbols s USING(instrument_id) WHERE NOT i.active;

-- 3. Per-instrument price gaps and SEC coverage
\echo '== latest adjusted vintage: sessions per instrument vs XNYS sessions in range'
WITH v AS (SELECT o.instrument_id, count(DISTINCT o.session_date) n FROM market_data.daily_bar_observations o
  JOIN operations.datasets d USING(dataset_id) WHERE d.code='daily-prices-sip-split_dividend' AND o.adjustment_as_of='2026-12-09'
  GROUP BY 1),
e AS (SELECT count(*) n FROM reference.trading_sessions WHERE exchange_mic='XNYS' AND NOT holiday AND session_date BETWEEN '2025-11-25' AND '2026-12-08')
SELECT e.n expected, count(*) instruments, count(*) FILTER (WHERE v.n=e.n) complete,
  count(*) FILTER (WHERE v.n<e.n) with_gaps, min(v.n) FROM v, e GROUP BY e.n;
WITH v AS (SELECT o.instrument_id, count(DISTINCT o.session_date) n FROM market_data.daily_bar_observations o
  JOIN operations.datasets d USING(dataset_id) WHERE d.code='daily-prices-sip-split_dividend' AND o.adjustment_as_of='2026-12-09'
  GROUP BY 1)
SELECT s.symbol, v.n FROM v JOIN reference.instrument_symbols s ON s.instrument_id=v.instrument_id AND s.effective_to IS NULL
WHERE v.n<(SELECT count(*) FROM reference.trading_sessions WHERE exchange_mic='XNYS' AND NOT holiday AND session_date BETWEEN '2025-11-25' AND '2026-12-08')
ORDER BY v.n;
\echo '== instruments whose issuer has no SEC v3 filing'
SELECT s.symbol, i.security_type FROM reference.instruments i
JOIN reference.instrument_symbols s ON s.instrument_id=i.instrument_id AND s.effective_to IS NULL
WHERE NOT EXISTS (SELECT 1 FROM fundamentals.filings f WHERE f.issuer_id=i.issuer_id AND f.mapping_version='sec-us-gaap-v3')
ORDER BY 1;
\echo '== SEC v3: issuers by first filed year'
SELECT extract(year FROM first)::int, count(*) FROM (SELECT issuer_id, min(filed_date) first FROM fundamentals.filings
  WHERE mapping_version='sec-us-gaap-v3' GROUP BY 1) x GROUP BY 1 ORDER BY 1;
