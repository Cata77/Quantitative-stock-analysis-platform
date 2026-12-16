"""Pilot step 7: independent check and breakdown of the development-partition result.

Run after quant_research.validation, from the repository root:
  python Documentation/evidence/p4/pilot_diagnostics.py <scores dir> <panel dir>
Only the development months are read: the first 60%, or the calendar partition that evidence.json
names. Validation and final months stay untouched.
The breakdown is exploratory (chosen after the result was seen): it explains, it selects nothing.
"""
import gzip
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "research-engine/src"))
from quant_research.validation import (  # noqa: E402
    calendar_partitions,
    chronological_partitions,
    hac_mean,
)

scores, panel_dir = Path(sys.argv[1]), Path(sys.argv[2])
frame = pd.read_csv(panel_dir / "panel.csv")
policy = json.loads((panel_dir / "evidence.json").read_text(encoding="utf-8")).get(
    "partition_policy")
months = (calendar_partitions(frame, policy) if policy
          else chronological_partitions(frame.signal_at.tolist()))["development"]
frame = frame[frame.signal_at.isin(months)].copy()
parts = []
for day in sorted(frame.score_date.unique()):
    with gzip.open(scores / "scores" / f"{day}.json.gz", "rt", encoding="utf-8") as handle:
        report = json.load(handle)
    parts += [{"score_date": day, "instrument_id": r["instrument_id"], "rank": r["rank"],
               "composite": r["composite"], **(r["families"] or {})} for r in report["rows"]]
frame = frame.merge(pd.DataFrame(parts), on=["score_date", "instrument_id"], validate="1:1")
for name in ("value", "quality", "momentum", "composite", "rank"):
    frame[name] = pd.to_numeric(frame[name])
end = frame.exit_at.max()
years = sorted(frame.score_date.str[:4].unique())


def ic(data, column="score", target="forward_6m"):
    """Spearman as Pearson of average ranks, written apart from the validator's."""
    values = {}
    for day, group in data.groupby("score_date"):
        group = group.dropna(subset=[column])
        if (target == "forward_6m" and (group.forward_end > end).any()) or len(group) < 30:
            continue
        values[day] = float(np.corrcoef(group[column].rank(), group[target].rank())[0, 1])
    return values


def line(values):
    result = hac_mean(list(values.values()))
    return {"mean": round(result["mean"], 4) if result["mean"] is not None else None,
            "t": round(result["t"], 2) if result["t"] is not None else None,
            "months": len(values)}


general = frame[frame.profile == "GENERAL"]
main = ic(frame)
out = {
    "partition": "development", "firstScoreDate": frame.score_date.min(),
    "lastScoreDate": frame.score_date.max(), "rows": len(frame),
    "check": {
        "ic6m": line(main),
        "panelScoreIsComposite": bool(np.allclose(frame.score, frame.composite, atol=1e-9)),
        "rank1HasHighestScore": bool(all(g.loc[g["rank"].idxmin(), "score"] == g.score.max()
                                         for _, g in frame.groupby("score_date"))),
    },
    "ic1m": line(ic(frame, target="total_return")),
    "ic6mByFamily": {f: line(ic(frame, f)) for f in ("value", "quality", "momentum")},
    "ic1mByFamily": {f: line(ic(frame, f, "total_return"))
                     for f in ("value", "quality", "momentum")},
    "ic6mByGroup": {"GENERAL": line(ic(general)),
                    "COMPLETE": line(ic(frame[frame.score_status == "COMPLETE"])),
                    "PARTIAL": line(ic(frame[frame.score_status == "PARTIAL"]))},
    "ic6mMeanByYear": {y: {"mean": round(float(np.mean(v)), 4), "months": len(v)}
                       for y in years
                       if (v := [x for d, x in main.items() if d.startswith(y)])},
}
rows, spread = [], {}
for day, group in frame.groupby("score_date"):
    ranked = group.sort_values(["score", "instrument_id"], ascending=[False, True])
    fifth = np.array_split(np.arange(len(ranked)), 5)
    means = [ranked.iloc[i].total_return.mean() for i in fifth]
    spread[day] = means[0] - means[4]
    rows.append([ranked.iloc[:20].score_status.eq("PARTIAL").mean(),
                 ranked.score_status.eq("PARTIAL").mean()])
out["grossTopMinusBottomMonthlyByYear"] = {
    y: round(float(np.mean([v for d, v in spread.items() if d.startswith(y)])), 4)
    for y in years}
out["partialShare"] = dict(zip(("top20", "all"),
                               (round(float(x), 3) for x in np.mean(rows, axis=0)), strict=True))
print(json.dumps(out, indent=2))
