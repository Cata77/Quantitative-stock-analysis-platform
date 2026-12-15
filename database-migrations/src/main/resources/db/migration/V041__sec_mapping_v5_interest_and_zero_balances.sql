-- P4: SEC mapping sec-us-gaap-v5 = v4 plus
--   * InterestExpenseNonoperating as a fallback of InterestExpense: filers moved to it (in the
--     production publication of 2026-12-08, 192 of the 335 GENERAL companies without interest
--     report it). Where one period was filed under both, 1225 of 1268 amounts are equal.
--     InterestExpenseDebt is left out: it covers only debt and differs by more than 50% at 8 of 40
--     companies; InterestAndDebtExpense too: only 5 companies report it beside InterestExpense;
--   * evidence metrics for an omitted preferred-equity or minority-interest line (preparation
--     canonical-preparation-v8, model 1.9.0). No formula reads their values.
-- v1-v4 stay unchanged. Facts for v5 exist only in a collection made with it: for now the research
-- SEC collections; the collector does not accept v5.

INSERT INTO fundamentals.metric_definitions VALUES
('TOTAL_LIABILITIES','BALANCE_SHEET','INSTANT','USD','BALANCE','fundamentals-v1',
 'Total liabilities; evidence that liabilities and parent equity exhaust the balance sheet'),
('LIABILITIES_AND_EQUITY','BALANCE_SHEET','INSTANT','USD','BALANCE','fundamentals-v1',
 'Total liabilities and equity; evidence that liabilities and parent equity exhaust the balance sheet'),
('TOTAL_EQUITY','BALANCE_SHEET','INSTANT','USD','BALANCE','fundamentals-v1',
 'Equity including noncontrolling interests; evidence of a minority interest'),
('REDEEMABLE_MINORITY_INTEREST','BALANCE_SHEET','INSTANT','USD','BALANCE','fundamentals-v1',
 'Redeemable noncontrolling interest outside equity; evidence of a minority interest'),
('MINORITY_INCOME','INCOME','DURATION','USD','ADDITIVE','fundamentals-v1',
 'Net income attributable to noncontrolling interests; evidence of a minority interest'),
('PREFERRED_SHARES_ISSUED','BALANCE_SHEET','INSTANT','shares','BALANCE','fundamentals-v1',
 'Preferred shares issued; evidence of preferred equity'),
('PREFERRED_SHARES_OUTSTANDING','BALANCE_SHEET','INSTANT','shares','BALANCE','fundamentals-v1',
 'Preferred shares outstanding; evidence of preferred equity'),
('PREFERRED_DIVIDENDS','CASH_FLOW','DURATION','USD','ADDITIVE','fundamentals-v1',
 'Preferred dividends; evidence of preferred equity');

INSERT INTO fundamentals.source_metric_mappings
SELECT 'sec-us-gaap-v5',taxonomy,source_concept,metric_code,source_unit,multiplier,priority,
       valid_from,valid_to,dimension_policy,notes
FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v4';

INSERT INTO fundamentals.source_metric_mappings VALUES
('sec-us-gaap-v5','us-gaap','InterestExpenseNonoperating','INTEREST_EXPENSE','USD',1,2,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Fallback for filers that replaced InterestExpense; equal in 97% of the periods filed under both'),
('sec-us-gaap-v5','us-gaap','Liabilities','TOTAL_LIABILITIES','USD',1,1,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','LiabilitiesAndStockholdersEquity','LIABILITIES_AND_EQUITY','USD',1,1,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap',
 'StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest','TOTAL_EQUITY','USD',1,1,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','RedeemableNoncontrollingInterestEquityCarryingAmount',
 'REDEEMABLE_MINORITY_INTEREST','USD',1,1,'2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','NetIncomeLossAttributableToNoncontrollingInterest',
 'MINORITY_INCOME','USD',1,1,'2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','PreferredStockSharesIssued','PREFERRED_SHARES_ISSUED','shares',1,1,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','PreferredStockSharesOutstanding','PREFERRED_SHARES_OUTSTANDING',
 'shares',1,1,'2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','PreferredStockDividendsIncomeStatementImpact','PREFERRED_DIVIDENDS',
 'USD',1,1,'2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','DividendsPreferredStock','PREFERRED_DIVIDENDS','USD',1,2,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only'),
('sec-us-gaap-v5','us-gaap','PaymentsOfDividendsPreferredStockAndPreferenceStock',
 'PREFERRED_DIVIDENDS','USD',1,3,'2009-01-01',NULL,'ENTITY_WIDE_ONLY','Evidence only');

ALTER TABLE research.sec_collections DROP CONSTRAINT ck_research_sec_collection_mapping;
ALTER TABLE research.sec_collections ADD CONSTRAINT ck_research_sec_collection_mapping
    CHECK (mapping_version IN ('sec-us-gaap-v1','sec-us-gaap-v2','sec-us-gaap-v3',
        'sec-us-gaap-v4','sec-us-gaap-v5'));
