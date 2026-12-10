"""Alpaca daily bars checked against the reconstructed index membership (P4).

``membership_history`` produces membership intervals per ticker of the day. Each interval must
be visible in the market data under that very ticker: bars from its first session (a member
trades when it joins) to its last (an acquired member trades until it leaves), without long gaps
and without price jumps that betray two securities joined under one ticker (Alpaca's literal
history does that for reused tickers: SN = Sanchez Energy + SharkNinja).

The bars are Alpaca SIP daily closes for the literal ticker (``asof=-``: no mapping of later
symbol changes), split-adjusted so that splits are not jumps. After a delisting Alpaca keeps
emitting bars with the last close and no volume (SNDK, ADT in 2016): only bars with trades count
as trading. The session calendar is the bar dates of SPY. Findings are reported, never
repaired; a missing symbol change (Booking traded as PCLN until 2018-02-27) shows as a late start
of the current ticker's interval.

``verify-changes`` re-checks the reviewed symbol changes of ``membership_history`` against raw
literal bars: the old ticker's last trade just before the effective day, the new ticker's first
trade on it, and the price across the change.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.membership_bars fetch --intervals DIR --output FILE --end DATE
    python -m quant_research.membership_bars check --intervals DIR --bars FILE --output FILE
    python -m quant_research.membership_bars verify-changes --output FILE
"""

from __future__ import annotations

import argparse
import csv
import gzip
import json
import sys
import time
import urllib.error
import urllib.parse
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

CALENDAR_SYMBOL = "SPY"
REVIEWS = (Path(__file__).resolve().parents[3] / "infrastructure" / "reference-data"
           / "membership-history-reviews.json")
INTERVAL_FILES = ("sp500-intervals.csv", "nasdaq100-intervals.csv")
HISTORY_START = date(2016, 1, 1)
MARGIN = timedelta(days=30)          # bars fetched around every interval
EDGE_TOLERANCE = 3                   # sessions without bars at an interval's start or end
GAP_TOLERANCE = 5                    # longest run of sessions without bars inside an interval
JUMP = 3.0                           # split-adjusted close ratio between consecutive bars
ACQUISITION = ("acqui", "merge", "bought", "taken private", "purchased")


# --- intervals ------------------------------------------------------------------------------

def read_intervals(directory: Path) -> list[dict]:
    rows = []
    for name in INTERVAL_FILES:
        with (directory / name).open(encoding="utf-8", newline="") as handle:
            rows += list(csv.DictReader(handle))
    return rows


def symbol_ranges(intervals: list[dict], end: date) -> dict[str, tuple[date, date]]:
    """Per ticker, the dates to fetch: every interval of it, with a margin on both sides."""
    ranges: dict[str, tuple[date, date]] = {}
    for row in intervals:
        begins = max(HISTORY_START, date.fromisoformat(row["from"]) - MARGIN)
        ends = min(end, date.fromisoformat(row["to"]) + MARGIN) if row["to"] else end
        known = ranges.get(row["symbol"])
        ranges[row["symbol"]] = (min(begins, known[0]), max(ends, known[1])) if known \
            else (begins, ends)
    return ranges


# --- retrieval ------------------------------------------------------------------------------

def fetch_bars(sources, ranges: dict[str, tuple[date, date]], pause: float = 0.32,
               retries: int = 5, sleep=time.sleep) -> dict:
    """Literal split-adjusted SIP daily bars of every ticker (date, close, volume, trades), with
    a checksum per response.

    ``sources`` is a ``publication.identity.Sources`` (keys in headers only). Requests are
    spaced by ``pause`` seconds (Alpaca allows 200 a minute) and retried on 429 and 5xx.
    """
    from .publication.identity import NEW_YORK, instant
    bars: dict[str, list[list]] = {}
    responses = []
    for symbol, (begins, ends) in sorted(ranges.items()):
        params = {"timeframe": "1Day", "start": instant(begins), "end": instant(ends, last=True),
                  "adjustment": "split", "feed": "sip", "asof": "-", "sort": "asc",
                  "limit": "10000"}
        series, token = [], None
        while True:
            url = (f"{sources.base}/v2/stocks/{urllib.parse.quote(symbol)}/bars?"
                   + urllib.parse.urlencode({**params, **({"page_token": token} if token
                                                          else {})}))
            body = request(sources, url, retries, sleep)
            sleep(pause)
            responses.append({"symbol": symbol, "page": token,
                              "sha256": sources.retrieved[url]})
            for bar in body.get("bars") or []:
                moment = datetime.fromisoformat(bar["t"].replace("Z", "+00:00"))
                series.append([moment.astimezone(NEW_YORK).date().isoformat(), bar["c"],
                               bar.get("v", 0), bar.get("n", 0)])
            token = body.get("next_page_token")
            if not token:
                break
        bars[symbol] = series
    return {"retrievedAt": datetime.now(UTC).replace(microsecond=0).isoformat(),
            "source": "Alpaca /v2/stocks/{symbol}/bars", "feed": "sip",
            "adjustment": "split", "asof": "-", "calendarSymbol": CALENDAR_SYMBOL,
            "ranges": {s: [a.isoformat(), b.isoformat()] for s, (a, b) in ranges.items()},
            "responses": responses, "bars": bars}


def missing_ranges(ranges: dict[str, tuple[date, date]],
                   document: dict) -> dict[str, tuple[date, date]]:
    """Tickers whose wanted dates an earlier download does not cover (fetched whole again)."""
    covered = {s: (date.fromisoformat(a), date.fromisoformat(b))
               for s, (a, b) in document.get("ranges", {}).items()}
    return {s: r for s, r in ranges.items()
            if s not in covered or r[0] < covered[s][0] or r[1] > covered[s][1]}


def merge(document: dict, update: dict) -> dict:
    """An earlier download with some tickers fetched again; responses keep both histories."""
    return {**update, "retrievedAt": document["retrievedAt"], "updatedAt": update["retrievedAt"],
            "ranges": {**document["ranges"], **update["ranges"]},
            "responses": document["responses"] + update["responses"],
            "bars": {**document["bars"], **update["bars"]}}


def request(sources, url: str, retries: int, sleep) -> dict:
    for attempt in range(retries + 1):
        try:
            return sources.get(url, sources.alpaca)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == retries:
                raise
            sleep(min(60, 2 ** attempt * 3))
    raise AssertionError("unreachable")


def write_bars(document: dict, path: Path) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(document, handle)


def read_document(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def load_bars(path: Path) -> tuple[list[date], dict[str, dict[date, float]]]:
    """The session calendar (SPY bar dates) and the closes of every ticker on the sessions it
    traded (bars without trades are the provider's placeholders after a delisting)."""
    document = read_document(path)
    bars = {symbol: {date.fromisoformat(bar[0]): bar[1] for bar in series
                     if len(bar) < 4 or bar[3] > 0}
            for symbol, series in document["bars"].items()}
    calendar = sorted(bars[document["calendarSymbol"]])
    return calendar, bars


# --- checks ---------------------------------------------------------------------------------

def check_interval(row: dict, calendar: list[date], closes: dict[date, float],
                   end: date) -> dict | None:
    """Coverage of one membership interval by its ticker's bars, or None without sessions."""
    begins = date.fromisoformat(row["from"])
    stops = date.fromisoformat(row["to"]) if row["to"] else end + timedelta(days=1)
    sessions = [d for d in calendar if begins <= d < stops]
    if not sessions:
        return None
    present = [d for d in sessions if d in closes]
    finding = {"index": row["index"], "symbol": row["symbol"], "from": row["from"],
               "to": row["to"], "name": row.get("name", ""), "sessions": len(sessions),
               "withBars": len(present), "removalReason": row.get("removalReason", "")}
    if not present:
        return finding | {"flags": ["NO_BARS"], "notes": []}
    first, last = sessions.index(present[0]), sessions.index(present[-1])
    longest = run = 0
    for day in sessions[first:last + 1]:
        run = 0 if day in closes else run + 1
        longest = max(longest, run)
    jumps = []
    for previous, day in zip(present, present[1:], strict=False):
        ratio = closes[day] / closes[previous] if closes[previous] else float("inf")
        if ratio > JUMP or ratio < 1 / JUMP:
            jumps.append({"date": day.isoformat(), "from": closes[previous],
                          "to": closes[day]})
    following = [d for d in calendar if d >= stops][:GAP_TOLERANCE + 1]
    after = [d for d in following if d in closes]             # the sessions right after it
    finding |= {"firstBar": present[0].isoformat(), "lastBar": present[-1].isoformat(),
                "missingAtStart": first, "missingAtEnd": len(sessions) - 1 - last,
                "longestGap": longest, "jumps": jumps,
                "tradedAfterRemoval": len(after) if row["to"] else None}
    acquired = any(word in row.get("removalReason", "").lower() for word in ACQUISITION)
    flags, notes = [], []
    if first > EDGE_TOLERANCE:
        flags.append("LATE_START")
    if len(sessions) - 1 - last > EDGE_TOLERANCE:
        # An acquired member delisted at the deal's close and replaced a few sessions later.
        held = acquired and row["to"] and not after
        (notes if held else flags).append("HELD_AFTER_DELISTING" if held else "EARLY_END")
    if longest > GAP_TOLERANCE:
        flags.append("GAP")
    if jumps:
        flags.append("JUMP")
    if row["to"] and len(after) > GAP_TOLERANCE and acquired:
        # Removed before the deal closed, or the reason cell describes the other company's deal.
        notes.append("ACQUIRED_STILL_TRADING")
    return finding | {"flags": flags, "notes": notes}


def check(intervals: list[dict], calendar: list[date], bars: dict[str, dict[date, float]],
          end: date, reviews: list[dict] = ()) -> dict:
    """Every interval checked; a flag is explained only by a review of that very finding
    (index, ticker, interval start, flag). A review matching no flag is refused as stale."""
    findings = [f for row in intervals
                if (f := check_interval(row, calendar, bars.get(row["symbol"], {}), end))]
    reviewed = {(r["index"], r["symbol"], r["from"], r["flag"]): r for r in reviews}
    used = set()
    for finding in findings:
        finding["reviewed"] = []
        for flag in finding["flags"]:
            key = (finding["index"], finding["symbol"], finding["from"], flag)
            if key in reviewed:
                finding["reviewed"].append(flag)
                used.add(key)
    if set(reviewed) - used:
        raise ValueError(f"Bar reviews matching no flag: {sorted(set(reviewed) - used)}")
    flagged = [f for f in findings if f["flags"]]
    unexplained = [f for f in flagged if set(f["flags"]) - set(f["reviewed"])]
    counts = Counter(flag for f in flagged for flag in f["flags"])
    return {"end": end.isoformat(), "calendarSessions": len(calendar),
            "calendarFrom": calendar[0].isoformat(), "calendarTo": calendar[-1].isoformat(),
            "intervals": len(findings), "intervalsWithoutFlags": len(findings) - len(flagged),
            "flags": dict(counts.most_common()),
            "reviewedFlags": sum(len(f["reviewed"]) for f in flagged),
            "unexplainedIntervals": len(unexplained),
            "notes": dict(Counter(n for f in findings for n in f["notes"]).most_common()),
            "byIndex": {index: dict(Counter(flag for f in flagged if f["index"] == index
                                            for flag in f["flags"]))
                        for index in sorted({f["index"] for f in findings})},
            "flagged": flagged,
            "noted": [f for f in findings if f["notes"] and not f["flags"]]}


# --- reviewed symbol changes -----------------------------------------------------------------

def traded_bars(sources, symbol: str, begins: date, ends: date) -> tuple[list[dict], str]:
    """Raw literal daily bars with trades (open and close), and the response checksum."""
    from .publication.identity import NEW_YORK, instant
    query = {"timeframe": "1Day", "start": instant(begins), "end": instant(ends, last=True),
             "adjustment": "raw", "feed": "sip", "asof": "-", "sort": "asc", "limit": "1000"}
    url = (f"{sources.base}/v2/stocks/{urllib.parse.quote(symbol)}/bars?"
           + urllib.parse.urlencode(query))
    body = request(sources, url, 5, time.sleep)
    rows = [{"date": datetime.fromisoformat(b["t"].replace("Z", "+00:00"))
             .astimezone(NEW_YORK).date().isoformat(), "open": b["o"], "close": b["c"]}
            for b in body.get("bars") or [] if b.get("n", 0) > 0]
    return rows, sources.retrieved[url]


def verify_change(effective: date, old_bars: list[dict], new_bars: list[dict]) -> dict:
    """Whether the bars show one security changing ticker on ``effective``.

    NEW_STARTS_OTHER_DAY: the new ticker's first trade is not on the effective day.
    OLD_STOPS_EARLY: the old ticker's last trade is more than five days before it.
    NEW_TRADED_BEFORE: the new ticker already traded (another security, or a wrong date).
    PRICE_BREAK: the first open differs from the last close by more than 20% (a spin-off
    the same day explains it). The old ticker trading again afterwards is noted, not flagged:
    a spin-off can take it over (DLPH, FOXA).
    """
    day = effective.isoformat()
    before = [b for b in old_bars if b["date"] < day]
    first = next((b for b in new_bars if b["date"] >= day), None)
    last = before[-1] if before else None
    flags = []
    if first is None or first["date"] != day:
        flags.append("NEW_STARTS_OTHER_DAY")
    if last is None or (effective - date.fromisoformat(last["date"])).days > 5:
        flags.append("OLD_STOPS_EARLY")
    if any(b["date"] < day for b in new_bars):
        flags.append("NEW_TRADED_BEFORE")
    ratio = round(first["open"] / last["close"], 4) if first and last else None
    if ratio is not None and not 0.8 <= ratio <= 1.25:
        flags.append("PRICE_BREAK")
    return {"oldLastTrade": last, "newFirstTrade": first, "firstOpenOverLastClose": ratio,
            "oldTradesFromEffective": sum(1 for b in old_bars if b["date"] >= day),
            "flags": flags}


def verify_changes(sources, changes: list[dict], window: int = 12) -> list[dict]:
    results = []
    for change in changes:
        effective = date.fromisoformat(change["effective"])
        span = (effective - timedelta(days=window), effective + timedelta(days=window))
        old_bars, old_sha = traded_bars(sources, change["old"], *span)
        new_bars, new_sha = traded_bars(sources, change["new"], *span)
        time.sleep(0.32)
        results.append({"effective": change["effective"], "old": change["old"],
                        "new": change["new"], **verify_change(effective, old_bars, new_bars),
                        "sha256": {change["old"]: old_sha, change["new"]: new_sha}})
    return results


def load_bar_reviews(path: Path) -> list[dict]:
    from .membership_history import reviewed_entries
    return reviewed_entries(path, "barReviews")


# --- command line ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    retrieve = commands.add_parser("fetch")
    retrieve.add_argument("--intervals", type=Path, required=True)
    retrieve.add_argument("--output", type=Path, required=True)
    retrieve.add_argument("--end", type=date.fromisoformat, required=True)
    retrieve.add_argument("--update", action="store_true",
                          help="keep an existing --output and fetch only what it lacks")
    checked = commands.add_parser("check")
    checked.add_argument("--intervals", type=Path, required=True)
    checked.add_argument("--bars", type=Path, required=True)
    checked.add_argument("--output", type=Path, required=True)
    checked.add_argument("--reviews", type=Path, default=REVIEWS)
    verified = commands.add_parser("verify-changes")
    verified.add_argument("--output", type=Path, required=True)
    verified.add_argument("--reviews", type=Path, default=REVIEWS)
    args = parser.parse_args()
    if args.command == "verify-changes":
        from .membership_history import reviewed_entries
        from .publication.identity import Sources
        from .publication.monthly import read_env
        results = verify_changes(Sources(read_env()),
                                 reviewed_entries(args.reviews, "symbolChanges"))
        args.output.write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
        for r in results:
            print(r["effective"], r["old"], "->", r["new"], r["firstOpenOverLastClose"],
                  r["flags"] or "ok")
        return
    intervals = read_intervals(args.intervals)
    if args.command == "fetch":
        from .publication.identity import Sources
        from .publication.monthly import read_env
        ranges = symbol_ranges(intervals, args.end)
        ranges[CALENDAR_SYMBOL] = (HISTORY_START, args.end)
        if args.update and args.output.exists():
            earlier = read_document(args.output)
            wanted = missing_ranges(ranges, earlier)
            print(f"fetching {len(wanted)} tickers: {sorted(wanted)}")
            document = merge(earlier, fetch_bars(Sources(read_env()), wanted))
        else:
            document = fetch_bars(Sources(read_env()), ranges)
        write_bars(document, args.output)
        print(f"{len(document['bars'])} tickers, {len(document['responses'])} responses, "
              f"{sum(len(s) for s in document['bars'].values())} bars")
        return
    calendar, bars = load_bars(args.bars)
    report = check(intervals, calendar, bars, calendar[-1], load_bar_reviews(args.reviews))
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k not in ("flagged", "noted")},
                     indent=2))


if __name__ == "__main__":
    main()
