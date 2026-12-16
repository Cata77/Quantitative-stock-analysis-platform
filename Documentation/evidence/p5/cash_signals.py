"""P5 cash formula: coverage and structure of its two indicators on 2017-2022. No returns.

Run from the repository root, with PYTHONPATH=research-engine/src:
  python Documentation/evidence/p5/cash_signals.py <SEC bundles dir> <scores dir>
Reads the raw SEC packages and the stored score inputs. It never opens the returns panel. The
formula is in quant_research.cash_formula; until the protocol was approved it stood here, with
the same code (commit 41e0189).
"""
import gzip
import json
import sys
from collections import Counter
from pathlib import Path

import numpy as np
from quant_research.cash_formula import (
    LAST_DAY,
    all_facts,
    general_members,
    indicators,
    percentiles,
    score_month,
)
from scipy.stats import spearmanr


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
    facts = all_facts(sys.argv[1])
    months, coverage, reasons, agreement = {}, {}, Counter(), []
    approximation, with_balance_sheets = [], []
    for path in sorted((Path(sys.argv[2]) / "inputs").glob("*.json.gz")):
        day = path.name[:10]
        if day > LAST_DAY:
            raise SystemExit("only the development months may be read")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            stored = json.load(handle)
        members = general_members(stored)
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
