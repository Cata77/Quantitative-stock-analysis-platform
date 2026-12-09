"""Forward performance of the monthly publications (read-only).

The calculation lives in one place, the database function ``research.monthly_performance()``
(migration V034), which the web backend reads too. For every month-end publication (the final
primary run on the month's last XNYS session), the ranking is held from the close of the first
session after the run's knowledge cutoff to the close of the last session of the following month,
on adjusted closes (splits and dividends) of one vintage. A month whose exit session is not yet
collected is PARTIAL and stays out of the cumulative figures.

Per month: equal-weighted returns of all ranked (eligible) instruments, of the top and bottom
fifth by published rank, and the rank information coefficient (Spearman). Returns are gross: no
trading costs. Instruments without a price at entry or exit (e.g. delisted) are counted and left
out of every group.

This is an observation of published rankings, not a validation of the model: a few months say
little, and the model version can differ between months.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.publication.performance [--out report.json]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from .monthly import dsn, read_env

FIELDS = {"score_run_id": "runId", "score_date": "scoreDate", "model_version": "model",
          "knowledge_cutoff": "cutoff", "entry_session": "entry", "exit_session": "exit",
          "evaluated_exit": "evaluatedExit", "status": "status", "vintage": "vintage",
          "ranked": "ranked", "without_prices": "withoutPrices", "instruments": "instruments",
          "group_size": "groupSize", "all_return": "all", "top_return": "top",
          "bottom_return": "bottom", "rank_ic": "rankIc", "cumulative_all": "cumulativeAll",
          "cumulative_top": "cumulativeTop", "cumulative_bottom": "cumulativeBottom"}


def months(connection) -> list[dict]:
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute("SELECT * FROM research.monthly_performance()").fetchall()
    result = []
    for row in rows:
        month = {FIELDS[key]: value for key, value in row.items()}
        if month["top"] is not None:
            month["topMinusAll"] = month["top"] - month["all"]
            month["topMinusBottom"] = month["top"] - month["bottom"]
        result.append(month)
    return result


def summary(months: list[dict]) -> dict:
    complete = [m for m in months if m["status"] == "COMPLETE" and m.get("top") is not None]
    last = complete[-1] if complete else {}
    ics = [m["rankIc"] for m in complete if m.get("rankIc") is not None]
    return {"completeMonths": len(complete),
            "cumulative": {"top": last.get("cumulativeTop"), "all": last.get("cumulativeAll"),
                           "bottom": last.get("cumulativeBottom")},
            "monthsTopBeatAll": sum(m["topMinusAll"] > 0 for m in complete),
            "monthsTopBeatBottom": sum(m["topMinusBottom"] > 0 for m in complete),
            "meanRankIc": sum(ics) / len(ics) if ics else None,
            "note": "Gross returns, no costs; a few months are not evidence of model quality."}


def report(connection) -> dict:
    result = months(connection)
    return {"months": result, "summary": summary(result)}


def table(result: dict) -> str:
    def pct(value):
        return "-" if value is None else f"{value * 100:+.2f}%"
    lines = ["| Score date | Model | Period | Status | Top 20% | All | Bottom 20% | Top-All | IC |",
             "|---|---|---|---|---|---|---|---|---|"]
    for m in result["months"]:
        period = f"{m['entry']} -> {m.get('evaluatedExit') or m['exit']}"
        ic = "-" if m.get("rankIc") is None else f"{m['rankIc']:+.3f}"
        lines.append(f"| {m['scoreDate']} | {m['model']} | {period} | {m['status']} | "
                     f"{pct(m.get('top'))} | {pct(m.get('all'))} | {pct(m.get('bottom'))} | "
                     f"{pct(m.get('topMinusAll'))} | {ic} |")
    s = result["summary"]
    lines.append("")
    total = s["cumulative"]
    lines.append(f"Complete months: {s['completeMonths']}; cumulative top {pct(total['top'])}, "
                 f"all {pct(total['all'])}, bottom {pct(total['bottom'])}.")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path, help="write the full report as JSON")
    args = parser.parse_args()
    with psycopg.connect(dsn(read_env())) as connection:
        connection.read_only = True
        result = report(connection)
        connection.rollback()
    if args.out:
        args.out.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    print(table(result))


if __name__ == "__main__":
    main()
