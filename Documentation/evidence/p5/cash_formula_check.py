"""P5 cash formula: its scores and the result of its test, recomputed by other code.

Run from the repository root, with PYTHONPATH=research-engine/src:
  python Documentation/evidence/p5/cash_formula_check.py scores <SEC bundles> <inputs> <scores.csv>
  python Documentation/evidence/p5/cash_formula_check.py result <scores.csv> <panel.csv> <report>
Written from the text of cash-formula.md before the real run and tried on shuffled scores. It uses
nothing of quant_research.cash_formula: the twelve months come from the rule of production
(model.periods.ttm), the ranks from pandas, the portfolios are followed in money, company by
company, and t has its own Newey-West formula.
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd
from quant_research.historical_scores import uuid_of
from quant_research.model.periods import ttm

OPERATING, INVESTING = ("NetCashProvidedByUsedInOperatingActivities",
                        "NetCashProvidedByUsedInInvestingActivities")
FLOWS = {"ocf": [OPERATING, OPERATING + "ContinuingOperations"],
         "cfi": [INVESTING, INVESTING + "ContinuingOperations"],
         "income": ["ProfitLoss", "NetIncomeLoss",
                    "NetIncomeLossAvailableToCommonStockholdersBasic"]}
REPORTS = ["10-K", "10-K/A", "10-KT", "10-Q", "10-Q/A", "10-QT"]


def company_facts(path):
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        bundle = json.load(handle)
    tables = []
    for document in bundle["documents"]:
        if "companyfacts" in document["url"] and document["status"] == 200:
            gaap = json.loads(document["body"])["facts"].get("us-gaap", {})
            for concept in ["Assets", *sum(FLOWS.values(), [])]:
                values = gaap.get(concept, {}).get("units", {}).get("USD", [])
                tables.append(pd.DataFrame(values, columns=["start", "end", "val", "filed",
                                                            "form"]).assign(concept=concept))
            break
    facts = pd.concat(tables) if tables else pd.DataFrame(
        columns=["start", "end", "val", "filed", "form", "concept"])
    facts = facts[facts.form.isin(REPORTS)].sort_values("filed", kind="stable")
    return uuid_of(f"research-cik:{bundle['cik']}"), facts


def twelve_months(flows, end):
    stamp = "2000-01-01T00:00:00Z"
    facts = [{"metric": "OPERATING_CASH_FLOW", "start": f.start, "end": f.end, "value": f.val,
              "factId": "", "availableAt": stamp, "observedAt": stamp, "filedDate": f.filed}
             for f in flows.itertuples()]
    result = ttm(facts, "OPERATING_CASH_FLOW", end)
    return None if result is None else result["value"]


def two_numbers(filed):
    """(last filing, cash, growth) from everything filed until a day, or None."""
    filed = filed.drop_duplicates(["concept", "start", "end"], keep="last")
    assets = filed[(filed.concept == "Assets") & filed.start.isna()]
    if assets.empty:
        return None
    latest = assets.loc[assets.end == assets.end.max()].iloc[0]
    flows = {}
    for name, concepts in FLOWS.items():
        mine = filed[filed.concept.isin(concepts) & filed.start.notna()
                     & (filed.end >= str(int(latest.end[:4]) - 3))]
        order = mine.concept.map({concept: i for i, concept in enumerate(concepts)})
        tries = [mine[mine.concept == concept] for concept in concepts]
        tries.append(mine.iloc[np.argsort(order.to_numpy(), kind="stable")]
                     .drop_duplicates(["start", "end"], keep="first"))
        flows[name] = next((v for t in tries if (v := twelve_months(t, latest.end)) is not None),
                           None)
    if None in flows.values() or latest.val <= 0:
        return None
    return (assets.filed.max(), flows["ocf"] / latest.val,
            (flows["income"] - flows["ocf"] - flows["cfi"]) / latest.val)


def check_scores(bundles, inputs, written):
    facts = dict(company_facts(path) for path in sorted(Path(bundles).glob("CIK*.json.gz")))
    filings = {issuer: sorted(table.filed.unique()) for issuer, table in facts.items()}
    done, months = {}, []
    for path in sorted(Path(inputs).glob("*.json.gz")):
        day, rows = path.name[:10], []
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            members = json.load(handle)["canonical"]["inputs"]
        for member in members:
            if member["profile"] != "GENERAL" or not member["primaryClass"]:
                continue
            issuer = member["issuerId"]
            last = max((f for f in filings[issuer] if f <= day), default=None)
            if (issuer, last) not in done:         # nothing changes between two filings
                table = facts[issuer]
                done[issuer, last] = last and two_numbers(table[table.filed <= last])
            found = done[issuer, last]
            if found and (pd.Timestamp(day) - pd.Timestamp(found[0])).days <= 180:
                rows.append((member["instrumentId"], member["sector"], *found[1:]))
        month = pd.DataFrame(rows, columns=["instrument_id", "sector", "cash", "growth"])
        month = month[month.groupby("sector").instrument_id.transform("size") >= 5].copy()
        sectors, size = month.sector, month.groupby("sector").instrument_id.transform("size")
        month["cash"] = (month.groupby("sector").cash.rank() - .5) / size
        month["growth"] = (month.groupby("sector").growth.rank(ascending=False) - .5) / size
        mean = (month.cash + month.growth) / 2
        month["score"] = (mean.round(12).groupby(sectors).rank() - .5) / size
        months.append(month.assign(score_date=day))
    ours, theirs = pd.concat(months), pd.read_csv(written)
    both = ours.merge(theirs, on=["score_date", "instrument_id", "sector"], how="outer",
                      suffixes=("", "_written"), indicator=True)
    gap = {name: (both[name] - both[f"{name}_written"]).abs() for name in
           ("cash", "growth", "score")}
    print(json.dumps({
        "months": len(months), "recomputed": len(ours), "written": len(theirs),
        "onlyInOne": int((both._merge != "both").sum()),
        "largestDifference": {name: float(values.max()) for name, values in gap.items()},
        "scoresThatDiffer": int((gap["score"] > 1e-9).sum())}, indent=2))


def newey_west(values, lags=6):
    """Mean and t with Bartlett weights."""
    x = np.asarray(values)
    e = x - x.mean()
    variance = e @ e + 2 * sum((1 - k / (lags + 1)) * (e[k:] @ e[:-k])
                               for k in range(1, lags + 1))
    return float(x.mean()), float(x.mean() * len(x) / np.sqrt(variance))


def followed(groups, chosen):
    """One unit of money in the chosen companies: monthly (gain, cost), both per unit held."""
    owned, results = {}, []
    for group in groups:
        mine = group[chosen(group.score)]
        money = sum(owned.values()) if owned else 1.
        each = money / len(mine)
        sold = sum(value for key, value in owned.items() if key not in set(mine.instrument_id))
        moved = sum(abs(each - owned.get(key, 0.)) for key in mine.instrument_id)
        owned = {row.instrument_id: each * (1 + row.total_return) for row in mine.itertuples()}
        results.append((sum(owned.values()) / money - 1, .0010 * (sold + moved) / money))
    return np.array(results).T


def check_result(scores, panel, report):
    frame = pd.read_csv(scores).merge(
        pd.read_csv(panel).drop(columns=["score", "sector"]), on=["score_date", "instrument_id"])
    groups = [group for _, group in frame.groupby("score_date")]
    early = np.array([group.score_date.iloc[0] < "2020" for group in groups])
    best, best_cost = followed(groups, lambda score: score >= .8)
    worst, worst_cost = followed(groups, lambda score: score < .2)
    net = (best - best_cost) - (worst + worst_cost)
    scored = np.array([group.total_return.mean() for group in groups])
    mean, t = newey_west(net)
    end = pd.to_datetime(frame.exit_at, utc=True).max()
    ic = newey_west([np.corrcoef(g.score.rank(), g.forward_6m.rank())[0, 1] for g in groups
                     if (pd.to_datetime(g.forward_end, utc=True) <= end).all()])
    ours = {"meanPercentPerMonth": 100 * mean, "t": t, "2017-2019": 100 * net[early].mean(),
            "2020-2022": 100 * net[~early].mean(),
            "bestFifthMinusScored": 100 * (best - best_cost - scored).mean(),
            "sixMonthRankIc": ic[0]}
    written = json.loads(Path(report).read_text(encoding="utf-8"))
    main = written["bestMinusWorstFifthAfterCosts"]
    theirs = {"meanPercentPerMonth": main["meanPercentPerMonth"], "t": main["t"], **main["parts"],
              "bestFifthMinusScored": written["bestFifthAfterCostsMinus"]["scoredCompanies"][
                  "meanPercentPerMonth"],
              "sixMonthRankIc": written["descriptive"]["sixMonthRankIc"]["mean"]}
    print(json.dumps({"months": len(groups), "recomputed": {k: round(float(v), 4)
                                                            for k, v in ours.items()},
                      "largestDifferenceFromTheReport": round(max(
                          abs(float(ours[k]) - theirs[k]) for k in ours), 5)}, indent=2))


if __name__ == "__main__":
    {"scores": check_scores, "result": check_result}[sys.argv[1]](*sys.argv[2:])
