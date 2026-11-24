-- P3 banks: FR Y-9C (consolidated holding company) regulatory facts from the FFIEC NIC BHCF files.
-- Item codes verified on the official FR Y-9C form (Federal Reserve, OMB 7100-0128, approval
-- expires December 31, 2028): Schedule HC-R Part I items 19, 31, 46, 47 and 60 (column A BHCA =
-- standardized approach, column B BHCW = advanced approaches holding companies that exited the
-- parallel run), Schedule HC-N item 9 and Schedule HC-C item 12. Dollar amounts are reported in
-- thousands; ratios and buffers as percentages with four decimals (e.g. 12.3456). The mapping
-- converts both to canonical units (USD, fraction). Evidence: Documentation/evidence/p3/README.md.

INSERT INTO fundamentals.metric_definitions VALUES
('CET1_CAPITAL','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Common equity tier 1 capital, standardized approach column; consolidated holding company'),
('CET1_CAPITAL_ADVANCED','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Common equity tier 1 capital, advanced approaches column; consolidated holding company'),
('RISK_WEIGHTED_ASSETS','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Total risk-weighted assets, standardized approach; consolidated holding company'),
('RISK_WEIGHTED_ASSETS_ADVANCED','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Total risk-weighted assets, advanced approaches rule; consolidated holding company'),
('TIER1_LEVERAGE_RATIO','REGULATORY','INSTANT','pure','RATIO','fundamentals-v1','Tier 1 leverage ratio as reported; consolidated holding company'),
('STRESS_CAPITAL_BUFFER','REGULATORY','INSTANT','pure','RATIO','fundamentals-v1','Capital plan rule holding companies: stress capital buffer component of the capital conservation buffer requirement (standardized)'),
('GSIB_SURCHARGE','REGULATORY','INSTANT','pure','RATIO','fundamentals-v1','Capital plan rule holding companies: GSIB surcharge component of the capital conservation buffer requirement (standardized), if applicable'),
('COUNTERCYCLICAL_BUFFER','REGULATORY','INSTANT','pure','RATIO','fundamentals-v1','Capital plan rule holding companies: countercyclical capital buffer component (standardized), if applicable'),
('STRESS_CAPITAL_BUFFER_ADVANCED','REGULATORY','INSTANT','pure','RATIO','fundamentals-v1','Advanced approaches column of item 60.a (2.500 percent for advanced approaches)'),
('GSIB_SURCHARGE_ADVANCED','REGULATORY','INSTANT','pure','RATIO','fundamentals-v1','Advanced approaches column of item 60.b'),
('COUNTERCYCLICAL_BUFFER_ADVANCED','REGULATORY','INSTANT','pure','RATIO','fundamentals-v1','Advanced approaches column of item 60.c'),
('PAST_DUE_30_89_LOANS','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Total loans and leases 30 through 89 days past due and still accruing'),
('PAST_DUE_90_LOANS','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Total loans and leases 90 days or more past due and still accruing'),
('NONACCRUAL_LOANS','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Total nonaccrual loans and leases'),
('GROSS_LOANS','REGULATORY','INSTANT','USD','BALANCE','fundamentals-v1','Total loans and leases held for investment and held for sale, net of unearned income');

INSERT INTO fundamentals.source_metric_mappings VALUES
('ffiec-y9c-v1','ffiec','BHCAP859','CET1_CAPITAL','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 19, column A'),
('ffiec-y9c-v1','ffiec','BHCWP859','CET1_CAPITAL_ADVANCED','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 19, column B'),
('ffiec-y9c-v1','ffiec','BHCAA223','RISK_WEIGHTED_ASSETS','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 46.a (from Part II item 31)'),
('ffiec-y9c-v1','ffiec','BHCWA223','RISK_WEIGHTED_ASSETS_ADVANCED','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 46.b'),
('ffiec-y9c-v1','ffiec','BHCAP793','CET1_RATIO','percent',0.01,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 47, column A; percentage converted to a fraction'),
('ffiec-y9c-v1','ffiec','BHCWP793','CET1_RATIO_ADVANCED','percent',0.01,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 47, column B; percentage converted to a fraction'),
('ffiec-y9c-v1','ffiec','BHCA7204','TIER1_LEVERAGE_RATIO','percent',0.01,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 31; percentage converted to a fraction'),
('ffiec-y9c-v1','ffiec','BHCALE85','STRESS_CAPITAL_BUFFER','percent',0.01,1,'2020-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 60.a, column A'),
('ffiec-y9c-v1','ffiec','BHCALE86','GSIB_SURCHARGE','percent',0.01,1,'2020-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 60.b, column A'),
('ffiec-y9c-v1','ffiec','BHCALE87','COUNTERCYCLICAL_BUFFER','percent',0.01,1,'2020-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 60.c, column A'),
('ffiec-y9c-v1','ffiec','BHCWLE85','STRESS_CAPITAL_BUFFER_ADVANCED','percent',0.01,1,'2020-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 60.a, column B'),
('ffiec-y9c-v1','ffiec','BHCWLE86','GSIB_SURCHARGE_ADVANCED','percent',0.01,1,'2020-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 60.b, column B'),
('ffiec-y9c-v1','ffiec','BHCWLE87','COUNTERCYCLICAL_BUFFER_ADVANCED','percent',0.01,1,'2020-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-R Part I item 60.c, column B'),
('ffiec-y9c-v1','ffiec','BHCK1406','PAST_DUE_30_89_LOANS','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-N item 9, column A'),
('ffiec-y9c-v1','ffiec','BHCK1407','PAST_DUE_90_LOANS','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-N item 9, column B'),
('ffiec-y9c-v1','ffiec','BHCK1403','NONACCRUAL_LOANS','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-N item 9, column C'),
('ffiec-y9c-v1','ffiec','BHCK2122','GROSS_LOANS','USD_THOUSANDS',1000,1,'2015-01-01',NULL,'ENTITY_WIDE_ONLY','FR Y-9C HC-C item 12, consolidated column');
