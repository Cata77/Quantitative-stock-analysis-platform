"""Alpaca prices of the reconstructed index members for the historical pipeline (P4, step 2).

A membership period (``research.membership_periods``) names the ticker of the day, but Momentum
needs the year before a member joined and forward returns need the months after it left. Every
period therefore gets a price line: its ticker extended back by ``LOOKBACK`` and forward by
``FORWARD`` (within the history), following the symbol changes of the security (Alpaca's, those
reviewed for the reconstruction and those reviewed here) and stopping where the ticker belonged
to another security: a symbol change out of or into it, a when-issued line, or a reviewed issuer
change. Periods whose lines share a ticker on the same days are one security and form one line.
A line holding several issuers (a holding company reorganization keeps the ticker) needs a
review that it continues the same security.

Bars are Alpaca SIP daily bars of the literal ticker (``asof=-``), raw. Bars without trades are
the provider's placeholders after a delisting and are dropped; a line is cut at the first run of
more than ``GAP_TOLERANCE`` sessions without trades before its first period or after its last
one (a reused ticker, a delisting). The session calendar (with early closes) is Alpaca's.

Adjustment is computed here, not taken from Alpaca: Alpaca records some spin-offs as reverse
splits (Tegna, WestRock), lists some dividends twice under an old and a new CUSIP, and lacks some
distributions altogether (Under Armour's class C, nVent). Each action gets a price factor, applied
to the bars before its ex-date:

- cash dividend: 1 - D / previous close (Alpaca's formula, verified on its adjusted closes);
- split, stock dividend, share exchange under the same ticker: old rate / new rate, applied only
  when the raw closes move that way; otherwise ``SPLIT_NOT_IN_PRICES`` until a review says what
  the action is;
- spin-off: P / (P + sum of child shares per share x child close), the parent and the children
  at the children's first close, so that the holder's return over the ex-date is exact.

The same event listed twice (another id or CUSIP) is applied once. A bar stores the product of
the factors of the later actions (``adjustment_factor``). The close adjusted as of a date d is
close x factor(bar) / factor(d): only actions with an ex-date up to d count, as the availability
policy says. Mergers, worthless removals and redemptions are kept as terminal events for the
forward returns.

Every step between two traded bars is compared with Alpaca's split-and-dividend adjusted closes.
A duplicate Alpaca applies twice and a spin-off it values otherwise are explained; a spin-off is
checked instead by the holder's return over its ex-date (``SPIN_OFF_RETURN``). Any other
difference is a finding, and so is an adjusted close moving more than ``JUMP`` in one session,
which catches a distribution neither source adjusts for.

Findings are reported, never repaired: a flag needs a review in
``infrastructure/reference-data/price-history-reviews.json``, and a review that matches nothing is
refused. ``import`` writes one immutable collection (``research.price_collections`` and the tables
of migration V037) in one transaction; the same evidence imported twice is a no-op. Raw prices
stay in the local database and the local bundles: Alpaca's terms forbid redistributing them, so
reports carry dates, counts and flags only.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.price_history fetch --output DIR --renames FILE [--through DATE]
    python -m quant_research.price_history check --bundles DIR --renames FILE [--report FILE]
    python -m quant_research.price_history import --bundles DIR --renames FILE [--report FILE]
"""

from __future__ import annotations

import argparse
import functools
import gzip
import hashlib
import json
import math
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from .membership_history import REVIEWS as MEMBERSHIP_REVIEWS
from .membership_history import (
    Rename,
    load_renames,
    load_reviews,
    reject_renames,
    reviewed_entries,
    when_issued,
)
from .publication import canonical_json
from .publication.monthly import dsn, read_env
from .sec_history import Spacing, file_sha256

METHOD = "ALPACA_LITERAL_LINES_V1"
NEW_YORK = ZoneInfo("America/New_York")
DATA_URL = "https://data.alpaca.markets"
CALENDAR_URL = "https://paper-api.alpaca.markets"     # the collector's calendar source
REVIEWS = (Path(__file__).resolve().parents[3] / "infrastructure" / "reference-data"
           / "price-history-reviews.json")
HISTORY_START = date(2016, 1, 1)     # Alpaca's history with delisted securities (ROADMAP P4)
LOOKBACK = timedelta(days=400)       # 253 sessions before a period, for Momentum
FORWARD = timedelta(days=220)        # six months after it, for forward returns
ACTIONS_AFTER = timedelta(days=120)  # Alpaca dates a dividend by its payment, after the ex-date
AVAILABLE_AFTER_CLOSE = timedelta(minutes=16)   # availability policy (ROADMAP P4)
GAP_TOLERANCE = 5                    # sessions without trades that end a line
EDGE_TOLERANCE = 3                   # sessions without trades at a period's start
TERMINAL_GRACE = timedelta(days=30)  # a merger's date after the line's last trade
LATE_HISTORY = timedelta(days=10)    # a line starting this much after it was wanted
FILED_BEFORE = timedelta(days=120)   # periodic SEC reports this long before the first trade
JUMP = 1.5                           # adjusted close ratio between consecutive bars
SPLIT_CHECK = math.log(1.25)         # smaller splits are applied without the price check
CHILD_SESSIONS = 5                   # a spin-off's child must trade within these sessions
TOLERANCE = 1e-3                     # relative difference from Alpaca's adjustment
SPIN_OFF_RETURN = math.log(1.15)     # a holder's return over a spin-off's ex-date
REQUEST_PAUSE = 0.31                 # Alpaca allows 200 requests a minute
ACTION_BATCH = 25                    # symbols per corporate actions request
EXAMPLES = 25

# The symbol fields of an Alpaca action, by role.
SUBJECT = {"cash_dividends": "symbol", "stock_dividends": "symbol", "forward_splits": "symbol",
           "reverse_splits": "symbol", "redemptions": "symbol", "worthless_removals": "symbol",
           "spin_offs": "source_symbol", "rights_distributions": "source_symbol",
           "cash_mergers": "acquiree_symbol", "stock_mergers": "acquiree_symbol",
           "stock_and_cash_mergers": "acquiree_symbol", "name_changes": "old_symbol",
           "unit_splits": "old_symbol"}
OTHER = {"spin_offs": "new_symbol", "rights_distributions": "new_symbol",
         "cash_mergers": "acquirer_symbol", "stock_mergers": "acquirer_symbol",
         "stock_and_cash_mergers": "acquirer_symbol", "name_changes": "new_symbol",
         "unit_splits": "new_symbol"}
IDENTITY_FIELDS = {"id", "symbol", "cusip", "old_symbol", "old_cusip", "source_symbol",
                   "source_cusip", "acquiree_symbol", "acquiree_cusip", "process_date"}
ADJUSTING = {"cash_dividends", "stock_dividends", "forward_splits", "reverse_splits", "spin_offs"}
TERMINAL = {"cash_mergers", "stock_mergers", "stock_and_cash_mergers", "worthless_removals",
            "redemptions"}
ACTION_TREATMENTS = {"IGNORE", "APPLY", "SPIN_OFF"}
ADDED_TYPES = {"spin_offs", "forward_splits", "reverse_splits"}
ISSUER_TREATMENTS = {"CONTINUATION", "NEW_SECURITY"}


# --- membership periods and lines ------------------------------------------------------------

@dataclass(frozen=True)
class Period:
    """A membership period, or the part of it a line serves: S&P 500's "UA" was Under Armour's
    class A until 2016-12-07, when class A became UAA and class C took UA."""
    reconstruction: str
    index: str
    symbol: str
    start: date                  # the membership period's key
    end: date | None             # exclusive; None: a member at the anchor date
    cik: str
    part: tuple[date, date | None] | None = None

    @property
    def begins(self) -> date:
        return self.part[0] if self.part else self.start

    @property
    def stops(self) -> date | None:
        return self.part[1] if self.part else self.end


@dataclass(frozen=True)
class Segment:
    symbol: str
    start: date                  # inclusive
    end: date                    # exclusive


@dataclass
class Plan:
    period: Period
    segments: list[Segment]
    wanted_from: date
    wanted_to: date              # exclusive


@dataclass
class Line:
    segments: list[Segment]
    periods: list[Period]
    wanted_from: date
    wanted_to: date              # exclusive
    notes: list[str] = field(default_factory=list)
    conflicts: list[tuple[str, str, date]] = field(default_factory=list)

    @property
    def ciks(self) -> list[str]:
        return list(dict.fromkeys(p.cik for p in sorted(self.periods, key=lambda p: p.begins)))

    def symbol_on(self, day: date) -> str | None:
        return next((s.symbol for s in self.segments if s.start <= day < s.end), None)


def membership_periods(cursor) -> list[Period]:
    """Periods of the latest reconstruction of each index."""
    cursor.execute("""
        SELECT p.reconstruction_id, u.code, p.source_symbol, p.period_from, p.period_to, p.cik
        FROM research.membership_periods p
        JOIN research.membership_reconstructions r USING (reconstruction_id)
        JOIN reference.universes u USING (universe_id)
        WHERE p.reconstruction_id IN (
            SELECT DISTINCT ON (universe_id) reconstruction_id
            FROM research.membership_reconstructions
            ORDER BY universe_id, sources_retrieved_at DESC, imported_at DESC)
        ORDER BY u.code, p.source_symbol, p.period_from""")
    return [Period(str(row[0]), row[1], row[2], row[3], row[4], row[5])
            for row in cursor.fetchall()]


class Renames:
    """Symbol changes indexed by the ticker they leave and the ticker they reach."""

    def __init__(self, renames: list[Rename]):
        """The same change from two sources (Alpaca and a review: LB to BBWI) counts once."""
        self.into: dict[str, list[Rename]] = defaultdict(list)
        self.out: dict[str, list[Rename]] = defaultdict(list)
        seen = set()
        for rename in renames:
            key = (rename.effective, rename.old, rename.new)
            if rename.old != rename.new and key not in seen:
                seen.add(key)
                self.into[rename.new].append(rename)
                self.out[rename.old].append(rename)


def _back(symbol: str, start: date, wanted: date, renames: Renames,
          cuts: dict[str, list[date]], inclusive: bool) -> tuple[date, Rename | None]:
    """Where ``symbol`` starts to be this security, going back from ``start``, and the symbol
    change it continues (None: the line starts there). A change at ``start`` itself counts only
    for a period's own ticker: after following a change, that change is the segment's end."""
    def before(day: date) -> bool:
        return day <= start if inclusive else day < start
    entering = [r for r in renames.into.get(symbol, ()) if before(r.effective)]
    bound = max([wanted, *(r.effective for r in entering),
                 *(r.effective for r in renames.out.get(symbol, ()) if before(r.effective)),
                 *(day for day in cuts.get(symbol, ()) if before(day))])
    follow = [r for r in entering if r.effective == bound and bound > wanted]
    if len(follow) == 1 and not when_issued(follow[0]) and bound not in cuts.get(symbol, ()):
        return bound, follow[0]
    return bound, None


def _forward(symbol: str, end: date, wanted: date, renames: Renames,
             cuts: dict[str, list[date]], inclusive: bool) -> tuple[date, Rename | None]:
    """Where ``symbol`` stops being this security, going forward from ``end``. A reviewed new
    security under the next ticker stops it too."""
    def after(day: date) -> bool:
        return day >= end if inclusive else day > end
    leaving = [r for r in renames.out.get(symbol, ()) if after(r.effective)]
    bound = min([wanted, *(r.effective for r in leaving),
                 *(r.effective for r in renames.into.get(symbol, ()) if after(r.effective)),
                 *(day for day in cuts.get(symbol, ()) if after(day))])
    follow = [r for r in leaving if r.effective == bound and bound < wanted]
    if len(follow) == 1 and not when_issued(follow[0]) \
            and bound not in cuts.get(symbol, ()) and bound not in cuts.get(follow[0].new, ()):
        return bound, follow[0]
    return bound, None


def split_periods(periods: list[Period], renames: Renames,
                  cuts: dict[str, list[date]]) -> list[Period]:
    """Periods whose ticker passed to another security inside them, in parts."""
    result = []
    for period in periods:
        stop = period.end or date.max
        inside = sorted({r.effective for r in (*renames.into.get(period.symbol, ()),
                                               *renames.out.get(period.symbol, ()))
                         if period.start < r.effective < stop}
                        | {d for d in cuts.get(period.symbol, ()) if period.start < d < stop})
        if not inside:
            result.append(period)
            continue
        bounds = [period.start, *inside, period.end]
        result += [Period(period.reconstruction, period.index, period.symbol, period.start,
                          period.end, period.cik, (a, b))
                   for a, b in zip(bounds, bounds[1:], strict=False)]
    return result


def own_symbol(period: Period, renames: Renames) -> str:
    """The ticker of a period part: after a symbol change out of the period's ticker that no
    other security took (Wikipedia kept FBHS until 2022-12-19, Alpaca renamed it FBIN on
    2022-12-15), the member traded under the new one."""
    if period.part is None or period.begins == period.start:
        return period.symbol
    if any(r.effective == period.begins for r in renames.into.get(period.symbol, ())):
        return period.symbol
    leaving = [r for r in renames.out.get(period.symbol, ())
               if r.effective == period.begins and not when_issued(r)]
    return leaving[0].new if len(leaving) == 1 else period.symbol


def plan_period(period: Period, renames: Renames, cuts: dict[str, list[date]],
                history_from: date, through: date) -> Plan:
    """The tickers of a period's security over the dates it is wanted for."""
    stop = period.stops or through + timedelta(days=1)
    wanted_from = max(history_from, period.begins - LOOKBACK)
    wanted_to = min(through + timedelta(days=1), stop + FORWARD)
    symbol = own_symbol(period, renames)
    first, change = _back(symbol, period.begins, wanted_from, renames, cuts, True)
    last, onward = _forward(symbol, stop, wanted_to, renames, cuts, True)
    segments = [Segment(symbol, first, last)]
    while change is not None:
        begins, change_before = _back(change.old, change.effective, wanted_from, renames, cuts,
                                      False)
        segments.insert(0, Segment(change.old, begins, change.effective))
        change = change_before
    while onward is not None:
        ends, onward_after = _forward(onward.new, onward.effective, wanted_to, renames, cuts,
                                      False)
        segments.append(Segment(onward.new, onward.effective, ends))
        onward = onward_after
    return Plan(period, [s for s in segments if s.start < s.end], wanted_from, wanted_to)


def plan(periods: list[Period], renames: Renames, cuts: dict[str, list[date]],
         history_from: date, through: date) -> list[Plan]:
    return [plan_period(period, renames, cuts, history_from, through)
            for period in split_periods(periods, renames, cuts)]


def plan_symbols(plans: list[Plan]) -> list[str]:
    return sorted({s.symbol for p in plans for s in p.segments})


# --- reviews --------------------------------------------------------------------------------

@dataclass
class Reviews:
    renames: list[Rename]
    cuts: dict[str, list[date]]
    continuations: dict[tuple[str, str], dict]
    actions: dict[tuple[str, str, str], dict]
    flags: dict[tuple[str, str, str], dict]
    rejected: list[Rename] = field(default_factory=list)
    added: list = field(default_factory=list)          # actions Alpaca lacks (Action)


def valid_spin_off(entry: dict) -> bool:
    """Children with shares per parent share; a child without US bars carries the issuer's value
    of one share (amount, currency, US dollars per unit)."""
    children = entry.get("children")
    return bool(children) and all(
        c.get("symbol") and float(c.get("perShare", 0)) > 0
        and ("issuerValue" not in c or {"amount", "currency", "usdPerUnit"} <= set(
            c["issuerValue"])) for c in children)


def load_price_reviews(path: Path = REVIEWS) -> Reviews:
    renames, rejected = [], []
    for e in reviewed_entries(path, "symbolChanges"):
        if e.get("treatment", "ADD") not in ("ADD", "REJECT"):
            raise ValueError(f"Unknown symbol change treatment in {e}")
        (rejected if e.get("treatment") == "REJECT" else renames).append(
            Rename(date.fromisoformat(e["effective"]), e["old"], e["new"], "PRICE_REVIEW"))
    cuts: dict[str, list[date]] = defaultdict(list)
    continuations = {}
    for entry in reviewed_entries(path, "issuerChanges"):
        if entry["treatment"] not in ISSUER_TREATMENTS:
            raise ValueError(f"Unknown issuer change treatment in {entry}")
        if entry["treatment"] == "NEW_SECURITY":
            cuts[entry["symbol"]].append(date.fromisoformat(entry["date"]))
        else:
            continuations[(entry["symbol"], entry["date"])] = entry
    actions = {}
    for entry in reviewed_entries(path, "actionReviews"):
        if entry["treatment"] not in ACTION_TREATMENTS or (
                entry["treatment"] == "SPIN_OFF" and not valid_spin_off(entry)):
            raise ValueError(f"Invalid action review {entry}")
        actions[(entry["symbol"], entry["date"], entry["type"])] = entry
    added = []
    for entry in reviewed_entries(path, "addedActions"):
        key = (entry["symbol"], entry["date"], entry["type"])
        spin_off = entry["type"] == "spin_offs"
        if entry["type"] not in ADDED_TYPES or key in actions or (
                not valid_spin_off(entry) if spin_off
                else not float(entry.get("oldRate", 0)) > 0 < float(entry.get("newRate", 0))):
            raise ValueError(f"Invalid added action {entry}")
        content = {"symbol": entry["symbol"], "ex_date": entry["date"], "addedByReview": True}
        if not spin_off:
            content |= {"old_rate": float(entry["oldRate"]), "new_rate": float(entry["newRate"])}
        added.append(Action(f"review:{entry['type']}:{entry['symbol']}:{entry['date']}",
                            entry["type"], entry["symbol"], None,
                            date.fromisoformat(entry["date"]), content))
        actions[key] = {**entry, "treatment": "SPIN_OFF" if spin_off else "APPLY"}
    flags = {(e["flag"], e["symbol"], e["date"]): e
             for e in reviewed_entries(path, "flagReviews")}
    return Reviews(renames, dict(cuts), continuations, actions, flags, rejected, added)


def all_renames(renames_file: Path, reviews: Reviews,
                membership_reviews: Path = MEMBERSHIP_REVIEWS) -> list[Rename]:
    """Alpaca's symbol changes less the rejected ones, plus the reviewed ones."""
    provider, _ = reject_renames(load_renames(renames_file), membership_reviews)
    rejected = {(r.effective, r.old, r.new) for r in reviews.rejected}
    if missing := rejected - {(r.effective, r.old, r.new) for r in provider}:
        raise ValueError(f"Rejected symbol changes that Alpaca does not list: {sorted(missing)}")
    provider = [r for r in provider if (r.effective, r.old, r.new) not in rejected]
    return provider + load_reviews(membership_reviews) + reviews.renames


# --- retrieval ------------------------------------------------------------------------------

class Alpaca:
    """Read-only Alpaca requests; the keys travel only in headers and are never recorded."""

    def __init__(self, env: dict[str, str], opener=None, sleep=time.sleep):
        self.headers = {"APCA-API-KEY-ID": env["ALPACA_API_KEY_ID"],
                        "APCA-API-SECRET-KEY": env["ALPACA_API_SECRET_KEY"],
                        "Accept": "application/json"}
        self.data = env.get("ALPACA_BASE_URL") or DATA_URL
        self.open = opener or urllib.request.urlopen
        self.sleep = sleep
        self.spacing = Spacing(REQUEST_PAUSE, sleep)

    def get(self, url: str, documents: list[dict], retries: int = 5):
        """The parsed response; its exact text, checksum and retrieval time go to ``documents``."""
        for attempt in range(retries + 1):
            self.spacing.wait()
            retrieved = datetime.now(UTC).isoformat()
            try:
                with self.open(urllib.request.Request(url, headers=self.headers),
                               timeout=60) as response:
                    raw = response.read()
            except urllib.error.HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == retries:
                    raise
                self.sleep(min(60, 2 ** attempt * 3))
                continue
            documents.append({"url": url, "retrievedAt": retrieved,
                              "sha256": hashlib.sha256(raw).hexdigest(),
                              "body": raw.decode("utf-8")})
            return json.loads(raw)
        raise AssertionError("unreachable")


def instant(day: date, last: bool = False) -> str:
    """Start (or last second) of a New York day, in RFC-3339 UTC."""
    moment = datetime.combine(day + timedelta(days=1) if last else day, datetime.min.time(),
                              NEW_YORK)
    if last:
        moment -= timedelta(seconds=1)
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fetch_bars(client: Alpaca, symbol: str, start: date, through: date) -> dict:
    """Raw and split-and-dividend adjusted SIP daily bars of a literal ticker (every page)."""
    documents: list[dict] = []
    for adjustment in ("raw", "all"):
        token = None
        while True:
            query = {"timeframe": "1Day", "start": instant(start),
                     "end": instant(through, last=True), "adjustment": adjustment,
                     "feed": "sip", "asof": "-", "sort": "asc", "limit": "10000",
                     **({"page_token": token} if token else {})}
            body = client.get(f"{client.data}/v2/stocks/{urllib.parse.quote(symbol)}/bars?"
                              + urllib.parse.urlencode(query), documents)
            documents[-1]["adjustment"] = adjustment
            token = body.get("next_page_token")
            if not token:
                break
    return {"symbol": symbol, "start": start.isoformat(), "through": through.isoformat(),
            "documents": documents}


def fetch_actions(client: Alpaca, symbols: list[str], start: date, end: date) -> dict:
    documents: list[dict] = []
    token = None
    while True:
        query = {"symbols": ",".join(symbols), "start": start.isoformat(),
                 "end": end.isoformat(), "limit": "1000", "sort": "asc",
                 **({"page_token": token} if token else {})}
        body = client.get(f"{client.data}/v1/corporate-actions?" + urllib.parse.urlencode(query),
                          documents)
        token = body.get("next_page_token")
        if not token:
            break
    return {"symbols": symbols, "start": start.isoformat(), "end": end.isoformat(),
            "documents": documents}


def fetch_calendar(client: Alpaca, start: date, through: date) -> dict:
    documents: list[dict] = []
    client.get(f"{CALENDAR_URL}/v2/calendar?"
               + urllib.parse.urlencode({"start": start.isoformat(), "end": through.isoformat()}),
               documents)
    return {"start": start.isoformat(), "through": through.isoformat(), "documents": documents}


def bars_name(symbol: str) -> str:
    return f"bars-{symbol}.json.gz"


def write_bundle(path: Path, bundle: dict) -> None:
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(bundle, handle, ensure_ascii=False)
    os.replace(temporary, path)


def read_bundle(path: Path) -> dict:
    """A bundle with every response parsed and checked against its checksum."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        bundle = json.load(handle)
    for document in bundle["documents"]:
        text = document.pop("body")
        if hashlib.sha256(text.encode("utf-8")).hexdigest() != document["sha256"]:
            raise ValueError(f"checksum mismatch in {path.name}: {document['url']}")
        document["parsed"] = json.loads(text)
    return bundle


def action_children(directory: Path, batches: dict[str, list[str]],
                    reviews: Reviews) -> set[str]:
    """Spin-off children whose closes price a parent's spin-off."""
    children = {child["symbol"] for entry in reviews.actions.values()
                if entry["treatment"] == "SPIN_OFF" for child in entry["children"]
                if "issuerValue" not in child}
    for name in batches:
        for document in read_bundle(directory / name)["documents"]:
            for row in (document["parsed"].get("corporate_actions") or {}).get("spin_offs", []):
                if row.get("new_symbol"):
                    children.add(row["new_symbol"])
    return children


def fetch(client: Alpaca, symbols: list[str], directory: Path, start: date, through: date,
          reviews: Reviews, progress=lambda text: None, workers: int = 1) -> dict:
    """Download what the directory lacks: calendar, actions of every ticker, bars of every
    ticker and spin-off child. Existing files are kept, so an interrupted download resumes.
    Several workers share one request spacing (Alpaca's responses are slower than its limit)."""
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "manifest.json"
    manifest = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {
        "source": DATA_URL, "calendarSource": CALENDAR_URL, "feed": "sip",
        "start": start.isoformat(), "through": through.isoformat(),
        "actionsEnd": (through + ACTIONS_AFTER).isoformat(), "actionBatches": {},
        "bars": {}, "files": {}, "failures": {}}
    failures: dict[str, str] = {}
    if not (directory / "calendar.json.gz").exists():
        write_bundle(directory / "calendar.json.gz", fetch_calendar(client, start, through))
    covered = {s for batch in manifest["actionBatches"].values() for s in batch}
    todo = [s for s in symbols if s not in covered]
    for offset in range(0, len(todo), ACTION_BATCH):
        batch = todo[offset:offset + ACTION_BATCH]
        name = f"actions-{len(manifest['actionBatches']) + 1:04d}.json.gz"
        try:
            write_bundle(directory / name, fetch_actions(client, batch, start, date.fromisoformat(
                manifest["actionsEnd"])))
        except (urllib.error.URLError, ValueError, OSError) as error:
            failures[f"actions:{batch[0]}"] = f"{type(error).__name__}: {error}"
            continue
        manifest["actionBatches"][name] = batch
        path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        progress(f"actions of {offset + len(batch)}/{len(todo)} tickers")
    wanted = sorted(set(symbols) | action_children(directory, manifest["actionBatches"],
                                                   reviews))
    missing = [s for s in wanted if not (directory / bars_name(s)).exists()]

    def download(symbol: str) -> str | None:
        try:
            write_bundle(directory / bars_name(symbol), fetch_bars(client, symbol, start, through))
        except (urllib.error.URLError, ValueError, OSError) as error:
            return f"{type(error).__name__}: {error}"
        return None

    with ThreadPoolExecutor(max_workers=workers) as pool:
        for count, (symbol, failure) in enumerate(zip(missing, pool.map(download, missing),
                                                      strict=True), start=1):
            if failure:
                failures[f"bars:{symbol}"] = failure
            if count % 50 == 0:
                progress(f"bars of {count}/{len(missing)} tickers")
    manifest["bars"] = {s: bars_name(s) for s in wanted if (directory / bars_name(s)).exists()}
    names = ["calendar.json.gz", *manifest["actionBatches"], *manifest["bars"].values()]
    manifest["files"] = {name: file_sha256(directory / name) for name in sorted(names)}
    manifest["failures"] = failures
    path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


# --- reading --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Bar:
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: int
    trades: int
    vwap: float | None


def session_day(stamp: str) -> date:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00")).astimezone(NEW_YORK).date()


@dataclass
class Ticker:
    symbol: str
    bars: list[Bar]                      # traded bars, by date
    placeholders: int                    # bars without trades
    adjusted: dict[date, float]          # Alpaca's split-and-dividend adjusted closes
    raw_close: dict[date, float]         # every raw close, with placeholders
    retrieved: str

    @functools.cached_property
    def days(self) -> list[date]:
        return [bar.day for bar in self.bars]


def read_ticker(path: Path) -> Ticker:
    bundle = read_bundle(path)
    bars: dict[date, Bar] = {}
    raw_close: dict[date, float] = {}
    adjusted: dict[date, float] = {}
    placeholders = 0
    for document in bundle["documents"]:
        for row in document["parsed"].get("bars") or []:
            day = session_day(row["t"])
            if document["adjustment"] == "all":
                adjusted[day] = row["c"]
                continue
            raw_close[day] = row["c"]
            if row.get("n", 0) > 0:
                bars[day] = Bar(day, row["o"], row["h"], row["l"], row["c"], row.get("v", 0),
                                row["n"], row.get("vw"))
            else:
                placeholders += 1
    return Ticker(bundle["symbol"], [bars[d] for d in sorted(bars)], placeholders, adjusted,
                  raw_close, max(d["retrievedAt"] for d in bundle["documents"]))


def read_calendar(directory: Path) -> tuple[list[date], dict[date, tuple[datetime, datetime]]]:
    bundle = read_bundle(directory / "calendar.json.gz")
    sessions = {}
    for row in bundle["documents"][0]["parsed"]:
        day = date.fromisoformat(row["date"])
        opens = datetime.combine(day, datetime.strptime(row["open"], "%H:%M").time(), NEW_YORK)
        closes = datetime.combine(day, datetime.strptime(row["close"], "%H:%M").time(),
                                  NEW_YORK)
        sessions[day] = (opens, closes)
    return sorted(sessions), sessions


@dataclass(frozen=True)
class Action:
    id: str
    type: str
    subject: str                         # the symbol the action is about
    other: str | None                    # the acquirer, the child, the new symbol
    day: date                            # ex-date, else effective date, else process date
    content: dict


def read_actions(directory: Path, batches: dict[str, list[str]]) -> dict[str, list[Action]]:
    """Every action by the symbols it concerns (subject and counterpart), once per id."""
    seen: dict[str, Action] = {}
    for name in sorted(batches):
        for document in read_bundle(directory / name)["documents"]:
            for kind, rows in (document["parsed"].get("corporate_actions") or {}).items():
                for row in rows:
                    when = row.get("ex_date") or row.get("effective_date") or row["process_date"]
                    seen.setdefault(row["id"], Action(
                        row["id"], kind, row.get(SUBJECT.get(kind, "symbol")) or "",
                        row.get(OTHER[kind]) if kind in OTHER else None,
                        date.fromisoformat(when), row))
    by_symbol: dict[str, list[Action]] = defaultdict(list)
    for action in seen.values():
        for symbol in {action.subject, action.other} - {None, ""}:
            by_symbol[symbol].append(action)
    for actions in by_symbol.values():
        actions.sort(key=lambda a: (a.day, a.type, a.id))
    return dict(by_symbol)


def with_added(actions: dict[str, list[Action]], reviews: Reviews) -> dict[str, list[Action]]:
    """Alpaca's actions plus the reviewed ones it lacks; an added action Alpaca has is refused."""
    merged = {symbol: list(items) for symbol, items in actions.items()}
    for action in reviews.added:
        if any((a.type, a.day) == (action.type, action.day) and a.subject == action.subject
               for a in merged.get(action.subject, ())):
            raise ValueError(f"Alpaca already lists the added action {action.id}")
        merged.setdefault(action.subject, []).append(action)
        merged[action.subject].sort(key=lambda a: (a.day, a.type, a.id))
    return merged


# --- one line -------------------------------------------------------------------------------

@dataclass
class Finding:
    flag: str
    symbol: str
    day: date
    detail: str = ""

    @property
    def key(self) -> tuple[str, str, str]:
        return (self.flag, self.symbol, self.day.isoformat())


@dataclass
class Treated:
    action: Action
    treatment: str                       # APPLIED, NOT_APPLIED, TERMINAL, INFORMATIONAL
    factor: float | None = None
    detail: dict = field(default_factory=dict)


@dataclass
class Built:
    line: Line
    bars: list[tuple[str, Bar]]          # (ticker of the day, bar)
    factors: list[float]                 # product of the later applied factors, per bar
    actions: list[Treated]
    findings: list[Finding]
    comparison: Counter
    used_reviews: set = field(default_factory=set)


def gap(sessions: list[date], before: date, after: date) -> int:
    """Sessions strictly between two bar dates."""
    return bisect_left(sessions, after) - bisect_right(sessions, before)


def segment_bars(segments: list[Segment], tickers) -> list[tuple[str, Bar]]:
    found = []
    for segment in segments:
        ticker = tickers(segment.symbol)
        days = ticker.days
        for bar in ticker.bars[bisect_left(days, segment.start):bisect_left(days, segment.end)]:
            found.append((segment.symbol, bar))
    return sorted(found, key=lambda item: item[1].day)


def trim(period: Period, bars: list[tuple[str, Bar]],
         sessions: list[date]) -> tuple[list[tuple[str, Bar]], list[str]]:
    """Cut a period's bars at the first long run without trades before it starts and after it
    ends: another security under a reused ticker, or a delisting."""
    notes = []
    days = [bar.day for _, bar in bars]
    keep_from = 0
    for i in range(min(bisect_left(days, period.begins), len(bars) - 1), 0, -1):
        if gap(sessions, days[i - 1], days[i]) > GAP_TOLERANCE:
            keep_from = i
            notes.append(f"LEADING_GAP:{bars[i][0]}:{days[i - 1]}..{days[i]}")
            break
    keep_to = len(bars)
    if period.stops is not None:
        for i in range(max(bisect_left(days, period.stops) - 1, keep_from), len(bars) - 1):
            if gap(sessions, days[i], days[i + 1]) > GAP_TOLERANCE:
                keep_to = i + 1
                notes.append(f"TRAILING_GAP:{bars[i][0]}:{days[i]}..{days[i + 1]}")
                break
    return bars[keep_from:keep_to], notes


def merge_lines(plans: list[Plan], tickers, sessions: list[date]) -> list[Line]:
    """One line per security: the periods whose traded bars share a ticker on the same days.

    Each plan is first cut to its traded bars, so that two securities that used one ticker at
    different times (Dow Chemical until 2017, Dow Inc. from 2019) stay apart."""
    pieces = []
    for item in plans:
        bars, notes = trim(item.period, segment_bars(item.segments, tickers), sessions)
        clipped = []
        if bars:
            first, after = bars[0][1].day, bars[-1][1].day + timedelta(days=1)
            clipped = [Segment(s.symbol, max(s.start, first), min(s.end, after))
                       for s in item.segments]
            clipped = [s for s in clipped if s.start < s.end]
        pieces.append((item, clipped, notes))
    parent = list(range(len(pieces)))

    def root(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    spans: dict[str, list[tuple[date, date, int]]] = defaultdict(list)
    for i, (_, clipped, _) in enumerate(pieces):
        for segment in clipped:
            spans[segment.symbol].append((segment.start, segment.end, i))
    for items in spans.values():
        items.sort()
        reach, holder = None, None
        for start, end, i in items:
            if reach is not None and start < reach:
                parent[root(i)] = root(holder)
                reach = max(reach, end)
            else:
                reach, holder = end, i
    groups: dict[int, list[int]] = defaultdict(list)
    for i in range(len(pieces)):
        groups[root(i)].append(i)
    lines = []
    for members in groups.values():
        segments: list[Segment] = []
        for segment in sorted((s for i in members for s in pieces[i][1]),
                              key=lambda s: (s.start, s.symbol)):
            same = next((k for k in range(len(segments) - 1, -1, -1)
                         if segments[k].symbol == segment.symbol
                         and segment.start <= segments[k].end), None)
            if same is not None:
                kept = segments[same]
                segments[same] = Segment(kept.symbol, kept.start, max(kept.end, segment.end))
            else:
                segments.append(segment)
        segments.sort(key=lambda s: (s.start, s.symbol))
        line = Line(segments, sorted((pieces[i][0].period for i in members),
                                     key=lambda p: (p.begins, p.index, p.symbol)),
                    min(pieces[i][0].wanted_from for i in members),
                    max(pieces[i][0].wanted_to for i in members),
                    sorted({n for i in members for n in pieces[i][2]}))
        line.conflicts = [(a.symbol, b.symbol, b.start)
                          for a, b in zip(segments, segments[1:], strict=False)
                          if b.start < a.end]
        lines.append(line)
    return sorted(lines, key=lambda line: (line.periods[0].begins, line.periods[0].symbol,
                                           line.periods[0].index))


def treat(action: Action, symbol: str, bars: list[tuple[str, Bar]], days: list[date],
          tickers, sessions: list[date], reviews: Reviews, used: set,
          findings: list[Finding]) -> Treated | None:
    """The treatment of one action of a line's ticker (None when it has no effect on the line)."""
    kind, row = action.type, action.content
    if action.subject != symbol:          # the line is the acquirer, the child, the new name
        return Treated(action, "INFORMATIONAL")
    if kind == "name_changes":
        return Treated(action, "INFORMATIONAL")
    # A share exchange under the same ticker (AZN's ADRs for its ordinary shares) is a split.
    exchange = kind == "stock_mergers" and row.get("acquirer_symbol") == symbol
    if kind in TERMINAL and not exchange:
        return Treated(action, "TERMINAL")
    review_key = (symbol, action.day.isoformat(), kind)
    review = reviews.actions.get(review_key)
    if review is not None:
        used.add(("action",) + review_key)
    if kind not in ADJUSTING and not exchange:   # unit splits, rights, a type unknown here
        if review is None or review["treatment"] != "IGNORE":
            findings.append(Finding("ACTION_NOT_SUPPORTED", symbol, action.day, kind))
        return Treated(action, "NOT_APPLIED", detail={"reason": kind})
    position = bisect_left(days, action.day)
    if position == 0 or position >= len(days):
        return None                       # no bar before it, or none from it: no effect
    previous, following = bars[position - 1][1], bars[position][1]
    detail = {"previousSession": previous.day.isoformat()}
    if review is not None and review["treatment"] == "IGNORE":
        return Treated(action, "NOT_APPLIED", detail={**detail, "review": "IGNORE"})
    if kind == "cash_dividends":
        factor = 1 - row["rate"] / previous.close
    elif kind == "spin_offs" or (review is not None and review["treatment"] == "SPIN_OFF"):
        valued = spin_off_values(action, review, tickers, sessions)
        if isinstance(valued, str):
            findings.append(Finding("SPIN_OFF_WITHOUT_PRICE", symbol, action.day, valued))
            return Treated(action, "NOT_APPLIED", detail={**detail, "children": [valued]})
        # The holder keeps the parent and receives the children: the parent's share of their
        # value, all at the children's first closes (the holder's ex-date return is exact).
        session = max(day for _, _, _, day in valued)
        parent = bars[max(position, bisect_right(days, session) - 1)][1]
        factor = parent.close / (parent.close + sum(n * value for _, n, value, _ in valued))
        detail |= {"parentSession": parent.day.isoformat(), "children": [
            {"symbol": s, "perShare": n, "session": day.isoformat()} for s, n, _, day in valued]}
        if review is not None:
            detail["review"] = "SPIN_OFF"
    else:
        if kind == "stock_dividends":
            factor = 1 / (1 + row["rate"])
        elif exchange:
            factor = row["acquiree_rate"] / row["acquirer_rate"]
        else:
            factor = row["old_rate"] / row["new_rate"]
        moved = math.log(following.close / previous.close)
        if (abs(math.log(factor)) >= SPLIT_CHECK
                and abs(moved - math.log(factor)) >= abs(moved)
                and (review is None or review["treatment"] != "APPLY")):
            findings.append(Finding("SPLIT_NOT_IN_PRICES", symbol, action.day, kind))
            return Treated(action, "NOT_APPLIED", detail=detail)
        if review is not None:
            detail["review"] = review["treatment"]
    distribution = kind == "cash_dividends" or "children" in detail
    if not 0 < factor < (1 if distribution else math.inf):
        findings.append(Finding("INVALID_FACTOR", symbol, action.day, kind))
        return Treated(action, "NOT_APPLIED", detail=detail)
    return Treated(action, "APPLIED", factor, detail)


def spin_off_values(action: Action, review: dict | None, tickers, sessions: list[date]):
    """(child, shares per parent share, value of one share, session) for every child, or the
    first child without a close within ``CHILD_SESSIONS`` of the valuation day. A review can
    name the children, move the valuation day (the child's first regular-way session) or give
    the issuer's value of a child that has no US bars."""
    if review is not None and review["treatment"] == "SPIN_OFF":
        children = review["children"]
        valued_on = date.fromisoformat(review.get("valuedOn", action.day.isoformat()))
    else:
        row = action.content
        children = [{"symbol": row.get("new_symbol"),
                     "perShare": row["new_rate"] / row["source_rate"]}]
        valued_on = action.day
    limit = sessions[min(bisect_left(sessions, valued_on) + CHILD_SESSIONS, len(sessions) - 1)]
    valued = []
    for child in children:
        shares = float(child["perShare"])
        if "issuerValue" in child:
            value = child["issuerValue"]
            valued.append((child["symbol"], shares,
                           float(value["amount"]) * float(value["usdPerUnit"]), valued_on))
            continue
        child_bars = tickers(child["symbol"]).bars
        at = bisect_left([b.day for b in child_bars], valued_on)
        if at >= len(child_bars) or child_bars[at].day > limit:
            return child["symbol"]
        valued.append((child["symbol"], shares, child_bars[at].close, child_bars[at].day))
    return valued


def build_line(line: Line, tickers, actions: dict[str, list[Action]], sessions: list[date],
               reviews: Reviews, first_filing: dict[str, datetime]) -> Built:
    findings: list[Finding] = [Finding("SEGMENT_CONFLICT", second, day, first)
                               for first, second, day in line.conflicts]
    used: set = set()
    bars = segment_bars(line.segments, tickers)
    if not bars:
        findings.append(Finding("NO_BARS", line.periods[0].symbol, line.periods[0].begins))
        return Built(line, [], [], [], findings, Counter(), used)
    days = [bar.day for _, bar in bars]
    # Issuers: a line holding several needs a review that the security continued.
    for before, after in zip(line.periods, line.periods[1:], strict=False):
        if after.cik != before.cik and after.cik not in {p.cik for p in line.periods
                                                         if p.begins < after.begins}:
            key = (after.symbol, after.begins.isoformat())
            if key in reviews.continuations:
                used.add(("issuer",) + key)
            else:
                at = bisect_left(days, after.begins)
                ratio = (f", close ratio {bars[at][1].close / bars[at - 1][1].close:.4f}"
                         if 0 < at < len(bars) else "")
                findings.append(Finding("ISSUER_CHANGE", after.symbol, after.begins,
                                        f"{before.cik}->{after.cik}{ratio}"))
    # Coverage of each period and of the wanted history.
    for period in line.periods:
        stop = period.stops or sessions[-1] + timedelta(days=1)
        inside = sessions[bisect_left(sessions, period.begins):bisect_left(sessions, stop)]
        if not inside:
            continue
        first_bar = bisect_left(days, period.begins)
        if first_bar >= len(days) or days[first_bar] >= stop:
            findings.append(Finding("PERIOD_WITHOUT_BARS", period.symbol, period.begins))
            continue
        if bisect_left(inside, days[first_bar]) > EDGE_TOLERANCE:
            findings.append(Finding("PERIOD_STARTS_WITHOUT_BARS", period.symbol, period.begins,
                                    days[first_bar].isoformat()))
        last_bar = days[bisect_left(days, stop) - 1]
        if len(inside) - bisect_right(inside, last_bar) > EDGE_TOLERANCE:
            line.notes.append(f"ENDS_BEFORE_PERIOD:{period.symbol}:{last_bar}")
    if days[0] > line.wanted_from + LATE_HISTORY:
        cik = line.periods[0].cik
        filed = first_filing.get(cik)
        if filed is not None and filed.date() < days[0] - FILED_BEFORE:
            findings.append(Finding("STARTS_AFTER_FILINGS", bars[0][0], days[0],
                                    f"CIK {cik} filed from {filed.date()}"))
        else:
            line.notes.append(f"LISTED_IN_WINDOW:{bars[0][0]}:{days[0]}")
    for before, after in zip(days, days[1:], strict=False):
        if gap(sessions, before, after) > GAP_TOLERANCE:
            findings.append(Finding("GAP", line.symbol_on(after) or "", after,
                                    f"{gap(sessions, before, after)} sessions"))
    for symbol, bar in bars:
        position = bisect_left(sessions, bar.day)
        if position == len(sessions) or sessions[position] != bar.day:
            findings.append(Finding("BAR_OUTSIDE_CALENDAR", symbol, bar.day))
        if not (bar.high >= max(bar.open, bar.close, bar.low) and bar.low <= min(bar.open,
                                                                                 bar.close)):
            findings.append(Finding("INCONSISTENT_BAR", symbol, bar.day))
    # Actions of each ticker while the line holds it, from its first bar; a merger or a removal
    # is dated after the last trade.
    # An ex-date on the day of a symbol change can be recorded under the old symbol (Alcoa's
    # spin-off on 2016-11-01, when AA became ARNC): a segment's actions include its end day.
    treated: list[Treated] = []
    seen_ids, seen_events = set(), {}
    for segment in line.segments:
        ends = segment.end + (TERMINAL_GRACE if segment is line.segments[-1] else timedelta())
        for action in actions.get(segment.symbol, ()):
            if action.id in seen_ids or not max(segment.start, days[0]) <= action.day <= (
                    ends if action.type in TERMINAL else segment.end):
                continue
            seen_ids.add(action.id)
            event = (action.type, action.day, action.subject == segment.symbol, json.dumps(
                {k: v for k, v in action.content.items() if k not in IDENTITY_FIELDS},
                sort_keys=True))
            if event in seen_events:      # the same event under another id or CUSIP
                line.notes.append(f"DUPLICATE_ACTION:{segment.symbol}:{action.day}:{action.type}")
                treated.append(Treated(action, "NOT_APPLIED",
                                       detail={"duplicateOf": seen_events[event]}))
                continue
            seen_events[event] = action.id
            result = treat(action, segment.symbol, bars, days, tickers, sessions, reviews, used,
                           findings)
            if result is not None:
                treated.append(result)
    applied = sorted((t for t in treated if t.treatment == "APPLIED"),
                     key=lambda t: t.action.day)
    factors = cumulative_factors(days, applied)
    for i in range(1, len(bars)):
        ratio = (bars[i][1].close * factors[i]) / (bars[i - 1][1].close * factors[i - 1])
        if ratio > JUMP or ratio < 1 / JUMP:
            findings.append(Finding("JUMP", bars[i][0], days[i], f"{ratio:.4f}"))
    # A spin-off valued from the wrong child or rate shows as an implausible holder's return
    # over its ex-date (checked whatever Alpaca did, including across symbol changes).
    for item in applied:
        i = bisect_left(days, item.action.day)
        if "children" in item.detail and 0 < i < len(days):
            ratio = (bars[i][1].close * factors[i]) / (bars[i - 1][1].close * factors[i - 1])
            if abs(math.log(ratio)) > SPIN_OFF_RETURN:
                findings.append(Finding("SPIN_OFF_RETURN", item.action.subject, item.action.day,
                                        f"{ratio:.4f}"))
    comparison = compare_provider(line, bars, applied, treated, tickers, findings)
    for finding in findings:
        if finding.key in reviews.flags:
            used.add(("flag",) + finding.key)
    return Built(line, bars, factors, treated, findings, comparison, used)


def cumulative_factors(days: list[date], applied: list[Treated]) -> list[float]:
    """Per bar, the product of the factors of the applied actions after it."""
    factors = [1.0] * len(days)
    running, pending = 1.0, sorted(applied, key=lambda t: t.action.day, reverse=True)
    k = 0
    for i in range(len(days) - 1, -1, -1):
        while k < len(pending) and pending[k].action.day > days[i]:
            running *= pending[k].factor
            k += 1
        factors[i] = running
    return factors


def compare_provider(line: Line, bars: list[tuple[str, Bar]], applied: list[Treated],
                     treated: list[Treated], tickers, findings: list[Finding]) -> Counter:
    """Each step between two traded bars of one ticker against Alpaca's adjusted closes."""
    counts: Counter = Counter()
    applied_days = [t.action.day for t in applied]
    for i in range(1, len(bars)):
        (symbol, before), (same, after) = bars[i - 1], bars[i]
        if symbol != same:
            continue
        ticker = tickers(symbol)
        if before.day not in ticker.adjusted or after.day not in ticker.adjusted:
            counts["withoutProviderAdjustment"] += 1
            continue
        provider = (ticker.adjusted[before.day] / before.close) / (
            ticker.adjusted[after.day] / after.close)
        mine = math.prod(t.factor for t in applied[bisect_right(applied_days, before.day):
                                                   bisect_right(applied_days, after.day)])
        counts["steps"] += 1
        if abs(mine / provider - 1) <= TOLERANCE:
            continue
        here = [t for t in treated if before.day < t.action.day <= after.day
                and t.action.subject == symbol]
        spin_off = any(t.action.type == "spin_offs" and t.treatment == "APPLIED" for t in here)
        # Alpaca applies a distribution listed under two CUSIPs twice; the line applies it once.
        twice = mine * math.prod(t.factor for t in applied if t.action.id in {
            d.detail["duplicateOf"] for d in here if "duplicateOf" in d.detail})
        if twice != mine and abs(twice / provider - 1) <= TOLERANCE:
            counts["providerCountsDuplicates"] += 1
        elif any(t.detail.get("review") for t in here):
            counts["reviewedDifferences"] += 1
        elif spin_off and abs(provider - 1) <= TOLERANCE:
            counts["spinOffsNotAdjustedByProvider"] += 1
        elif spin_off:                    # checked by the holder's return (SPIN_OFF_RETURN)
            counts["spinOffsValuedDifferently"] += 1
        else:
            counts["differences"] += 1
            findings.append(Finding("ADJUSTMENT_DIFFERS", symbol, after.day,
                                    f"{','.join(sorted({t.action.type for t in here})) or 'none'}"))
    return counts


# --- check and import -----------------------------------------------------------------------

def first_periodic_filings(cursor) -> dict[str, datetime]:
    """Earliest accepted filing of every CIK in the latest SEC history collection (V036)."""
    cursor.execute("""
        SELECT cik, min(accepted_at) FROM research.sec_filings
        WHERE collection_id = (SELECT collection_id FROM research.sec_collections
                               ORDER BY imported_at DESC LIMIT 1)
        GROUP BY cik""")
    return dict(cursor.fetchall())


def reconstruction_artifacts(cursor) -> dict[str, set[str]]:
    cursor.execute("SELECT reconstruction_id, artifacts FROM research.membership_reconstructions")
    return {str(row[0]): set(row[1].values()) for row in cursor.fetchall()}


def source_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def sessions_complete(sessions: list[date], start: date, through: date) -> bool:
    return bool(sessions) and sessions[0] <= start + timedelta(days=7) \
        and sessions[-1] >= through - timedelta(days=7)


class Loader:
    """Ticker bundles read on demand, the recent ones kept."""

    def __init__(self, directory: Path, manifest: dict):
        self.directory, self.manifest = directory, manifest
        self.read = functools.lru_cache(maxsize=48)(self._read)

    def _read(self, symbol: str) -> Ticker:
        name = self.manifest["bars"].get(symbol)
        if name is None:
            return Ticker(symbol, [], 0, {}, {}, "")
        return read_ticker(self.directory / name)

    def __call__(self, symbol: str) -> Ticker:
        return self.read(symbol)


def prepare(connection, directory: Path, renames_file: Path, reviews_path: Path = REVIEWS,
            membership_reviews: Path = MEMBERSHIP_REVIEWS):
    """Inputs of a check: manifest, periods, lines, reviews, SEC filings, evidence problems."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    reviews = load_price_reviews(reviews_path)
    with connection.cursor() as cursor:
        periods = membership_periods(cursor)
        artifacts = reconstruction_artifacts(cursor)
        filings = first_periodic_filings(cursor)
    start, through = (date.fromisoformat(manifest[k]) for k in ("start", "through"))
    plans = plan(periods, Renames(all_renames(renames_file, reviews, membership_reviews)),
                 reviews.cuts, start, through)
    problems = []
    renames_sha = file_sha256(renames_file)
    reconstructions = sorted({p.reconstruction for p in periods})
    if any(renames_sha not in artifacts[r] for r in reconstructions):
        problems.append("RENAMES_NOT_IN_RECONSTRUCTION: the symbol changes file is not the one "
                        "the membership reconstructions recorded")
    missing = [s for s in plan_symbols(plans) if s not in manifest["bars"]]
    covered = {s for batch in manifest["actionBatches"].values() for s in batch}
    if missing:
        problems.append(f"MISSING_TICKERS: {len(missing)}, e.g. {missing[:5]}")
    if uncovered := [s for s in plan_symbols(plans) if s not in covered]:
        problems.append(f"MISSING_ACTIONS: {len(uncovered)}, e.g. {uncovered[:5]}")
    if manifest["failures"]:
        problems.append(f"FETCH_FAILURES: {sorted(manifest['failures'])[:5]}")
    for name, digest in sorted(manifest["files"].items()):
        if not (directory / name).exists() or file_sha256(directory / name) != digest:
            problems.append(f"CHECKSUM_MISMATCH: {name}")
    evidence = {"method": METHOD, "manifestFiles": manifest["files"], "start": manifest["start"],
                "through": manifest["through"], "renamesSha256": renames_sha,
                "membershipReviewsSha256": file_sha256(membership_reviews),
                "priceReviewsSha256": file_sha256(reviews_path) if reviews_path.exists()
                else None, "reconstructions": reconstructions, "sourceSha256": source_sha256(),
                "parameters": {"lookbackDays": LOOKBACK.days, "forwardDays": FORWARD.days,
                               "gapTolerance": GAP_TOLERANCE, "tolerance": TOLERANCE,
                               "spinOffReturn": round(math.exp(SPIN_OFF_RETURN), 2)}}
    return manifest, periods, plans, reviews, filings, problems, evidence


def built_lines(directory: Path, manifest: dict, plans: list[Plan], reviews: Reviews,
                filings: dict[str, datetime], progress=lambda text: None):
    """The lines, then each line built; the line count comes first."""
    sessions, _ = read_calendar(directory)
    actions = with_added(read_actions(directory, manifest["actionBatches"]), reviews)
    loader = Loader(directory, manifest)
    lines = merge_lines(plans, loader, sessions)
    yield len(lines)
    for number, line in enumerate(lines, start=1):
        if number % 100 == 0:
            progress(f"{number}/{len(lines)} lines")
        yield build_line(line, loader, actions, sessions, reviews, filings)


def line_exit(built: Built, through: date) -> dict | None:
    """A line whose security stopped trading inside the dates it is wanted for, with the
    terminal actions that value its exit. Alpaca lists few mergers before 2019: the exits without
    one are for the forward returns to value from another source."""
    if not built.bars:
        return None
    last = built.bars[-1][1].day
    if last >= min(built.line.wanted_to, through) - LATE_HISTORY:
        return None
    return {"symbol": built.bars[-1][0], "lastSession": last.isoformat(),
            "terminal": sorted({t.action.type for t in built.actions
                                if t.treatment == "TERMINAL"})}


def check(connection, directory: Path, renames_file: Path, reviews_path: Path = REVIEWS,
          progress=lambda text: None, membership_reviews: Path = MEMBERSHIP_REVIEWS) -> dict:
    """What an import would write, and the problems that stop it. Nothing is written."""
    manifest, periods, plans, reviews, filings, problems, evidence = prepare(
        connection, directory, renames_file, reviews_path, membership_reviews)
    if problems:
        return {"evidenceSha256": None, "counts": {}, "problems": problems}
    sessions, _ = read_calendar(directory)
    start, through = (date.fromisoformat(manifest[k]) for k in ("start", "through"))
    if not sessions_complete(sessions, start, through):
        return {"evidenceSha256": None, "counts": {}, "problems": ["INCOMPLETE_CALENDAR"]}
    counts: Counter = Counter()
    flags: Counter = Counter()
    notes: Counter = Counter()
    treatments: Counter = Counter()
    comparison: Counter = Counter(dict.fromkeys(
        ("steps", "differences", "reviewedDifferences", "providerCountsDuplicates",
         "spinOffsNotAdjustedByProvider", "spinOffsValuedDifferently",
         "withoutProviderAdjustment"), 0))
    unexplained, used, flagged_lines, exits = [], set(), [], []
    lines = built_lines(directory, manifest, plans, reviews, filings, progress)
    next(lines)
    for number, built in enumerate(lines, start=1):
        counts["lines"] += 1
        counts["linePeriods"] += len(built.line.periods)
        counts["bars"] += len(built.bars)
        counts["actions"] += len(built.actions)
        counts["multiIssuerLines"] += len(built.line.ciks) > 1
        counts["multiTickerLines"] += len({s.symbol for s in built.line.segments}) > 1
        for treated in built.actions:
            treatments[f"{treated.action.type}:{treated.treatment}"] += 1
        comparison.update(built.comparison)
        used |= built.used_reviews
        for note in built.line.notes:
            notes[note.split(":")[0]] += 1
        if exit_ := line_exit(built, through):
            exits.append(exit_)
        for finding in built.findings:
            flags[finding.flag] += 1
        pending = [f for f in built.findings if f.key not in reviews.flags]
        if built.findings:
            flagged_lines.append({
                "line": number, "symbols": [s.symbol for s in built.line.segments],
                "ciks": built.line.ciks,
                "findings": [{"flag": f.flag, "symbol": f.symbol, "date": f.day.isoformat(),
                              "detail": f.detail, "reviewed": f.key in reviews.flags}
                             for f in built.findings]})
        unexplained += pending
    stale = stale_reviews(reviews, used)
    if stale:
        problems.append(f"STALE_REVIEWS: {stale[:5]}")
    if unexplained:
        problems.append(f"UNEXPLAINED_FINDINGS: {len(unexplained)} "
                        f"({dict(Counter(f.flag for f in unexplained))})")
    evidence_sha = canonical_json.sha256(canonical_json.write(evidence))
    retrieved_from, retrieved_to = manifest_retrieval(directory, manifest)
    return {"evidenceSha256": evidence_sha, "evidence": evidence,
            "retrievedFrom": retrieved_from, "retrievedTo": retrieved_to,
            "counts": {**dict(counts), "periods": len(periods), "sessions": len(sessions),
                       "tickers": len(manifest["bars"])},
            "flags": dict(flags.most_common()), "notes": dict(notes.most_common()),
            "treatments": dict(sorted(treatments.items())),
            "providerComparison": dict(comparison), "exits": {
                "inWindow": len(exits),
                "withoutTerminalAction": [e for e in exits if not e["terminal"]]},
            "flaggedLines": flagged_lines, "problems": problems}


def manifest_retrieval(directory: Path, manifest: dict) -> tuple[str, str]:
    """First and last retrieval time of the bundles (from the files, read without bodies)."""
    stamps = []
    for name in manifest["files"]:
        with gzip.open(directory / name, "rt", encoding="utf-8") as handle:
            bundle = json.load(handle)
        stamps += [d["retrievedAt"] for d in bundle["documents"]]
    return min(stamps), max(stamps)


def stale_reviews(reviews: Reviews, used: set) -> list:
    keys = ([("action",) + k for k in reviews.actions]
            + [("issuer",) + k for k in reviews.continuations]
            + [("flag",) + k for k in reviews.flags])
    return [k for k in keys if k not in used]


def store(connection, directory: Path, renames_file: Path, result: dict,
          reviews_path: Path = REVIEWS, progress=lambda text: None,
          membership_reviews: Path = MEMBERSHIP_REVIEWS) -> dict:
    """Write one collection in one transaction; the same evidence imported again is a no-op."""
    manifest, _, plans, reviews, filings, _, _ = prepare(connection, directory, renames_file,
                                                          reviews_path, membership_reviews)
    connection.commit()
    _, calendar = read_calendar(directory)
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SET LOCAL enable_seqscan = off")   # see sec_history.store
        cursor.execute("SELECT collection_id FROM research.price_collections "
                       "WHERE evidence_sha256 = %s", (result["evidenceSha256"],))
        if (existing := cursor.fetchone()) is not None:
            return {"collectionId": str(existing[0]), "imported": False}
        counts = result["counts"]
        summary = {k: result[k] for k in ("flags", "notes", "treatments", "providerComparison",
                                          "exits")}
        cursor.execute("""
            INSERT INTO research.price_collections (method, reconstruction_ids, history_from,
                history_through, retrieved_from, retrieved_to, feed, manifest, evidence_sha256,
                validation, session_count, line_count, period_count, bar_count, action_count)
            VALUES (%s, %s::uuid[], %s, %s, %s, %s, 'sip', %s::jsonb, %s, %s::jsonb, %s, %s, %s,
                    %s, %s)
            RETURNING collection_id""",
                       (METHOD, result["evidence"]["reconstructions"], manifest["start"],
                        manifest["through"], result["retrievedFrom"], result["retrievedTo"],
                        json.dumps(result["evidence"]), result["evidenceSha256"],
                        json.dumps(summary), counts["sessions"], counts["lines"],
                        counts["linePeriods"], counts["bars"], counts["actions"]))
        collection = cursor.fetchone()[0]
        with cursor.copy("COPY research.price_sessions (collection_id, session_date, opens_at, "
                         "closes_at) FROM STDIN") as copy:
            for day, (opens, closes) in sorted(calendar.items()):
                copy.write_row((collection, day, opens, closes))
        lines = built_lines(directory, manifest, plans, reviews, filings, progress)
        total = next(lines)
        for number, built in enumerate(lines, start=1):
            line = built.line
            cursor.execute("""
                INSERT INTO research.price_lines (collection_id, line_id, ciks, segments,
                    first_session, last_session, bar_count, reviewed_flags, notes)
                VALUES (%s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s)""",
                           (collection, number, line.ciks,
                            json.dumps([{"symbol": s.symbol, "from": s.start.isoformat(),
                                         "to": s.end.isoformat()} for s in line.segments]),
                            built.bars[0][1].day if built.bars else None,
                            built.bars[-1][1].day if built.bars else None, len(built.bars),
                            sorted({f.flag for f in built.findings}), line.notes))
            with cursor.copy("COPY research.price_line_periods (collection_id, line_id, "
                             "reconstruction_id, source_symbol, period_from, serves_from, "
                             "serves_to) FROM STDIN") as copy:
                for period in line.periods:
                    copy.write_row((collection, number, period.reconstruction, period.symbol,
                                    period.start, period.begins, period.stops))
            with cursor.copy("COPY research.price_bars (collection_id, line_id, session_date, "
                             "symbol, open, high, low, close, volume, vwap, trade_count, "
                             "adjustment_factor, available_at) FROM STDIN") as copy:
                for (symbol, bar), factor in zip(built.bars, built.factors, strict=True):
                    copy.write_row((collection, number, bar.day, symbol, bar.open, bar.high,
                                    bar.low, bar.close, bar.volume, bar.vwap, bar.trades,
                                    factor, calendar[bar.day][1] + AVAILABLE_AFTER_CLOSE))
            with cursor.copy("COPY research.price_actions (collection_id, line_id, "
                             "action_id, action_type, symbol, action_date, treatment, "
                             "price_factor, detail, content) FROM STDIN") as copy:
                for treated in built.actions:
                    action = treated.action
                    copy.write_row((collection, number, action.id, action.type, action.subject,
                                    action.day, treated.treatment, treated.factor,
                                    json.dumps(treated.detail), json.dumps(action.content)))
            if number % 100 == 0:
                progress(f"{number}/{total} lines written")
    return {"collectionId": str(collection), "imported": True,
            **{k: counts[k] for k in ("lines", "bars", "actions", "sessions")}}


# --- command line ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    retrieve = commands.add_parser("fetch", help="download the prices of the member lines")
    retrieve.add_argument("--output", type=Path, required=True)
    retrieve.add_argument("--renames", type=Path, required=True,
                          help="the Alpaca symbol changes of the membership reconstruction")
    retrieve.add_argument("--start", type=date.fromisoformat, default=HISTORY_START)
    retrieve.add_argument("--through", type=date.fromisoformat,
                          help="last session (default: yesterday in New York)")
    retrieve.add_argument("--workers", type=int, default=3,
                          help="parallel downloads; request starts stay 0.31 s apart")
    for name in ("check", "import"):
        command = commands.add_parser(name, help=f"{name} a downloaded collection")
        command.add_argument("--bundles", type=Path, required=True)
        command.add_argument("--renames", type=Path, required=True)
        command.add_argument("--report", type=Path, help="write the full check report here")
    args = parser.parse_args(argv)
    progress = lambda text: print(text, file=sys.stderr, flush=True)  # noqa: E731
    env = read_env()
    if args.command == "fetch":
        through = args.through or datetime.now(NEW_YORK).date() - timedelta(days=1)
        if (args.output / "manifest.json").exists():   # a resumed download keeps its window
            earlier = json.loads((args.output / "manifest.json").read_text(encoding="utf-8"))
            if earlier["start"] != args.start.isoformat():
                raise SystemExit(f"{args.output} was downloaded from {earlier['start']}")
            through = date.fromisoformat(earlier["through"])
        reviews = load_price_reviews()
        with psycopg.connect(dsn(env)) as connection:
            connection.read_only = True
            with connection.cursor() as cursor:
                periods = membership_periods(cursor)
        plans = plan(periods, Renames(all_renames(args.renames, reviews)), reviews.cuts,
                     args.start, through)
        manifest = fetch(Alpaca(env), plan_symbols(plans), args.output, args.start, through,
                         reviews, progress, args.workers)
        print(json.dumps({"plans": len(plans), "tickers": len(manifest["bars"]),
                          "actionBatches": len(manifest["actionBatches"]),
                          "failures": manifest["failures"]}, indent=2))
        return 0 if not manifest["failures"] else 1
    with psycopg.connect(dsn(env)) as connection:
        connection.read_only = args.command == "check"
        result = check(connection, args.bundles, args.renames, progress=progress)
        if args.report:
            args.report.write_text(json.dumps(result, indent=2, default=str) + "\n",
                                   encoding="utf-8")
        summary = {k: result.get(k) for k in ("evidenceSha256", "counts", "flags", "notes",
                                              "treatments", "providerComparison", "problems")}
        if args.command == "check" or result["problems"]:
            print(json.dumps(summary, indent=2, default=str))
            return 1 if result["problems"] else 0
        connection.commit()
        try:
            print(json.dumps(store(connection, args.bundles, args.renames, result,
                                   progress=progress), indent=2))
        except psycopg.errors.UndefinedTable as error:
            raise SystemExit("research.price_collections is missing: apply V037 first") \
                from error
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
