"""Members of a publication whose SEC facts stop before their own last report (read-only).

Since July 2026 the SEC companyfacts of many companies that report together with subsidiaries no
longer hold those reports. Run again after a new SEC collection, from the repository root, with
PYTHONPATH=research-engine/src:
  python Documentation/evidence/p3/stale_facts.py <run id>
"""
import sys
from collections import Counter

import psycopg
from quant_research.publication.monthly import dsn, read_env

QUERY = """
WITH packages AS (
    SELECT DISTINCT ON (split_part(request_key, ':', 2)) split_part(request_key, ':', 2) AS cik,
           source_artifact_id
    FROM operations.source_artifacts WHERE request_key LIKE 'sec:%%' AND retrieved_at <= (
        SELECT knowledge_cutoff FROM research.scoring_runs WHERE score_run_id=%(run)s)
    ORDER BY 1, retrieved_at DESC, source_artifact_id
), facts AS (
    SELECT p.cik, (SELECT max(f->>'filed') FROM jsonb_array_elements(
               a.inline_content->'companyFacts'->'facts'->'us-gaap'->'Assets'->'units'->'USD') f
           WHERE f->>'form' IN ('10-Q','10-K')) AS filed
    FROM packages p JOIN operations.source_artifacts a USING (source_artifact_id)
)
SELECT l.canonical_input->>'profile', l.symbol, s.ordinal_rank, s.available_metric_count, f.filed,
       (SELECT max(x.filed_date)::text FROM fundamentals.filings x
        WHERE x.issuer_id=l.issuer_id AND x.form IN ('10-Q','10-K')) AS last_report
FROM research.score_lineage l JOIN reference.issuers i USING (issuer_id)
JOIN research.stock_scores s USING (score_run_id, instrument_id) LEFT JOIN facts f USING (cik)
WHERE l.score_run_id=%(run)s ORDER BY 1, s.ordinal_rank"""

with psycopg.connect(dsn(read_env())) as connection:
    connection.read_only = True
    rows = connection.execute(QUERY, {"run": sys.argv[1]}).fetchall()
late = [row for row in rows if row[5] and (row[4] is None or row[5] > row[4])]
print(f"{len(late)} of {len(rows)} members: {dict(Counter(row[0] for row in late))}")
print("profile | symbol | rank | metrics known | facts filed until | last report")
for row in late:
    print(" | ".join(str(value) for value in row))
