"""P5 hypothesis: how the redistributed weights of partial scores shape the ranking. No returns.

Run from the repository root:
  python Documentation/evidence/p5/partial_scores.py <scores dir>
Reads only the scores of 2017-2022, never the panel: it measures the mechanism, not performance.
Banks are left out, as in the panel: the research history has no FR Y-9C for them.
Compares the published rule with four rules that never redistribute a missing family's weight:
  family     a missing family adds nothing; within a family the available metrics are averaged;
  metric     every missing metric adds nothing;
  expected   the full score expected from the available metrics, given the metrics' correlations;
  proposed   the closed form of expected with one correlation inside a family and none across:
             the family's mean times FACTOR for one, two or three available metrics.
"""
import gzip
import json
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

WEIGHTS = {"value": .5, "quality": .3, "momentum": .2}
GENERAL = ("ebit_ev", "fcf_yield", "book_market", "gross_profitability", "roic",
           "cash_earnings", "momentum")
FAMILY = dict(zip(GENERAL, ["value"] * 3 + ["quality"] * 3 + ["momentum"], strict=True))
METRIC_WEIGHT = np.array([WEIGHTS[FAMILY[m]] / (1 if FAMILY[m] == "momentum" else 3)
                          for m in GENERAL])

RHO = .25                      # inside a family, rounded from the measured correlations
FACTOR = {k: k * (1 + 2 * RHO) / (3 * (1 + (k - 1) * RHO)) for k in (1, 2, 3)}

directory = Path(sys.argv[1]) / "scores"
rows, banks = [], 0
for path in sorted(directory.glob("*.json.gz")):
    if path.name[:10] > "2022-12-31":
        raise SystemExit("only the development months may be read")
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for r in json.load(handle)["rows"]:
            if r["eligible"] and r["profile"] == "BANK":
                banks += 1
            elif r["eligible"]:
                z = {k: m["clipped_z"] for k, m in r["metrics"].items()
                     if m["clipped_z"] is not None}
                rows.append({"day": path.name[:10], "id": r["instrument_id"],
                             "published": r["composite"], "peer": r["peer_group"] or "NONE",
                             "families": r["families"], "z": z, "n": len(z)})
frame = pd.DataFrame(rows)
if not all(set(z) <= set(GENERAL) for z in frame.z):
    raise SystemExit("a profile other than BANK has its own metrics")
Z = np.array([[z.get(m, np.nan) for m in GENERAL] for z in frame.z], dtype=float)
kind = np.where(frame.n == 7, "complete", np.where(
    (frame.n == 1) & ~np.isnan(Z[:, 6]), "momentum_only", "partial"))
frame["kind"] = kind

correlation = pd.DataFrame(Z, columns=GENERAL).corr(min_periods=500).to_numpy()


def mean_correlations(matrix):
    pairs = defaultdict(list)
    for i in range(7):
        for j in range(i):
            a, b = FAMILY[GENERAL[i]], FAMILY[GENERAL[j]]
            pairs["within_" + a if a == b else "across"].append(matrix[i, j])
    return {k: round(float(np.mean(v)), 3) for k, v in sorted(pairs.items())}


def correlations_between(start, stop):
    chosen = ((frame.day >= start) & (frame.day < stop)).to_numpy()
    return mean_correlations(pd.DataFrame(Z[chosen], columns=GENERAL).corr().to_numpy())


def expected(z):
    """The full score's expectation given the available metrics (joint normal, zero means)."""
    have = ~np.isnan(z)
    solved = np.linalg.solve(correlation[np.ix_(have, have)], z[have])
    return float(METRIC_WEIGHT @ correlation[:, have] @ solved)


frame["family"] = [sum(WEIGHTS[f] * v for f, v in fam.items() if v is not None)
                   for fam in frame.families]
frame["metric"] = np.nansum(Z * METRIC_WEIGHT, axis=1)
frame["expected"] = [expected(z) for z in Z]
counts = {f: (~np.isnan(Z[:, [i for i, m in enumerate(GENERAL) if FAMILY[m] == f]])).sum(axis=1)
          for f in ("value", "quality")}
frame["proposed"] = [
    sum(WEIGHTS[f] * v * (1 if f == "momentum" else FACTOR[counts[f][i]])
        for f, v in fam.items() if v is not None)
    for i, fam in enumerate(frame.families)]
RULES = ("published", "family", "metric", "expected", "proposed")


def extremes(rule):
    top, fifths, sectors = [], [], defaultdict(list)
    for _, group in frame.groupby("day"):
        ranked = group.sort_values([rule, "id"], ascending=[False, True])
        top.append(ranked.kind.iloc[:20].value_counts(normalize=True))
        fifths.append([ranked.kind.iloc[i].eq("momentum_only").mean()
                       for i in np.array_split(np.arange(len(ranked)), 5)])
        for peer, share in ranked.peer.iloc[:20].value_counts(normalize=True).items():
            sectors[peer].append(share)
    days = frame.day.nunique()
    return {"top20ByKind": pd.DataFrame(top).fillna(0).mean().round(3).to_dict(),
            "momentumOnlyByFifth": [round(float(x), 3) for x in np.mean(fifths, axis=0)],
            "top20LargestSectors": {k: round(sum(v) / days, 3) for k, v in sorted(
                sectors.items(), key=lambda x: -sum(x[1]))[:3]}}


def agreement(a, b):
    return round(float(np.mean([g[a].corr(g[b], method="spearman")
                                for _, g in frame.groupby("day")])), 3)


out = {
    "months": int(frame.day.nunique()), "scores": len(frame), "bankScoresLeftOut": banks,
    "shareByKind": frame.kind.value_counts(normalize=True).round(3).to_dict(),
    "effectiveMomentumWeight": {"complete": .2, "momentum_only": 1.0},
    "scoreDeviationByKind": {rule: frame.groupby("kind")[rule].std().round(3).to_dict()
                             for rule in RULES},
    "scoreDeviationByMetricCount": {rule: frame.groupby("n")[rule].std().round(3).to_dict()
                                    for rule in RULES},
    "meanMetricCorrelation": {"2017-2022": mean_correlations(correlation),
                              "2017-2019": correlations_between("2017", "2020"),
                              "2020-2022": correlations_between("2020", "2023")},
    "proposedFactors": {str(k): round(v, 3) for k, v in FACTOR.items()},
    "extremes": {rule: extremes(rule) for rule in RULES},
    "rankCorrelationWithPublished": {r: agreement("published", r) for r in RULES[1:]},
    "rankCorrelationWithExpected": {r: agreement("expected", r) for r in RULES if r != "expected"},
}
print(json.dumps(out, indent=2))
