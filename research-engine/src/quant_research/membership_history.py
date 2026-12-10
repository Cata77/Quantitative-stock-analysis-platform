"""Historical S&P 500 and Nasdaq-100 membership reconstructed from Wikipedia (P4).

User decision (2026-12-10): the historical membership comes from Wikipedia (CC BY-SA 4.0) and is
used only with a passed quantitative validation. The pages are retrieved at pinned revisions,
kept with their SHA-256, and parsed into dated changes (effective date, added, removed, reason)
and the current constituents (with the CIK for the S&P 500 and the ISIN for the Nasdaq-100).

Reconstruction walks back from the current list: a change effective on day ``d`` means the
added ticker is a member from ``d`` and the removed ticker until ``d`` (exclusive). Wikipedia
does not record ticker changes (FB -> META) in these tables, so the provider's dated symbol
changes (Alpaca name changes) are undone as well. Every inconsistency is kept, never repaired:
an added ticker that is not a member, a removed ticker that still is, rows without a date.

Nothing here touches the database or decides that the data is good enough: ``validate`` reports
the member counts at every month end, the comparison with the dated snapshots imported locally
and the anomalies, for review.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.membership_history fetch --output DIR [--revisions MANIFEST]
    python -m quant_research.membership_history build --input DIR --output DIR [--renames FILE]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
API = "https://en.wikipedia.org/w/api.php"
USER_AGENT = "QuantPlatform/0.1 (personal research; historical index membership)"
LICENSE = "CC BY-SA 4.0"
PAGES = {
    "sp500_changes": "Historical components of the S&P 500",
    "sp500_current": "List of S&P 500 companies",
    "nasdaq100_changes": "Historical components of the Nasdaq-100",
    "nasdaq100_current": "List of NASDAQ-100 companies",
}
# (file prefix, expected securities, expected companies): several share classes of one company
# (GOOG/GOOGL, Liberty tracking stocks) make more securities than companies.
INDICES = {"SP500": ("sp500", (500, 506), 500), "NASDAQ100": ("nasdaq100", (100, 110), 100)}
SNAPSHOTS = ROOT / "infrastructure" / "reference-data"
REVIEWS = SNAPSHOTS / "membership-history-reviews.json"
MIN_EVIDENCE = 20
HISTORY_START = date(2016, 1, 1)
SYMBOL_TEMPLATES = {"nysesymbol", "nasdaqsymbol", "bzx link", "nyse", "nasdaq", "ticker"}
DATE_FORMATS = ("%B %d, %Y", "%d %B %Y", "%Y-%m-%d", "%b %d, %Y", "%B %d %Y")


# --- retrieval ------------------------------------------------------------------------------

def fetch_page(title: str, revision: int | None = None, opener=urllib.request.urlopen) -> bytes:
    """MediaWiki API response with the wikitext of one revision (the latest when unpinned)."""
    query = {"action": "query", "prop": "revisions", "rvprop": "ids|timestamp|content",
             "rvslots": "main", "format": "json", "formatversion": "2"}
    query.update({"revids": str(revision)} if revision else {"titles": title})
    request = urllib.request.Request(f"{API}?{urllib.parse.urlencode(query)}",
                                     headers={"User-Agent": USER_AGENT})
    with opener(request, timeout=60) as response:
        return response.read()


def page_revision(raw: bytes) -> dict:
    page = json.loads(raw)["query"]["pages"][0]
    revision = page["revisions"][0]
    return {"title": page["title"], "revid": revision["revid"],
            "timestamp": revision["timestamp"], "text": revision["slots"]["main"]["content"]}


def fetch(output: Path, pinned: dict[str, int] | None = None) -> dict:
    """Retrieve the four pages into ``output`` with a manifest of revisions and checksums."""
    output.mkdir(parents=True, exist_ok=True)
    manifest = {"retrievedAt": None, "license": LICENSE, "userAgent": USER_AGENT, "pages": {}}
    for key, title in PAGES.items():
        raw = fetch_page(title, (pinned or {}).get(key))
        revision = page_revision(raw)
        name = f"{key}-{revision['revid']}.json"
        (output / name).write_bytes(raw)
        manifest["pages"][key] = {
            "title": revision["title"], "revid": revision["revid"],
            "timestamp": revision["timestamp"], "file": name,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "uri": f"https://en.wikipedia.org/w/index.php?oldid={revision['revid']}"}
    manifest["retrievedAt"] = datetime.now(UTC).replace(microsecond=0).isoformat()
    (output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                          encoding="utf-8")
    return manifest


def load_pages(directory: Path) -> tuple[dict, dict[str, dict]]:
    """The manifest and the revisions, after checking every file against its checksum."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    pages = {}
    for key, entry in manifest["pages"].items():
        raw = (directory / entry["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["sha256"]:
            raise ValueError(f"{entry['file']} does not match its manifest checksum")
        pages[key] = page_revision(raw)
    return manifest, pages


# --- wikitext tables ------------------------------------------------------------------------

REFS = re.compile(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>|<!--.*?-->", re.DOTALL | re.IGNORECASE)


def split_top(text: str, separator: str) -> list[str]:
    """Split on ``separator`` outside [[links]] and {{templates}}."""
    parts, depth, start, i = [], 0, 0, 0
    while i < len(text):
        pair = text[i:i + 2]
        if pair in ("[[", "{{"):
            depth, i = depth + 1, i + 2
            continue
        if pair in ("]]", "}}"):
            depth, i = max(0, depth - 1), i + 2
            continue
        if depth == 0 and text.startswith(separator, i):
            parts.append(text[start:i])
            i += len(separator)
            start = i
            continue
        i += 1
    parts.append(text[start:])
    return parts


def depth_change(line: str) -> int:
    return (line.count("[[") + line.count("{{")) - (line.count("]]") + line.count("}}"))


@dataclass
class Cell:
    text: str
    header: bool
    attributes: str = ""


def wikitables(text: str) -> dict[str, list[list[Cell]]]:
    """Top-level wikitables by their ``id`` attribute (or position), as rows of cells."""
    text = REFS.sub("", text)
    tables: dict[str, list[list[Cell]]] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        if not lines[i].lstrip().startswith("{|"):
            i += 1
            continue
        found = re.search(r'id\s*=\s*"([^"]+)"', lines[i])
        name = found.group(1) if found else f"table{len(tables)}"
        rows: list[list[Cell]] = []
        row: list[Cell] = []
        depth = 0
        i += 1
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            i += 1
            if depth > 0 and row:                       # inside a multi-line link/template
                row[-1].text += "\n" + line
                depth += depth_change(line)
                continue
            if stripped.startswith("|}"):
                break
            if stripped.startswith("|-"):
                if row:
                    rows.append(row)
                row = []
                continue
            if stripped.startswith("|+"):
                continue
            if stripped.startswith(("|", "!")):
                header = stripped.startswith("!")
                body = stripped[1:]
                if body.startswith(("|", "!")):         # "||" or "!!" opening a row
                    body = body[1:]
                for part in split_top(body, "!!" if header else "||"):
                    attributes, value = "", part
                    pieces = split_top(part, "|")
                    if len(pieces) > 1 and "=" in pieces[0] and "[[" not in pieces[0]:
                        attributes, value = pieces[0], "|".join(pieces[1:])
                    row.append(Cell(value, header, attributes.strip()))
                depth = max(0, depth_change(stripped))
            elif row:
                row[-1].text += "\n" + line
                depth = max(0, depth + depth_change(line))
        if row:
            rows.append(row)
        tables[name] = rows
    return tables


TEMPLATE = re.compile(r"\{\{([^{}]*)\}\}")
LINK = re.compile(r"\[\[([^\[\]|]*)(?:\|([^\[\]]*))?\]\]")


def clean(text: str, unknown: Counter | None = None) -> str:
    """Plain text of a cell: symbol templates keep their symbol, links their label."""
    def template(match: re.Match) -> str:
        parts = [p.strip() for p in match.group(1).split("|")]
        name = parts[0].lower()
        positional = [p for p in parts[1:] if "=" not in p]
        if name in SYMBOL_TEMPLATES or name in ("isin", "nowrap", "sort"):
            return positional[-1] if positional else ""
        if unknown is not None:
            unknown[name] += 1
        return ""
    previous = None
    while previous != text:                               # nested templates, inner first
        previous, text = text, TEMPLATE.sub(template, text)
    text = LINK.sub(lambda m: m.group(2) if m.group(2) is not None else m.group(1), text)
    text = re.sub(r"<[^>]+>", "", text).replace("&nbsp;", " ").replace("&amp;", "&")
    return re.sub(r"\s+", " ", text).strip()


def link_target(text: str) -> str | None:
    found = LINK.search(text)
    return found.group(1).strip() if found else None


def symbol(text: str) -> str:
    return clean(text).upper().replace(" ", "")


def plain(ticker: str) -> str:
    """Ticker without class punctuation, for comparisons (BRK.B, BRK-B, BRKB)."""
    return re.sub(r"[^A-Z0-9]", "", ticker.upper())


def parse_date(text: str) -> date | None:
    value = clean(text).rstrip(".")
    for pattern in DATE_FORMATS:
        try:
            return datetime.strptime(value, pattern).date()
        except ValueError:
            continue
    return None


# --- changes and current lists --------------------------------------------------------------

@dataclass(frozen=True)
class Change:
    index: str
    row: int                         # position in the source table (1 = first data row)
    effective: date | None
    date_text: str
    added: str
    added_name: str
    added_link: str | None
    removed: str
    removed_name: str
    removed_link: str | None
    reason: str


def parse_changes(index: str, rows: list[list[Cell]], unknown: Counter) -> list[Change]:
    changes = []
    data = [r for r in rows if r and not all(c.header for c in r)]
    for number, row in enumerate(data, start=1):
        if len(row) < 6:
            raise ValueError(f"{index} change row {number} has {len(row)} cells: "
                             f"{[c.text for c in row]}")
        cells = [c.text for c in row]
        changes.append(Change(
            index=index, row=number, effective=parse_date(cells[0]),
            date_text=clean(cells[0]), added=symbol(cells[1]),
            added_name=clean(cells[2], unknown), added_link=link_target(cells[2]),
            removed=symbol(cells[3]), removed_name=clean(cells[4], unknown),
            removed_link=link_target(cells[4]), reason=clean(cells[5], unknown)))
    return changes


@dataclass(frozen=True)
class Constituent:
    symbol: str
    name: str
    cik: str | None = None
    isin: str | None = None
    link: str | None = None


def parse_sp500_current(rows: list[list[Cell]]) -> list[Constituent]:
    header = [clean(c.text).lower() for c in rows[0]]
    position = {name: header.index(name) for name in ("symbol", "security", "cik")}
    members = []
    for row in rows[1:]:
        if not row or all(c.header for c in row):
            continue
        cells = [c.text for c in row]
        cik = clean(cells[position["cik"]])
        members.append(Constituent(symbol(cells[position["symbol"]]),
                                   clean(cells[position["security"]]),
                                   cik.zfill(10) if cik.isdigit() else None,
                                   link=link_target(cells[position["security"]])))
    return members


def parse_nasdaq100_current(rows: list[list[Cell]]) -> list[Constituent]:
    header = [clean(c.text).lower() for c in rows[0]]
    position = {name: header.index(name) for name in ("ticker", "company", "isin")}
    members = []
    for row in rows[1:]:
        if not row or all(c.header for c in row):
            continue
        cells = [c.text for c in row]
        isin = clean(cells[position["isin"]])
        members.append(Constituent(symbol(cells[position["ticker"]]),
                                   clean(cells[position["company"]]),
                                   isin=isin if re.fullmatch(r"[A-Z]{2}[A-Z0-9]{9}\d", isin)
                                   else None, link=link_target(cells[position["company"]])))
    return members


# --- reconstruction -------------------------------------------------------------------------

@dataclass(frozen=True)
class Rename:
    effective: date
    old: str
    new: str
    source: str = "ALPACA_NAME_CHANGE"
    old_cusip: str | None = None
    new_cusip: str | None = None


def when_issued(rename: Rename) -> bool:
    """A when-issued symbol becoming regular-way (HWM.WI -> HWM, VTRSV -> VTRS): the index member
    before that day traded under the parent's symbol, not under the when-issued one."""
    if rename.old in (rename.new + ".WI", rename.new + "WI"):
        return True
    return len(rename.old) == 5 and rename.old == rename.new + "V"   # Nasdaq fifth letter V


@dataclass
class Reconstruction:
    index: str
    anchor: date
    periods: list[tuple[date | None, date | None, frozenset[str]]]
    anomalies: list[dict] = field(default_factory=list)
    after_anchor: list[Change] = field(default_factory=list)
    undated: list[Change] = field(default_factory=list)
    renames_applied: list[Rename] = field(default_factory=list)

    def members(self, day: date) -> frozenset[str]:
        for begins, ends, members in self.periods:
            if (begins is None or begins <= day) and (ends is None or day < ends):
                return members
        raise ValueError(f"{day} is outside the reconstruction")


def reconstruct(index: str, anchor: date, current: Iterable[str], changes: list[Change],
                renames: Iterable[Rename] = (), start: date = HISTORY_START) -> Reconstruction:
    """Membership periods [from, to) from ``start`` to the anchor and after it.

    Changes effective after the anchor (announced, not yet reflected in the current list) and
    undated rows are not applied; both are reported.
    """
    result = Reconstruction(index, anchor, [])
    result.undated = [c for c in changes if c.effective is None]
    result.after_anchor = [c for c in changes if c.effective and c.effective > anchor]
    applied = [c for c in changes if c.effective and start < c.effective <= anchor]
    by_day: dict[date, list] = defaultdict(list)
    for change in applied:
        by_day[change.effective].append(change)
    for rename in renames:
        if start < rename.effective <= anchor:
            by_day[rename.effective].append(rename)
    members = set(current)
    upper: date | None = None
    for day in sorted(by_day, reverse=True):
        result.periods.append((day, upper, frozenset(members)))
        events = by_day[day]
        for change in (e for e in events if isinstance(e, Change)):
            if change.added:
                if change.added in members:
                    members.discard(change.added)
                else:
                    result.anomalies.append(anomaly("ADDED_NOT_MEMBER", change, change.added))
            if change.removed:
                if change.removed in members:
                    result.anomalies.append(anomaly("REMOVED_STILL_MEMBER", change,
                                                    change.removed))
                members.add(change.removed)
        # The day's symbol changes act together (UA -> UAA and UA.C -> UA on 2016-12-07):
        # each member takes the old symbol of the change that gave it its current one.
        undo = {}
        for rename in (e for e in events if isinstance(e, Rename)):
            ticker = next((m for m in members if plain(m) == plain(rename.new)), None)
            if ticker is not None:
                undo.setdefault(ticker, []).append(rename)
        for ticker, candidates in undo.items():
            if len(candidates) > 1:
                result.anomalies.append({"kind": "AMBIGUOUS_SYMBOL_CHANGE", "index": index,
                                         "effective": day.isoformat(), "ticker": ticker,
                                         "olds": sorted(r.old for r in candidates)})
                continue
            members.discard(ticker)
            result.renames_applied.append(candidates[0])
        members |= {candidates[0].old for candidates in undo.values() if len(candidates) == 1}
        upper = day
    result.periods.append((None, upper, frozenset(members)))
    result.periods.reverse()
    return result


def anomaly(kind: str, change: Change, ticker: str) -> dict:
    return {"kind": kind, "index": change.index, "row": change.row,
            "effective": change.effective.isoformat(), "ticker": ticker,
            "added": change.added, "removed": change.removed, "reason": change.reason}


def intervals(result: Reconstruction, changes: list[Change], start: date) -> list[dict]:
    """Membership intervals per ticker, with the change rows that open and close them.

    A row that adds a ticker which was a member the day before starts a new interval: the
    ticker passed to another security that day (FOXA on 2019-03-19, from 21st Century Fox,
    renamed TFCFA, to Fox Corporation; AVGO on 2016-02-01 on the Nasdaq-100)."""
    opened_by = {(c.added, c.effective): c for c in changes if c.added and c.effective}
    closed_by = {(c.removed, c.effective): c for c in changes if c.removed and c.effective}
    spans: dict[str, list[list]] = defaultdict(list)
    for begins, ends, members in result.periods:
        begins = max(begins or start, start)
        if ends is not None and ends <= start:
            continue
        for ticker in members:
            runs = spans[ticker]
            if runs and runs[-1][1] == begins and (ticker, begins) not in opened_by:
                runs[-1][1] = ends
            else:
                runs.append([begins, ends])
    rows = []
    for ticker, runs in sorted(spans.items()):
        for begins, ends in runs:
            added = opened_by.get((ticker, begins))
            removed = closed_by.get((ticker, ends)) if ends else None
            rows.append({
                "index": result.index, "symbol": ticker,
                "companyLink": (added and added.added_link) or (removed and
                                                                 removed.removed_link) or "",
                "from": begins.isoformat(), "to": ends.isoformat() if ends else "",
                "fromIsHistoryStart": begins == start and added is None,
                "addedRow": added.row if added else "", "removedRow": removed.row if removed
                else "", "name": (added and added.added_name) or (removed and
                                                                 removed.removed_name) or "",
                "removalReason": removed.reason if removed else ""})
    return rows


# --- validation -----------------------------------------------------------------------------

def month_ends(start: date, end: date) -> list[date]:
    days, year, month = [], start.year, start.month
    while True:
        following = date(year + month // 12, month % 12 + 1, 1)
        last = following - timedelta(days=1)
        if last > end:
            return days
        days.append(last)
        year, month = following.year, following.month


def snapshot_symbols(prefix: str, day: date, directory: Path = SNAPSHOTS) -> set[str] | None:
    path = directory / f"{prefix}-{day.isoformat()}.csv"
    if not path.exists():
        return None
    with path.open(encoding="utf-8", newline="") as handle:
        return {row["symbol"].strip().upper() for row in csv.DictReader(handle)}


def compare(reconstructed: Iterable[str], snapshot: Iterable[str]) -> dict:
    ours = {plain(s): s for s in reconstructed}
    theirs = {plain(s): s for s in snapshot}
    return {"reconstructed": len(ours), "snapshot": len(theirs),
            "onlyReconstructed": sorted(ours[k] for k in ours.keys() - theirs.keys()),
            "onlySnapshot": sorted(theirs[k] for k in theirs.keys() - ours.keys())}


def validate(result: Reconstruction, expected: tuple[int, int], start: date,
             snapshot_days: Iterable[date], prefix: str,
             directory: Path = SNAPSHOTS) -> dict:
    counts = {d.isoformat(): len(result.members(d)) for d in month_ends(start, result.anchor)}
    outside = {d: n for d, n in counts.items() if not expected[0] <= n <= expected[1]}
    snapshots = {}
    for day in snapshot_days:
        symbols = snapshot_symbols(prefix, day, directory)
        if symbols is not None and day <= result.anchor:
            snapshots[day.isoformat()] = compare(result.members(day), symbols)
    return {"anchor": result.anchor.isoformat(), "expectedCount": list(expected),
            "monthEndCounts": counts, "monthEndsOutsideExpected": outside,
            "snapshotComparisons": snapshots, "anomalies": result.anomalies,
            "afterAnchor": [change_summary(c) for c in result.after_anchor],
            "undated": [change_summary(c) for c in result.undated],
            "renamesApplied": [rename_summary(r) for r in result.renames_applied],
            # Pure ticker changes keep the CUSIP; a different one asks for a review (FLT -> CPAY
            # is a renamed company, CUK -> CCL was another share line merging into CCL).
            "renamesWithCusipChange": [rename_summary(r) for r in result.renames_applied
                                       if r.old_cusip and r.new_cusip
                                       and r.old_cusip != r.new_cusip]}


def rename_summary(rename: Rename) -> dict:
    return asdict(rename) | {"effective": rename.effective.isoformat()}


def change_summary(change: Change) -> dict:
    return {"row": change.row, "date": change.date_text, "added": change.added,
            "removed": change.removed, "reason": change.reason}


def ambiguous_rows(changes: list[Change]) -> list[dict]:
    """Rows a reviewer must read: one-sided changes and tickers changing hands."""
    found = []
    for change in changes:
        if bool(change.added) != bool(change.removed):
            found.append({"kind": "ONE_SIDED", **change_summary(change)})
    names: dict[str, set[str]] = defaultdict(set)
    for change in changes:
        for ticker, link in ((change.added, change.added_link),
                             (change.removed, change.removed_link)):
            if ticker and link:
                names[ticker].add(link)
    for ticker, links in sorted(names.items()):
        if len(links) > 1:
            found.append({"kind": "TICKER_WITH_SEVERAL_COMPANIES", "ticker": ticker,
                          "companies": sorted(links)})
    return found


# --- command line ---------------------------------------------------------------------------

def reviewed_entries(path: Path, section: str) -> list[dict]:
    if not path.exists():
        return []
    entries = json.loads(path.read_text(encoding="utf-8")).get(section, [])
    for entry in entries:
        if len(entry.get("evidence", "").strip()) < MIN_EVIDENCE or not entry.get("reviewed"):
            raise ValueError(f"Review {entry} needs evidence and a review date")
    return entries


def load_reviews(path: Path = REVIEWS) -> list[Rename]:
    """Reviewed symbol changes the provider lacks (it has none before late 2019)."""
    return [Rename(date.fromisoformat(e["effective"]), e["old"], e["new"], "LOCAL_REVIEW")
            for e in reviewed_entries(path, "symbolChanges")]


def reject_renames(renames: list[Rename], path: Path = REVIEWS) -> tuple[list[Rename], list]:
    """Drop provider symbol changes a review found not to be a ticker change of the member
    (CUK -> CCL: another share line merged into a symbol that kept trading). A rejection that
    matches no provider change is refused, so a stale review cannot hide silently."""
    rejected = reviewed_entries(path, "rejectedSymbolChanges")
    keys = {(date.fromisoformat(e["effective"]), e["old"], e["new"]) for e in rejected}
    present = {(r.effective, r.old, r.new) for r in renames}
    if keys - present and renames:
        raise ValueError(f"Rejected symbol changes absent from the provider: {keys - present}")
    return [r for r in renames if (r.effective, r.old, r.new) not in keys], rejected


def correct_rows(changes: list[Change], path: Path = REVIEWS) -> tuple[list[Change], list]:
    """Apply reviewed row corrections, matched by index, date and tickers (row numbers move
    between revisions). Every correction must match exactly one row. ``setRemoved`` fills a
    missing removed side; ``setAdded`` replaces an added ticker written with a later symbol
    (BKR for Baker Hughes, a GE company, which traded as BHGE until 2019-10-18)."""
    applied, result = [], list(changes)
    for entry in reviewed_entries(path, "rowCorrections"):
        matches = [i for i, c in enumerate(result) if c.index == entry["index"]
                   and c.effective == date.fromisoformat(entry["effective"])
                   and c.added == entry["added"] and c.removed == entry.get("removed", "")]
        if len(matches) != 1:
            if any(c.index == entry["index"] for c in result):
                raise ValueError(f"Row correction {entry} matches {len(matches)} rows")
            continue
        old = result[matches[0]]
        fields = asdict(old)
        if "setRemoved" in entry:      # a filled side has no article; a replaced one keeps it
            fields |= {"removed": entry["setRemoved"],
                       "removed_name": entry.get("removedName", old.removed_name),
                       "removed_link": old.removed_link if old.removed else None}
        if "setAdded" in entry:
            fields |= {"added": entry["setAdded"]}
        result[matches[0]] = Change(**fields)
        applied.append({**entry, "row": old.row})
    return result, applied


def link_continuations(rows: list[dict], renames: list[Rename]) -> None:
    """An interval ended or begun by a symbol change, without an article of its own, takes the
    article of the interval it continues (21st Century Fox as FOXA until 2019-03-19, then as
    TFCFA): one security, one company."""
    ending = {(r["symbol"], r["to"]): r for r in rows if r["to"]}
    starting = {(r["symbol"], r["from"]): r for r in rows}
    pairs = [(ending.get((n.old, n.effective.isoformat())),
              starting.get((n.new, n.effective.isoformat()))) for n in renames]
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    changed = True
    while changed:
        changed = False
        for before, after in pairs:
            if bool(before["companyLink"]) != bool(after["companyLink"]):
                link = before["companyLink"] or after["companyLink"]
                before["companyLink"] = after["companyLink"] = link
                changed = True


def company_keys(rows: list[dict], current: list[Constituent],
                 renames: Iterable[Rename] = ()) -> None:
    """Company of every interval: the current identifier (CIK, else ISIN) when the interval
    or its Wikipedia article belongs to a current member, else the article (shared along
    symbol changes), else the ticker."""
    by_symbol = {c.symbol: c for c in current}
    by_link = {c.link: issuer(c) for c in current if c.link and issuer(c)}
    for row in rows:
        member = by_symbol.get(row["symbol"]) if not row["to"] else None
        if member and member.link:
            row["companyLink"] = row["companyLink"] or member.link
    link_continuations(rows, list(renames))
    for row in rows:
        member = by_symbol.get(row["symbol"]) if not row["to"] else None
        link = row["companyLink"]
        row["cik"] = member.cik if member and member.cik else ""
        row["isin"] = member.isin if member and member.isin else ""
        row["companyKey"] = ((member and issuer(member)) or by_link.get(link)
                             or (f"wiki:{link.lower()}" if link else f"ticker:{row['symbol']}"))


def issuer(member: Constituent) -> str | None:
    """The issuer of a current member: its CIK, else the CUSIP issuer code inside its ISIN
    (share classes of one issuer differ only after the first six CUSIP characters)."""
    if member.cik:
        return f"cik:{member.cik}"
    return f"cusip6:{member.isin[2:8]}" if member.isin else None


def company_counts(rows: list[dict], days: list[date]) -> dict[str, int]:
    counts = {}
    for day in days:
        text = day.isoformat()
        counts[text] = len({r["companyKey"] for r in rows
                            if r["from"] <= text and (not r["to"] or text < r["to"])})
    return counts


def explain(period: dict, expected: int, reviewed: list[dict],
            previous: dict | None = None) -> str | None:
    """Why a period's company count differs from the index size, or None.

    SPIN_OFF_WINDOW: opened only by additions without a removal (a spin-off or a fast entry the
    index holds until a later removal), or by removals without an addition that shrink such a
    window without closing it. DELAYED_REPLACEMENT: opened only by removals without an addition
    and closed by an addition without a removal. REVIEWED: a reviewed explanation.
    """
    opened, closed = period["openedBy"], period["closedBy"]
    one_sided_additions = bool(opened) and all(c["added"] and not c["removed"] for c in opened)
    one_sided_removals = bool(opened) and all(c["removed"] and not c["added"] for c in opened)
    if period["companies"] > expected and one_sided_additions:
        return "SPIN_OFF_WINDOW"
    if period["companies"] > expected and one_sided_removals and previous \
            and previous["to"] == period["from"] \
            and previous.get("explanation") == "SPIN_OFF_WINDOW" \
            and previous["companies"] > period["companies"]:
        return "SPIN_OFF_WINDOW"
    if period["companies"] < expected and opened and closed \
            and all(c["removed"] and not c["added"] for c in opened) \
            and any(c["added"] and not c["removed"] for c in closed):
        return "DELAYED_REPLACEMENT"
    if any(r["from"] == period["from"] and r["to"] == period["to"]
           and r["companies"] == period["companies"] for r in reviewed):
        return "REVIEWED"
    return None


def load_count_reviews(index: str, path: Path = REVIEWS) -> list[dict]:
    return [e for e in reviewed_entries(path, "companyCountReviews") if e["index"] == index]


def company_deviations(rows: list[dict], changes: list[Change], expected: int, start: date,
                       anchor: date) -> list[dict]:
    """Periods [from, to) whose company count differs from the index size, each with the
    change rows effective on its first and its last day: the explanation a reviewer reads (a
    spin-off held until the next removal, an addition the source table lacks)."""
    days = sorted({date.fromisoformat(r["from"]) for r in rows}
                  | {date.fromisoformat(r["to"]) for r in rows if r["to"]})
    days = [d for d in days if start <= d <= anchor]
    count = company_counts(rows, days)
    by_day: dict[date, list[dict]] = defaultdict(list)
    for change in changes:
        if change.effective:
            by_day[change.effective].append(change_summary(change))
    periods: list[dict] = []
    for position, day in enumerate(days):
        companies = count[day.isoformat()]
        if companies == expected:
            continue
        ends = days[position + 1] if position + 1 < len(days) else None
        if periods and periods[-1]["to"] == day.isoformat() \
                and periods[-1]["companies"] == companies:
            periods[-1]["to"] = ends.isoformat() if ends else ""
            periods[-1]["closedBy"] = by_day.get(ends, []) if ends else []
            continue
        periods.append({"from": day.isoformat(), "to": ends.isoformat() if ends else "",
                        "companies": companies, "openedBy": by_day.get(day, []),
                        "closedBy": by_day.get(ends, []) if ends else []})
    return periods


def build(directory: Path, output: Path, renames: list[Rename], start: date,
          reviews: Path | None = None, snapshots: Path | None = None) -> dict:
    """Parse, reconstruct and validate both indices; write intervals, changes and the report."""
    reviews, snapshots = reviews or REVIEWS, snapshots or SNAPSHOTS
    manifest, pages = load_pages(directory)
    unknown: Counter = Counter()
    report = {"sources": manifest, "historyStart": start.isoformat(), "indices": {}}
    output.mkdir(parents=True, exist_ok=True)
    ignored = [r for r in renames if when_issued(r)]
    reviewed = load_reviews(reviews)
    renames, rejected = reject_renames([r for r in renames if not when_issued(r)], reviews)
    report["symbolChanges"] = {
        "provider": len(renames), "reviewed": [rename_summary(r) for r in reviewed],
        "rejected": rejected, "ignoredWhenIssued": [rename_summary(r) for r in ignored]}
    # A reviewed change the provider also has would be undone twice: it is refused, so that the
    # review file keeps only what the provider lacks.
    provided = {(r.effective, r.old, r.new) for r in renames}
    duplicates = [r for r in reviewed if (r.effective, r.old, r.new) in provided]
    if duplicates and renames:
        raise ValueError(f"Reviewed symbol changes the provider already has: {duplicates}")
    renames += reviewed
    for code, (prefix, expected, companies) in INDICES.items():
        changes_page, current_page = pages[f"{prefix}_changes"], pages[f"{prefix}_current"]
        changes = parse_changes(code, wikitables(changes_page["text"])["changes"], unknown)
        changes, corrected = correct_rows(changes, reviews)
        current_rows = wikitables(current_page["text"])["constituents"]
        current = (parse_sp500_current(current_rows) if code == "SP500"
                   else parse_nasdaq100_current(current_rows))
        anchor = date.fromisoformat(current_page["timestamp"][:10])
        result = reconstruct(code, anchor, [c.symbol for c in current], changes, renames, start)
        snapshot_days = sorted({date.fromisoformat(p.stem[len(prefix) + 1:])
                                for p in snapshots.glob(f"{prefix}-*.csv")
                                if re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.stem[len(prefix) + 1:])})
        report["indices"][code] = {
            "changeRows": len(changes), "rowCorrections": corrected,
            "currentMembers": len(current),
            "currentWithIdentifier": sum(1 for c in current if c.cik or c.isin),
            **validate(result, expected, start, snapshot_days, prefix, snapshots),
            "ambiguousRows": ambiguous_rows([c for c in changes
                                             if c.effective and c.effective > start])}
        rows = intervals(result, changes, start)
        company_keys(rows, current, result.renames_applied)
        counted = company_counts(rows, month_ends(start, result.anchor))
        reviewed_counts = load_count_reviews(code, reviews)
        deviations = company_deviations(rows, changes, companies, start, result.anchor)
        for position, period in enumerate(deviations):
            period["explanation"] = explain(period, companies, reviewed_counts,
                                            deviations[position - 1] if position else None)
        report["indices"][code].update({
            "expectedCompanies": companies, "monthEndCompanies": counted,
            "monthEndsWithOtherCompanyCount": {d: n for d, n in counted.items()
                                               if n != companies},
            "companyCountDeviations": deviations})
        with (output / f"{prefix}-intervals.csv").open("w", encoding="utf-8",
                                                      newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0].keys()),
                                    lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)
        with (output / f"{prefix}-changes.csv").open("w", encoding="utf-8",
                                                    newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(asdict(changes[0]).keys()),
                                    lineterminator="\n")
            writer.writeheader()
            writer.writerows(asdict(c) for c in changes)
    report["unknownTemplates"] = dict(unknown.most_common())
    (output / "validation.json").write_text(json.dumps(report, indent=2, default=str) + "\n",
                                            encoding="utf-8")
    return report


def fetch_renames(sources, start: date, end: date) -> dict:
    """Every Alpaca symbol change (name_change with a new ticker) between two dates.

    ``sources`` is a ``publication.identity.Sources`` (keys in headers only). Quarterly
    requests, every page kept as a checksum.
    """
    renames, responses, begins = [], [], start
    while begins <= end:
        ends = min(end, date(begins.year + (begins.month + 2) // 12,
                             (begins.month + 2) % 12 + 1, 1) - timedelta(days=1))
        token = None
        while True:
            query = {"types": "name_change", "start": begins.isoformat(),
                     "end": ends.isoformat(), "limit": "1000", "sort": "asc",
                     **({"page_token": token} if token else {})}
            url = f"{sources.base}/v1/corporate-actions?" + urllib.parse.urlencode(query)
            body = sources.get(url, sources.alpaca)
            responses.append({"start": begins.isoformat(), "end": ends.isoformat(),
                              "page": token, "sha256": sources.retrieved[url]})
            for row in (body.get("corporate_actions") or {}).get("name_changes", []):
                if row.get("old_symbol") and row.get("new_symbol") \
                        and row["old_symbol"] != row["new_symbol"]:
                    renames.append({"effective": row["process_date"], "old": row["old_symbol"],
                                    "new": row["new_symbol"], "oldCusip": row.get("old_cusip"),
                                    "newCusip": row.get("new_cusip")})
            token = body.get("next_page_token")
            if not token:
                break
        begins = ends + timedelta(days=1)
    return {"retrievedAt": datetime.now(UTC).replace(microsecond=0).isoformat(),
            "source": "Alpaca /v1/corporate-actions name_change", "start": start.isoformat(),
            "end": end.isoformat(), "responses": responses,
            "renames": sorted(renames, key=lambda r: (r["effective"], r["old"]))}


def load_renames(path: Path | None) -> list[Rename]:
    if path is None:
        return []
    rows = json.loads(path.read_text(encoding="utf-8"))["renames"]
    return [Rename(date.fromisoformat(r["effective"]), r["old"], r["new"],
                   r.get("source", "ALPACA_NAME_CHANGE"), r.get("oldCusip"), r.get("newCusip"))
            for r in rows]


def summarize(data: dict) -> dict:
    """The validation of one index without the per-month series."""
    lists = ("anomalies", "ambiguousRows", "renamesApplied", "afterAnchor", "undated",
             "rowCorrections", "monthEndsWithOtherCompanyCount")
    if data.get("renamesWithCusipChange"):
        data = {**data, "renamesWithCusipChange": [f"{r['old']}->{r['new']} {r['effective']}"
                                                   for r in data["renamesWithCusipChange"]]}
    summary = {k: v for k, v in data.items()
               if k not in lists and k not in ("monthEndCounts", "monthEndCompanies",
                                               "companyCountDeviations")}
    summary["unexplainedCompanyCounts"] = sum(1 for p in data["companyCountDeviations"]
                                              if p["explanation"] is None)
    summary["companyCountDeviations"] = [
        {"from": p["from"], "to": p["to"], "companies": p["companies"],
         "explanation": p["explanation"],
         "openedBy": [f"{c['added'] or '-'}/{c['removed'] or '-'}" for c in p["openedBy"]],
         "closedBy": [f"{c['added'] or '-'}/{c['removed'] or '-'}" for c in p["closedBy"]]}
        for p in data["companyCountDeviations"]]
    counts, companies = data["monthEndCounts"].values(), data["monthEndCompanies"].values()
    summary.update({k: len(data[k]) for k in lists})
    summary.update({"securitiesRange": [min(counts), max(counts)],
                    "companiesRange": [min(companies), max(companies)]})
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    retrieve = commands.add_parser("fetch")
    retrieve.add_argument("--output", type=Path, required=True)
    retrieve.add_argument("--revisions", type=Path,
                          help="a previous manifest: retrieve the same revisions")
    built = commands.add_parser("build")
    built.add_argument("--input", type=Path, required=True)
    built.add_argument("--output", type=Path, required=True)
    built.add_argument("--renames", type=Path)
    built.add_argument("--start", type=date.fromisoformat, default=HISTORY_START)
    renamed = commands.add_parser("renames", help="Alpaca symbol changes for --renames")
    renamed.add_argument("--output", type=Path, required=True)
    renamed.add_argument("--end", type=date.fromisoformat, required=True)
    args = parser.parse_args()
    if args.command == "renames":
        from .publication.identity import Sources
        from .publication.monthly import read_env
        document = fetch_renames(Sources(read_env()), HISTORY_START, args.end)
        args.output.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        print(f"{len(document['renames'])} symbol changes, "
              f"{len(document['responses'])} responses")
        return
    if args.command == "fetch":
        pinned = None
        if args.revisions:
            pages = json.loads(args.revisions.read_text(encoding="utf-8"))["pages"]
            pinned = {key: entry["revid"] for key, entry in pages.items()}
        print(json.dumps(fetch(args.output, pinned), indent=2))
        return
    report = build(args.input, args.output, load_renames(args.renames), args.start)
    summary = {code: summarize(data) for code, data in report["indices"].items()}
    sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(summary, indent=2, default=str))


if __name__ == "__main__":
    main()
