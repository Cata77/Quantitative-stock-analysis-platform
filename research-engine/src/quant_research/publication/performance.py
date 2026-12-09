"""Forward performance of the monthly publications (read-only).

For every month-end publication (the final run published on the month's last XNYS session), the
ranking is held from the close of the first session after the run's knowledge cutoff (when the
ranking could first be used) to the close of the last session of the following month. Returns
use adjusted closes (splits and dividends) of one adjusted vintage, the latest that covers both
dates. A month whose exit session is not yet collected is evaluated to the latest common session
and marked PARTIAL; it is left out of the cumulative figures.

Per month: equal-weighted return of all ranked (eligible) instruments, of the top and bottom fifth
by published rank, the top-minus-bottom spread and the rank information coefficient (Spearman
correlation of rank and return). Returns are gross: no trading costs. Instruments without a price
at entry or exit (e.g. delisted) are counted and left out of every group.

This is an observation of published rankings, not a validation of the model: a few months say
little, and the model version can differ between months.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.publication.performance [--out report.json]
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path
from uuid import UUID

import pandas as pd
import psycopg

from .monthly import dsn, read_env

FRACTION = 0.2   # top and bottom fifth of the ranked instruments


def monthly_runs(connection) -> list[dict]:
    """Final published run of every month-end session (latest knowledge cutoff wins)."""
    rows = connection.execute("""
        WITH month_end AS (
            SELECT max(session_date) AS session_date FROM reference.trading_sessions
            WHERE exchange_mic='XNYS' AND NOT holiday GROUP BY date_trunc('month', session_date))
        SELECT DISTINCT ON (r.as_of_date) r.score_run_id, r.as_of_date, r.knowledge_cutoff,
               m.semantic_version
        FROM research.scoring_runs r JOIN research.model_versions m USING(model_version_id)
        JOIN month_end e ON e.session_date=r.as_of_date
        WHERE r.state='PUBLISHED'
        ORDER BY r.as_of_date, r.knowledge_cutoff DESC""").fetchall()
    return [{"runId": r[0], "scoreDate": r[1], "cutoff": r[2], "model": r[3]} for r in rows]


def holding_period(connection, cutoff, score_date: date) -> tuple[date | None, date | None]:
    """Entry: first session closing after the cutoff. Exit: last session of the next month."""
    entry = connection.execute("""
        SELECT min(session_date) FROM reference.trading_sessions
        WHERE exchange_mic='XNYS' AND NOT holiday AND closes_at>%s""", (cutoff,)).fetchone()[0]
    exit_ = connection.execute("""
        SELECT max(session_date) FROM reference.trading_sessions
        WHERE exchange_mic='XNYS' AND NOT holiday
          AND date_trunc('month', session_date)=date_trunc('month', %s::date) + interval '1 month'
        """, (score_date,)).fetchone()[0]
    return entry, exit_


def closes(connection, dataset: UUID, entry: date, exit_: date) -> tuple[date | None, date, dict]:
    """Adjusted closes at entry and at the exit (or the latest session of the vintage before it).

    Returns (vintage, evaluated exit session, {instrument: (entry close, exit close)}).
    """
    row = connection.execute("""
        SELECT adjustment_as_of, max(session_date) FROM market_data.daily_bar_observations
        WHERE dataset_id=%s AND adjustment_mode='SPLIT_DIVIDEND' AND session_date<=%s
          AND adjustment_as_of IN (SELECT DISTINCT adjustment_as_of
              FROM market_data.daily_bar_observations
              WHERE dataset_id=%s AND adjustment_mode='SPLIT_DIVIDEND' AND session_date=%s)
        GROUP BY adjustment_as_of ORDER BY 2 DESC, 1 DESC LIMIT 1""",
                             (dataset, exit_, dataset, entry)).fetchone()
    if row is None:
        return None, exit_, {}
    vintage, last = row
    prices = connection.execute("""
        SELECT DISTINCT ON (instrument_id, session_date) instrument_id, session_date, close
        FROM market_data.daily_bar_observations
        WHERE dataset_id=%s AND adjustment_mode='SPLIT_DIVIDEND' AND adjustment_as_of=%s
          AND session_date IN (%s, %s) AND quality_state='VALID'
        ORDER BY instrument_id, session_date, observed_at DESC""",
                                (dataset, vintage, entry, last)).fetchall()
    pairs: dict = {}
    for instrument, session, close in prices:
        pairs.setdefault(instrument, {})[session] = float(close)
    return vintage, last, {k: (v.get(entry), v.get(last)) for k, v in pairs.items()}


def evaluate(ranks: pd.DataFrame) -> dict:
    """Group returns and rank IC of one month. ``ranks``: rank, ret (eligible, priced)."""
    n = len(ranks)
    size = max(1, int(n * FRACTION))
    ordered = ranks.sort_values("rank")
    top, bottom = ordered.head(size)["ret"].mean(), ordered.tail(size)["ret"].mean()
    everything = ranks["ret"].mean()
    ic = (-ranks["rank"]).corr(ranks["ret"], method="spearman") if n > 2 else None
    return {"instruments": n, "groupSize": size, "all": everything, "top": top, "bottom": bottom,
            "topMinusBottom": top - bottom, "topMinusAll": top - everything, "rankIc": ic}


def month(connection, run: dict, dataset: UUID) -> dict:
    entry, exit_ = holding_period(connection, run["cutoff"], run["scoreDate"])
    result = {"runId": str(run["runId"]), "scoreDate": run["scoreDate"], "model": run["model"],
              "entry": entry, "exit": exit_}
    if entry is None or exit_ is None:
        return {**result, "status": "NOT_STARTED"}
    vintage, last, prices = closes(connection, dataset, entry, exit_)
    if vintage is None or last <= entry:
        return {**result, "status": "NOT_STARTED"}
    ranked = connection.execute("""
        SELECT instrument_id, ordinal_rank FROM research.stock_scores
        WHERE score_run_id=%s AND eligible""", (run["runId"],)).fetchall()
    rows, unpriced = [], 0
    for instrument, rank in ranked:
        start, end = prices.get(instrument, (None, None))
        if start is None or end is None:
            unpriced += 1
            continue
        rows.append({"rank": rank, "ret": end / start - 1})
    metrics = evaluate(pd.DataFrame(rows)) if len(rows) >= 10 else {}
    return {**result, "status": "COMPLETE" if last == exit_ else "PARTIAL",
            "evaluatedExit": last, "vintage": vintage, "ranked": len(ranked),
            "withoutPrices": unpriced, **metrics}


def summary(months: list[dict]) -> dict:
    complete = [m for m in months if m["status"] == "COMPLETE" and "top" in m]
    def compound(key):
        return math.prod(1 + m[key] for m in complete) - 1 if complete else None
    ics = [m["rankIc"] for m in complete if m.get("rankIc") is not None]
    return {"completeMonths": len(complete),
            "cumulative": {"top": compound("top"), "all": compound("all"),
                           "bottom": compound("bottom")},
            "monthsTopBeatAll": sum(m["topMinusAll"] > 0 for m in complete),
            "monthsTopBeatBottom": sum(m["topMinusBottom"] > 0 for m in complete),
            "meanRankIc": sum(ics) / len(ics) if ics else None,
            "note": "Gross returns, no costs; a few months are not evidence of model quality."}


def report(connection, dataset: UUID) -> dict:
    months = [month(connection, run, dataset) for run in monthly_runs(connection)]
    return {"months": months, "summary": summary(months)}


def table(result: dict) -> str:
    def pct(value):
        return "-" if value is None else f"{value * 100:+.2f}%"
    lines = ["| Score date | Model | Period | Status | Top 20% | All | Bottom 20% | Top-All | IC |",
             "|---|---|---|---|---|---|---|---|---|"]
    for m in result["months"]:
        period = f"{m['entry']} -> {m.get('evaluatedExit', m['exit'])}"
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
    env = read_env()
    with psycopg.connect(dsn(env)) as connection:
        connection.read_only = True
        result = report(connection, UUID(env["SCORING_MODEL_ADJUSTED_DATASET"]))
        connection.rollback()
    if args.out:
        args.out.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    print(table(result))


if __name__ == "__main__":
    main()
