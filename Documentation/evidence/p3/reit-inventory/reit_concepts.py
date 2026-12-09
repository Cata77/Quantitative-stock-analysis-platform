"""Read-only REIT inventory: which inputs of the EQUITY_REIT contract SEC XBRL can feed.

For every EQUITY_REIT row of a publication, reads the latest stored SEC companyfacts response and,
per contract component, lists the candidate concepts (regex) with the number of issuers for which a
value exists at the issuer's latest reported period end: a balance at that end, or a trailing
twelve months built from facts (a ~1-year duration, YTD + prior fiscal year - prior YTD, or four
contiguous quarters). Nothing is written (read-only transaction, rolled back).

Usage: python -I reit_concepts.py <repo root> <score run id> <output dir>
"""
import json
import re
import sys
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import psycopg

ROOT, RUN, OUT = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
COMPONENTS = {
    "NET_INCOME": r"^(NetIncomeLoss|ProfitLoss|NetIncomeLossAvailableToCommonStockholdersBasic)$",
    "DEPRECIATION_AMORTIZATION": r"(?i)deprec|amortiz",
    "GAINS_LOSSES_ON_PROPERTY": r"(?i)gain.*(sale|dispos|realestate|propert)|(sale|dispos).*gain",
    "IMPAIRMENT": r"(?i)impairment",
    "INTEREST": r"(?i)^interest(expense|paid)",
    "INCOME_TAX": r"^(IncomeTaxExpenseBenefit|IncomeTaxesPaidNet)$",
    "JV_AND_NONCONTROLLING": r"(?i)equitymethod|noncontrolling|unconsolidated|minorityinterest",
    "CAPEX_TI_LEASING": (r"(?i)tenantimprov|leasingcommission|leasingcost|capitalimprov|recurringcapital"
                         r"|maintenance|paymentstoacquire.*realestate|paymentstodeveloprealestate"
                         r"|paymentsforcapitalimprovements|paymentstoacquireproductiveassets"
                         r"|paymentstoacquirepropertyplantandequipment"),
    "NONCASH_RENT": r"(?i)straightline|aboveandbelowmarket|belowmarketlease|abovemarketlease",
    "DIVIDENDS_DECLARED": r"(?i)^dividends|distributionsmadeto|dividendsdeclared|dividendspershare",
    "DEBT": (r"(?i)^(longtermdebt|seniornotes|unsecureddebt|secureddebt|notespayable|lineofcredit"
             r"|debtinstrumentcarryingamount|mortgageloans|securednotes|unsecuredlongtermdebt"
             r"|convertiblenotes|commercialpaper|debtlongtermandshortterm|otherlongtermdebt)"),
    "CASH": r"^(CashAndCashEquivalentsAtCarryingValue|Cash|CashCashEquivalentsRestrictedCash"
            r"AndRestrictedCashEquivalents)$",
    "EQUITY": r"^(StockholdersEquity|StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest)$",
    "NON_GAAP_AND_OPERATING": (r"(?i)fundsfromoperation|samestore|netoperatingincome|occupan"
                               r"|areaofrealestate|numberofrealestate|leasedpercent|squarefoot|squarefeet"),
}
FORMS = ("10-Q", "10-K", "10-Q/A", "10-K/A")


def d(text):
    return date.fromisoformat(text)


def facts_of(concept):
    """Deduplicated 10-K/10-Q facts of one concept: (start or None, end) -> latest filed value."""
    best = {}
    for unit, rows in concept.get("units", {}).items():
        for e in rows:
            if e.get("form") not in FORMS:
                continue
            key = (e.get("start"), e["end"])
            if key not in best or e.get("filed", "") > best[key][1]:
                best[key] = (e["val"], e.get("filed", ""), unit)
    return best


def ttm(best, end):
    """Trailing twelve months ending at ``end`` from duration facts, else None."""
    durations = {(d(s), d(e)): v[0] for (s, e), v in best.items() if s}
    for (s, e), v in durations.items():
        if e == end and 350 <= (e - s).days <= 380:
            return v, "ANNUAL"
    for (s, e), v in durations.items():
        if e != end or (e - s).days >= 350:
            continue
        prior_year = [(ps, pe, pv) for (ps, pe), pv in durations.items()
                      if abs((pe - (s - timedelta(days=1))).days) <= 7 and 350 <= (pe - ps).days <= 380]
        prior_ytd = [pv for (ps, pe), pv in durations.items()
                     if abs((pe - (e - timedelta(days=365))).days) <= 7
                     and abs(((pe - ps) - (e - s)).days) <= 7]
        if prior_year and prior_ytd:
            return v + prior_year[0][2] - prior_ytd[0], "YTD_PLUS_PRIOR_YEAR"
    quarters = {e: (s, v) for (s, e), v in durations.items() if 80 <= (e - s).days <= 100}
    total, cursor = 0, end
    for _ in range(4):
        if cursor not in quarters:
            break
        s, v = quarters[cursor]
        total += v
        cursor = s - timedelta(days=1)
        cursor = next((q for q in quarters if abs((q - cursor).days) <= 3), cursor)
    else:
        return total, "FOUR_QUARTERS"
    return None


env = dict(line.split("=", 1) for line in (ROOT / "infrastructure/.env").read_text().splitlines()
           if "=" in line and not line.lstrip().startswith("#"))
conn = psycopg.connect(host="127.0.0.1", port=6543, dbname=env.get("TIMESCALEDB_DB", "quant_platform"),
                       user=env.get("TIMESCALEDB_USER", "postgres"), password=env["TIMESCALEDB_PASSWORD"])
conn.read_only = True
try:
    with conn.cursor() as cur:
        cur.execute("""
            SELECT l.symbol, r.cik, (SELECT sa.inline_content->'companyFacts'->'facts'
                                     FROM operations.source_artifacts sa
                                     WHERE sa.source_uri='sec://company/'||r.cik
                                     ORDER BY sa.retrieved_at DESC LIMIT 1)
            FROM research.score_lineage l JOIN reference.issuers r ON r.issuer_id=l.issuer_id
            WHERE l.score_run_id=%s AND l.prepared_input->>'profile'='EQUITY_REIT'
            ORDER BY l.symbol""", (RUN,))
        reits = cur.fetchall()
finally:
    conn.rollback()
    conn.close()

coverage = defaultdict(lambda: defaultdict(set))   # component -> concept -> symbols with value
issuers, taxonomies = {}, defaultdict(int)
for symbol, cik, facts in reits:
    for taxonomy in facts or {}:
        taxonomies[taxonomy] += 1
    gaap = (facts or {}).get("us-gaap", {})
    parsed = {name: facts_of(concept) for name, concept in gaap.items()}
    # The report date is the latest total-assets balance: other concepts carry future instants
    # (debt maturities, lease schedules) that are not report dates.
    ends = [e for (s, e) in parsed.get("Assets", {}) if s is None]
    latest = max(ends) if ends else None
    issuers[symbol] = {"cik": cik, "latestPeriodEnd": latest, "concepts": len(gaap)}
    if latest is None:
        continue
    for component, pattern in COMPONENTS.items():
        for name, best in parsed.items():
            if not re.search(pattern, name) or name.startswith("Accumulated"):
                continue
            instant = any(s is None for (s, _) in best)
            value = best.get((None, latest)) if instant else ttm(best, d(latest))
            if value is not None:
                coverage[component][name].add(symbol)

OUT.mkdir(parents=True, exist_ok=True)
lines = ["component|concept|issuers_with_value_at_latest_end|of|symbols"]
for component in COMPONENTS:
    for name, symbols in sorted(coverage[component].items(), key=lambda x: (-len(x[1]), x[0])):
        if len(symbols) >= 2:
            lines.append(f"{component}|{name}|{len(symbols)}|{len(reits)}|{' '.join(sorted(symbols))}")
(OUT / "reit-concepts.psv").write_text("\n".join(lines) + "\n", encoding="utf-8")
(OUT / "reit-issuers.json").write_text(json.dumps(
    {"run": RUN, "taxonomies": dict(taxonomies), "issuers": issuers}, indent=2) + "\n", encoding="utf-8")
print(len(reits), "REIT issuers; taxonomies", dict(taxonomies))
print("latest period ends", sorted({v["latestPeriodEnd"] for v in issuers.values()}, key=str))
