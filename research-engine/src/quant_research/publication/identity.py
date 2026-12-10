"""Identity continuity of new index members: the ``identity`` step of the monthly publication.

A member that joins the universe at a month end is imported as a new instrument valid from the
month end (``UniverseSnapshotImporter``). Its earlier sessions then have no effective symbol, so
the collector rejects their bars, and SEC share facts dated before the month end are not linked
to it: an established company would be excluded for insufficient history.

Continuity is set by one reviewed entry per instrument in
``infrastructure/reference-data/local-identity-reviews.json`` (user decision, 2026-12-10):

    validFrom = max(IDENTITY_FLOOR, listing session)

The listing session is the first Alpaca bar of the security under its month-end symbol mapping.
``IDENTITY_FLOOR`` (2025-08-01) is where the local reference validity starts
(``LOCAL_ALPACA_IDENTITY_REVIEW``, September 2026). Only the instrument's lifecycle and its
symbol history are extended: index membership stays dated at the month end, and no price,
filing or timestamp changes.

``propose`` gathers the evidence: SEC submissions, plus Alpaca bars and corporate actions. It
flags what a reviewer must read: a ticker not registered to the CIK, bars that differ between
the mapped symbol and the literal ticker, identity events or exchange registrations in the
window, and missing sessions. A proposal is not a review. ``accept`` copies an entry to the
reviews file only after its evidence has been read, and a flagged entry needs a written note.
The monthly ``identity`` step stops with ``IDENTITY_REVIEW_REQUIRED`` while a new member has
no accepted review. Otherwise it applies the reviews, before the ``sec`` step links share facts.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.publication.identity propose --snapshot-dir DIR --snapshot-date D
    python -m quant_research.publication.identity accept --proposals FILE --symbols A,B [--note N]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from .inputs import NEW_YORK

ROOT = Path(__file__).resolve().parents[4]
REVIEWS = ROOT / "infrastructure" / "reference-data" / "local-identity-reviews.json"
IDENTITY_FLOOR = date(2025, 8, 1)
SOURCE = "LOCAL_IDENTITY_REVIEW"
HISTORY_START = date(2016, 1, 1)           # Alpaca daily history starts in January 2016
ALPACA_URL = "https://data.alpaca.markets"
SEC_SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik}.json"
# Corporate actions that can change what a ticker designates.
IDENTITY_ACTIONS = ("name_change", "spin_off", "cash_merger", "stock_merger",
                    "stock_and_cash_merger", "worthless_removal")
# Exchange registrations (Form 8-A, Form 10 for spin-offs) and delistings (Form 25).
REGISTRATION_FORMS = ("8-A12B", "8-A12G", "10-12B", "25", "25-NSE")
MIN_NOTE = 20


class IdentityReviewRequired(Exception):
    """New members without an accepted review; the message lists them."""


@dataclass(frozen=True)
class Member:
    cik: str
    symbol: str
    exchange_mic: str
    security_type: str
    share_class: str
    legal_name: str
    instrument_id: str | None = None

    @property
    def key(self) -> str:
        return review_key(self.cik, self.symbol)


def review_key(cik: str, symbol: str) -> str:
    return f"{cik}/{symbol}"


# --- reviews file ---------------------------------------------------------------------------

def load_reviews(path: Path = REVIEWS) -> dict[str, dict]:
    if not path.exists():
        return {}
    reviews = json.loads(path.read_text(encoding="utf-8"))["reviews"]
    for key, entry in reviews.items():
        problems = review_problems(key, entry)
        if problems:
            raise ValueError(f"Invalid identity review {key}: {'; '.join(problems)}")
    return reviews


def review_problems(key: str, entry: dict) -> list[str]:
    """Why an accepted entry cannot be applied (empty when it can)."""
    problems = []
    for field in ("symbol", "cik", "exchangeMic", "securityType", "shareClass", "validFrom",
                  "listingSession", "reviewed"):
        if not entry.get(field):
            problems.append(f"missing {field}")
    if problems:
        return problems
    if key != review_key(entry["cik"], entry["symbol"]):
        problems.append("key is not CIK/symbol")
    valid_from = date.fromisoformat(entry["validFrom"])
    listing = date.fromisoformat(entry["listingSession"])
    if valid_from < IDENTITY_FLOOR:
        problems.append(f"validFrom precedes {IDENTITY_FLOOR}")
    if valid_from < listing:
        problems.append("validFrom precedes the listing session")
    if entry.get("flags") and len(entry.get("reviewNote", "").strip()) < MIN_NOTE:
        problems.append(f"flags {entry['flags']} need a reviewNote of at least {MIN_NOTE} "
                        "characters")
    start = valid_from
    for prior in entry.get("priorSymbols", []):
        if not all(prior.get(f) for f in ("symbol", "exchangeMic", "from", "to")):
            problems.append("priorSymbols rows need symbol, exchangeMic, from and to")
            break
        begins, ends = date.fromisoformat(prior["from"]), date.fromisoformat(prior["to"])
        if begins != start or ends <= begins or prior["symbol"] != prior["symbol"].upper():
            problems.append("priorSymbols must be uppercase, contiguous periods from validFrom")
            break
        start = ends
    return problems


def symbol_history(review: dict, month_end: date) -> list[tuple[str, str, date, date]]:
    """The listings of the extension [validFrom, month end): prior symbols, then the current."""
    rows = [(p["symbol"], p["exchangeMic"], date.fromisoformat(p["from"]),
             date.fromisoformat(p["to"])) for p in review.get("priorSymbols", [])]
    current_from = rows[-1][3] if rows else date.fromisoformat(review["validFrom"])
    if current_from >= month_end:
        raise ValueError(f"{review['symbol']}: prior symbols reach the month end")
    return rows + [(review["symbol"], review["exchangeMic"], current_from, month_end)]


def accept(proposals: dict[str, dict], symbols: Iterable[str], note: str, reviewed: date,
           path: Path = REVIEWS, listing_session: date | None = None) -> list[str]:
    """Copy the named proposals to the reviews file; returns their keys.

    ``listing_session`` corrects the listing of a single proposal after review (for example a
    reused ticker whose provider history starts with another company); ``validFrom`` follows
    the rule from the corrected session.
    """
    wanted = {s.strip().upper() for s in symbols if s.strip()}
    chosen = {k: v for k, v in proposals.items() if v["symbol"] in wanted}
    unknown = wanted - {v["symbol"] for v in chosen.values()}
    if unknown:
        raise ValueError(f"No proposal for {sorted(unknown)}")
    if listing_session is not None:
        if len(chosen) != 1:
            raise ValueError("--listing-session corrects exactly one proposal")
        chosen = {k: {**v, "listingSession": listing_session.isoformat(),
                      "validFrom": max(IDENTITY_FLOOR, listing_session).isoformat(),
                      "proposedListingSession": v["listingSession"]}
                  for k, v in chosen.items()}
    document = (json.loads(path.read_text(encoding="utf-8")) if path.exists()
                else {"source": SOURCE, "description": DESCRIPTION, "reviews": {}})
    for key, proposal in chosen.items():
        if proposal.get("validFrom") is None:
            raise ValueError(f"{key}: no listing session; set validFrom by hand after review")
        entry = {**proposal, "reviewed": reviewed.isoformat()}
        if note:
            entry["reviewNote"] = note
        problems = review_problems(key, entry)
        if problems:
            raise ValueError(f"{key}: {'; '.join(problems)}")
        document["reviews"][key] = entry
    document["reviews"] = dict(sorted(document["reviews"].items(),
                                      key=lambda item: item[1]["symbol"]))
    path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    return sorted(chosen)


DESCRIPTION = (
    "Reviewed identity continuity of instruments that joined the universe at a month end, keyed "
    "by SEC CIK/symbol. validFrom = max(2025-08-01, listing session) extends the instrument's "
    "lifecycle and symbol history, never its index membership. Accept an entry only after "
    "reading its evidence; flagged entries need a reviewNote. Applied by the monthly 'identity' "
    "step (quant_research.publication.identity).")


# --- evidence and proposal ------------------------------------------------------------------

def assess(member: Member, *, window_end: date, sessions: list[date],
           listing: date | None, mapped: dict[date, float], literal: dict[date, float],
           actions: list[dict], sec: dict) -> dict:
    """The proposal for one member from its evidence (pure).

    ``mapped`` and ``literal`` are the raw closes of the validity window under the month-end
    symbol mapping and under the literal ticker; ``sessions`` are the XNYS sessions from the
    identity floor through ``window_end``.
    """
    flags = []
    valid_from = None if listing is None else max(IDENTITY_FLOOR, listing)
    if listing is None:
        flags.append("NO_ALPACA_BARS")
    first_filing = sec.get("firstFiling")
    if listing and first_filing and listing < date.fromisoformat(first_filing):
        # The mapped ticker history is older than the registrant: a reused ticker or a
        # predecessor (SN maps back to Sanchez Energy, 2016-2019).
        flags.append("BARS_PREDATE_SEC_REGISTRANT")
    if plain(member.symbol) not in {plain(t) for t in sec.get("tickers", [])}:
        flags.append("TICKER_NOT_REGISTERED_TO_CIK")
    if mapped != literal:
        flags.append("SYMBOL_HISTORY_DIFFERS")
    doubts = identity_doubts(member, actions, listing)
    if doubts:
        flags.append("IDENTITY_ACTIONS_IN_WINDOW")
    start = valid_from or IDENTITY_FLOOR
    registrations = [f for f in sec.get("registrations", [])
                     if start < date.fromisoformat(f["filingDate"]) <= window_end]
    if registrations:
        flags.append("EXCHANGE_REGISTRATION_IN_WINDOW")
    renames = [n for n in sec.get("formerNames", [])
               if n.get("to") and date.fromisoformat(n["to"][:10]) >= start]
    if renames:
        flags.append("RENAMED_IN_WINDOW")
    expected = [s for s in sessions if start <= s <= window_end]
    missing = sorted(set(expected) - set(mapped))
    if missing:
        flags.append("MISSING_SESSIONS")
    proposal = {
        "symbol": member.symbol, "cik": member.cik, "legalName": member.legal_name,
        "exchangeMic": member.exchange_mic, "securityType": member.security_type,
        "shareClass": member.share_class,
        "validFrom": valid_from and valid_from.isoformat(),
        "listingSession": listing and listing.isoformat(),
        "flags": flags,
        "evidence": {
            "windowEnd": window_end.isoformat(),
            "windowSessions": len(expected), "windowBars": len(mapped),
            "missingSessions": [d.isoformat() for d in missing],
            "literalTickerBars": len(literal),
            "barsDifferingFromLiteral": len(set(mapped.items()) ^ set(literal.items())),
            "identityActions": actions, "identityDoubts": doubts,
            "secName": sec.get("name"), "secTickers": sec.get("tickers", []),
            "secExchanges": sec.get("exchanges", []), "secFirstFiling": first_filing,
            "secRegistrationsInWindow": registrations, "secRenamesInWindow": renames,
        },
    }
    prior = prior_symbols(member, actions, valid_from)
    if prior:
        proposal["priorSymbols"] = prior
    return proposal


def identity_doubts(member: Member, actions: list[dict], listing: date | None) -> list[dict]:
    """Corporate actions that may change what the member's ticker designates.

    Not doubts: a merger the member survives as acquirer, a spin-off the member distributes,
    and the spin-off that created the member on its listing session.
    """
    doubts = []
    for action in actions:
        kind = action["type"]
        if kind in ("stock_mergers", "cash_mergers", "stock_and_cash_mergers") \
                and action.get("acquirer_symbol") == member.symbol:
            continue
        if kind == "spin_offs" and (
                action.get("source_symbol") == member.symbol
                or (action.get("new_symbol") == member.symbol and listing is not None
                    and listing.isoformat() in (action.get("ex_date"),
                                                action.get("process_date")))):
            continue
        doubts.append(action)
    return doubts


def prior_symbols(member: Member, actions: list[dict], valid_from: date | None) -> list[dict]:
    """Earlier tickers of the member from a consistent chain of name changes in the window.

    The exchange is assumed unchanged; name changes are always flagged, so the reviewer checks.
    """
    renames = sorted((a for a in actions if a["type"] == "name_changes"
                      and a.get("old_symbol") != a.get("new_symbol")),
                     key=lambda a: a["process_date"])
    if valid_from is None or not renames or renames[-1].get("new_symbol") != member.symbol:
        return []
    rows, start = [], valid_from
    for index, rename in enumerate(renames):
        changed = date.fromisoformat(rename["process_date"])
        follows = index == 0 or renames[index - 1].get("new_symbol") == rename.get("old_symbol")
        if not follows or changed <= start:
            return []
        rows.append({"symbol": rename["old_symbol"], "exchangeMic": member.exchange_mic,
                     "from": start.isoformat(), "to": changed.isoformat()})
        start = changed
    return rows


class Sources:
    """Read-only HTTP evidence; keys travel only in headers and are never recorded."""

    def __init__(self, env: dict[str, str], opener: Callable | None = None):
        if not env.get("SEC_USER_AGENT", "").strip():
            raise SystemExit("SEC_USER_AGENT is required by SEC for data.sec.gov requests")
        self.alpaca = {"APCA-API-KEY-ID": env["ALPACA_API_KEY_ID"],
                       "APCA-API-SECRET-KEY": env["ALPACA_API_SECRET_KEY"]}
        self.sec_agent = env["SEC_USER_AGENT"].strip()
        self.base = env.get("ALPACA_BASE_URL") or ALPACA_URL
        self.open = opener or urllib.request.urlopen
        self.retrieved: dict[str, str] = {}      # URL -> SHA-256 of the response

    def get(self, url: str, headers: dict[str, str]) -> dict:
        request = urllib.request.Request(url, headers={**headers, "Accept": "application/json"})
        with self.open(request, timeout=60) as response:
            raw = response.read()
        self.retrieved[url] = hashlib.sha256(raw).hexdigest()
        return json.loads(raw)

    def bars(self, symbol: str, start: date, end: date, asof: str,
             limit: int = 10000) -> dict[date, float]:
        """Raw SIP daily closes by New York session date (all pages, or the first ``limit``)."""
        params = {"timeframe": "1Day", "start": instant(start), "end": instant(end, last=True),
                  "adjustment": "raw", "feed": "sip", "asof": asof, "sort": "asc",
                  "limit": str(limit)}
        closes: dict[date, float] = {}
        token = None
        while True:
            query = {**params, **({"page_token": token} if token else {})}
            body = self.get(f"{self.base}/v2/stocks/{urllib.parse.quote(symbol)}/bars?"
                            + urllib.parse.urlencode(query), self.alpaca)
            for bar in body.get("bars") or []:
                session = datetime.fromisoformat(bar["t"].replace("Z", "+00:00"))
                closes[session.astimezone(NEW_YORK).date()] = bar["c"]
            token = body.get("next_page_token")
            if not token or len(closes) >= limit:
                return closes

    def actions(self, symbol: str, start: date, end: date) -> list[dict]:
        found, token = [], None
        params = {"symbols": symbol, "types": ",".join(IDENTITY_ACTIONS),
                  "start": start.isoformat(), "end": end.isoformat(), "limit": "1000",
                  "sort": "asc"}
        while True:
            query = {**params, **({"page_token": token} if token else {})}
            body = self.get(f"{self.base}/v1/corporate-actions?" + urllib.parse.urlencode(query),
                            self.alpaca)
            for kind, rows in (body.get("corporate_actions") or {}).items():
                found += [{"type": kind, **row} for row in rows]
            token = body.get("next_page_token")
            if not token:
                return found

    def sec(self, cik: str) -> dict:
        body = self.get(SEC_SUBMISSIONS_URL.format(cik=cik), {"User-Agent": self.sec_agent})
        recent = body.get("filings", {}).get("recent", {})
        registrations = [
            {"form": form, "filingDate": filed, "accessionNumber": accession}
            for form, filed, accession in zip(recent.get("form", []),
                                              recent.get("filingDate", []),
                                              recent.get("accessionNumber", []), strict=False)
            if form in REGISTRATION_FORMS]
        older = body.get("filings", {}).get("files", [])
        filed = list(recent.get("filingDate", [])) + [f["filingFrom"] for f in older
                                                       if f.get("filingFrom")]
        return {"name": body.get("name"), "tickers": body.get("tickers", []),
                "exchanges": body.get("exchanges", []),
                "formerNames": body.get("formerNames", []), "registrations": registrations,
                "firstFiling": min(filed) if filed else None}


def plain(symbol: str) -> str:
    """Ticker without class punctuation (SEC writes BRK-B, the index sources BRK.B)."""
    return "".join(c for c in symbol.upper() if c.isalnum())


def instant(day: date, last: bool = False) -> str:
    """Start (or last second) of a New York day, in RFC-3339 UTC."""
    moment = datetime.combine(day + timedelta(days=1) if last else day, time(), NEW_YORK)
    if last:
        moment -= timedelta(seconds=1)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def propose(sources: Sources, members: Iterable[Member], sessions: list[date],
            window_end: date) -> dict[str, dict]:
    """Evidence and proposal per member; ``window_end`` is the last completed session used."""
    asof = window_end.isoformat()
    proposals = {}
    for member in members:
        first = sources.bars(member.symbol, HISTORY_START, window_end, asof, limit=1)
        listing = min(first) if first else None
        start = max(IDENTITY_FLOOR, listing) if listing else IDENTITY_FLOOR
        mapped = sources.bars(member.symbol, start, window_end, asof)
        literal = sources.bars(member.symbol, start, window_end, "-")
        actions = sources.actions(member.symbol, start, window_end)
        proposal = assess(member, window_end=window_end, sessions=sessions, listing=listing,
                          mapped=mapped, literal=literal, actions=actions,
                          sec=sources.sec(member.cik))
        proposal["proposedAt"] = datetime.now(UTC).replace(microsecond=0).isoformat()
        proposals[member.key] = proposal
    return proposals


# --- database -------------------------------------------------------------------------------

def new_members(connection, month_end: date) -> list[Member]:
    """Members of the month-end snapshots whose instrument starts on the month end."""
    rows = connection.execute("""
        SELECT DISTINCT e.cik, s.symbol, s.exchange_mic, i.security_type, i.share_class,
               e.legal_name, i.instrument_id::text
        FROM reference.universe_snapshots u
        JOIN reference.universe_memberships m USING (universe_snapshot_id)
        JOIN reference.instruments i ON i.instrument_id = m.instrument_id
        JOIN reference.issuers e ON e.issuer_id = i.issuer_id
        JOIN reference.instrument_symbols s
          ON s.instrument_id = i.instrument_id AND s.effective_to IS NULL
        WHERE u.effective_date = %(day)s AND u.completeness_status = 'COMPLETE'
          AND i.valid_from = %(day)s
        ORDER BY s.symbol""", {"day": month_end}).fetchall()
    return [Member(*row) for row in rows]


def pending(connection, month_end: date, reviews: dict[str, dict]) -> list[Member]:
    """New members without an accepted review, or whose review is not applied yet."""
    return [m for m in new_members(connection, month_end)
            if m.key not in reviews
            or date.fromisoformat(reviews[m.key]["validFrom"]) < month_end]


def recheck(open_sources: Callable[[], Sources], members: Iterable[Member],
            reviews: dict[str, dict], month_end: date) -> list[str]:
    """Identity doubts that appeared after a review's evidence window, up to the month end.

    A review accepted before the month end has not seen the last weeks. A renamed ticker
    changes the review key, so it already stops the step; a merger or another identity action
    under the same ticker is caught here.
    """
    sources, found = None, []
    for member in members:
        review = reviews.get(member.key)
        if review is None or date.fromisoformat(review["validFrom"]) >= month_end:
            continue
        checked = review.get("evidence", {}).get("windowEnd") or review["validFrom"]
        start = date.fromisoformat(checked) + timedelta(days=1)
        if start > month_end:
            continue
        sources = sources or open_sources()
        doubts = identity_doubts(member, sources.actions(member.symbol, start, month_end),
                                 date.fromisoformat(review["listingSession"]))
        if doubts:
            found.append(f"{member.symbol}: {doubts}")
    return found


def unknown_members(connection, members: Iterable[Member]) -> list[Member]:
    """Members the importer would create: no current instrument of the CIK, type and class."""
    return [m for m in members if connection.execute("""
        SELECT 1 FROM reference.instruments i JOIN reference.issuers e USING (issuer_id)
        WHERE e.cik = %s AND i.security_type = %s AND i.share_class = %s
          AND i.valid_to IS NULL""", (m.cik, m.security_type, m.share_class)).fetchone() is None]


def sessions_between(connection, start: date, end: date) -> list[date]:
    return [r[0] for r in connection.execute("""
        SELECT session_date FROM reference.trading_sessions
        WHERE exchange_mic = 'XNYS' AND NOT holiday AND session_date BETWEEN %s AND %s
        ORDER BY session_date""", (start, end)).fetchall()]


def apply(connection, month_end: date, reviews: dict[str, dict]) -> dict:
    """Apply the accepted reviews of this month's new members in one transaction (idempotent).

    ``connection`` must be in autocommit mode, so that the block below is the transaction. The
    writes use the collector role, as the snapshot import does.
    """
    if not connection.autocommit:
        raise ValueError("apply() needs an autocommit connection")
    applied, unchanged = [], []
    with connection.transaction():
        members = new_members(connection, month_end)
        missing = [m for m in members if m.key not in reviews]
        if missing:
            raise IdentityReviewRequired("; ".join(f"{m.symbol} (CIK {m.cik}, {m.legal_name})"
                                                   for m in missing))
        connection.execute("SET LOCAL ROLE quant_ingestion")
        for member in members:
            review = reviews[member.key]
            expected = (member.cik, member.symbol, member.exchange_mic, member.security_type,
                        member.share_class)
            reviewed = (review["cik"], review["symbol"], review["exchangeMic"],
                        review["securityType"], review["shareClass"])
            if reviewed != expected:
                raise ValueError(f"{member.key}: review {reviewed} does not match the imported "
                                 f"instrument {expected}")
            valid_from = date.fromisoformat(review["validFrom"])
            if valid_from > month_end:
                raise ValueError(f"{member.key}: validFrom is after the month end")
            if valid_from == month_end:
                unchanged.append(member.symbol)
                continue
            history = symbol_history(review, month_end)
            for symbol, mic, begins, ends in history:
                conflicts = connection.execute("""
                    SELECT 'lifecycle ' || x.instrument_id FROM reference.instruments i
                    JOIN reference.instruments x ON x.issuer_id = i.issuer_id
                     AND x.security_type = i.security_type AND x.share_class = i.share_class
                     AND x.instrument_id <> i.instrument_id
                     AND (x.valid_to IS NULL OR x.valid_to > %(from)s) AND x.valid_from < %(end)s
                    WHERE i.instrument_id = %(id)s
                    UNION ALL
                    SELECT 'listing ' || s.symbol || '@' || s.exchange_mic || ' of '
                           || s.instrument_id
                    FROM reference.instrument_symbols s
                    WHERE s.symbol = %(symbol)s AND s.exchange_mic = %(mic)s
                      AND s.instrument_id <> %(id)s AND s.effective_from < %(end)s
                      AND (s.effective_to IS NULL OR s.effective_to > %(from)s)""",
                    {"id": member.instrument_id, "from": begins, "end": ends,
                     "symbol": symbol, "mic": mic}).fetchall()
                if conflicts:
                    raise ValueError(f"{member.key}: the extension overlaps "
                                     f"{[c[0] for c in conflicts]}")
                connection.execute("""
                    INSERT INTO reference.instrument_symbols (instrument_id, symbol, exchange_mic,
                        effective_from, effective_to, source, available_at, observed_at)
                    SELECT %(id)s::uuid, %(symbol)s::varchar, %(mic)s::varchar, %(from)s::date,
                           %(end)s::date, %(source)s, clock_timestamp(), clock_timestamp()
                    WHERE NOT EXISTS (SELECT 1 FROM reference.instrument_symbols
                        WHERE instrument_id = %(id)s::uuid AND symbol = %(symbol)s::varchar
                          AND exchange_mic = %(mic)s::varchar
                          AND effective_from = %(from)s::date)""",
                    {"id": member.instrument_id, "symbol": symbol, "mic": mic, "from": begins,
                     "end": ends, "source": SOURCE})
            updated = connection.execute("""
                UPDATE reference.instruments SET valid_from = %s, updated_at = clock_timestamp()
                WHERE instrument_id = %s AND valid_from = %s""",
                (valid_from, member.instrument_id, month_end)).rowcount
            if updated != 1:
                raise ValueError(f"{member.key}: instrument lifecycle changed concurrently")
            applied.append({"symbol": member.symbol, "instrumentId": member.instrument_id,
                            "validFrom": valid_from.isoformat(),
                            "symbols": [[s, m, b.isoformat(), e.isoformat()]
                                        for s, m, b, e in history]})
    return {"applied": applied, "unchanged": unchanged}


# --- command line ---------------------------------------------------------------------------

def snapshot_members(directory: Path, snapshot_date: date) -> list[Member]:
    """Distinct instruments of the prepared snapshot files (CIK, security type, share class)."""
    members: dict[tuple, Member] = {}
    for prefix in ("sp500", "nasdaq100"):
        path = directory / f"{prefix}-{snapshot_date.isoformat()}.csv"
        with path.open(encoding="utf-8", newline="") as handle:
            for row in csv.DictReader(handle):
                member = Member(row["cik"], row["symbol"], row["exchange_mic"],
                                row["security_type"], row["share_class"], row["legal_name"])
                members.setdefault((member.cik, member.security_type, member.share_class),
                                   member)
    return sorted(members.values(), key=lambda m: m.symbol)


def last_completed_session(connection, day: date) -> date:
    """The latest XNYS session on or before ``day`` that closed before yesterday ended."""
    today = datetime.now(UTC).astimezone(NEW_YORK).date()
    return connection.execute("""
        SELECT max(session_date) FROM reference.trading_sessions
        WHERE exchange_mic = 'XNYS' AND NOT holiday AND session_date <= %s""",
        (min(day, today - timedelta(days=1)),)).fetchone()[0]


def main() -> None:
    import psycopg

    from .monthly import dsn, read_env

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("propose", help="proposals for the members of prepared "
                                  "snapshot files that the database does not hold yet")
    preview.add_argument("--snapshot-dir", type=Path, required=True)
    preview.add_argument("--snapshot-date", type=date.fromisoformat, required=True)
    preview.add_argument("--output", type=Path)
    accepted = commands.add_parser("accept", help="copy reviewed proposals to the reviews file")
    accepted.add_argument("--proposals", type=Path, required=True)
    accepted.add_argument("--symbols", required=True, help="comma-separated symbols")
    accepted.add_argument("--note", default="", help="required for flagged proposals")
    accepted.add_argument("--listing-session", type=date.fromisoformat,
                          help="reviewed listing session of a single proposal")
    args = parser.parse_args()

    if args.command == "accept":
        proposals = json.loads(args.proposals.read_text(encoding="utf-8"))["proposals"]
        keys = accept(proposals, args.symbols.split(","), args.note,
                      datetime.now(UTC).astimezone(NEW_YORK).date(),
                      listing_session=args.listing_session)
        print(json.dumps({"accepted": keys, "file": str(REVIEWS)}, indent=2))
        return
    env = read_env()
    reviews = load_reviews()
    with psycopg.connect(dsn(env)) as connection:
        connection.read_only = True
        unknown = [m for m in unknown_members(
            connection, snapshot_members(args.snapshot_dir, args.snapshot_date))
            if m.key not in reviews]
        window_end = last_completed_session(connection, args.snapshot_date)
        sessions = sessions_between(connection, IDENTITY_FLOOR, window_end)
        connection.rollback()
    result = proposal_document(Sources(env), unknown, sessions, window_end)
    text = json.dumps(result, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    sys.stdout.write(text)


def proposal_document(sources: Sources, members: list[Member], sessions: list[date],
                      window_end: date) -> dict:
    proposals = propose(sources, members, sessions, window_end)
    return {"windowEnd": window_end.isoformat(), "identityFloor": IDENTITY_FLOOR.isoformat(),
            "members": [asdict(m) for m in members], "proposals": proposals,
            "sources": sources.retrieved}


if __name__ == "__main__":
    main()
