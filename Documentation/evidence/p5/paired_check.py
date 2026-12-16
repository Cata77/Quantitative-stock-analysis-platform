"""P5: the paired rank IC difference of two panels, recomputed apart from the validator.

Run from the repository root, after the evaluation:
  python Documentation/evidence/p5/paired_check.py <1.10.0 panel dir> <1.11.0 panel dir>
Reads only 2017-2022. The turnover of the top 20 is exploratory: it explains, it selects nothing.
"""
import json
import sys
from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd

KEYS = ["score_date", "instrument_id"]
old, new = (pd.read_csv(Path(d) / "panel.csv") for d in sys.argv[1:3])
frame = new.merge(old[[*KEYS, "score"]], on=KEYS, suffixes=("_new", "_old"), validate="1:1")
frame = frame[frame.score_date <= "2022-12-31"]


def newey_west(values, lags=6):
    """Mean, t and 95% interval with Bartlett weights, written apart from statsmodels."""
    x = np.asarray(values)
    e, n = x - x.mean(), len(x)
    variance = e @ e + 2 * sum((1 - k / (lags + 1)) * (e[k:] @ e[:-k]) for k in range(1, lags + 1))
    error = np.sqrt(variance) / n
    return {"mean": round(float(x.mean()), 5), "t": round(float(x.mean() / error), 3),
            "interval95": [round(float(x.mean() + s * 1.96 * error), 4) for s in (-1, 1)],
            "months": n}


def monthly(data, column):
    end, out = data.exit_at.max(), []
    for _, group in data.groupby("score_date"):
        if not (group.forward_end > end).any() and len(group) >= 30:
            out.append(np.corrcoef(group[column].rank(), group.forward_6m.rank())[0, 1])
    return np.array(out)


def turnover(column):
    """Mean share of the top 20 replaced from one month to the next."""
    tops = [set(g.sort_values([column, "instrument_id"], ascending=[False, True])
                .instrument_id.iloc[:20]) for _, g in frame.groupby("score_date")]
    return round(float(np.mean([1 - len(a & b) / 20 for a, b in pairwise(tops)])), 3)


out = {}
for name, start, stop in (("2017-2022", "2017", "2023"), ("2017-2019", "2017", "2020"),
                          ("2020-2022", "2020", "2023")):
    data = frame[(frame.score_date >= start) & (frame.score_date < stop)]
    ours, theirs = monthly(data, "score_new"), monthly(data, "score_old")
    out[name] = {"new": newey_west(ours), "old": newey_west(theirs),
                 "difference": newey_west(ours - theirs),
                 "monthsBetter": int((ours > theirs).sum())}
out["top20MonthlyTurnover"] = {"old": turnover("score_old"), "new": turnover("score_new")}
print(json.dumps(out, indent=2))
