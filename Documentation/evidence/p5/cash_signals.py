"""P5 cash formula: coverage and structure of its two indicators on 2017-2022. No returns.

Run from the repository root:
  python Documentation/evidence/p5/cash_signals.py <SEC bundles dir> <scores dir>
Reads the raw SEC packages and, from the stored score inputs, only each month's members with
their sector, profile and primary class. It never opens the returns panel.

  cash    = operating cash flow / total assets
  growth  = (net income - operating cash flow - investing cash flow) / total assets,
            the cash flow form of the growth of net operating assets
  score   = percentile inside the sector of the mean of two percentiles inside the sector:
            cash (higher is better) and growth (lower is better)
Flows cover twelve months, by the rule of quant_research.model.periods.ttm. A filing counts from
its filing date. A flow uses one concept for all its periods, the first that gives a value; when
a company changed concepts in between, each period takes the first concept that reports it.
"""
import gzip
import json
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np
from quant_research.historical_scores import uuid_of
from scipy.stats import rankdata, spearmanr

CASH_FLOW = "NetCashProvidedByUsedIn{}Activities"
CONCEPTS = {"ocf": (CASH_FLOW.format("Operating"),
                    CASH_FLOW.format("Operating") + "ContinuingOperations"),
            "cfi": (CASH_FLOW.format("Investing"),
                    CASH_FLOW.format("Investing") + "ContinuingOperations"),
            # The last one is how a company without preferred stock may tag its net income.
            "income": ("ProfitLoss", "NetIncomeLoss",
                       "NetIncomeLossAvailableToCommonStockholdersBasic"),
            "assets": ("Assets",)}
FORMS = {"10-K", "10-K/A", "10-KT", "10-Q", "10-Q/A", "10-QT"}
MAXIMUM_AGE = 180              # days since the last filing, as maximum_filing_age_days
SMALLEST_SECTOR = 5
LAST_MONTH = "2022-12-31"


def facts_of(path):
    """{measure: [[(start, end, value, filed), ...] per concept]} of one SEC package."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        bundle = json.load(handle)
    body = next((d["body"] for d in bundle["documents"]
                 if "companyfacts" in d["url"] and d["status"] == 200), None)
    gaap = json.loads(body)["facts"].get("us-gaap", {}) if body else {}
    return bundle["cik"], {
        measure: [[(f.get("start"), f["end"], f["val"], f["filed"])
                   for f in gaap.get(concept, {}).get("units", {}).get("USD", [])
                   if f.get("form") in FORMS and f["end"] >= "2014" and f["filed"] <= LAST_MONTH]
                  for concept in concepts]
        for measure, concepts in CONCEPTS.items()}


def known(facts, day):
    """{period: (filing date, value)}, the latest filed value known at the end of the day."""
    latest = {}
    for start, end, value, filed in facts:
        if filed <= day and filed >= latest.get((start, end), ("",))[0]:
            latest[start, end] = (filed, value)
    return latest


def length(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days + 1


def twelve_months(values, end):
    """One year, four quarters, or year + year to date - prior year to date; else nothing."""
    spans = [(s, e, v, length(s, e)) for (s, e), (_, v) in values.items()
             if s and e <= end]
    years = [x for x in spans if 350 <= x[3] <= 380]
    direct = [x for x in years if x[1] == end]
    if direct:
        return direct[0][2] if len(direct) == 1 else None
    quarters, boundary = [], end
    while len(quarters) < 4:
        found = [x for x in spans if x[1] == boundary and 70 <= x[3] <= 110]
        if len(found) != 1:
            break
        quarters.append(found[0][2])
        boundary = (date.fromisoformat(found[0][0]) - timedelta(days=1)).isoformat()
    if len(quarters) == 4 and 350 <= length(boundary, end) - 1 <= 380:
        return sum(quarters)
    results = [year[2] + current[2] - prior[2]
               for current in spans if current[1] == end and 70 <= current[3] < 350
               for year in years if length(year[1], current[0]) == 2
               for prior in spans if prior[0] == year[0] and abs(prior[3] - current[3]) <= 7
               and 350 <= length(prior[1], end) - 1 <= 380]
    return results[0] if len(results) == 1 else None


def flow(concepts, day, end):
    """Twelve months of the first concept that gives them, else period by period."""
    reported = [known(facts, day) for facts in concepts]
    merged = {}
    for values in reversed(reported):
        merged |= values
    totals = (twelve_months(values, end) for values in (*reported, merged))
    return next((v for v in totals if v is not None), None)


def indicators(facts, day):
    """(cash, growth) over total assets, or the reason why there is none."""
    assets = {end: v for (start, end), v in known(facts["assets"][0], day).items() if not start}
    end = max(assets, default=None)
    if end is None or assets[end][1] <= 0:
        return "NO_BALANCE_SHEET"
    if length(max(filed for filed, _ in assets.values()), day) - 1 > MAXIMUM_AGE:
        return "OLD_FILING"
    flows = []
    for measure in ("ocf", "cfi", "income"):
        flows.append(flow(facts[measure], day, end))
        if flows[-1] is None:
            return "NO_TWELVE_MONTHS_" + measure.upper()
    ocf, cfi, income = flows
    total = assets[end][1]
    return ocf / total, (income - ocf - cfi) / total


def percentiles(values, sectors):
    """Percentile inside the sector, (rank - 0.5) / n; sectors that are too small get none."""
    groups = defaultdict(list)
    for key in values:
        groups[sectors[key]].append(key)
    return {key: (rank - .5) / len(keys) for keys in groups.values()
            if len(keys) >= SMALLEST_SECTOR
            for key, rank in zip(keys, rankdata([values[k] for k in keys]), strict=True)}


def score_month(members, facts, day):
    """Scores, parts and reasons of the general companies among one month's members."""
    found, reasons, sectors = {}, Counter(), {}
    for member in members:
        result = indicators(facts[member["issuerId"]], day)
        if isinstance(result, str):
            reasons[result] += 1
        else:
            found[member["instrumentId"]] = result
            sectors[member["instrumentId"]] = member["sector"]
    cash = percentiles({k: v[0] for k, v in found.items()}, sectors)
    growth = percentiles({k: -v[1] for k, v in found.items()}, sectors)
    reasons["SMALL_SECTOR"] += len(found) - len(cash)
    score = percentiles({k: (cash[k] + growth[k]) / 2 for k in cash}, sectors)
    return {"cash": cash, "growth": growth, "score": score, "sector": sectors}, reasons


def balance_sheet_growth(values):
    """Growth of net operating assets from two balance sheets: debt + equity - cash."""
    required = ("DEBT_NONCURRENT", "DEBT_CURRENT", "COMMON_EQUITY", "CASH")
    if any(name + year not in values for name in required for year in ("", "_PRIOR")):
        return None
    now, before = (sum(sign * values.get(name + year, 0) for name, sign in (
        ("DEBT_NONCURRENT", 1), ("DEBT_CURRENT", 1), ("COMMON_EQUITY", 1),
        ("PREFERRED_EQUITY", 1), ("MINORITY_INTEREST", 1), ("CASH", -1)))
        for year in ("", "_PRIOR"))
    return (now - before) / values["TOTAL_ASSETS"]


def main():
    facts = {}
    for path in sorted(Path(sys.argv[1]).glob("CIK*.json.gz")):
        cik, found = facts_of(path)
        facts[uuid_of(f"research-cik:{cik}")] = found
    months, coverage, reasons, agreement = {}, {}, Counter(), []
    approximation, with_balance_sheets = [], []
    for path in sorted((Path(sys.argv[2]) / "inputs").glob("*.json.gz")):
        day = path.name[:10]
        if day > LAST_MONTH:
            raise SystemExit("only the development months may be read")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            stored = json.load(handle)
        members = [m for m in stored["canonical"]["inputs"]
                   if m["profile"] == "GENERAL" and m["primaryClass"]]
        months[day], missing = score_month(members, facts, day)
        coverage[day] = len(months[day]["score"]) / len(members)
        reasons += missing
        prepared = {r["instrument_id"]: r["values"] for r in stored["prepared"]["rows"]}
        direct = {k: -g for k in months[day]["growth"]
                  if (g := balance_sheet_growth(prepared[k])) is not None}
        direct = percentiles(direct, months[day]["sector"])
        with_balance_sheets.append(len(direct) / len(members))
        approximation.append(spearmanr(list(direct.values()),
                                       [months[day]["growth"][k] for k in direct]).statistic)
        for member in members:
            values = prepared[member["instrumentId"]]
            result = indicators(facts[member["issuerId"]], day)
            if not isinstance(result, str) and "OPERATING_CASH_FLOW_TTM" in values:
                agreement.append(abs(result[0] - values["OPERATING_CASH_FLOW_TTM"]
                                     / values["TOTAL_ASSETS"]) < 5e-4)
    days = sorted(months)

    def mean_correlation(part, other, lag=0):
        pairs = []
        for now, later in zip(days, days[lag:], strict=False):
            a, b = months[now][part], months[later][other]
            keys = [k for k in a if k in b]
            pairs.append(spearmanr([a[k] for k in keys], [b[k] for k in keys]).statistic)
        return round(float(np.mean(pairs)), 2)

    def best_fifth(day):
        return {k for k, v in months[day]["score"].items() if v >= .8}

    sectors = Counter(months[d]["sector"][k] for d in days for k in best_fifth(d))
    print(json.dumps({
        "months": len(days), "first": days[0], "last": days[-1],
        "scoredPerMonth": round(float(np.mean([len(months[d]["score"]) for d in days]))),
        "coverageOfGeneralCompanies": {"mean": round(float(np.mean(list(coverage.values()))), 3),
                                       "lowest": round(min(coverage.values()), 3),
                                       "lowestMonth": min(coverage, key=coverage.get)},
        "companyMonthsWithoutScore": dict(reasons.most_common()),
        "operatingCashFlowEqualToTheModelInputs": round(float(np.mean(agreement)), 3),
        "growthFromBalanceSheets": {
            "companiesWithBoth": round(float(np.mean(with_balance_sheets)), 3),
            "rankCorrelation": round(float(np.mean(approximation)), 2)},
        "correlationCashAndLowGrowth": mean_correlation("cash", "growth"),
        "rankPersistence": {part: {str(lag): mean_correlation(part, part, lag)
                                   for lag in (1, 3, 6, 12)}
                            for part in ("cash", "growth", "score")},
        "bestFifth": {"companies": round(float(np.mean([len(best_fifth(d)) for d in days]))),
                      "replacedPerMonth": round(float(np.mean(
                          [1 - len(best_fifth(a) & best_fifth(b)) / len(best_fifth(b))
                           for a, b in zip(days, days[1:], strict=False)])), 3),
                      "companiesPerSector": {k: round(v / len(days), 1)
                                             for k, v in sectors.most_common()}},
    }, indent=2))


if __name__ == "__main__":
    main()
