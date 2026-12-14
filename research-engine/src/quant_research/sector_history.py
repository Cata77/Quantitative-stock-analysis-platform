"""Historical GICS sectors of the index members at every month-end, from Wikipedia (P4, step 3).

User decision (2026-12-11): the sector of a member at a past date is the GICS sector column of the
Wikipedia lists valid at that date; gaps are filled by reviewed local entries. Production takes the
sector of an S&P 500 member from the S&P list and a reviewed sector for a Nasdaq-100 member outside
the S&P 500. This module applies the same rule to the list revision that was live at each
month-end.

A revision is known from its timestamp, so the list valid at a month-end is the latest revision
saved before the end of that day in New York (the cutoff the SEC profiles use). Sector names are
kept as recorded: GICS added Real Estate in 2016-08 and replaced Telecommunication Services by
Communication Services in 2018-09, and a revision shows the scheme in force when it was edited.

* ``fetch`` lists the revisions of three pages (the S&P 500 list, the Nasdaq-100 list, long a
  redirect, and the Nasdaq-100 article, which held the constituents table before the list did),
  picks the one live at every month-end cutoff and downloads their wikitext in batches. An S&P
  revision without a usable constituents table (vandalism, a broken edit) gives way to the latest
  usable earlier one, and the skipped revisions are recorded. Every API response is kept with
  its SHA-256.
* ``check`` assigns the sector of every member at every month-end (V035 membership) and reports
  the sources, the gaps that need a dated local review, the sector changes and the comparison
  with the production snapshots. Nothing is written.
* ``import`` writes the checked assignments as one immutable collection (V039), with the reviews
  and the report; the same evidence imported again changes nothing.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.sector_history fetch --output DIR [--through YYYY-MM-DD]
    python -m quant_research.sector_history check --revisions DIR [--report FILE]
    python -m quant_research.sector_history import --revisions DIR
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from datetime import time as clock
from pathlib import Path
from zoneinfo import ZoneInfo

from .membership_history import API, LICENSE, USER_AGENT, Cell, clean, symbol, wikitables

NEW_YORK = ZoneInfo("America/New_York")
MONTHS_FROM = date(2015, 12, 31)              # a month before the membership, for the look-back
PAGES = {
    "SP500": "List of S&P 500 companies",
    "NASDAQ100_LIST": "List of NASDAQ-100 companies",
    "NASDAQ100_ARTICLE": "Nasdaq-100",
}
MINIMUM_ROWS = {"SP500": 480, "NASDAQ100_LIST": 90, "NASDAQ100_ARTICLE": 90}
SPACING = 2.0                                 # seconds between API requests
ATTEMPTS = 6
WALK_BACK = 25                                # older revisions tried for an unusable S&P one
GICS_SECTORS = {
    "Communication Services", "Consumer Discretionary", "Consumer Staples", "Energy",
    "Financials", "Health Care", "Industrials", "Information Technology", "Materials",
    "Real Estate", "Utilities",
    "Telecommunication Services",             # until 2018-09, replaced by Communication Services
}
# Spellings found in the list revisions, mapped explicitly to the GICS name.
ALIASES = {"Telecommunications Services": "Telecommunication Services",
           "Communications Services": "Communication Services"}


# --- dates ----------------------------------------------------------------------------------

def month_ends(start: date, through: date) -> list[date]:
    months, day = [], start
    while day <= through:
        months.append(day)
        following = (day.replace(day=1) + timedelta(days=32)).replace(day=1)
        day = (following + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return months


def cutoff(month: date) -> datetime:
    """The end of the month-end day in New York, in UTC: revisions saved before it are known."""
    return datetime.combine(month + timedelta(days=1), clock(), NEW_YORK).astimezone(UTC)


def stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# --- constituents tables --------------------------------------------------------------------

@dataclass(frozen=True)
class Row:
    symbol: str
    name: str
    sector: str
    cik: str | None
    sub_industry: str = ""


def _cells(row: list[Cell]) -> list[str]:
    """Cell texts; a header row written as ``!a || b`` is split like ``!a !! b``."""
    texts = []
    for cell in row:
        parts = cell.text.split("||") if cell.header and "||" in cell.text else [cell.text]
        texts += parts
    return texts


def _column(header: list[str], *names: str) -> int | None:
    for name in names:
        if name in header:
            return header.index(name)
    return None


def constituents(text: str) -> tuple[list[Row], str] | None:
    """The rows of the constituents table that has a GICS sector column, or None."""
    for name, rows in wikitables(text).items():
        if not rows:
            continue
        header = [clean(t).lower() for t in _cells(rows[0])]
        sector = _column(header, "gics sector")
        ticker = _column(header, "symbol", "ticker symbol", "ticker")
        company = _column(header, "security", "company")
        if sector is None or ticker is None:
            continue
        cik = _column(header, "cik")
        sub = _column(header, "gics sub-industry", "gics sub industry")
        found = []
        for row in rows[1:]:
            if not row or all(c.header for c in row):
                continue
            cells = [c.text for c in row]
            if len(cells) <= max(sector, ticker):
                continue
            value = clean(cells[cik]) if cik is not None and cik < len(cells) else ""
            found.append(Row(symbol(cells[ticker]),
                             clean(cells[company]) if company is not None else "",
                             clean(cells[sector]),
                             value.zfill(10) if value.isdigit() else None,
                             clean(cells[sub]) if sub is not None and sub < len(cells) else ""))
        return found, name
    return None


def usable(key: str, text: str) -> bool:
    table = constituents(text)
    return table is not None and len(table[0]) >= MINIMUM_ROWS[key]


# --- retrieval ------------------------------------------------------------------------------

class Wiki:
    """Serial MediaWiki API requests, spaced, honouring 429 and maxlag."""

    def __init__(self, opener=urllib.request.urlopen, sleep=time.sleep, spacing=SPACING):
        self.opener, self.sleep, self.spacing, self.last = opener, sleep, spacing, 0.0

    def get(self, params: dict) -> bytes:
        query = {"format": "json", "formatversion": "2", "maxlag": "5", **params}
        request = urllib.request.Request(f"{API}?{urllib.parse.urlencode(query)}",
                                         headers={"User-Agent": USER_AGENT})
        for attempt in range(ATTEMPTS):
            wait = self.last + self.spacing - time.monotonic()
            if wait > 0:
                self.sleep(wait)
            self.last = time.monotonic()
            try:
                with self.opener(request, timeout=60) as response:
                    raw = response.read()
            except urllib.error.HTTPError as error:
                if error.code not in (429, 500, 502, 503, 504) or attempt == ATTEMPTS - 1:
                    raise
                self.sleep(int(error.headers.get("Retry-After") or 10 * 2 ** attempt))
                continue
            except OSError:
                if attempt == ATTEMPTS - 1:
                    raise
                self.sleep(10 * 2 ** attempt)
                continue
            body = json.loads(raw)
            if body.get("error", {}).get("code") == "maxlag":
                self.sleep(int(body["error"].get("lag", 5)) + 5)
                continue
            if "error" in body:
                raise ValueError(f"MediaWiki error: {body['error']}")
            return raw
        raise AssertionError("unreachable")

    def history(self, title: str, since: datetime) -> list[bytes]:
        """API responses listing the page's revisions, newest first, back past ``since``."""
        params = {"action": "query", "prop": "revisions", "titles": title, "rvlimit": "500",
                  "rvdir": "older", "rvprop": "ids|timestamp|size|sha1"}
        responses = []
        while True:
            raw = self.get(params)
            responses.append(raw)
            body = json.loads(raw)
            revisions = body["query"]["pages"][0].get("revisions", [])
            if not revisions or revisions[-1]["timestamp"] < stamp(since) or \
                    "continue" not in body:
                return responses
            params = {**params, **body["continue"]}

    def contents(self, revids: list[int]) -> bytes:
        return self.get({"action": "query", "prop": "revisions", "rvslots": "main",
                         "revids": "|".join(map(str, revids)),
                         "rvprop": "ids|timestamp|content|size|sha1"})


def listed(raw: bytes) -> list[dict]:
    page = json.loads(raw)["query"]["pages"][0]
    return [{"title": page["title"], "revid": r["revid"], "parentid": r.get("parentid", 0),
             "timestamp": r["timestamp"]} for r in page.get("revisions", [])]


def parse_revisions(raw: bytes) -> dict[int, dict]:
    """Revision id -> title, timestamp and wikitext, from one API response."""
    found = {}
    for page in json.loads(raw)["query"]["pages"]:
        for revision in page.get("revisions", []):
            found[revision["revid"]] = {
                "title": page["title"], "revid": revision["revid"],
                "parentid": revision.get("parentid", 0), "timestamp": revision["timestamp"],
                "text": revision["slots"]["main"]["content"]}
    return found


def live_at(revisions: list[dict], moment: datetime) -> dict | None:
    """The latest revision saved before ``moment`` (revisions newest first)."""
    return next((r for r in revisions if r["timestamp"] < stamp(moment)), None)


def _store(directory: Path, name: str, raw: bytes, files: dict) -> None:
    path = directory / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(raw)
    files[name] = hashlib.sha256(raw).hexdigest()


BATCH = 10                                    # revisions per content request


def fetch(wiki: Wiki, directory: Path, through: date, progress=lambda text: None) -> dict:
    """The revision of each page live at every month-end cutoff, with its wikitext."""
    if (directory / "manifest.json").exists():
        raise SystemExit(f"{directory} already holds a download")
    months = month_ends(MONTHS_FROM, through)
    files: dict[str, str] = {}
    retrieved_from = datetime.now(UTC).replace(microsecond=0).isoformat()
    histories: dict[str, list[dict]] = {}
    for key, title in PAGES.items():
        histories[key] = []
        for number, raw in enumerate(wiki.history(title, cutoff(months[0])), start=1):
            _store(directory, f"history/{key}-{number}.json", raw, files)
            histories[key] += listed(raw)
        progress(f"{key}: {len(histories[key])} revisions listed")
    chosen = {month: {key: live_at(histories[key], cutoff(month)) for key in PAGES}
              for month in months}
    texts: dict[int, dict] = {}
    where: dict[int, str] = {}

    def load(revids: list[int]) -> None:
        wanted = sorted(set(revids) - texts.keys())
        for start in range(0, len(wanted), BATCH):
            batch = wanted[start:start + BATCH]
            raw = wiki.contents(batch)
            name = f"revisions/{batch[0]}-{len(batch)}.json"
            _store(directory, name, raw, files)
            for revid, revision in parse_revisions(raw).items():
                texts[revid], where[revid] = revision, name
            progress(f"{len(texts)} revisions downloaded")

    load([r["revid"] for entry in chosen.values() for r in entry.values() if r])
    skipped: dict[date, list[dict]] = {}
    for month in months:      # an unusable S&P revision gives way to the latest usable earlier one
        revision = chosen[month]["SP500"]
        older = [r for r in histories["SP500"] if r["timestamp"] <= revision["timestamp"]]
        for candidate in older[:WALK_BACK + 1]:
            load([candidate["revid"]])
            if usable("SP500", texts[candidate["revid"]]["text"]):
                chosen[month]["SP500"] = candidate
                break
            skipped.setdefault(month, []).append(
                {"revid": candidate["revid"], "timestamp": candidate["timestamp"]})
        else:
            raise ValueError(f"{month}: no usable S&P revision within {WALK_BACK} edits")
    manifest = {
        "source": API, "license": LICENSE, "userAgent": USER_AGENT, "pages": PAGES,
        "cutoff": "end of the month-end day, New York time",
        "retrievedFrom": retrieved_from,
        "retrievedTo": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "months": {month.isoformat(): {
            key: ({"revid": None} if revision is None else
                  {"title": revision["title"], "revid": revision["revid"],
                   "timestamp": revision["timestamp"], "file": where[revision["revid"]],
                   **({"skipped": skipped[month]} if key == "SP500" and month in skipped
                      else {})})
            for key, revision in entry.items()} for month, entry in chosen.items()},
        "files": files}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                             encoding="utf-8")
    return manifest


# --- sectors of the members -----------------------------------------------------------------

@dataclass(frozen=True)
class Period:
    index: str                       # SP500 or NASDAQ100
    symbol: str
    cik: str
    name: str
    start: date
    end: date | None


@dataclass(frozen=True)
class Review:
    cik: str
    start: date
    end: date | None
    sector: str | None               # None: no GICS source for the period; left without a sector
    symbol: str
    basis: str
    evidence: str
    reviewed: str


BASES = {
    "LATER_LIST": "the company's sector in the next list that has it, the business unchanged",
    "GICS_CHANGE": "a later list's sector, carried back across a GICS change the way the same "
                   "sub-industry moved for S&P members in the list revisions",
    "PEERS": "no list shows the company with a sector; the sector of the S&P members with the "
             "same business in the list of that time, named in the evidence",
    "PRODUCTION_REVIEW": "the reviewed sector of local-sector-reviews.json (production)",
    "NO_SOURCE": "no GICS source found; the member stays without a sector",
    "CORRECTION": "replaces a list value that is an editing error: the revisions before and after "
                  "agree with each other and with GICS, named in the evidence",
}


@dataclass(frozen=True)
class Assignment:
    sector: str | None
    source: str                      # SP500, NASDAQ100_LIST, NASDAQ100_ARTICLE or LOCAL_REVIEW
    revid: int | None
    available_at: str | None         # the revision timestamp; None for a local review
    match: str                       # CIK, SYMBOL or REVIEW
    month: str | None = None         # the month-end list used, when an earlier one


REVIEWS = Path(__file__).resolve().parents[3] / "infrastructure" / "reference-data" / \
    "sector-history-reviews.json"


def canonical_sector(name: str | None) -> str | None:
    if name is None:
        return None
    name = ALIASES.get(" ".join(name.split()), name)
    folded = " ".join(name.split()).casefold()
    return next((sector for sector in GICS_SECTORS if sector.casefold() == folded), None)


def plain(ticker: str) -> str:
    return "".join(ch for ch in ticker.upper() if ch.isalnum())


def member_periods(cursor) -> list[Period]:
    """The periods of the latest reconstruction of each index (V035)."""
    cursor.execute("""
        SELECT u.code, p.source_symbol, p.cik, p.sec_name, p.period_from, p.period_to
        FROM research.membership_periods p
        JOIN research.membership_reconstructions r USING (reconstruction_id)
        JOIN reference.universes u USING (universe_id)
        WHERE p.reconstruction_id IN (
            SELECT DISTINCT ON (universe_id) reconstruction_id
            FROM research.membership_reconstructions
            ORDER BY universe_id, sources_retrieved_at DESC, imported_at DESC)
        ORDER BY u.code, p.cik, p.period_from""")
    return [Period(*row) for row in cursor.fetchall()]


def reconstructions(cursor) -> dict[str, str]:
    cursor.execute("""
        SELECT DISTINCT ON (u.code) u.code, r.reconstruction_id::text
        FROM research.membership_reconstructions r JOIN reference.universes u USING (universe_id)
        ORDER BY u.code, r.sources_retrieved_at DESC, r.imported_at DESC""")
    return dict(cursor.fetchall())


def load_reviews(path: Path = REVIEWS) -> tuple[str, list[Review]]:
    if not path.exists():
        return "", []
    raw = path.read_bytes()
    entries = json.loads(raw)["reviews"]
    reviews = []
    for entry in entries:
        sector = canonical_sector(entry["sector"])
        if sector != entry["sector"]:
            raise ValueError(f"review {entry} names {entry['sector']!r}, not a GICS sector")
        if entry["basis"] not in BASES or (sector is None) != (entry["basis"] == "NO_SOURCE"):
            raise ValueError(f"review {entry} has basis {entry['basis']!r}")
        review = Review(entry["cik"], date.fromisoformat(entry["from"]),
                        date.fromisoformat(entry["to"]) if entry.get("to") else None,
                        sector, entry["symbol"], entry["basis"], entry["evidence"],
                        entry["reviewed"])
        if review.end is not None and review.end <= review.start:
            raise ValueError(f"review {entry} ends before it starts")
        for other in reviews:
            if other.cik == review.cik and (other.end is None or review.start < other.end) and \
                    (review.end is None or other.start < review.end):
                raise ValueError(f"reviews of {review.cik} overlap: {other} and {review}")
        reviews.append(review)
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(), reviews


def active(start: date, end: date | None, month: date) -> bool:
    return start <= month and (end is None or month < end)


class Table:
    """A parsed constituents table: sectors by CIK and by plain symbol."""

    def __init__(self, key: str, revision: dict, rows: list[Row]):
        self.key, self.revid, self.timestamp = key, revision["revid"], revision["timestamp"]
        self.by_cik: dict[str, set[str]] = {}
        self.by_symbol: dict[str, set[str]] = {}
        self.names: set[str] = set()
        self.sub_industries: dict[str, str] = {}
        for row in rows:
            self.names.add(row.sector)
            self.sub_industries.setdefault(plain(row.symbol), row.sub_industry)
            if row.cik:
                self.sub_industries.setdefault(row.cik, row.sub_industry)
            if row.cik:
                self.by_cik.setdefault(row.cik, set()).add(row.sector)
            self.by_symbol.setdefault(plain(row.symbol), set()).add(row.sector)
        self.size = len(rows)

    def find(self, cik: str | None, symbols: list[str],
             by_symbol: bool = True) -> tuple[set[str], str] | None:
        if cik and cik in self.by_cik:
            return self.by_cik[cik], "CIK"
        for ticker in symbols if by_symbol else []:
            if plain(ticker) in self.by_symbol:
                return self.by_symbol[plain(ticker)], "SYMBOL"
        return None


def load_tables(directory: Path, manifest: dict) -> tuple[dict[str, dict[str, Table]], list[str]]:
    """Month -> page key -> usable table, after checking every file against the manifest."""
    problems, cache, tables, batches = [], {}, {}, {}
    for name, digest in sorted(manifest["files"].items()):
        path = directory / name
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            problems.append(f"CHECKSUM_MISMATCH: {name}")
    if problems:
        return {}, problems
    for month, entry in sorted(manifest["months"].items()):
        tables[month] = {}
        for key, page in entry.items():
            if page.get("revid") is None:
                continue
            if page["revid"] not in cache:
                if page["file"] not in batches:
                    batches[page["file"]] = parse_revisions((directory / page["file"]).read_bytes())
                revision = batches[page["file"]][page["revid"]]
                table = constituents(revision["text"])
                cache[page["revid"]] = (Table(key, revision, table[0])
                                        if table and len(table[0]) >= MINIMUM_ROWS[key] else None)
            if cache[page["revid"]] is not None:
                tables[month][key] = cache[page["revid"]]
    return tables, problems


def assign(periods: list[Period], tables: dict[str, dict[str, Table]], reviews: list[Review],
           months: list[date]) -> tuple[dict[tuple[date, str], Assignment], dict]:
    """The sector of every member CIK at every month-end, with what could not be assigned."""
    assignments: dict[tuple[date, str], Assignment] = {}
    gaps: dict[str, dict] = {}
    conflicts: list[dict] = []
    disagreements: list[dict] = []
    corrections: list[dict] = []
    previous: list[date] = []
    for month in months:
        found = tables.get(month.isoformat(), {})
        members: dict[str, list[Period]] = {}
        for period in periods:
            if active(period.start, period.end, month):
                members.setdefault(period.cik, []).append(period)
        for cik, held in sorted(members.items()):
            symbols = sorted({p.symbol for p in held})
            in_sp500 = any(p.index == "SP500" for p in held)
            nasdaq = ["NASDAQ100_LIST", "NASDAQ100_ARTICLE"]
            # The list of the month first. A member missing from it (removed by an edit made
            # before the effective date, or a Nasdaq table without a GICS column) keeps the
            # sector of the latest earlier month-end list that had it: known, however old. An
            # earlier list matches by CIK, or by symbol only within the member's own period:
            # before it, the symbol may have belonged to another company (SanDisk, SNDK).
            order = [(month, "SP500")] if in_sp500 else [(month, key) for key in nasdaq]
            order += [(earlier, key) for earlier in previous
                      for key in (["SP500"] if in_sp500 else nasdaq)]
            if in_sp500:
                order += [(month, key) for key in nasdaq]
            assignment = None
            since = min(p.start for p in held)
            correction = next((r for r in reviews if r.basis == "CORRECTION" and r.cik == cik
                               and active(r.start, r.end, month)), None)
            for when, key in order:
                table = tables.get(when.isoformat(), {}).get(key)
                if table is None or (hit := table.find(cik, symbols, when >= since)) is None:
                    continue
                sectors, how = hit
                if len({canonical_sector(s) or s for s in sectors}) > 1:
                    conflicts.append({"month": month.isoformat(), "cik": cik, "page": key,
                                      "sectors": sorted(sectors)})
                    break
                assignment = Assignment(next(iter(sectors)), key, table.revid, table.timestamp,
                                        how, None if when == month else when.isoformat())
                break
            if correction is not None:
                corrections.append({"month": month.isoformat(), "cik": cik,
                                    "listed": None if assignment is None else assignment.sector,
                                    "revid": None if assignment is None else assignment.revid,
                                    "corrected": correction.sector})
                assignment = Assignment(correction.sector, "LOCAL_REVIEW", None, None,
                                        "CORRECTION")
            if assignment is None:
                review = next((r for r in reviews if r.basis != "CORRECTION"
                               and r.cik == cik and active(r.start, r.end, month)), None)
                if review is not None:
                    assignment = Assignment(review.sector, "LOCAL_REVIEW", None, None, "REVIEW")
            if assignment is None:
                gap = gaps.setdefault(cik, {"cik": cik, "symbols": set(), "name": held[0].name,
                                            "indices": set(), "months": []})
                gap["symbols"].update(symbols)
                gap["indices"].update(p.index for p in held)
                gap["months"].append(month.isoformat())
                continue
            assignments[(month, cik)] = assignment
            if in_sp500 and any(p.index == "NASDAQ100" for p in held):
                for key in ("NASDAQ100_LIST", "NASDAQ100_ARTICLE"):
                    if key in found and (hit := found[key].find(None, symbols)) is not None:
                        other = {canonical_sector(s) or s for s in hit[0]}
                        if other != {canonical_sector(assignment.sector) or assignment.sector}:
                            disagreements.append({"month": month.isoformat(), "cik": cik,
                                                  "sp500": assignment.sector,
                                                  "nasdaq100": sorted(other)})
                        break
        previous.insert(0, month)
    for gap in gaps.values():
        gap["symbols"], gap["indices"] = sorted(gap["symbols"]), sorted(gap["indices"])
        gap["from"], gap["through"] = gap["months"][0], gap["months"][-1]
        gap["memberMonths"] = len(gap.pop("months"))
    return assignments, {"gaps": sorted(gaps.values(), key=lambda g: (g["from"], g["cik"])),
                         "conflicts": conflicts, "disagreements": disagreements,
                         "corrections": corrections}


def sector_changes(assignments: dict[tuple[date, str], Assignment]) -> list[dict]:
    changes, last = [], {}
    for (month, cik), assignment in sorted(assignments.items()):
        sector = canonical_sector(assignment.sector)
        if cik in last and last[cik][1] != sector:
            changes.append({"cik": cik, "month": month.isoformat(), "from": last[cik][1],
                            "to": sector, "source": assignment.source, "revid": assignment.revid})
        last[cik] = (month, sector)
    return changes


def transient_changes(changes: list[dict], months: int = 2) -> list[dict]:
    """Sector changes reverted within ``months`` month-ends: likely editing errors to review."""
    found = []
    for first, second in zip(changes, changes[1:], strict=False):
        if first["cik"] == second["cik"] and first["from"] == second["to"] and \
                first["to"] == second["from"]:
            span = (int(second["month"][:4]) - int(first["month"][:4])) * 12 + \
                int(second["month"][5:7]) - int(first["month"][5:7])
            if span <= months:
                found.append({"cik": first["cik"], "from": first["month"],
                              "until": second["month"], "sector": first["from"],
                              "listed": first["to"], "revid": first["revid"]})
    return found


def compare_snapshot(assignments: dict[tuple[date, str], Assignment], month: date,
                     path: Path) -> dict:
    """Production snapshot sectors (by CIK) against the month-end assignment."""
    import csv
    rows = list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))
    same, differ, missing = 0, [], []
    for row in rows:
        assignment = assignments.get((month, row["cik"]))
        if assignment is None:
            missing.append(row["symbol"])
        elif canonical_sector(assignment.sector) == (expected := row["mapped_sector"]
                                                     or row["source_classification"]):
            same += 1
        else:
            differ.append({"symbol": row["symbol"], "snapshot": expected,
                           "history": assignment.sector, "source": assignment.source})
    return {"snapshot": path.name, "month": month.isoformat(), "same": same,
            "differ": differ, "missing": missing}


PILOT = (date(2017, 1, 31), date(2021, 12, 31))
SNAPSHOTS = {date(2026, 8, 31): "sp500-2026-08-27.csv", date(2026, 9, 30): "sp500-2026-09-26.csv"}


def source_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def check(connection, directory: Path, reviews_path: Path = REVIEWS) -> dict:
    """Everything an import needs, and the problems that stop it. Nothing is written."""
    from .publication import canonical_json
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    with connection.cursor() as cursor:
        periods = member_periods(cursor)
        sources = reconstructions(cursor)
    months = [date.fromisoformat(m) for m in sorted(manifest["months"])]
    problems: list[str] = []
    expected = month_ends(MONTHS_FROM, months[-1]) if months else []
    if months != expected:
        problems.append(f"MONTHS_MISSING: {sorted(set(expected) - set(months))[:5]}")
    tables, found = load_tables(directory, manifest)
    problems += found
    if problems:
        return {"evidenceSha256": None, "problems": problems}
    reviews_sha, reviews = load_reviews(reviews_path)
    reviews_document = json.loads(reviews_path.read_bytes()) if reviews_path.exists() else {}
    assignments, issues = assign(periods, tables, reviews, months)
    unknown = sorted({a.sector for a in assignments.values()
                      if a.sector is not None and canonical_sector(a.sector) is None})
    if unknown:
        problems.append(f"UNKNOWN_SECTOR_NAMES: {unknown}")
    if issues["conflicts"]:
        problems.append(f"SECTOR_CONFLICTS: {len(issues['conflicts'])}, "
                        f"e.g. {issues['conflicts'][:3]}")
    if issues["gaps"]:
        problems.append(f"SECTOR_REVIEW_REQUIRED: {len(issues['gaps'])} CIKs, "
                        f"{sum(g['memberMonths'] for g in issues['gaps'])} member-months")
    by_source: dict[str, int] = {}
    by_match: dict[str, int] = {}
    by_age: dict[int, int] = {}
    pilot: dict[str, int] = {}
    for (month, _), assignment in assignments.items():
        by_source[assignment.source] = by_source.get(assignment.source, 0) + 1
        match = assignment.match + ("_EARLIER_LIST" if assignment.month else "")
        by_match[match] = by_match.get(match, 0) + 1
        if assignment.month:
            age = (month.year - int(assignment.month[:4])) * 12 + month.month - int(
                assignment.month[5:7])
            by_age[age] = by_age.get(age, 0) + 1
        if PILOT[0] <= month <= PILOT[1]:
            sector = canonical_sector(assignment.sector) or assignment.sector or "(none, reviewed)"
            pilot[sector] = pilot.get(sector, 0) + 1
    schemes = {}
    for month in months:
        names = tuple(sorted({canonical_sector(a.sector) or a.sector
                              for (m, _), a in assignments.items()
                              if m == month and a.sector is not None}))
        schemes.setdefault(names, []).append(month.isoformat())
    nasdaq_pages = {key: [m for m in sorted(tables) if key in tables[m]]
                    for key in ("NASDAQ100_LIST", "NASDAQ100_ARTICLE")}
    skipped = {m: e["SP500"]["skipped"] for m, e in manifest["months"].items()
               if e["SP500"].get("skipped")}
    evidence = {"manifestFiles": manifest["files"], "months": manifest["months"],
                "reconstructions": sources, "reviewsSha256": reviews_sha,
                "sourceSha256": source_sha256()}
    used = {(a_cik, r) for (m, a_cik), a in assignments.items() if a.source == "LOCAL_REVIEW"
            for r in reviews if r.cik == a_cik and active(r.start, r.end, m)}
    unused = [{"cik": r.cik, "symbol": r.symbol, "from": r.start.isoformat()}
              for r in reviews if (r.cik, r) not in used]
    if unused:
        problems.append(f"UNUSED_REVIEWS: {unused[:5]}")
    inert = [c for c in issues["corrections"]
             if canonical_sector(c["listed"]) == canonical_sector(c["corrected"])]
    if inert:
        problems.append(f"CORRECTIONS_WITHOUT_EFFECT: {inert[:5]}")
    snapshots = [compare_snapshot(assignments, month, REVIEWS.parent / name)
                 for month, name in SNAPSHOTS.items() if month in months]
    result = {
        "evidenceSha256": canonical_json.sha256(canonical_json.write(evidence)),
        "evidence": evidence, "source": manifest["source"], "license": manifest["license"],
        "reviews": reviews_document, "monthsFrom": months[0].isoformat(),
        "monthsThrough": months[-1].isoformat(),
        "retrievedFrom": manifest["retrievedFrom"], "retrievedTo": manifest["retrievedTo"],
        "counts": {"months": len(months), "memberMonths": len(assignments) + sum(
            g["memberMonths"] for g in issues["gaps"]), "assigned": len(assignments),
            "bySource": dict(sorted(by_source.items())), "byMatch": dict(sorted(by_match.items())),
            "earlierListAgeMonths": dict(sorted(by_age.items())),
            "reviews": len(reviews)},
        "pilotSectors": dict(sorted(pilot.items())),
        "sectorSchemes": [{"sectors": list(names), "from": found[0], "through": found[-1],
                           "months": len(found)} for names, found in schemes.items()],
        "nasdaqTables": {key: {"months": len(found), "from": found[:1], "through": found[-1:]}
                         for key, found in nasdaq_pages.items()},
        "skippedRevisions": skipped,
        "sectorChanges": (changes := sector_changes(assignments)),
        "transientChanges": transient_changes(changes),
        **issues, "snapshots": snapshots, "problems": problems}
    if problems:
        result["evidenceSha256"] = None
    result["assignments"] = assignments
    return result


VALIDATION = ("counts", "pilotSectors", "sectorSchemes", "nasdaqTables", "skippedRevisions",
              "sectorChanges", "transientChanges", "conflicts", "disagreements", "corrections",
              "snapshots")


def store(connection, result: dict) -> dict:
    """Write one collection in one transaction; the same evidence imported again is a no-op."""
    if result["problems"] or result["evidenceSha256"] is None:
        raise ValueError(f"the check has problems: {result['problems']}")
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SELECT collection_id FROM research.sector_collections "
                       "WHERE evidence_sha256 = %s", (result["evidenceSha256"],))
        if (existing := cursor.fetchone()) is not None:
            return {"collectionId": str(existing[0]), "imported": False}
        sources = result["evidence"]["reconstructions"]
        cursor.execute("""
            INSERT INTO research.sector_collections (sp500_reconstruction_id,
                nasdaq100_reconstruction_id, months_from, months_through, retrieved_from,
                retrieved_to, license, manifest, reviews, evidence_sha256, member_month_count,
                validation)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s, %s, %s::jsonb)
            RETURNING collection_id""",
                       (sources["SP500"], sources["NASDAQ100"], result["monthsFrom"],
                        result["monthsThrough"], result["retrievedFrom"], result["retrievedTo"],
                        result["license"],
                        json.dumps({**result["evidence"], "source": result["source"]}),
                        json.dumps(result["reviews"]), result["evidenceSha256"],
                        len(result["assignments"]),
                        json.dumps({key: result[key] for key in VALIDATION}, default=str)))
        collection = cursor.fetchone()[0]
        with cursor.copy("""
            COPY research.member_sectors (collection_id, month_end, cik, sector, listed_sector,
                source, match, revid, available_at, list_month) FROM STDIN""") as copy:
            for (month, cik), a in sorted(result["assignments"].items()):
                listed = a.source != "LOCAL_REVIEW"
                copy.write_row((collection, month, cik, canonical_sector(a.sector),
                                a.sector if listed else None, a.source, a.match, a.revid,
                                a.available_at, a.month))
    return {"collectionId": str(collection), "imported": True,
            "memberMonths": len(result["assignments"])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    retrieve = commands.add_parser("fetch", help="download the list revisions at month-ends")
    retrieve.add_argument("--output", type=Path, required=True)
    retrieve.add_argument("--through", type=date.fromisoformat,
                          default=date.today().replace(day=1) - timedelta(days=1),
                          help="last month-end (default: the latest closed month)")
    for name in ("check", "import"):
        inspect = commands.add_parser(name, help=f"{name} the sectors of the members")
        inspect.add_argument("--revisions", type=Path, required=True)
        inspect.add_argument("--reviews", type=Path, default=REVIEWS)
        inspect.add_argument("--report", type=Path, help="write the full report here")
    args = parser.parse_args(argv)
    progress = lambda text: print(text, file=sys.stderr, flush=True)  # noqa: E731
    if args.command in ("check", "import"):
        import psycopg

        from .publication.monthly import dsn, read_env
        with psycopg.connect(dsn(read_env())) as connection:
            connection.read_only = args.command == "check"
            result = check(connection, args.revisions, args.reviews)
            connection.commit()
            if args.command == "import" and not result["problems"]:
                try:
                    print(json.dumps(store(connection, result), indent=2))
                except psycopg.errors.UndefinedTable as error:
                    raise SystemExit("research.sector_collections is missing: apply V039 "
                                     "first") from error
                return 0
        result.pop("assignments", None)
        if args.report:
            args.report.write_text(json.dumps(result, indent=2, default=str) + "\n",
                                   encoding="utf-8")
        summary = {key: result.get(key) for key in ("evidenceSha256", "counts", "pilotSectors",
                                                     "problems")}
        print(json.dumps(summary, indent=2, default=str))
        return 1 if result["problems"] else 0
    if args.command == "fetch":
        manifest = fetch(Wiki(), args.output, args.through, progress)
        print(json.dumps({"months": len(manifest["months"]), "files": len(manifest["files"]),
                          "skipped": sum(len(m["SP500"].get("skipped", []))
                                         for m in manifest["months"].values() if m["SP500"].get(
                                             "revid"))}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
