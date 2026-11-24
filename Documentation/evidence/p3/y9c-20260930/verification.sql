SELECT status, expected_count, staged_count, accepted_count, failed_count FROM operations.ingestion_runs WHERE ingestion_run_id='6161f19f-814a-4b71-868f-042365a9d3d0';
SELECT mapping_version, quality_state, source_unit, count(*) facts, count(DISTINCT regulated_entity_id) entities FROM fundamentals.regulatory_facts GROUP BY 1,2,3 ORDER BY 1,2,3;
SELECT count(*) links, count(DISTINCT issuer_id) issuers, min(available_at) FROM fundamentals.issuer_regulated_entity_links;
SELECT i.cik, e.rssd_id, e.legal_name,
  max(f.numeric_value) FILTER (WHERE f.metric_code='CET1_RATIO') cet1_ratio,
  round(coalesce(max(f.numeric_value) FILTER (WHERE f.metric_code='CET1_CAPITAL'),max(f.numeric_value) FILTER (WHERE f.metric_code='CET1_CAPITAL_ADVANCED'))
        / max(f.numeric_value) FILTER (WHERE f.metric_code='RISK_WEIGHTED_ASSETS'),4) recomputed,
  round(max(f.numeric_value) FILTER (WHERE f.metric_code='NONACCRUAL_LOANS')/max(f.numeric_value) FILTER (WHERE f.metric_code='GROSS_LOANS'),4) nonaccrual_share
FROM fundamentals.regulatory_facts f JOIN fundamentals.regulated_entities e USING (regulated_entity_id)
JOIN fundamentals.issuer_regulated_entity_links l USING (link_id) JOIN reference.issuers i USING (issuer_id)
GROUP BY 1,2,3 ORDER BY 3;
SELECT profile, reason, count(*) FROM fundamentals.profile_observations WHERE profile='BANK' GROUP BY 1,2;
