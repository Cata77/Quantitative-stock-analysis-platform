-- P4 history: SEC mapping sec-us-gaap-v4 = v3 plus three us-gaap concepts that the members used
-- before 2018 for pretax income, cost of revenue and operating cash flow. v3 was built on filings
-- from 2022; on the 2016 filings of the reconstructed members (inventory in
-- Documentation/evidence/p4/README.md) it misses:
--   * IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments
--     (353 CIKs), the pretax income before equity-method income;
--   * CostOfGoodsSold (208 CIKs), removed from the taxonomy in 2018;
--   * NetCashProvidedByUsedInOperatingActivitiesContinuingOperations (306 CIKs).
-- Each one is a fallback: a lower priority wins per issuer, metric and period, so a filing that
-- also reports the v3 concept keeps it. v1-v3 stay unchanged and publications keep reproducing.
-- Facts for v4 exist only in a collection made with it: for now the research SEC collections
-- (quant_research.sec_history --mapping sec-us-gaap-v4); the collector does not accept v4.

INSERT INTO fundamentals.source_metric_mappings
SELECT 'sec-us-gaap-v4',taxonomy,source_concept,metric_code,source_unit,multiplier,priority,
       valid_from,valid_to,dimension_policy,notes
FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v3';

INSERT INTO fundamentals.source_metric_mappings VALUES
('sec-us-gaap-v4','us-gaap',
 'IncomeLossFromContinuingOperationsBeforeIncomeTaxesMinorityInterestAndIncomeLossFromEquityMethodInvestments',
 'PRETAX_INCOME','USD',1,2,'2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Fallback for filings without the v3 concept, mostly before 2018: pretax income from continuing operations before equity-method income'),
('sec-us-gaap-v4','us-gaap','CostOfGoodsSold','COST_OF_REVENUE','USD',1,3,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Fallback: total cost of goods sold, the concept used until the 2018 taxonomy'),
('sec-us-gaap-v4','us-gaap','NetCashProvidedByUsedInOperatingActivitiesContinuingOperations',
 'OPERATING_CASH_FLOW','USD',1,2,'2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Fallback when the total operating cash flow is absent for the period: continuing operations only');

ALTER TABLE research.sec_collections DROP CONSTRAINT ck_research_sec_collection_mapping;
ALTER TABLE research.sec_collections ADD CONSTRAINT ck_research_sec_collection_mapping
    CHECK (mapping_version IN ('sec-us-gaap-v1','sec-us-gaap-v2','sec-us-gaap-v3',
        'sec-us-gaap-v4'));
