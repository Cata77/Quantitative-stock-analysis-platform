"""P5 cash formula, candidate 2.0.0: its monthly scores and its single historical test.

Research only: it reads local files, never the database, and publishes nothing. The hypothesis,
the measure and the three outcomes were fixed before the test, in
``Documentation/evidence/p5/cash-formula.md``.

  cash    = operating cash flow / total assets                             (higher is better)
  growth  = (net income - operating cash flow - investing cash flow) / total assets,
            the cash flow form of the growth of net operating assets       (lower is better)
  score   = percentile inside the sector of the mean of the two percentiles inside the sector

Rules of the scores:
- flows cover twelve months, by the rule of ``model.periods.ttm``;
- a filing counts from its filing date;
- a flow uses one concept for all its periods, the first that gives a value; when a company
  changed concepts in between, each period takes the first concept that reports it;
- only general companies with their primary share class are scored, and a missing number means
  no score, never zero.

Commands:
- ``scores`` writes the scores from the raw SEC packages. It reads no return.
- ``shuffle`` hands every score to another company of the sector, to check the test.
- ``test`` links scores to the returns panel of ``historical_returns``. It never replaces a
  report, and its report holds only aggregates: the panel stays under ``local-backups``.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
import zipfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import rankdata

from .historical_scores import source_sha256, uuid_of
from .validation import hac_mean, monthly_rank_ic, portfolio_series, validate_panel

VERSION = "2.0.0"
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
LAST_DAY = "2022-12-31"        # the development months; later ones stay closed
RANKS = ("score", "cash", "growth")
BEST, WORST = .8, .2           # the best fifth scores at least the first, the worst less than
                               # the second
COST = .001                    # 10 bps of the value of every trade
PARTS = {"2017-2019": ("2017", "2020"), "2020-2022": ("2020", "2023")}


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
                   if f.get("form") in FORMS and f["end"] >= "2014" and f["filed"] <= LAST_DAY]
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
    # Rounded, so that equal means stay equal and the last bit of a sum orders no companies.
    score = percentiles({k: round((cash[k] + growth[k]) / 2, 9) for k in cash}, sectors)
    return {"cash": cash, "growth": growth, "score": score, "sector": sectors}, reasons


def all_facts(bundles):
    """The facts of every SEC package, by the issuer id of the historical scores."""
    facts = {}
    for path in sorted(Path(bundles).glob("CIK*.json.gz")):
        cik, found = facts_of(path)
        facts[uuid_of(f"research-cik:{cik}")] = found
    return facts


def general_members(section):
    """The general companies of one stored cross-section, with their primary share class."""
    return [m for m in section["canonical"]["inputs"]
            if m["profile"] == "GENERAL" and m["primaryClass"]]


def monthly_scores(bundles, inputs):
    """One row per scored company and month, and each month's coverage of general companies."""
    facts, rows, coverage = all_facts(bundles), [], {}
    for path in sorted(Path(inputs).glob("*.json.gz")):
        day = path.name[:10]
        if day > LAST_DAY:
            raise ValueError("only the development months may be read")
        with gzip.open(path, "rt", encoding="utf-8") as handle:
            members = general_members(json.load(handle))
        month, _ = score_month(members, facts, day)
        coverage[day] = len(month["score"]) / len(members)
        rows += [{"score_date": day, "instrument_id": key, "sector": month["sector"][key],
                  **{name: month[name][key] for name in RANKS}} for key in sorted(month["score"])]
    return pd.DataFrame(rows), coverage


def shuffled(scores, seed):
    """The same scores, each handed to another company of the sector.

    The companies of a sector stand in one random circle, the same in every month, and each takes
    the score of the previous one. The scores so keep their sector, their values and their slow
    changes, and lose only the link to the company.
    """
    names = sorted(scores.instrument_id.unique())
    place = dict(zip(names, np.random.default_rng(seed).permutation(len(names)), strict=True))
    result = scores.assign(place=scores.instrument_id.map(place)).sort_values(
        ["score_date", "sector", "place"]).drop(columns="place")
    ranks = result.groupby(["score_date", "sector"])[list(RANKS)]
    result[list(RANKS)] = ranks.shift(1).fillna(ranks.transform("last"))
    return result.sort_values(["score_date", "instrument_id"])


def linked(scores, panel):
    """The scored companies with a row of returns, in the development months only."""
    if panel.score_date.max() > LAST_DAY or set(scores.score_date) != set(panel.score_date):
        raise ValueError("scores and returns must cover the same development months")
    returns = validate_panel(panel).drop(columns=["score", "sector"])
    return scores.merge(returns, on=["score_date", "instrument_id"], validate="1:1")


@dataclass(frozen=True)
class Month:
    day: str
    who: np.ndarray                # position of each company in the list of all companies
    sector: np.ndarray
    total_return: np.ndarray
    ranks: dict[str, np.ndarray]


def by_month(frame):
    """The months as arrays, and the number of companies that appear in any of them."""
    names = {key: i for i, key in enumerate(sorted(frame.instrument_id.unique()))}
    frame = frame.assign(who=frame.instrument_id.map(names))
    return [Month(day, group.who.to_numpy(), group.sector.to_numpy(),
                  group.total_return.to_numpy(), {k: group[k].to_numpy() for k in RANKS})
            for day, group in frame.groupby("score_date")], len(names)


def portfolio(months, size, chosen):
    """Monthly gross returns and costs of equal weights, restored at the start of every month."""
    held, gross, cost = np.zeros(size), [], []
    for month in months:
        target = np.zeros(size)
        target[month.who[chosen(month)]] = 1
        target /= target.sum()
        cost.append(COST * np.abs(target - held).sum())
        grown = target.copy()
        grown[month.who] *= 1 + month.total_return
        gross.append(grown.sum() - 1)
        held = grown / grown.sum()
    return np.array(gross), np.array(cost)


def fifths(months, size, rank="score"):
    """Gross return and cost of the best fifth, then of the worst fifth."""
    return (*portfolio(months, size, lambda m: m.ranks[rank] >= BEST),
            *portfolio(months, size, lambda m: m.ranks[rank] < WORST))


def spread(months, size, rank="score"):
    """The declared measure: the best fifth bought, the worst sold short, both costs paid."""
    best, best_cost, worst, worst_cost = fifths(months, size, rank)
    return best - best_cost - worst - worst_cost


def part_means(months, values):
    return {name: float(values[[first <= m.day < limit for m in months]].mean())
            for name, (first, limit) in PARTS.items()}


def outcome(mean, t, parts, best_over_scored):
    """The three outcomes of the protocol."""
    if mean <= 0:
        return "REJECTED"
    passed = t >= 2 and min(parts) > 0 and best_over_scored > 0
    return "PASSED" if passed else "UNDECIDED"


def percent(value):
    return round(100 * float(value), 4)


def described(months, values):
    """Mean, t and 95% interval of monthly results, and their mean in the two declared parts."""
    result = hac_mean(values.tolist())
    error = result["mean"] / result["t"]
    return {"meanPercentPerMonth": percent(result["mean"]), "t": round(result["t"], 3),
            "interval95": [percent(result["mean"] + sign * 1.96 * error) for sign in (-1, 1)],
            "parts": {k: percent(v) for k, v in part_means(months, values).items()}}


def yearly(values):
    """Compounded return and volatility, percent per year."""
    return {"return": round(100 * float(np.prod(1 + values) ** (12 / len(values)) - 1), 2),
            "volatility": round(100 * float(np.std(values, ddof=1)) * 12 ** .5, 1)}


def market_returns(path, months):
    """The public US market return (Ken French) of the calendar month after each score date."""
    with zipfile.ZipFile(path) as archive:
        lines = archive.read(archive.namelist()[0]).decode("latin-1").splitlines()
    rows = {}
    for cells in (line.split(",") for line in lines):
        if len(cells) == 5 and len(cells[0].strip()) == 6 and cells[0].strip().isdigit():
            rows[cells[0].strip()] = (float(cells[1]) + float(cells[4])) / 100
    return np.array([rows[(pd.Period(m.day[:7], "M") + 1).strftime("%Y%m")] for m in months])


def sector_spreads(months):
    """Gross difference between the best and the worst fifth inside each sector."""
    found = defaultdict(list)
    for month in months:
        for name in np.unique(month.sector):
            ranks, returns = (x[month.sector == name]
                              for x in (month.ranks["score"], month.total_return))
            if (ranks >= BEST).any() and (ranks < WORST).any():
                found[name].append(returns[ranks >= BEST].mean() - returns[ranks < WORST].mean())
    return {name: {"meanPercentPerMonth": percent(np.mean(values)), "months": len(values)}
            for name, values in sorted(found.items())}


def report(frame, market=None, draws=1000):
    """The declared measure and its outcome, then statistics that only describe."""
    months, size = by_month(frame)
    best, best_cost, worst, worst_cost = fifths(months, size)
    net, after_costs = spread(months, size), best - best_cost
    scored = np.array([m.total_return.mean() for m in months])
    top = np.array(portfolio_series(frame, "top20", round(COST * 10_000)))
    ic = hac_mean(list(monthly_rank_ic(frame).values()))
    measured = hac_mean(net.tolist())
    slim = frame[["score_date", "instrument_id", "sector", "total_return", *RANKS]]
    by_chance = [hac_mean(spread(*by_month(shuffled(slim, seed))).tolist())
                 for seed in range(draws)]
    per_year = {"bestFifthAfterCosts": yearly(after_costs), "top20AfterCosts": yearly(top),
                "scoredCompanies": yearly(scored), "worstFifthBeforeCosts": yearly(worst)}
    against = {"scoredCompanies": described(months, after_costs - scored)}
    if market is not None:
        index = market_returns(market, months)
        per_year["usMarket"] = yearly(index)
        against["usMarket"] = described(months, after_costs - index)
    return {
        "version": VERSION, "months": len(months), "first": months[0].day, "last": months[-1].day,
        "companiesPerMonth": round(len(frame) / len(months)),
        "outcome": outcome(measured["mean"], measured["t"], part_means(months, net).values(),
                           float((after_costs - scored).mean())),
        "bestMinusWorstFifthAfterCosts": described(months, net),
        "bestFifthAfterCostsMinus": against,
        "descriptive": {
            "bestMinusWorstFifthBeforeCosts": described(months, best - worst),
            "costPercentPerMonth": {"best": percent(best_cost.mean()),
                                    "worst": percent(worst_cost.mean())},
            "cashAlone": described(months, spread(months, size, "cash")),
            "lowGrowthAlone": described(months, spread(months, size, "growth")),
            "top20AfterCostsMinusScored": described(months, top - scored),
            "sixMonthRankIc": {"mean": round(ic["mean"], 4), "t": round(ic["t"], 2),
                               "months": ic["observations"]},
            "byYearOfTheScore": {year: percent(net[[m.day[:4] == year for m in months]].mean())
                                 for year in sorted({m.day[:4] for m in months})},
            "bySectorBeforeCosts": sector_spreads(months),
            "percentPerYear": per_year},
        "shuffledScores": {
            "draws": draws,
            "meanPercentPerMonth": percent(np.mean([x["mean"] for x in by_chance])),
            "standardDeviationOfT": round(float(np.std([x["t"] for x in by_chance], ddof=1)), 2),
            "shareWithTAtLeast2": round(float(np.mean([x["t"] >= 2 for x in by_chance])), 3),
            "shareAtLeastAsGood": round(float(np.mean(
                [x["mean"] >= measured["mean"] for x in by_chance])), 3)}}


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_new(path, text):
    """Reports are written once: a second run needs another file, so it cannot go unseen."""
    with open(path, "x", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    scores = commands.add_parser("scores")
    scores.add_argument("--bundles", type=Path, required=True)
    scores.add_argument("--inputs", type=Path, required=True,
                        help="stored cross-sections of historical_scores")
    shuffle = commands.add_parser("shuffle")
    shuffle.add_argument("--scores", type=Path, required=True)
    shuffle.add_argument("--seed", type=int, required=True)
    test = commands.add_parser("test")
    test.add_argument("--scores", type=Path, required=True)
    test.add_argument("--panel", type=Path, required=True)
    test.add_argument("--market", type=Path, help="F-F_Research_Data_Factors zip of Ken French")
    test.add_argument("--draws", type=int, default=1000)
    for command in (scores, shuffle, test):
        command.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.output.exists():
        raise SystemExit(f"{args.output} exists and is never replaced")
    if args.command == "scores":
        rows, coverage = monthly_scores(args.bundles, args.inputs)
        write_new(args.output, rows.to_csv(index=False, lineterminator="\n"))
        lowest = min(coverage, key=coverage.get)
        print(json.dumps({"version": VERSION, "months": len(coverage), "scores": len(rows),
                          "coverage": {"mean": round(float(np.mean(list(coverage.values()))), 3),
                                       "lowest": round(coverage[lowest], 3), "month": lowest},
                          "sha256": sha256(args.output)}, indent=2))
    elif args.command == "shuffle":
        rows = shuffled(pd.read_csv(args.scores), args.seed)
        write_new(args.output, rows.to_csv(index=False, lineterminator="\n"))
    else:
        frame = linked(pd.read_csv(args.scores), pd.read_csv(args.panel))
        result = report(frame, args.market, args.draws)
        result["inputs"] = {"scoresSha256": sha256(args.scores),
                            "panelSha256": sha256(args.panel),
                            "sourceSha256": source_sha256(Path(__file__))}
        write_new(args.output, json.dumps(result, indent=2, allow_nan=False) + "\n")
        print(args.output.read_text(encoding="utf-8"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
