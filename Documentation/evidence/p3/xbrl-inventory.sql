BEGIN READ ONLY;
\pset format unaligned
\pset fieldsep '|'
WITH members AS (
    SELECT DISTINCT l.issuer_id FROM research.score_lineage l WHERE l.score_run_id='bead056b-eb58-4e18-aa5b-6e7815d6f8e9'),
sic AS (
    SELECT DISTINCT ON (f.issuer_id) f.issuer_id, NULLIF(o.payload->>'sic','')::int sic
    FROM fundamentals.profile_observations f JOIN market_data.observations o USING (observation_key)
    JOIN members USING (issuer_id)
    WHERE o.event_type='FILING_FACTS' AND f.available_at<='2026-11-01T20:00Z'
    ORDER BY f.issuer_id, f.available_at DESC),
grp AS (
    SELECT s.issuer_id, i.cik, CASE
        WHEN s.sic=6798 OR i.cik='0001687229' THEN 'REIT'
        WHEN s.sic BETWEEN 6020 AND 6029 OR i.cik IN ('0000004962','0001601712') THEN 'BANK'
        WHEN s.sic BETWEEN 6330 AND 6339 AND i.cik NOT IN ('0001067983','0000060086') THEN 'PC_INSURER'
        WHEN s.sic BETWEEN 6310 AND 6329 AND s.sic<>6324 THEN 'LIFE_INSURER' END g
    FROM sic s JOIN reference.issuers i USING (issuer_id)),
art AS (
    SELECT DISTINCT ON (g.cik) g.cik, g.g, a.inline_content->'companyFacts'->'facts'->'us-gaap' facts
    FROM grp g JOIN operations.source_artifacts a ON a.request_key LIKE 'sec:'||g.cik||':%'
    WHERE g.g IS NOT NULL ORDER BY g.cik, a.retrieved_at DESC),
c AS (
    SELECT art.g, art.cik, k concept,
        (SELECT max(x->>'end') FROM jsonb_each(art.facts->k->'units') u, jsonb_array_elements(u.value) x) last_end
    FROM art, jsonb_object_keys(art.facts) k
    WHERE (art.g='BANK' AND k ~* '(Tier1|TierOne|CommonEquityTier|RiskWeighted|Nonaccrual|PastDue|LoansAndLeasesReceivable|FinancingReceivable.*Nonaccrual|Goodwill$|IntangibleAssetsNetExcludingGoodwill|StockholdersEquity$|NetIncomeLossAvailableToCommon|PaymentsOfDividendsCommonStock|PaymentsForRepurchaseOfCommonStock|CapitalConservationBuffer|CapitalRequired)')
       OR (art.g='REIT' AND k ~* '(RealEstate.*Deprec|DepreciationAndAmortization$|Depreciation$|GainLoss.*RealEstate|GainOnSale.*RealEstate|ImpairmentOfRealEstate|RealEstate.*Impairment|FundsFromOperations|InterestPaid|InterestExpense$|DividendsCommonStock|NoncashRent|StraightLineRent|OperatingLeaseLeaseIncome|LongTermDebt$|Goodwill$)')
       OR (art.g IN ('PC_INSURER','LIFE_INSURER') AND k ~* '(Statutory|RiskBased|PremiumsEarnedNet|PolicyholderBenefitsAndClaimsIncurred|LiabilityForClaimsAndClaimsAdjustmentExpense|DeferredPolicyAcquisitionCost|NetIncomeLossAvailableToCommon|Goodwill$|IntangibleAssetsNetExcludingGoodwill|PaymentsOfDividendsCommonStock|PaymentsForRepurchaseOfCommonStock)'))
SELECT g, concept, count(*) issuers, count(*) FILTER (WHERE last_end>='2025-06-30') recent,
       (SELECT count(*) FROM art a2 WHERE a2.g=c.g) group_size
FROM c GROUP BY g, concept HAVING count(*)>=2 ORDER BY g, recent DESC, concept;
COMMIT;
