-- P4: SEC mapping sec-us-gaap-v6 = v5 plus three long-term debt concepts, for preparation
-- canonical-preparation-v9 (model 1.10.0), which fills a missing part of the long-term debt:
--   * LongTermDebt: where a company reports both parts and the total is above the noncurrent one,
--     the total is their sum within 0.5% in 87% of 2655 periods, and within 1% of assets in 96%;
--   * LongTermDebtAndCapitalLeaseObligations and its current part: they include finance leases
--     (median 1% of the noncurrent line), so a score that uses them carries a LIMITATION.
-- They are metrics of their own, not fallbacks of DEBT_CURRENT or DEBT_NONCURRENT, so a reported
-- part is never replaced and the rule stays in the versioned preparation. DebtCurrent is left out:
-- it holds short-term borrowings and matches in 73% of the periods only.
-- v1-v5 stay unchanged. Facts for v6 exist only in a collection made with it: for now the research
-- SEC collections; the collector does not accept v6.

INSERT INTO fundamentals.metric_definitions VALUES
('LONG_TERM_DEBT_TOTAL','BALANCE_SHEET','INSTANT','USD','BALANCE','fundamentals-v1',
 'Long-term debt including its current part; source of a missing part'),
('DEBT_WITH_LEASES_CURRENT','BALANCE_SHEET','INSTANT','USD','BALANCE','fundamentals-v1',
 'Current long-term debt combined with finance lease obligations'),
('DEBT_WITH_LEASES_NONCURRENT','BALANCE_SHEET','INSTANT','USD','BALANCE','fundamentals-v1',
 'Noncurrent long-term debt combined with finance lease obligations');

INSERT INTO fundamentals.source_metric_mappings
SELECT 'sec-us-gaap-v6',taxonomy,source_concept,metric_code,source_unit,multiplier,priority,
       valid_from,valid_to,dimension_policy,notes
FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v5';

INSERT INTO fundamentals.source_metric_mappings VALUES
('sec-us-gaap-v6','us-gaap','LongTermDebt','LONG_TERM_DEBT_TOTAL','USD',1,1,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY','Total; only preparation v9 reads it'),
('sec-us-gaap-v6','us-gaap','LongTermDebtAndCapitalLeaseObligationsCurrent',
 'DEBT_WITH_LEASES_CURRENT','USD',1,1,'2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Includes finance leases; only preparation v9 reads it'),
('sec-us-gaap-v6','us-gaap','LongTermDebtAndCapitalLeaseObligations',
 'DEBT_WITH_LEASES_NONCURRENT','USD',1,1,'2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Includes finance leases; only preparation v9 reads it');

ALTER TABLE research.sec_collections DROP CONSTRAINT ck_research_sec_collection_mapping;
ALTER TABLE research.sec_collections ADD CONSTRAINT ck_research_sec_collection_mapping
    CHECK (mapping_version IN ('sec-us-gaap-v1','sec-us-gaap-v2','sec-us-gaap-v3',
        'sec-us-gaap-v4','sec-us-gaap-v5','sec-us-gaap-v6'));
