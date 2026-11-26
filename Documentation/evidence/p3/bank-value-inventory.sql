BEGIN READ ONLY;
\pset format unaligned
\pset fieldsep '|'
WITH banks(cik,sym) AS (VALUES
 ('0000019617','JPM'),('0000070858','BAC'),('0000831001','C'),('0000072971','WFC'),('0000036104','USB'),
 ('0000713676','PNC'),('0000092230','TFC'),('0000927628','COF'),('0001390777','BNY'),('0000093751','STT'),
 ('0000073124','NTRS'),('0000035527','FITB'),('0000036270','MTB'),('0000049196','HBAN'),('0000091576','KEY'),
 ('0001281761','RF'),('0000759944','CFG'),('0000004962','AXP'),('0001601712','SYF')),
art AS (
 SELECT DISTINCT ON (b.cik) b.cik,b.sym,a.inline_content->'companyFacts'->'facts'->'us-gaap' facts
 FROM banks b JOIN operations.source_artifacts a ON a.request_key LIKE 'sec:'||b.cik||':%'
 WHERE a.inline_content->'companyFacts' IS NOT NULL ORDER BY b.cik,a.retrieved_at DESC)
SELECT sym,k concept,
 (SELECT string_agg(DISTINCT coalesce(x->>'start','')||'..'||(x->>'end')||'='||(x->>'val'),' ; ')
  FROM jsonb_each(facts->k->'units') u, jsonb_array_elements(u.value) x
  WHERE x->>'end'='2026-09-30' AND x->>'form' LIKE '10-Q%') q3
FROM art, jsonb_object_keys(facts) k
WHERE k ~* '(^PaymentsForRepurchase.*Common|^ProceedsFrom.*(Stock|Equity|Share)|^Payments.*Dividend|^Dividends.*Common|IntangibleAssets|^Goodwill$|^StockholdersEquity$|^PreferredStock(Value|IncludingAdditional|.*Outstanding)|CommonStockholdersEquity|MortgageServicing|^ServicingAsset)'
ORDER BY 2,1;
COMMIT;
