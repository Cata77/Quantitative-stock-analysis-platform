BEGIN READ ONLY;
\pset format unaligned
\pset fieldsep '|'
WITH run AS (SELECT * FROM research.scoring_runs WHERE score_run_id='bead056b-eb58-4e18-aa5b-6e7815d6f8e9'),
classified AS (
    SELECT DISTINCT ON (c.issuer_id) c.issuer_id, c.mapped_sector
    FROM reference.issuer_classifications c CROSS JOIN run
    WHERE c.classification_version_id = CAST(run.request->'inputs'->>'classificationVersion' AS uuid)
      AND c.effective_from <= run.as_of_date AND (c.effective_to IS NULL OR c.effective_to > run.as_of_date)
      AND c.available_at <= run.knowledge_cutoff AND c.observed_at <= run.knowledge_cutoff
    ORDER BY c.issuer_id, c.effective_from DESC, c.available_at DESC, c.issuer_classification_id),
sic AS (
    SELECT DISTINCT ON (i.issuer_id) i.issuer_id, NULLIF(o.payload->>'sic','') sic, o.payload->>'form' form
    FROM market_data.observations o JOIN reference.instruments i USING (instrument_id) CROSS JOIN run
    WHERE o.event_type='FILING_FACTS' AND o.observed_at <= run.knowledge_cutoff
    ORDER BY i.issuer_id, o.observed_at DESC, o.observation_key),
prof AS (
    SELECT DISTINCT ON (p.issuer_id) p.issuer_id, p.reason FROM fundamentals.profile_observations p CROSS JOIN run
    WHERE p.available_at <= run.knowledge_cutoff ORDER BY p.issuer_id, p.available_at DESC)
SELECT l.symbol, s.scoring_profile, sic.sic, sic.form, c.mapped_sector, s.eligible, prof.reason, iss.*
FROM research.stock_scores s
JOIN research.score_lineage l USING (score_run_id, instrument_id)
LEFT JOIN classified c ON c.issuer_id=l.issuer_id
LEFT JOIN sic ON sic.issuer_id=l.issuer_id
LEFT JOIN prof ON prof.issuer_id=l.issuer_id
LEFT JOIN reference.issuers iss ON iss.issuer_id=l.issuer_id
WHERE s.score_run_id=(SELECT score_run_id FROM run) AND (s.scoring_profile<>'GENERAL' OR c.mapped_sector IN ('Financials','Real Estate'))
ORDER BY s.scoring_profile, sic.sic, l.symbol;
COMMIT;
