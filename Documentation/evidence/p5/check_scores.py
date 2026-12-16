"""P5: the 1.11.0 scores of 2017-2022 against 1.10.0 and the rule of the hypothesis. No returns.

Run from the repository root:
  python Documentation/evidence/p5/check_scores.py <1.10.0 scores dir> <1.11.0 scores dir>
"""
import gzip
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np

WEIGHTS = {"value": .5, "quality": .3, "momentum": .2}
FACTOR = {1: .5, 2: .8, 3: 1}


def rows(directory, name):
    with gzip.open(Path(directory) / "scores" / name, "rt", encoding="utf-8") as handle:
        return {r["instrument_id"]: r for r in json.load(handle)["rows"]}


counts, worst = Counter(), 0.0
top, spread = Counter(), defaultdict(list)
names = sorted(p.name for p in (Path(sys.argv[1]) / "scores").glob("*.json.gz"))
for name in names:
    if name[:10] > "2022-12-31":
        raise SystemExit("only the development months may be read")
    old, new = rows(sys.argv[1], name), rows(sys.argv[2], name)
    counts["months"] += 1
    counts["monthsWithOtherEligible"] += (
        {k for k, r in old.items() if r["eligible"]} != {k for k, r in new.items() if r["eligible"]})
    scored = []
    for key, row in new.items():
        if not row["eligible"]:
            continue
        have = Counter(m["family"] for m in row["metrics"].values() if m["clipped_z"] is not None)
        rule = sum(WEIGHTS[f] * (1 if f == "momentum" else FACTOR[n]) * row["families"][f]
                   for f, n in have.items())
        worst = max(worst, abs(rule - row["composite"]))
        counts["scored"] += 1
        counts["familiesChanged"] += row["families"] != old[key]["families"]
        if row["score_status"] == "COMPLETE":
            counts["complete"] += 1
            counts["completeChanged"] += row["composite"] != old[key]["composite"]
        if row["profile"] != "BANK":
            kind = ("complete" if sum(have.values()) == 7 else
                    "momentum_only" if have == {"momentum": 1} else "partial")
            scored.append((-row["composite"], key, kind))
            spread[sum(have.values())].append(row["composite"])
    top.update(kind for _, _, kind in sorted(scored)[:20])
print(json.dumps({
    **counts, "largestDifferenceFromTheRule": worst,
    "top20ByKind": {k: round(v / sum(top.values()), 3) for k, v in sorted(top.items())},
    "scoreDeviationByMetricCount": {k: round(float(np.std(v, ddof=1)), 3)
                                    for k, v in sorted(spread.items())}}, indent=2))
