"""P4: independent check and exploratory breakdown of the 2017-2022 development result.

Run after pilot_diagnostics.py, from the repository root:
  python Documentation/evidence/p4/development_breakdown.py <scores dir> <panel dir>
Reads only the development months of the panel. Exploratory (chosen after the result was seen):
it explains, it selects nothing.
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "research-engine/src"))
from quant_research.validation import hac_mean  # noqa: E402

scores, panel_dir = Path(sys.argv[1]), Path(sys.argv[2])
frame = pd.read_csv(panel_dir / "panel.csv")
frame = frame[frame.score_date <= "2022-12-31"].copy()
parts = []
for day in sorted(frame.score_date.unique()):
    with gzip.open(scores / "scores" / f"{day}.json.gz", "rt", encoding="utf-8") as handle:
        parts += [{"score_date": day, "instrument_id": r["instrument_id"], **(r["families"] or {})}
                  for r in json.load(handle)["rows"]]
frame = frame.merge(pd.DataFrame(parts), on=["score_date", "instrument_id"], validate="1:1")
frame["momentum_only"] = frame.families == "momentum"
NAMES = ("value", "quality", "momentum")


def ic(data, column):
    """Spearman as Pearson of average ranks, purged at the end of the data's own period."""
    end, values = data.exit_at.max(), []
    for _, group in data.groupby("score_date"):
        group = group.dropna(subset=[column])
        if (group.forward_end > end).any() or len(group) < 30:
            continue
        values.append(float(np.corrcoef(group[column].rank(), group.forward_6m.rank())[0, 1]))
    result = hac_mean(values)
    return {"mean": round(result["mean"], 4), "t": round(result["t"], 2), "months": len(values)}


def fifths(data):
    """Share of momentum-only scores in each fifth, best first."""
    shares = []
    for _, group in data.groupby("score_date"):
        ranked = group.sort_values(["score", "instrument_id"], ascending=[False, True])
        shares.append([ranked.momentum_only.iloc[i].mean()
                       for i in np.array_split(np.arange(len(ranked)), 5)])
    return [round(float(x), 3) for x in np.mean(shares, axis=0)]


def top20(data):
    """Monthly gross excess of the top 20 over equal weight, and its largest months."""
    excess = {}
    for day, group in data.groupby("score_date"):
        ranked = group.sort_values(["score", "instrument_id"], ascending=[False, True])
        excess[day] = ranked.total_return.iloc[:20].mean() - group.total_return.mean()
    series = pd.Series(excess)
    result = hac_mean(series.tolist())
    best = series.nlargest(3)
    return {"mean": round(float(series.mean()), 4), "t": round(result["t"], 2),
            "months": len(series), "monthsAbove": int((series > 0).sum()),
            "meanWithoutBest3": round(float(series.drop(best.index).mean()), 4),
            "best3": list(best.index)}


out = {}
for name, start, stop in (("2017-2022", "2017", "2023"), ("2017-2019", "2017", "2020"),
                          ("2020-2022", "2020", "2023")):
    data = frame[(frame.score_date >= start) & (frame.score_date < stop)]
    families = data[~data.momentum_only]
    out[name] = {"ic6m": ic(data, "score"),
                 "ic6mByFamily": {f: ic(data, f) for f in NAMES},
                 "ic6mWithoutMomentumOnly": ic(families, "score"),
                 "momentumOnlyShare": round(float(data.momentum_only.mean()), 3),
                 "momentumOnlyShareByFifth": fifths(data), "top20GrossExcess": top20(data)}
print(json.dumps(out, indent=2))
