"""P5: the cash formula 2.0.0 followed month by month, next to the published model.

The formula is the unchanged code of the single test, ``cash_formula``. What is saved, how the two
rankings are compared and when one may replace the other were fixed before the first month, in
``Documentation/evidence/p5/cash-tracking.md``.

It only reads the database and publishes nothing. It is not a step of the monthly publication, so
it can neither delay nor stop one.

Commands (from the repository root, PYTHONPATH=research-engine/src):
- ``save --month 2026-12`` ranks the companies of that month's publication and writes the ranking
  beside the publication's state. It must run before the close at which both rankings could be
  bought. Run again, it changes nothing and checks that the ranking can be rebuilt.
- ``preview --run-id <uuid>`` only counts what the ranking of a publication would hold.
- ``report [--market <zip>]`` compares the two rankings over the months with complete returns. The
  market file is the daily one of Ken French, F-F_Research_Data_Factors_daily_CSV.zip.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import zipfile
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import numpy as np
import pandas as pd
import psycopg

from . import cash_formula as cf
from .historical_scores import source_sha256
from .publication import performance
from .publication.monthly import ROOT, dsn, read_env

FIRST_MONTH = "2026-12"
MONTHLY = ROOT / "local-backups/monthly"
LOWEST_COVERAGE = .9           # the lowest month of the test had 96.6%
CHECKS = (24, 36, 48, 60)      # complete months after which the rule is applied, and only then
ENOUGH = 2.1                   # a formula without value reaches this t at any check in 5% of cases


def company_facts(gaap, day):
    """What ``cash_formula.facts_of`` reads from a file, from a stored package and up to a day."""
    return {measure: [[(f.get("start"), f["end"], f["val"], f["filed"])
                       for f in gaap.get(concept, {}).get("units", {}).get("USD", [])
                       if f.get("form") in cf.FORMS and f["end"] >= "2014" and f["filed"] <= day]
                      for concept in concepts]
            for measure, concepts in cf.CONCEPTS.items()}


def sec_packages(connection, cutoff):
    """{cik: (artifact, content hash, retrieval)} of the last package of every company."""
    return {row[0]: row[1:] for row in connection.execute("""
        SELECT DISTINCT ON (split_part(request_key, ':', 2)) split_part(request_key, ':', 2),
               source_artifact_id, content_hash, retrieved_at
        FROM operations.source_artifacts
        WHERE request_key LIKE 'sec:%%' AND retrieved_at <= %s
        ORDER BY 1, retrieved_at DESC, source_artifact_id""", (cutoff,))}


def us_gaap(connection, artifact):
    """The concepts of the formula, as the SEC package holds them."""
    concepts = [name for names in cf.CONCEPTS.values() for name in names]
    return connection.execute("""
        SELECT jsonb_object_agg(g.key, g.value) FROM operations.source_artifacts a,
               jsonb_each(a.inline_content->'companyFacts'->'facts'->'us-gaap') g
        WHERE a.source_artifact_id=%s AND g.key = ANY(%s)""",
                              (artifact, concepts)).fetchone()[0] or {}


def members(connection, run_id):
    """The companies of a publication that the formula may score; the issuer id is the CIK."""
    keys = ("instrumentId", "symbol", "issuerId", "sector", "profile", "primaryClass")
    rows = connection.execute("""
        SELECT l.instrument_id::text, l.symbol, i.cik, l.canonical_input->>'sector',
               l.canonical_input->>'profile', (l.canonical_input->>'primaryClass')::boolean
        FROM research.score_lineage l JOIN reference.issuers i USING (issuer_id)
        WHERE l.score_run_id=%s ORDER BY l.symbol""", (run_id,)).fetchall()
    return cf.general_members({"canonical": {"inputs": [dict(zip(keys, row, strict=True))
                                                        for row in rows]}})


def ranking(connection, run_id):
    """The ranking of one publication's companies, from the packages it could read."""
    run = connection.execute("""
        SELECT r.as_of_date, r.knowledge_cutoff, m.semantic_version::text
        FROM research.scoring_runs r JOIN research.model_versions m USING (model_version_id)
        WHERE r.score_run_id=%s AND r.state='PUBLISHED'""", (run_id,)).fetchone()
    if run is None:
        raise SystemExit(f"{run_id} is not a publication")
    day, cutoff, model = str(run[0]), run[1], run[2]
    companies, packages = members(connection, run_id), sec_packages(connection, cutoff)
    used = {m["issuerId"]: packages[m["issuerId"]] for m in companies if m["issuerId"] in packages}
    facts = {m["issuerId"]: company_facts({}, day) for m in companies}     # no package: no score
    facts |= {cik: company_facts(us_gaap(connection, package[0]), day)
              for cik, package in used.items()}
    month, reasons = cf.score_month(companies, facts, day)
    retrieved = [package[2].astimezone(UTC).isoformat() for package in used.values()]
    return {
        "version": cf.VERSION, "formulaSha256": source_sha256(Path(cf.__file__)),
        "runId": str(run_id), "scoreDate": day, "publishedModel": model,
        "knowledgeCutoff": cutoff.astimezone(UTC).isoformat(),
        "secPackages": {"companies": len(used), "oldest": min(retrieved, default=None),
                        "newest": max(retrieved, default=None),
                        "sha256": hashlib.sha256("\n".join(
                            f"{cik}:{used[cik][1]}" for cik in sorted(used)).encode()).hexdigest()},
        "generalCompanies": len(companies), "scored": len(month["score"]),
        "noScore": {reason: n for reason, n in sorted(reasons.items()) if n},
        "companies": [{"instrument_id": m["instrumentId"], "symbol": m["symbol"],
                       "cik": m["issuerId"], "sector": m["sector"],
                       **{name: month[name][m["instrumentId"]] for name in cf.RANKS}}
                      for m in companies if m["instrumentId"] in month["score"]]}


def saved_path(publication, directory):
    """One file per publication: another publication of the same month needs its own ranking."""
    name = f"cash-ranking-{str(publication['runId'])[:8]}.json"
    return directory / f"{publication['scoreDate']:%Y-%m}" / name


def counts(result):
    return {key: value for key, value in result.items() if key != "companies"}


def save(connection, month, directory=MONTHLY, now=None):
    """Write the ranking once, before its first price; afterwards only rebuild and compare it."""
    publication = next((p for p in performance.months(connection)
                        if f"{p['scoreDate']:%Y-%m}" == month), None)
    if publication is None:
        raise SystemExit(f"{month} has no month-end publication yet")
    path, result = saved_path(publication, directory), ranking(connection, publication["runId"])
    if path.exists():
        saved = json.loads(path.read_text(encoding="utf-8"))
        changed = [key for key, value in result.items() if saved.get(key) != value]
        if changed:
            raise SystemExit(f"{path} is kept, but the ranking rebuilt now differs in {changed}")
        return {"state": "ALREADY_SAVED_AND_REBUILT_IDENTICALLY", "savedAt": saved["savedAt"],
                **counts(result), "file": str(path), "fileSha256": cf.sha256(path)}
    bought = connection.execute("""
        SELECT closes_at FROM reference.trading_sessions
        WHERE exchange_mic='XNYS' AND session_date=%s""", (publication["entry"],)).fetchone()[0]
    now = now or datetime.now(UTC)
    if now >= bought:
        raise SystemExit(f"Too late: the first price was the close of {bought.isoformat()}. The "
                         f"month {month} is not followed")
    if result["scored"] < LOWEST_COVERAGE * result["generalCompanies"]:
        raise SystemExit(f"Not saved, too few companies have a score: {json.dumps(counts(result))}")
    path.parent.mkdir(parents=True, exist_ok=True)
    cf.write_new(path, json.dumps({"savedAt": now.isoformat(), **result}, indent=1,
                                  allow_nan=False) + "\n")
    return {"state": "SAVED", "savedAt": now.isoformat(), **counts(result), "file": str(path),
            "fileSha256": cf.sha256(path)}


def common_companies(connection, publication, saved):
    """The companies ranked by both formulas, with the return the published ranking is given."""
    run_id = publication["runId"]
    closes = {(str(instrument), day): float(close) for instrument, day, close in
              connection.execute("""
        SELECT o.instrument_id, o.session_date, o.close
        FROM market_data.daily_bar_observations o JOIN research.scoring_runs r
          ON o.dataset_id=(r.request->'inputs'->>'adjustedDataset')::uuid
        WHERE r.score_run_id=%s AND o.adjustment_mode='SPLIT_DIVIDEND' AND o.adjustment_as_of=%s
          AND o.session_date IN (%s,%s) AND o.quality_state='VALID' ORDER BY o.observed_at""",
                                 (run_id, publication["vintage"], publication["entry"],
                                  publication["exit"]))}
    ranks = dict(connection.execute("""
        SELECT instrument_id::text, ordinal_rank FROM research.stock_scores
        WHERE score_run_id=%s AND eligible""", (run_id,)).fetchall())
    returns = {key: closes[key, publication["exit"]] / closes[key, publication["entry"]] - 1
               for key in ranks if {(key, publication["entry"]), (key, publication["exit"])}
               <= closes.keys()}
    if abs(np.mean(list(returns.values())) - publication["all"]) > 1e-9:
        raise ValueError("these are not the returns of research.monthly_performance()")
    frame = pd.DataFrame([
        {**company, "score_date": saved["scoreDate"], "published": ranks[company["instrument_id"]],
         "total_return": returns[company["instrument_id"]]}
        for company in saved["companies"] if company["instrument_id"] in returns])
    # The published rank becomes a percentile among these companies; the best one is close to 1.
    frame["published"] = 1 - (frame.published.rank() - .5) / len(frame)
    return frame


def market_returns(path, periods):
    """The US market from close to close, from a public file; None for months it does not cover."""
    with zipfile.ZipFile(path) as archive:
        lines = archive.read(archive.namelist()[0]).decode("latin-1").splitlines()
    growth = {}
    for cells in (line.split(",") for line in lines):
        if len(cells) == 5 and len(cells[0].strip()) == 8 and cells[0].strip().isdigit():
            growth[cells[0].strip()] = 1 + (float(cells[1]) + float(cells[4])) / 100
    last, found = max(growth), []
    for entry, close in ((f"{a:%Y%m%d}", f"{b:%Y%m%d}") for a, b in periods):
        found.append(float(np.prod([x for day, x in growth.items() if entry < day <= close])) - 1
                     if close <= last else None)
    return found


def compare(frame, market):
    """Monthly results on the same companies: equal weights, after the costs of the test."""
    months, _ = cf.by_month(frame)
    result = {"scoreDate": [m.day for m in months], "companies": [len(m.who) for m in months],
              "mean": [m.total_return.mean() for m in months],
              "market": [np.nan if value is None else value for value in market]}
    for name, scores in (("cash", frame.score), ("published", frame.published)):
        best, best_cost, worst, worst_cost = cf.fifths(*cf.by_month(frame.assign(score=scores)))
        result[name + "Best"] = best - best_cost
        result[name + "Spread"] = best - best_cost - worst - worst_cost
    return pd.DataFrame(result)


def averages(results):
    """Means per month: the main difference, then the best fifth over its two references."""
    return {"bestMinusWorst": float(results.cashSpread.mean()),
            "overPublishedBest": float((results.cashBest - results.publishedBest).mean()),
            "overMarket": float((results.cashBest - results.market).mean(skipna=False))}


def rounded(means):
    return {name: None if np.isnan(value) else cf.percent(value) for name, value in means.items()}


def checks(results):
    """The rule at every check reached, on the months complete by then; None waits for the market.

    The t is the plain one. Monthly returns do not overlap, and on so few months the HAC errors of
    the historical test would accept too many formulas without value.
    """
    found = []
    for n in (n for n in CHECKS if n <= len(results)):
        means = averages(results.head(n))
        t = means["bestMinusWorst"] / float(results.cashSpread.head(n).std() / n ** .5)
        met = t >= ENOUGH and means["overPublishedBest"] > 0 and means["overMarket"] > 0
        found.append({"months": n, "t": round(t, 3), **rounded(means),
                      "met": None if np.isnan(means["overMarket"]) else met})
    return found


def report(connection, directory=MONTHLY, market=None):
    """Both rankings over the complete months; months without a saved ranking never count."""
    months, frames, periods = [], [], []
    for publication in performance.months(connection):
        if f"{publication['scoreDate']:%Y-%m}" < FIRST_MONTH:
            continue
        path = saved_path(publication, directory)
        months.append({"scoreDate": str(publication["scoreDate"]),
                       "publishedModel": publication["model"], "returns": publication["status"],
                       "ranking": "SAVED" if path.exists() else "NOT_SAVED"})
        if path.exists() and publication["status"] == "COMPLETE":
            saved = json.loads(path.read_text(encoding="utf-8"))
            frames.append(common_companies(connection, publication, saved))
            periods.append((publication["entry"], publication["exit"]))
    result = {"version": cf.VERSION, "months": months, "completeMonths": len(frames),
              "results": [], "soFar": None, "checks": []}
    if frames:
        index = market_returns(market, periods) if market else [None] * len(periods)
        table = compare(pd.concat(frames, ignore_index=True), index)
        result["soFar"], result["checks"] = rounded(averages(table)), checks(table)
        result["results"] = [
            {key: value if key in ("scoreDate", "companies") else
             None if np.isnan(value) else cf.percent(value) for key, value in row.items()}
            for row in table.to_dict("records")]
    return result


def text(result):
    """The report as a table, in plain ASCII for Windows consoles; percent, after costs."""
    columns = {"scoreDate": "Score date", "companies": "Companies", "cashBest": "Cash best fifth",
               "publishedBest": "Published best fifth", "mean": "All", "market": "US market",
               "cashSpread": "Cash best-worst", "publishedSpread": "Published best-worst"}
    lines = [f"{m['scoreDate']}: ranking {m['ranking']}, returns {m['returns']}"
             for m in result["months"]] or ["No month is followed yet."]
    if result["results"]:
        lines += ["", "| " + " | ".join(columns.values()) + " |", "|" + "---|" * len(columns)]
        lines += ["| " + " | ".join("-" if row[key] is None else f"{row[key]:+.2f}%"
                                    if isinstance(row[key], float) else str(row[key])
                                    for key in columns) + " |" for row in result["results"]]
        lines += ["", f"Means so far, percent per month: {json.dumps(result['soFar'])}"]
    lines += ["", f"Complete months: {result['completeMonths']}. The rule is applied after "
              f"{', '.join(map(str, CHECKS))} complete months; until then no figure decides."]
    states = {True: "MET", False: "NOT MET", None: "NEEDS THE MARKET FILE"}
    lines += [f"After {c['months']} months: {states[c['met']]} {json.dumps(c)}"
              for c in result["checks"]]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("save").add_argument("--month", required=True, help="YYYY-MM")
    commands.add_parser("preview").add_argument("--run-id", type=UUID, required=True)
    shown = commands.add_parser("report")
    shown.add_argument("--market", type=Path, help="daily factors zip of Ken French")
    shown.add_argument("--out", type=Path, help="also write the report as JSON")
    args = parser.parse_args(argv)
    with psycopg.connect(dsn(read_env())) as connection:
        connection.read_only = True
        if args.command == "save":
            result = save(connection, args.month)
        elif args.command == "preview":
            result = counts(ranking(connection, args.run_id))
        else:
            result = report(connection, market=args.market)
        connection.rollback()
    if args.command != "report":
        print(json.dumps(result, indent=2))
        return 0
    if args.out:
        args.out.write_text(json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    print(text(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
