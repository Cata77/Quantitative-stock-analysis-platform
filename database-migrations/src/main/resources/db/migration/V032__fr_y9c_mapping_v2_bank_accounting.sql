-- P3 banks: FR Y-9C mapping ffiec-y9c-v2 = ffiec-y9c-v1 plus the accounting items the BANK Value
-- and ROA inputs need, so that every mapped holding company (Citigroup included, whose SEC
-- companyfacts stop at the 2025 10-K) is measured from one regulatory source, at the CET1 period.
-- ffiec-y9c-v1 stays unchanged: model 1.6.0 requests keep reading only v1 facts.
--
-- Item codes verified on the official FR Y-9C form (OMB 7100-0128, approval expires December 31,
-- 2028; downloaded 2026-12-07 from federalreserve.gov) and its instructions:
--   Schedule HC item 12 "Total assets" (BHCK 2170); item 23 "Perpetual preferred stock and related
--   surplus" (BHCK 3283); item 27.a "Total holding company equity capital" (BHCK 3210, excludes
--   noncontrolling interests, item 27.b BHCK 3000).
--   Schedule HC-M item 12.b "Goodwill" (BHCK 3163) and 12.c "All other intangible assets"
--   (BHCK JF76); mortgage servicing assets (12.a, BHCK 3164) are not deducted, as in SEC v3.
--   Schedule HI-A item 4 "Net income (loss) attributable to holding company" (BHCK 4340, equal to
--   Schedule HI item 14), item 10 "Cash dividends declared on preferred stock" (BHCK 4598) and
--   item 11 "Cash dividends declared on common stock" (BHCK 4460). Schedule HI and HI-A amounts
--   are calendar year-to-date (instructions: "All amounts in Schedule HI-A, other than those
--   reported in items 1, 3, and 12, should represent net aggregate changes for the calendar
--   year-to-date").
-- Not mapped on purpose: HI-A item 8 "Purchase of treasury stock" (BHCK 4783) covers only shares
-- acquired without retirement (preferred or common); retirements are netted with share-based
-- compensation in item 6.b (BHCK 3580). Banks that retire repurchased shares report zero in
-- item 8 (BAC, FITB, RF, AXP, TFC on 2026-09-30), so repurchases and issuance stay on SEC.
-- Amounts are in thousands of USD.

INSERT INTO fundamentals.metric_definitions VALUES
('HOLDING_COMPANY_EQUITY','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','FR Y-9C HC item 27.a: total holding company equity capital, including perpetual preferred stock, excluding noncontrolling interests'),
('PERPETUAL_PREFERRED_EQUITY','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','FR Y-9C HC item 23: perpetual preferred stock and related surplus'),
('REGULATORY_GOODWILL','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','FR Y-9C HC-M item 12.b: goodwill'),
('REGULATORY_OTHER_INTANGIBLES','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','FR Y-9C HC-M item 12.c: all other intangible assets (excludes goodwill and mortgage servicing assets)'),
('REGULATORY_TOTAL_ASSETS','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','FR Y-9C HC item 12: total assets'),
('NET_INCOME_HOLDING_COMPANY_YTD','REGULATORY','DURATION','USD','ADDITIVE','fundamentals-v1','FR Y-9C HI-A item 4 (= HI item 14): net income attributable to holding company, calendar year-to-date ending at the report date'),
('PREFERRED_DIVIDENDS_DECLARED_YTD','REGULATORY','DURATION','USD','ADDITIVE','fundamentals-v1','FR Y-9C HI-A item 10: cash dividends declared on preferred stock, calendar year-to-date'),
('COMMON_DIVIDENDS_DECLARED_YTD','REGULATORY','DURATION','USD','ADDITIVE','fundamentals-v1','FR Y-9C HI-A item 11: cash dividends declared on common stock, calendar year-to-date');

INSERT INTO fundamentals.source_metric_mappings
SELECT 'ffiec-y9c-v2',taxonomy,source_concept,metric_code,source_unit,multiplier,priority,
       valid_from,valid_to,dimension_policy,notes
FROM fundamentals.source_metric_mappings WHERE mapping_version='ffiec-y9c-v1';

INSERT INTO fundamentals.source_metric_mappings VALUES
('ffiec-y9c-v2','ffiec','BHCK3210','HOLDING_COMPANY_EQUITY','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC item 27.a'),
('ffiec-y9c-v2','ffiec','BHCK3283','PERPETUAL_PREFERRED_EQUITY','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC item 23'),
('ffiec-y9c-v2','ffiec','BHCK3163','REGULATORY_GOODWILL','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-M item 12.b'),
('ffiec-y9c-v2','ffiec','BHCKJF76','REGULATORY_OTHER_INTANGIBLES','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-M item 12.c'),
('ffiec-y9c-v2','ffiec','BHCK2170','REGULATORY_TOTAL_ASSETS','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC item 12'),
('ffiec-y9c-v2','ffiec','BHCK4340','NET_INCOME_HOLDING_COMPANY_YTD','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HI-A item 4; calendar year-to-date; a loss is a valid negative value'),
('ffiec-y9c-v2','ffiec','BHCK4598','PREFERRED_DIVIDENDS_DECLARED_YTD','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HI-A item 10; calendar year-to-date'),
('ffiec-y9c-v2','ffiec','BHCK4460','COMMON_DIVIDENDS_DECLARED_YTD','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HI-A item 11; calendar year-to-date');

-- Regulatory facts of one mapping version. The latest import of each entity and period wins within
-- that mapping only, so a v2 import never hides or duplicates the v1 facts that model 1.6.0
-- requests read. The two-argument function (every mapping, Call Report included) is unchanged.
CREATE FUNCTION fundamentals.regulatory_facts_as_of(p_issuer UUID,p_cutoff TIMESTAMPTZ,p_mapping TEXT)
RETURNS SETOF fundamentals.regulatory_facts LANGUAGE sql STABLE AS $$
WITH revisions AS (
    SELECT f AS fact,l.scope,l.effective_from,l.effective_to,
        dense_rank() OVER (PARTITION BY f.regulated_entity_id,f.period_end
            ORDER BY f.available_at DESC) revision_rank
    FROM fundamentals.regulatory_facts f
    JOIN fundamentals.issuer_regulated_entity_links l USING (link_id)
    WHERE l.issuer_id=p_issuer AND l.available_at<=p_cutoff AND f.mapping_version=p_mapping
        AND f.available_at<=p_cutoff AND f.observed_at<=p_cutoff
)
SELECT (fact).* FROM revisions WHERE revision_rank=1 AND scope='SAME_LEGAL_ENTITY'
    AND effective_from<=(fact).period_end AND (effective_to IS NULL OR effective_to>(fact).period_end)
    AND (fact).quality_state='VALID'
$$;
-- R__security_grants grants every function only when it changes; grant this one explicitly.
REVOKE EXECUTE ON FUNCTION fundamentals.regulatory_facts_as_of(UUID,TIMESTAMPTZ,TEXT) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION fundamentals.regulatory_facts_as_of(UUID,TIMESTAMPTZ,TEXT)
    TO quant_ingestion,quant_scoring,quant_research;
