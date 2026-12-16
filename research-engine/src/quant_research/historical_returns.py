"""P4 pilot step 6: forward total returns of the historical scores, and the research panel.

``build`` reads one directory of ``historical_scores build`` and writes the monthly panel that
``quant_research.validation`` evaluates, with a coverage report. Both use the collections the
scores were built from.

Rules:
- the signal is the knowledge cutoff (30 minutes before the opening that follows the month-end);
- execution is that opening; the position is held to the execution of the next month's signal;
  ``forward_6m`` runs to the execution of the signal six months later;
- returns are total: raw opens times the price factors of V037 (dividends are reinvested at the
  ex-date, splits and spin-offs adjusted);
- a security that stops trading inside an interval is valued at its last traded close, and the
  proceeds stay in cash, without interest, to the end of the interval;
- every such exit needs a proof: a terminal action of Alpaca, or a review in
  ``infrastructure/reference-data/historical-exit-reviews.json`` with the issuer's 8-K. The last
  close is compared with the merger's terms; a difference above the tolerance needs an
  explanation;
- a failed issuer (a reviewed FAILURE, with the authority's statement) is valued at zero, not at
  its last close on the exchange, which came before the failure;
- a security without an opening trade at the execution cannot be bought: it is left out of the
  panel and counted;
- banks are left out (user decision 2026-12-11: no historical FR Y-9C) and counted.

The panel holds returns and capitalizations, so it stays under ``local-backups``; the coverage
report has dates, counts and reasons. It says whether an exit passed the check of its terms, not
the ratio: with the public cash of a merger, the ratio would give back the price. ``build``
computes no performance.
``placebo`` runs the validator on the panel with scores replaced by a hash, which proves the flow
without looking at the model's results.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import math
import sys
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from .historical_scores import source_sha256, uuid_of
from .model.flexible import manifest
from .model.manifest import checksum

ROOT = Path(__file__).resolve().parents[3]
REVIEWS = ROOT / "infrastructure/reference-data/historical-exit-reviews.json"
FORWARD_MONTHS = 6
TERMS_TOLERANCE = 0.02              # last close against the merger's terms
OPEN_JUMP = 1.25                    # opening against the same day's close, reported
EXCLUDED_PROFILES = {"BANK": "BANK_WITHOUT_HISTORICAL_FR_Y9C"}
NOT_TRADABLE = "NOT_TRADABLE_AT_EXECUTION"
FAMILIES = ("value", "quality", "momentum")
KINDS = {"MERGER", "CONTINUES", "FAILURE"}
PANEL_COLUMNS = (
    "signal_at", "knowledge_at", "execution_at", "next_session_open", "exit_at", "forward_end",
    "score_date", "instrument_id", "issuer_id", "symbol", "sector", "profile", "score",
    "score_status", "families", "market_cap", "expected_count", "total_return", "forward_6m",
    "exited_in_month", "exited_in_forward")


@dataclass(frozen=True)
class Exit:
    """The end of a line inside a return interval, with the proof of its value."""
    symbol: str
    last_session: date
    source: str                     # ALPACA or REVIEW
    kind: str
    terms_ratio: float | None       # last close / value of the terms; never reported
    note: str | None

    @property
    def check(self) -> str:
        if self.terms_ratio is None:
            return self.note
        return "EXPLAINED_DIFFERENCE" if self.note else "WITHIN_TOLERANCE"


@dataclass
class Prices:
    sessions: list[date]
    opens_at: dict[date, datetime]
    last: dict[int, tuple[date, float]]             # line -> last session, adjusted close
    opens: dict[tuple[int, date], float]            # adjusted opens at the executions


class Returns:
    def __init__(self, prices: Prices, exits: dict[int, Exit]):
        self.prices, self.exits = prices, exits
        self.used: set[int] = set()

    def between(self, line: int, start: date, end: date) -> tuple[float, bool]:
        """Total return from the opening of start to the opening of end; True if it exited."""
        bought = self.prices.opens[(line, start)]
        sold = self.prices.opens.get((line, end))
        if sold is not None:
            return sold / bought - 1, False
        last, close = self.prices.last[line]
        if last >= end:
            raise ValueError(f"Line {line} has no trade on {end} but trades later")
        if line not in self.exits:
            raise ValueError(f"Line {line} stops on {last} without a proven exit")
        self.used.add(line)
        if self.exits[line].kind == "FAILURE":
            return -1.0, True
        return close / bought - 1, True


def execution(sessions: list[date], score_date: date, months: int = 0) -> date:
    """The first session of the month after the score date's, or ``months`` later."""
    index = score_date.year * 12 + score_date.month + months
    first = date(index // 12, index % 12 + 1, 1)
    position = bisect_left(sessions, first)
    if position == len(sessions) or (sessions[position].year, sessions[position].month) != (
            first.year, first.month):
        raise ValueError(f"No session in {first:%Y-%m} in the price collection")
    return sessions[position]


# --- exits ------------------------------------------------------------------------------------

def load_reviews(path: Path = REVIEWS) -> tuple[str, dict[tuple[str, date], dict]]:
    raw = path.read_bytes()
    reviews = {}
    for entry in json.loads(raw)["exits"]:
        key = (entry["symbol"], date.fromisoformat(entry["lastSession"]))
        # A failed bank reports to its regulator, not to EDGAR: its proof is a source address.
        proof = "source" if entry["kind"] == "FAILURE" else "accession"
        valid = (entry["kind"] in KINDS and entry.get(proof) and entry["evidence"]
                 and entry["reviewed"] and (entry["kind"] == "MERGER") == ("terms" in entry))
        if key in reviews or not valid:
            raise ValueError(f"Invalid or duplicate exit review for {key}")
        reviews[key] = entry
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(), reviews


def action_terms(kind: str, content: dict) -> dict:
    """Cash and shares per share of the acquired security, from an Alpaca terminal action."""
    if kind == "cash_mergers":
        return {"cashPerShare": str(content["rate"])}
    if kind not in ("stock_mergers", "stock_and_cash_mergers"):
        raise ValueError(f"Terminal action {kind} has no valuation rule")
    acquired = Decimal(str(content["acquiree_rate"]))
    terms = {"shares": [{"symbol": content["acquirer_symbol"],
                         "perShare": str(Decimal(str(content["acquirer_rate"])) / acquired)}]}
    if kind == "stock_and_cash_mergers":
        terms["cashPerShare"] = str(Decimal(str(content["cash_rate"])) / acquired)
    return terms


def terms_value(terms: dict, price_of) -> float | None:
    """The terms in dollars; None when a successor has no price in the collection."""
    value = float(terms.get("cashPerShare", 0))
    for part in terms.get("shares", []):
        price = price_of(part["symbol"])
        if price is None:
            return None
        value += float(part["perShare"]) * price
    return value


def prove_exit(symbol: str, last: date, close: float, actions: list[tuple[str, dict]],
               review: dict | None, price_on, following: date) -> tuple[Exit | None, str | None]:
    """The exit, or the reason why it is not proven.

    ``price_on(symbol, day, field)`` gives a successor's raw close of the last session, or its
    opening of the next one, the first price after the exit, when the exchange only took effect
    then. An exit with an Alpaca action can have a review too, only to explain a difference.
    """
    if len(actions) > 1:
        return None, "SEVERAL_TERMINAL_ACTIONS"
    if not actions and review is None:
        return None, "EXIT_REVIEW_REQUIRED"
    review = review or {}
    if actions:
        source, kind, terms = "ALPACA", actions[0][0], action_terms(*actions[0])
    else:
        source, kind, terms = "REVIEW", review["kind"], review.get("terms")
    note, unpriced = review.get("difference"), review.get("unpriced")
    if terms is None:
        note = "FAILED_VALUED_AT_ZERO" if kind == "FAILURE" else "CONTINUES_OUTSIDE_LINE"
        return Exit(symbol, last, source, kind, None, note), None
    day, field = (following, "open") if terms.get("valued") == "NEXT_SESSION" else (last, "close")
    value = terms_value(terms, lambda successor: price_on(successor, day, field))
    if value is None:
        if source == "REVIEW" and not unpriced:
            return None, "SUCCESSOR_WITHOUT_PRICE"
        return Exit(symbol, last, source, kind, None, "SUCCESSOR_NOT_IN_COLLECTION"), None
    if unpriced:
        return None, "UNPRICED_REVIEW_HAS_A_PRICE"
    ratio = close / value
    different = abs(ratio - 1) > TERMS_TOLERANCE
    if different and not note:
        return None, f"LAST_CLOSE_DIFFERS_FROM_TERMS:{ratio:.4f}"
    if note and not different:
        return None, "DIFFERENCE_REVIEW_NOT_NEEDED"
    return Exit(symbol, last, source, kind, round(ratio, 4), note), None


def load_prices(cursor, collection: str, score_dates: list[date]) -> Prices:
    cursor.execute("SELECT session_date, opens_at FROM research.price_sessions "
                   "WHERE collection_id = %s ORDER BY session_date", (collection,))
    opens_at = dict(cursor.fetchall())
    sessions = list(opens_at)
    days = sorted({execution(sessions, d, n) for d in score_dates
                   for n in (0, 1, FORWARD_MONTHS)})
    cursor.execute("""
        SELECT line_id, session_date, (open * adjustment_factor)::double precision
        FROM research.price_bars WHERE collection_id = %s AND session_date = ANY(%s)""",
                   (collection, days))
    opens = {(line, day): value for line, day, value in cursor.fetchall()}
    cursor.execute("""
        SELECT l.line_id, l.last_session, (b.close * b.adjustment_factor)::double precision
        FROM research.price_lines l JOIN research.price_bars b
            ON b.collection_id = l.collection_id AND b.line_id = l.line_id
            AND b.session_date = l.last_session
        WHERE l.collection_id = %s""", (collection,))
    last = {line: (day, close) for line, day, close in cursor.fetchall()}
    return Prices(sessions, opens_at, last, opens)


def opening_jumps(cursor, collection: str, days: list[date]) -> list[tuple[int, date]]:
    """Openings far from the close of the same day: real moves, or a wrong first trade."""
    cursor.execute("""
        SELECT line_id, session_date FROM research.price_bars
        WHERE collection_id = %s AND session_date = ANY(%s)
            AND greatest(open / close, close / open) > %s ORDER BY 2, 1""",
                   (collection, days, OPEN_JUMP))
    return cursor.fetchall()


def load_exits(cursor, collection: str, prices: Prices, lines: set[int],
               reviews: dict[tuple[str, date], dict]) -> tuple[dict[int, Exit], list[dict]]:
    """The proven exits of the lines, and the problems of the others."""
    def price_on(symbol: str, day: date, field: str) -> float | None:
        cursor.execute("""SELECT DISTINCT open::double precision, close::double precision
            FROM research.price_bars
            WHERE collection_id = %s AND symbol = %s AND session_date = %s""",
                       (collection, symbol, day))
        found = cursor.fetchall()
        if len(found) > 1:
            raise ValueError(f"{symbol} has several bars on {day}")
        return found[0][field == "close"] if found else None

    cursor.execute("""
        SELECT l.line_id, b.symbol, l.last_session, b.close::double precision,
            coalesce((SELECT jsonb_agg(jsonb_build_array(a.action_type, a.content)
                    ORDER BY a.action_id)
                FROM research.price_actions a WHERE a.collection_id = l.collection_id
                    AND a.line_id = l.line_id AND a.treatment = 'TERMINAL'), '[]')
        FROM research.price_lines l JOIN research.price_bars b
            ON b.collection_id = l.collection_id AND b.line_id = l.line_id
            AND b.session_date = l.last_session
        WHERE l.collection_id = %s AND l.line_id = ANY(%s) ORDER BY 3, 2""",
                   (collection, sorted(lines)))
    exits, problems = {}, []
    for line, symbol, last, close, actions in cursor.fetchall():
        following = prices.sessions[bisect_right(prices.sessions, last)]
        found, problem = prove_exit(symbol, last, close, [tuple(a) for a in actions],
                                    reviews.get((symbol, last)), price_on, following)
        if problem:
            problems.append({"problem": problem, "symbol": symbol,
                             "lastSession": last.isoformat()})
        else:
            exits[line] = found
    return exits, problems


# --- the panel --------------------------------------------------------------------------------

@dataclass
class Month:
    score_date: date
    knowledge: datetime
    rows: list[dict]                # one per member, scored or not


def instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def read_gz(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def late_information(canonical: dict) -> Counter:
    """Temporal integrity of a stored cross-section: what it holds from after its cutoffs."""
    request, late = canonical["request"], Counter()
    knowledge, score_date = instant(request["knowledgeCutoff"]), request["scoreDate"]
    for item in canonical["inputs"]:
        for fact in item["facts"]:
            late["FACT_AVAILABLE_AFTER_CUTOFF"] += instant(fact["availableAt"]) > knowledge
            late["FACT_PERIOD_AFTER_SCORE_DATE"] += fact["end"] > score_date
        late["PRICE_AFTER_SCORE_DATE"] += sum(p["date"] > score_date
                                              for p in item["priceLineage"])
    return late


def read_month(directory: Path, name: str, expected: dict) -> tuple[Month, Counter]:
    """One month of the scores, checked against the fingerprints of its summary."""
    for folder, key in (("inputs", "inputFileSha256"), ("scores", "scoresSha256")):
        path = directory / folder / f"{name}.json.gz"
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected[key]:
            raise ValueError(f"{path} differs from its summary")
    canonical = read_gz(directory / "inputs" / f"{name}.json.gz")["canonical"]
    scores = {r["instrument_id"]: r
              for r in read_gz(directory / "scores" / f"{name}.json.gz")["rows"]}
    if set(scores) != {i["instrumentId"] for i in canonical["inputs"]}:
        raise ValueError(f"{name}: scores and inputs hold different securities")
    rows = []
    for item in canonical["inputs"]:
        scored = scores[item["instrumentId"]]
        shares, close = item["sharesOutstanding"], item["rawClose"]
        rows.append({
            "instrument_id": item["instrumentId"], "issuer_id": item["issuerId"],
            "symbol": item["symbol"], "sector": item["sector"], "profile": item["profile"],
            "eligible": scored["eligible"], "reasons": scored["reasons"],
            "score": scored["composite"], "score_status": scored["score_status"],
            "families": "+".join(f for f in FAMILIES
                                 if (scored["contributions"] or {}).get(f) is not None),
            "market_cap": float(shares) * float(close) if shares and close else None})
    month = Month(date.fromisoformat(name), instant(canonical["request"]["knowledgeCutoff"]),
                  rows)
    return month, late_information(canonical)


def crossing(months: list[Month], lines: dict[str, int], prices: Prices) -> set[int]:
    """The lines of scored members that stop trading inside one of their intervals."""
    found = set()
    for month in months:
        entry = execution(prices.sessions, month.score_date)
        end = execution(prices.sessions, month.score_date, FORWARD_MONTHS)
        for row in month.rows:
            line = lines.get(row["instrument_id"])
            if (row["eligible"] and row["profile"] not in EXCLUDED_PROFILES
                    and entry <= prices.last[line][0] < end):
                found.add(line)
    return found


def panel_rows(month: Month, lines: dict[str, int], returns: Returns) -> tuple[list[dict], dict]:
    """The month's panel rows and its coverage counts."""
    sessions, opens_at = returns.prices.sessions, returns.prices.opens_at
    entry, leave, horizon = (execution(sessions, month.score_date, n)
                             for n in (0, 1, FORWARD_MONTHS))
    if month.knowledge >= opens_at[entry]:
        raise ValueError(f"{month.score_date}: the knowledge cutoff is after the execution")
    expected = sum(r["profile"] not in EXCLUDED_PROFILES for r in month.rows)
    outcomes, reasons, families = Counter(), Counter(), Counter()
    profiles, sectors = defaultdict(Counter), defaultdict(Counter)
    rows = []
    for row in month.rows:
        line = lines.get(row["instrument_id"])
        if row["profile"] in EXCLUDED_PROFILES:
            state = EXCLUDED_PROFILES[row["profile"]]
        elif not row["eligible"]:
            state = "NOT_SCORED"
            reasons.update({r.split(":")[0] for r in row["reasons"]})
        else:
            state = "PANEL" if (line, entry) in returns.prices.opens else NOT_TRADABLE
        outcomes[state] += 1
        profiles[row["profile"]][state] += 1
        sectors[row["sector"] or "NONE"][state] += 1
        if state != "PANEL":
            continue
        if row["profile"] == "GENERAL":
            families[row["families"]] += 1
        month_return, exited = returns.between(line, entry, leave)
        forward, exited_forward = returns.between(line, entry, horizon)
        rows.append({
            "signal_at": month.knowledge.isoformat(), "knowledge_at": month.knowledge.isoformat(),
            "execution_at": opens_at[entry].isoformat(),
            "next_session_open": opens_at[entry].isoformat(),
            "exit_at": opens_at[leave].isoformat(),
            "forward_end": opens_at[horizon].isoformat(),
            "score_date": month.score_date.isoformat(), "expected_count": expected,
            "total_return": month_return, "forward_6m": forward,
            "exited_in_month": int(exited), "exited_in_forward": int(exited_forward),
            **{k: row[k] for k in ("instrument_id", "issuer_id", "symbol", "sector", "profile",
                                   "score", "score_status", "families", "market_cap")}})
    return rows, {
        "scoreDate": month.score_date.isoformat(), "execution": entry.isoformat(),
        "exit": leave.isoformat(), "forwardEnd": horizon.isoformat(),
        "members": len(month.rows), "expected": expected, "panel": len(rows),
        "coverage": round(len(rows) / expected, 4),
        "outcomes": dict(sorted(outcomes.items())),
        "notScoredReasons": dict(sorted(reasons.items())),
        "generalFamilies": dict(sorted(families.items())),
        "withoutMarketCap": sum(r["market_cap"] is None for r in rows),
        "exitedInMonth": sum(r["exited_in_month"] for r in rows),
        "exitedInForward": sum(r["exited_in_forward"] for r in rows),
        "byProfile": {k: dict(sorted(v.items())) for k, v in sorted(profiles.items())},
        "bySector": {k: dict(sorted(v.items())) for k, v in sorted(sectors.items())}}


def membership_evidence(cursor, reconstructions: list[str]) -> tuple[str, dict[str, str]]:
    """One fingerprint for the validated reconstructions behind the membership."""
    cursor.execute("""SELECT reconstruction_id::text, evidence_sha256
        FROM research.membership_reconstructions WHERE reconstruction_id = ANY(%s::uuid[])""",
                   (reconstructions,))
    found = dict(cursor.fetchall())
    if set(found) != set(reconstructions):
        raise ValueError("The membership reconstructions of the scores are not in the database")
    return checksum(found), found


def write_panel(path: Path, rows: list[dict]) -> str:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, PANEL_COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(connection, scores: Path, output: Path, reviews_path: Path = REVIEWS,
          progress=lambda text: None, partition_policy: str | None = None) -> dict:
    """Write panel.csv, coverage.json and evidence.json; nothing while an exit is unproven.

    ``partition_policy`` names the validator's partitions fixed by date; without it the validator
    cuts the panel 60/20/20."""
    source = json.loads((scores / "manifest.json").read_text(encoding="utf-8"))
    found = source["collections"]
    collection = found["priceCollection"]
    reviews_sha, reviews = load_reviews(reviews_path)
    months, late = [], Counter()
    for name, summary in sorted(source["months"].items()):
        month, after = read_month(scores, summary["scoreDate"], summary)
        months.append(month)
        late.update(after)
        progress(f"{name}: read")
    if any(late.values()):
        raise ValueError(f"The scores hold later information: {dict(late)}")
    with connection.cursor() as cursor:
        prices = load_prices(cursor, collection, [m.score_date for m in months])
        lines = {uuid_of(f"research-line:{collection}:{line}"): line for line in prices.last}
        needed = crossing(months, lines, prices)
        exits, problems = load_exits(cursor, collection, prices, needed, reviews)
        jumps = opening_jumps(cursor, collection, sorted({d for _, d in prices.opens}))
        membership_sha, reconstructions = membership_evidence(
            cursor, [found["sp500Reconstruction"], found["nasdaq100Reconstruction"]])
    known = {(e.symbol, e.last_session) for e in exits.values()} | {
        (p["symbol"], date.fromisoformat(p["lastSession"])) for p in problems}
    unused = sorted(f"{symbol} {day}" for symbol, day in set(reviews) - known)
    if problems:
        return {"problems": problems, "unusedReviews": unused}
    returns, rows, coverage = Returns(prices, exits), [], []
    for month in months:
        added, counts = panel_rows(month, lines, returns)
        rows.extend(added)
        coverage.append(counts)
    output.mkdir(parents=True, exist_ok=True)
    panel_sha = write_panel(output / "panel.csv", rows)
    priced = {(lines[r["instrument_id"]], execution(prices.sessions,
                                                    date.fromisoformat(r["score_date"]), n))
              for r in rows for n in (0, 1, FORWARD_MONTHS)}
    report = {
        "scores": scores.name, "model": source["model"], "secMapping": source["secMapping"],
        "collections": found, "membershipValidationSha256": membership_sha,
        "scoresManifestSha256": hashlib.sha256(
            (scores / "manifest.json").read_bytes()).hexdigest(),
        "exitReviewsSha256": reviews_sha, "sourceSha256": source_sha256(Path(__file__)),
        "panelSha256": panel_sha, "rows": len(rows), "months": coverage,
        "lateInformation": dict(sorted(late.items())),
        "openingJumps": sum(tuple(j) in priced for j in jumps),
        "exits": [{"symbol": e.symbol, "lastSession": e.last_session.isoformat(),
                   "source": e.source, "kind": e.kind, "termsCheck": e.check}
                  for line, e in sorted(exits.items(),
                                        key=lambda x: (x[1].last_session, x[1].symbol))
                  if line in returns.used],
        "unusedReviews": unused, "problems": problems}
    evidence = {
        "model_version": source["model"],
        "model_manifest_sha256": checksum(manifest(source["model"])),
        "candidate": "primary", "synthetic": False, "sec_mapping": source["secMapping"],
        "universe_mode": "POINT_IN_TIME_RECONSTRUCTED_VALIDATED",
        "membership_validation_sha256": membership_sha,
        "membership_reconstructions": reconstructions, "collections": found,
        "excluded_profiles": EXCLUDED_PROFILES, "panel_sha256": panel_sha}
    if partition_policy:
        evidence["partition_policy"] = partition_policy
    for name, document in (("coverage.json", report), ("evidence.json", evidence)):
        (output / name).write_text(json.dumps(document, indent=2, sort_keys=True) + "\n",
                                   encoding="utf-8")
    return report


def placebo(directory: Path) -> dict:
    """The validator on hashed scores: proves the flow and shows nothing about the model."""
    import pandas as pd

    from .validation import evaluate, validate_panel
    frame = pd.read_csv(directory / "panel.csv")
    evidence = json.loads((directory / "evidence.json").read_text(encoding="utf-8"))
    validate_panel(frame)
    frame["score"] = [int(hashlib.sha256(f"placebo:{a}:{b}".encode()).hexdigest()[:12], 16)
                      for a, b in zip(frame.signal_at, frame.instrument_id, strict=True)]
    result = evaluate(frame, evidence, "development")
    finite = all(math.isfinite(v) for cost in result["performance_by_cost_bps_per_side"].values()
                 for v in cost["mean_monthly_return"].values())
    return {"panelValid": True, "months": int(frame.signal_at.nunique()), "rows": len(frame),
            "partition": "development", "placeboRankIc": result["rank_ic_6m"],
            "finiteReturns": finite, "status": result["status"],
            "unmetEvidenceGates": result["unmet_evidence_gates"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    making = commands.add_parser("build", help="write the panel and its coverage report")
    making.add_argument("--scores", type=Path, required=True)
    making.add_argument("--output", type=Path, required=True)
    making.add_argument("--partition-policy", choices=("P4_CALENDAR_V1",),
                        help="the validator's partitions fixed by date; default 60/20/20")
    proving = commands.add_parser("placebo", help="run the validator on hashed scores")
    proving.add_argument("--panel", type=Path, required=True, help="a build's directory")
    args = parser.parse_args(argv)
    if args.command == "placebo":
        print(json.dumps(placebo(args.panel), indent=2))
        return 0
    import psycopg

    from .publication.monthly import dsn, read_env
    with psycopg.connect(dsn(read_env())) as connection:
        connection.read_only = True
        result = build(connection, args.scores, args.output,
                       progress=lambda text: print(text, file=sys.stderr, flush=True),
                       partition_policy=args.partition_policy)
    print(json.dumps({k: result[k] for k in ("rows", "lateInformation", "openingJumps",
                                             "unusedReviews", "problems") if k in result},
                     indent=2))
    return 1 if result["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
