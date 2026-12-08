SELECT ingestion_run_id, status, expected_count, staged_count, accepted_count, failed_count FROM operations.ingestion_runs WHERE ingestion_run_id IN ('0a985333-eef8-45a5-bf9e-ca5196df1607','18475e48-caba-4731-94c0-3dc0eb18b67e') ORDER BY created_at;
SELECT mapping_version, period_end, quality_state, source_unit, count(*) facts, count(DISTINCT regulated_entity_id) entities, min(available_at) FROM fundamentals.regulatory_facts WHERE mapping_version='ffiec-y9c-v2' GROUP BY 1,2,3,4 ORDER BY 2,1,3,4;
SELECT effective_from, count(*) links, count(DISTINCT issuer_id) issuers FROM fundamentals.issuer_regulated_entity_links GROUP BY 1 ORDER BY 1;
-- CET1 ratio as reported vs recomputed from the imported facts, per quarter (v2 import).
SELECT f.period_end, count(*) entities,
  count(*) FILTER (WHERE abs(cet1_ratio-recomputed)<=0.0001) reconciled
FROM (SELECT f.period_end, f.regulated_entity_id,
        max(f.numeric_value) FILTER (WHERE f.metric_code='CET1_RATIO') cet1_ratio,
        round(coalesce(max(f.numeric_value) FILTER (WHERE f.metric_code='CET1_CAPITAL'),max(f.numeric_value) FILTER (WHERE f.metric_code='CET1_CAPITAL_ADVANCED'))
              / max(f.numeric_value) FILTER (WHERE f.metric_code='RISK_WEIGHTED_ASSETS'),4) recomputed
      FROM fundamentals.regulatory_facts f WHERE f.mapping_version='ffiec-y9c-v2' GROUP BY 1,2) f
GROUP BY 1 ORDER BY 1;
-- Trailing twelve months = YTD 2026-09-30 + FY 2025 - YTD 2025-09-30 (preparation v6), in USD bn.
SELECT e.legal_name,
  round(sum(CASE f.period_end WHEN '2025-09-30' THEN -1 ELSE 1 END*f.numeric_value) FILTER (WHERE f.metric_code='NET_INCOME_HOLDING_COMPANY_YTD')/1e9,2) net_income_ttm,
  round(sum(CASE f.period_end WHEN '2025-09-30' THEN -1 ELSE 1 END*f.numeric_value) FILTER (WHERE f.metric_code='COMMON_DIVIDENDS_DECLARED_YTD')/1e9,2) common_dividends_ttm,
  count(DISTINCT f.period_end) periods
FROM fundamentals.regulatory_facts f JOIN fundamentals.regulated_entities e USING (regulated_entity_id)
WHERE f.mapping_version='ffiec-y9c-v2' AND f.quality_state='VALID' GROUP BY 1 ORDER BY 2 DESC;
