-- P3 banks: SEC mapping sec-us-gaap-v3 for the BANK Value inputs of model 1.6.0.
-- sec-us-gaap-v1 and -v2 stay unchanged (publications keep reproducing). v3 = v2 plus standard
-- us-gaap concepts found in the 2026-09-30 10-Q of the mapped banks (inventory in
-- Documentation/evidence/p3/README.md). A lower priority wins per issuer, metric and period.
-- Facts for v3 exist only after an SEC collection with SEC_MAPPING_VERSION=sec-us-gaap-v3.

INSERT INTO fundamentals.source_metric_mappings
SELECT 'sec-us-gaap-v3',taxonomy,source_concept,metric_code,source_unit,multiplier,
       CASE source_concept
           -- The total excluding goodwill (finite plus indefinite lived) is the tangible equity
           -- deduction; the finite-lived net amount becomes the fallback.
           WHEN 'FiniteLivedIntangibleAssetsNet' THEN 2
           -- Common-only proceeds come first; the generic concept may include preferred stock.
           WHEN 'ProceedsFromStockIssuance' THEN 2
           ELSE priority END,
       valid_from,valid_to,dimension_policy,notes
FROM fundamentals.source_metric_mappings WHERE mapping_version='sec-us-gaap-v2';

INSERT INTO fundamentals.source_metric_mappings VALUES
('sec-us-gaap-v3','us-gaap','IntangibleAssetsNetExcludingGoodwill','INTANGIBLES','USD',1,1,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Total intangible assets excluding goodwill (finite and indefinite lived); servicing assets are separate concepts and are not deducted'),
('sec-us-gaap-v3','us-gaap','PreferredStockValueOutstanding','PREFERRED_EQUITY','USD',1,2,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Fallback when PreferredStockValue is absent for the period; carrying value of outstanding preferred stock'),
('sec-us-gaap-v3','us-gaap','PreferredStockIncludingAdditionalPaidInCapitalNetOfDiscount','PREFERRED_EQUITY','USD',1,3,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Fallback: preferred stock carrying value including additional paid-in capital, net of discount'),
('sec-us-gaap-v3','us-gaap','ProceedsFromIssuanceOfCommonStock','STOCK_ISSUANCE','USD',1,1,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Cash proceeds from common stock issuance; preferred issuance is not part of common payout'),
('sec-us-gaap-v3','us-gaap','DividendsCommonStockCash','COMMON_DIVIDENDS','USD',1,2,
 '2009-01-01',NULL,'ENTITY_WIDE_ONLY',
 'Fallback when PaymentsOfDividendsCommonStock is absent for the period: cash dividends declared on common stock (statement of equity), not cash paid');
