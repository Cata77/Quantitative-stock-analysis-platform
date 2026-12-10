"""Issuer identity (SEC CIK) of every reconstructed index membership interval (P4).

A ticker is not an identity: Alpaca's literal history joins securities that reused a ticker, and
the same ticker can pass from one issuer to another while it keeps trading (FOXA on 2019-03-19:
21st Century Fox, then Fox Corporation). Every interval of ``membership_history`` therefore gets
the CIK of its issuer, which is also the key of the SEC filings the model reads.

Candidates, in order: a reviewed assignment; for current members the CIK of the S&P 500 list and
of SEC's current ticker map; the CIK (P5531) of the Wikidata item of the interval's Wikipedia
article; for an interval without these, the CIK of the interval it continues through a symbol
change, else the current holder of its ticker in SEC's map. The chosen CIK must fit the
issuer's SEC filing history:

- REGISTRANT_AFTER_START: the CIK's first filing is after the interval starts;
- REGISTRANT_GONE_BEFORE_END: its last filing is long before the interval ends;
- PERIODIC_GAP: more than ``PERIODIC_GAP`` days without a periodic report inside the interval;
- NO_OWNERSHIP_REPORTS: an interval longer than ``PERIODIC_GAP`` days without a Schedule 13G or
  13D in the CIK's filing list. Holders of more than 5% of a listed class file these about the
  issuer; a subsidiary that files its own periodic reports (United Airlines, Inc. under United
  Airlines Holdings) has none. The list also holds reports the CIK filed as a holder, so the
  check misses a subsidiary that reports its own holdings.

Findings are reported, never repaired; reviews (``identityReviews`` to assign or split,
``identityFlagReviews`` to explain a flag) carry evidence. EDGAR's entity search proposes CIKs
for the intervals still without one and predecessors for an issuer that registered during its
interval (a new holding company, split at its 8-K12B/8-K12G3 succession filing); proposals are
never applied without a review, since a subsidiary that files its own reports fits as well as
its parent (Pacific Gas & Electric Co under PG&E Corp). Nothing is written to the database.

CUSIPs (``covers``) come from the cover pages of the Schedules 13G/13D filed during each period:
the CUSIP field (check digit verified) of the covers whose "Name of Issuer" is the registrant.
A period gets one CUSIP when its covers agree (SINGLE); a CUSIP that changed during the period
(SEQUENTIAL), covers of several classes (CONCURRENT) and issuers with several member classes
(SHARED_CIK: a cover does not say which class is the member) keep the observed timeline instead.
Alpaca's new CUSIP at a symbol change and a current member's ISIN fill and check the rest.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.membership_identity fetch --intervals DIR --output FILE
    python -m quant_research.membership_identity build --intervals DIR --sources FILE --output DIR
    python -m quant_research.membership_identity covers --identity DIR --sources FILE --output FILE
    python -m quant_research.membership_identity build ... --covers FILE
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import html
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

from .membership_history import (
    API as WIKIPEDIA_API,
)
from .membership_history import (
    INDICES,
    REVIEWS,
    USER_AGENT,
    Change,
    company_counts,
    company_deviations,
    explain,
    load_count_reviews,
    month_ends,
    reviewed_entries,
)

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
SEC_TICKERS = "https://www.sec.gov/files/company_tickers.json"
SEC_SUBMISSIONS = "https://data.sec.gov/submissions/"
SEC_SEARCH = "https://efts.sec.gov/LATEST/search-index?keysTyped="
INTERVAL_FILES = {"SP500": "sp500-intervals.csv", "NASDAQ100": "nasdaq100-intervals.csv"}
PERIODIC = {"10-K", "10-Q", "10-KT", "10-QT", "20-F", "40-F", "6-K", "10-K405", "N-CSR"}
DEREGISTRATION = {"25", "25-NSE", "15-12B", "15-12G", "15-15D", "15F-12B"}
SUCCESSION = {"8-K12B", "8-K12G3", "8-K12B/A", "8-K12G3/A"}
SCHEDULES = {"SC 13G", "SC 13D", "SCHEDULE 13G", "SCHEDULE 13D"}
SEC_ARCHIVES = "https://www.sec.gov/Archives/edgar/data/"
COVERS_PER_PERIOD = 4                # Schedule 13G/13D cover pages read per identity period
COVER_SPACING = 0.15                 # seconds between request starts with several workers
CUSIP_TEXT = re.compile(r"(?<![0-9A-Za-z])([0-9A-Z]{6})[ -]?([0-9A-Z]{2})[ -]?([0-9])"
                        r"(?![0-9A-Za-z])")
CUSIP_TAG = re.compile(r"<(?:\w+:)?\w*cusip\w*>\s*([0-9A-Z]{9})\s*<", re.IGNORECASE)
ISSUER_TAG = re.compile(r"<(?:\w+:)?issuerName>\s*([^<]+?)\s*<", re.IGNORECASE)
ISSUER_LABEL = re.compile(r"\(\s*Name\s+of\s+(?:the\s+)?Issuer\s*\)", re.IGNORECASE)
ISSUER_ITEM = re.compile(r"Name\s+of\s+Issuer\s*[:.]?\s*(.{3,120}?)\s*(?:Item\b|\(b\)|1\s*\(b\)"
                         r"|Address\b)", re.IGNORECASE)
NAME_STOP = {"inc", "corp", "corporation", "company", "co", "plc", "ltd", "limited", "group",
             "holdings", "holding", "the", "nv", "sa", "de", "llc", "lp", "of", "and",
             "incorporated", "ag", "se", "trust", "new"}
COVER_TEXT = 4000                    # characters of cover text kept for later reading
SEARCH_HITS = 6                      # EDGAR entity search results kept per query
SUFFIXES = {"inc", "inc.", "corp", "corp.", "corporation", "company", "co", "co.", "plc",
            "ltd", "ltd.", "limited", "group", "holdings", "the", "n.v.", "sa", "s.a.", "&"}
HISTORY_FROM = date(2015, 1, 1)      # periodic reports kept from here (before the history start)
PERIODIC_GAP = 400                   # days without a periodic report inside an interval
END_GRACE = 180                      # days between an issuer's last filing and its interval end
BATCH = 50                           # titles or items per MediaWiki/Wikidata request


# --- retrieval ------------------------------------------------------------------------------

class Client:
    """Read-only HTTP with a checksum of every response; SEC gets its required User-Agent."""

    def __init__(self, sec_agent: str, opener=urllib.request.urlopen, sleep=time.sleep):
        self.sec_agent, self.open, self.sleep = sec_agent, opener, sleep
        self.responses: list[dict] = []

    def get(self, url: str, pause: float, retries: int = 5) -> dict | None:
        raw = self.raw(url, pause, retries)
        return None if raw is None else json.loads(raw)

    def raw(self, url: str, pause: float, retries: int = 5) -> bytes | None:
        agent = self.sec_agent if "sec.gov" in url else USER_AGENT
        for attempt in range(retries + 1):
            request = urllib.request.Request(url, headers={"User-Agent": agent,
                                                           "Accept": "application/json"})
            try:
                with self.open(request, timeout=60) as response:
                    raw = response.read()
                break
            except urllib.error.HTTPError as error:
                if error.code == 404:
                    self.responses.append({"url": url, "status": 404})
                    return None
                if error.code not in (429, 500, 502, 503, 504) or attempt == retries:
                    raise
                self.sleep(min(60, 2 ** attempt * 3))
        self.sleep(pause)
        self.responses.append({"url": url, "sha256": hashlib.sha256(raw).hexdigest()})
        return raw


def read_intervals(directory: Path) -> dict[str, list[dict]]:
    found = {}
    for index, name in INTERVAL_FILES.items():
        with (directory / name).open(encoding="utf-8", newline="") as handle:
            found[index] = list(csv.DictReader(handle))
    return found


def wikidata_items(client: Client, titles: list[str]) -> dict[str, str | None]:
    """Wikipedia article -> Wikidata item, following normalization and redirects."""
    items: dict[str, str | None] = {}
    for start in range(0, len(titles), BATCH):
        batch = titles[start:start + BATCH]
        query = {"action": "query", "prop": "pageprops", "ppprop": "wikibase_item",
                 "redirects": "1", "format": "json", "formatversion": "2",
                 "titles": "|".join(batch)}
        body = client.get(f"{WIKIPEDIA_API}?{urllib.parse.urlencode(query)}", 0.5)["query"]
        moved = {n["from"]: n["to"] for n in body.get("normalized", [])}
        moved.update({r["from"]: r["to"] for r in body.get("redirects", [])})
        pages = {p["title"]: p.get("pageprops", {}).get("wikibase_item")
                 for p in body.get("pages", [])}
        for title in batch:
            target = title
            for _ in range(3):                                # normalized, then redirected
                target = moved.get(target, target)
            items[title] = pages.get(target)
    return items


def claim_values(entity: dict, prop: str) -> list[str]:
    values = []
    for claim in entity.get("claims", {}).get(prop, []):
        value = claim.get("mainsnak", {}).get("datavalue", {}).get("value")
        if claim.get("rank") != "deprecated" and isinstance(value, str):
            values.append(value)
    return values


def wikidata_entities(client: Client, ids: list[str]) -> dict[str, dict]:
    """Label, revision, CIKs (P5531) and ISINs (P946) of Wikidata items."""
    entities = {}
    for start in range(0, len(ids), BATCH):
        query = {"action": "wbgetentities", "ids": "|".join(ids[start:start + BATCH]),
                 "props": "claims|labels|info", "languages": "en", "format": "json"}
        body = client.get(f"{WIKIDATA_API}?{urllib.parse.urlencode(query)}", 0.5)
        for qid, entity in body.get("entities", {}).items():
            entities[qid] = {
                "label": entity.get("labels", {}).get("en", {}).get("value"),
                "lastrevid": entity.get("lastrevid"),
                "ciks": sorted({c.zfill(10) for c in claim_values(entity, "P5531")
                                if c.isdigit()}),
                "isins": sorted(set(claim_values(entity, "P946")))}
    return entities


def columns(block: dict) -> list[tuple[str, str]]:
    return list(zip(block.get("form", []), block.get("filingDate", []), strict=False))


def schedules(block: dict) -> list[list[str]]:
    """Beneficial ownership reports about the issuer (Schedules 13G/13D): their cover page
    names the CUSIP of the class held."""
    forms, dates = block.get("form", []), block.get("filingDate", [])
    numbers, documents = block.get("accessionNumber", []), block.get("primaryDocument", [])
    return [[d, f, n, doc] for f, d, n, doc in zip(forms, dates, numbers, documents,
                                                   strict=False)
            if f.removesuffix("/A") in SCHEDULES and d >= HISTORY_FROM.isoformat()]


def sec_registrant(client: Client, cik: str) -> dict | None:
    """Name, former names, current tickers and the filing history of one CIK since 2015."""
    body = client.get(f"{SEC_SUBMISSIONS}CIK{cik}.json", 0.12)
    if body is None:
        return None
    recent = body.get("filings", {}).get("recent", {})
    filings, ownership = columns(recent), schedules(recent)
    older = body.get("filings", {}).get("files", [])
    for page in older:
        if page.get("filingTo", "") >= HISTORY_FROM.isoformat():
            block = client.get(SEC_SUBMISSIONS + page["name"], 0.12) or {}
            filings, ownership = filings + columns(block), ownership + schedules(block)
    dates = [d for _, d in filings] + [p["filingFrom"] for p in older if p.get("filingFrom")]
    return {"name": body.get("name"), "formerNames": body.get("formerNames", []),
            "tickers": body.get("tickers", []), "exchanges": body.get("exchanges", []),
            "firstFiling": min(dates) if dates else None,
            "lastFiling": max(d for _, d in filings) if filings else None,
            "periodic": sorted({d for form, d in filings
                                if form.removesuffix("/A") in PERIODIC
                                and d >= HISTORY_FROM.isoformat()}),
            "deregistration": sorted({f"{d} {form}" for form, d in filings
                                      if form in DEREGISTRATION}),
            "succession": sorted({d for form, d in filings if form in SUCCESSION}),
            "schedules": sorted(ownership)}


def sec_symbol(ticker: str) -> str:
    return ticker.upper().replace(".", "-")


def queries(row: dict, chosen: dict | None = None) -> list[str]:
    """EDGAR entity search texts for one interval: its name, its article title and the name of
    the registrant it currently points to, each also without corporate suffixes."""
    texts = [row.get("name", ""), row["companyLink"].split("#")[0].split(" (")[0]]
    if chosen:
        texts += [chosen.get("name") or ""] + [f["name"] for f in chosen.get("formerNames", [])]
    found = []
    for text in texts:
        text = " ".join(text.replace(",", " ").split())
        short = " ".join(w for w in text.split() if w.lower() not in SUFFIXES)
        for variant in (text, short):
            if len(variant) >= 3 and variant.lower() not in {f.lower() for f in found}:
                found.append(variant)
    return found


def search(client: Client, text: str) -> list[str]:
    body = client.get(SEC_SEARCH + urllib.parse.quote(text), 0.12) or {}
    hits = body.get("hits", {}).get("hits", [])
    return [str(h["_id"]).zfill(10) for h in hits[:SEARCH_HITS] if str(h.get("_id", "")).isdigit()]


def needs_search(row: dict, sources: dict, end: date) -> bool:
    """No direct or ticker candidate that fits, or every direct candidate registered later."""
    found = candidates(row, sources)
    begins = date.fromisoformat(row["from"])
    ends = date.fromisoformat(row["to"]) if row["to"] else end
    options = {c for cs in found.values() for c in cs}
    if not options:
        return True
    return all("REGISTRANT_AFTER_START" in fit(sources["registrants"].get(c), begins, ends)
               for c in options)


def fetch(intervals: dict[str, list[dict]], client: Client, reviews: Path = REVIEWS,
          earlier: dict | None = None) -> dict:
    """Wikidata items (reused from ``earlier`` when given), SEC's ticker map, the filing
    history of every candidate CIK, then EDGAR entity searches for what remains unresolved."""
    links = sorted({r["companyLink"] for rows in intervals.values() for r in rows
                    if r["companyLink"]})
    wikidata_reused = bool(earlier) and set(links) <= set(earlier["articles"])
    if earlier and wikidata_reused:
        items = {link: earlier["articles"][link] for link in links}
        entities = {q: earlier["entities"][q] for q in set(items.values()) if q}
    else:
        items = wikidata_items(client, links)
        entities = wikidata_entities(client, sorted({q for q in items.values() if q}))
    tickers = client.get(SEC_TICKERS, 0.12) or {}
    current = {sec_symbol(t["ticker"]): str(t["cik_str"]).zfill(10) for t in tickers.values()}
    symbols = {sec_symbol(r["symbol"]) for rows in intervals.values() for r in rows}
    reused = earlier or {}
    document = {"retrievedAt": None, "reusedFrom": reused.get("retrievedAt"),
                "licenses": {"wikipedia": "CC BY-SA 4.0", "wikidata": "CC0 1.0",
                             "sec": "public domain (U.S. government)"},
                "articles": items, "entities": entities,
                "secCurrentTickers": {s: current[s] for s in sorted(symbols) if s in current},
                "registrants": dict(reused.get("registrants", {})),
                "nameSearch": dict(reused.get("nameSearch", {})), "searchQueries": {},
                "responses": []}
    ciks = {c for e in entities.values() for c in e["ciks"]}
    ciks |= {r["cik"] for rows in intervals.values() for r in rows if r.get("cik")}
    ciks |= set(document["secCurrentTickers"].values())
    for entry in reviewed_entries(reviews, "identityReviews"):
        ciks |= {p["cik"] for p in entry["periods"]}
    registrants(client, document, ciks)
    end = latest_filing(document["registrants"])
    texts: set[str] = set()
    for index, rows in intervals.items():
        for row in rows:
            if needs_search(row, document, end):
                found = candidates(row, document)
                chosen = next((document["registrants"].get(c) for cs in found.values()
                               for c in cs), None)
                asked = queries(row, chosen)
                document["searchQueries"][f"{index}|{row['symbol']}|{row['from']}"] = asked
                texts |= set(asked)
    for text in sorted(texts - set(document["nameSearch"])):
        document["nameSearch"][text] = search(client, text)
    registrants(client, document, {c for hits in document["nameSearch"].values()
                                   for c in hits})
    superseded = (SEC_TICKERS,) + (() if wikidata_reused else ("wikipedia.org", "wikidata.org"))
    document["responses"] = [r for r in reused.get("responses", [])
                             if not any(x in r["url"] for x in superseded)] + client.responses
    document["retrievedAt"] = datetime.now(UTC).replace(microsecond=0).isoformat()
    return document


def registrants(client: Client, document: dict, ciks: set[str]) -> None:
    wanted = sorted(ciks - set(document["registrants"]))
    for number, cik in enumerate(wanted, start=1):
        document["registrants"][cik] = sec_registrant(client, cik)
        if number % 100 == 0:
            print(f"{number}/{len(wanted)} registrants", flush=True)


def latest_filing(found: dict) -> date:
    return max(date.fromisoformat(r["lastFiling"]) for r in found.values()
               if r and r["lastFiling"])


def write_sources(document: dict, path: Path) -> None:
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump(document, handle)


def read_sources(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


# --- assignment -----------------------------------------------------------------------------

def continuations(rows: list[dict], renames: list[dict]) -> tuple[dict[int, int],
                                                                   dict[int, int]]:
    """Intervals joined by a symbol change: the old ticker's interval ends on the day the new
    ticker's begins. Returns the successor and the predecessor of each, by row position."""
    ending = {(r["symbol"], r["to"]): i for i, r in enumerate(rows) if r["to"]}
    starting = {(r["symbol"], r["from"]): i for i, r in enumerate(rows)}
    successor, predecessor = {}, {}
    for rename in renames:
        before = ending.get((rename["old"], rename["effective"]))
        after = starting.get((rename["new"], rename["effective"]))
        if before is not None and after is not None:
            successor[before], predecessor[after] = after, before
    return successor, predecessor


def fit(registrant: dict | None, begins: date, ends: date) -> list[str]:
    """Flags of one CIK against one identity period [begins, ends)."""
    if registrant is None:
        return ["NO_SEC_DATA"]
    flags = []
    if registrant["firstFiling"] and date.fromisoformat(registrant["firstFiling"]) > begins:
        flags.append("REGISTRANT_AFTER_START")
    last = registrant["lastFiling"]
    if last and (ends - date.fromisoformat(last)).days > END_GRACE:
        flags.append("REGISTRANT_GONE_BEFORE_END")
    reports = [date.fromisoformat(d) for d in registrant["periodic"]]
    inside = [d for d in reports if begins <= d < ends]
    edges = [max(begins, HISTORY_FROM), *inside, ends]
    if any((b - a).days > PERIODIC_GAP for a, b in zip(edges, edges[1:], strict=False)):
        flags.append("PERIODIC_GAP")
    if "schedules" in registrant and (ends - max(begins, HISTORY_FROM)).days > PERIODIC_GAP \
            and not any(begins.isoformat() <= s[0] < ends.isoformat()
                        for s in registrant["schedules"]):
        flags.append("NO_OWNERSHIP_REPORTS")
    return flags


def candidates(row: dict, sources: dict) -> dict[str, list[str]]:
    """Direct CIK candidates of one interval by source."""
    found: dict[str, list[str]] = {}
    if not row["to"] and row.get("cik"):
        found["CURRENT_LIST"] = [row["cik"]]
    if not row["to"]:
        sec = sources["secCurrentTickers"].get(sec_symbol(row["symbol"]))
        if sec:
            found["SEC_CURRENT_TICKER"] = [sec]
    item = sources["articles"].get(row["companyLink"]) if row["companyLink"] else None
    if item and sources["entities"].get(item, {}).get("ciks"):
        found["WIKIDATA"] = sources["entities"][item]["ciks"]
    return found


def fallback(row: dict, sources: dict) -> list[str]:
    """The current holder of a closed interval's ticker (verified by the filing history)."""
    cik = sources["secCurrentTickers"].get(sec_symbol(row["symbol"])) if row["to"] else None
    return [cik] if cik else []


def choose(found: dict[str, list[str]], registrants: dict, begins: date, ends: date) -> str:
    """The candidate named by most sources, then the one that fits the period best (fewest
    flags), then the lowest CIK. A current member's CIK in the S&P list and SEC's map wins
    over an older Wikidata CIK even when it registered during the interval: the flag then
    asks for a split instead of hiding the newer issuer."""
    options = sorted({c for cs in found.values() for c in cs})
    return min(options, key=lambda c: (-sum(c in cs for cs in found.values()),
                                       len(fit(registrants.get(c), begins, ends)), c))


def assign(index: str, rows: list[dict], renames: list[dict], sources: dict, end: date,
           reviews: list[dict], flag_reviews: list[dict]) -> list[dict]:
    """Identity periods of every interval: CIK, source, candidates and flags."""
    registrants = sources["registrants"]
    direct = [candidates(r, sources) for r in rows]
    successor, predecessor = continuations(rows, renames)
    reviewed = {(r["symbol"], r["from"]): r for r in reviews if r["index"] == index}
    for key, review in reviewed.items():
        row = next((r for r in rows if (r["symbol"], r["from"]) == key), None)
        starts = [p["from"] for p in review["periods"]]
        if row is None:
            raise ValueError(f"Identity review matching no interval: {index} {key}")
        if starts[0] != row["from"] or starts != sorted(set(starts)) or (
                row["to"] and starts[-1] >= row["to"]) or not all(
                p["cik"] for p in review["periods"]):
            raise ValueError(f"Identity review periods outside the interval: {index} {key}")
    explained = {(r["symbol"], r["from"], r["flag"]) for r in flag_reviews
                 if r["index"] == index}
    plan: dict[int, tuple[list[dict], str]] = {}
    for i, row in enumerate(rows):
        begins = date.fromisoformat(row["from"])
        ends = date.fromisoformat(row["to"]) if row["to"] else end
        options = sorted({c for cs in direct[i].values() for c in cs})
        if (row["symbol"], row["from"]) in reviewed:
            plan[i] = (reviewed[(row["symbol"], row["from"])]["periods"], "REVIEW")
        elif options:
            plan[i] = ([{"from": row["from"], "cik": choose(direct[i], registrants, begins,
                                                             ends)}],
                       "+".join(sorted(direct[i])))
    pending = [i for i in range(len(rows)) if i not in plan]
    while pending:
        progress = True
        while progress:                         # chains of symbol changes, link by link
            progress = False
            for i in list(pending):
                if successor.get(i) in plan:
                    cik = plan[successor[i]][0][0]["cik"]
                elif predecessor.get(i) in plan:
                    cik = plan[predecessor[i]][0][-1]["cik"]
                else:
                    continue
                plan[i] = ([{"from": rows[i]["from"], "cik": cik}], "CONTINUATION")
                pending.remove(i)
                progress = True
        settled = []                            # then the current holder of the ticker
        for i in pending:
            row = rows[i]
            ends = date.fromisoformat(row["to"]) if row["to"] else end
            for cik in fallback(row, sources):
                if not fit(registrants.get(cik), date.fromisoformat(row["from"]), ends):
                    plan[i] = ([{"from": row["from"], "cik": cik}], "SEC_TICKER_NOW")
                    settled.append(i)
        if not settled:
            break
        pending = [i for i in pending if i not in settled]
    result = []
    for i, row in enumerate(rows):
        periods, source = plan.get(i, ([{"from": row["from"], "cik": ""}], ""))
        ends = date.fromisoformat(row["to"]) if row["to"] else end
        options = sorted({c for cs in direct[i].values() for c in cs})
        for number, period in enumerate(periods):
            last = number + 1 == len(periods)
            stops = ends if last else date.fromisoformat(periods[number + 1]["from"])
            flags = fit(registrants.get(period["cik"]), date.fromisoformat(period["from"]),
                        stops) if period["cik"] else ["NO_CIK"]
            if len(options) > 1 and source != "REVIEW":
                flags.append("SOURCES_DISAGREE")
            result.append({
                "index": index, "symbol": row["symbol"], "intervalFrom": row["from"],
                "intervalTo": row["to"], "from": period["from"],
                "to": row["to"] if last else stops.isoformat(), "cik": period["cik"],
                "source": source,
                "secName": (registrants.get(period["cik"]) or {}).get("name") or "",
                "name": row.get("name", ""), "companyLink": row["companyLink"],
                "candidates": json.dumps(direct[i], sort_keys=True),
                "flags": flags,
                "reviewed": [f for f in flags if (row["symbol"], row["from"], f) in explained]})
    return result


def propose(index: str, period: dict, sources: dict, end: date) -> dict | None:
    """What a reviewer could accept for a flagged period, from EDGAR's entity search:
    registrants that fit the whole interval, and for an issuer that registered during it a
    split at its succession filing with the predecessors that fit the part before."""
    open_flags = set(period["flags"]) - set(period["reviewed"]) - {"SOURCES_DISAGREE"}
    if not open_flags:
        return None
    registrants = sources["registrants"]
    key = f"{index}|{period['symbol']}|{period['intervalFrom']}"
    hits = []
    for text in sources.get("searchQueries", {}).get(key, []):
        hits += [c for c in sources.get("nameSearch", {}).get(text, []) if c not in hits]
    begins = date.fromisoformat(period["from"])
    ends = date.fromisoformat(period["to"]) if period["to"] else end

    def described(cik: str) -> dict:
        found = registrants.get(cik) or {}
        return {"cik": cik, "name": found.get("name"), "firstFiling": found.get("firstFiling"),
                "lastFiling": found.get("lastFiling")}

    proposal = {"index": index, "symbol": period["symbol"], "from": period["from"],
                "to": period["to"], "cik": period["cik"], "flags": sorted(open_flags),
                "whole": [described(c) for c in hits if c != period["cik"]
                          and not fit(registrants.get(c), begins, ends)]}
    chosen = registrants.get(period["cik"]) or {}
    if "REGISTRANT_AFTER_START" in open_flags and chosen:
        moments = [d for d in chosen.get("succession", []) if period["from"] < d]
        reports = [d for d in chosen.get("periodic", []) if period["from"] < d]
        at = (moments or reports or [chosen["firstFiling"]])[0]
        proposal["split"] = {
            "at": at, "basis": "SUCCESSION_FILING" if moments else "FIRST_PERIODIC_REPORT",
            "before": [described(c) for c in hits if c != period["cik"]
                       and not fit(registrants.get(c), begins, date.fromisoformat(at))]}
    return proposal


# --- CUSIP ----------------------------------------------------------------------------------

def cusip_valid(code: str) -> bool:
    """Nine characters ending in the check digit, with at least two digits before it."""
    if len(code) != 9 or not code[8].isdigit() or sum(c.isdigit() for c in code[:8]) < 2 \
            or code == "000000000":
        return False
    total = 0
    for position, char in enumerate(code[:8]):
        if char.isdigit():
            value = int(char)
        elif "A" <= char <= "Z":
            value = ord(char) - 55
        else:
            return False
        value *= 2 if position % 2 else 1
        total += value // 10 + value % 10
    return (10 - total % 10) % 10 == int(code[8])


def cover_text(document: str) -> str:
    text = html.unescape(re.sub(r"<[^>]+>", " ", document)).replace("\xa0", " ")
    return " ".join(text.split())


def cover_issuer(document: str) -> str | None:
    """The issuer a Schedule 13G/13D is about: its XML field, the text before the
    "(Name of Issuer)" label of the cover, or Item 1(a)."""
    tag = ISSUER_TAG.search(document)
    if tag:
        return html.unescape(tag.group(1)).strip()
    text = cover_text(document)
    label = ISSUER_LABEL.search(text)
    if label:
        before = text[max(0, label.start() - 160):label.start()]
        cut = max((before.rfind(d) + len(d) if d in before else 0)
                  for d in (")", "*", ":", "1934"))
        name = before[cut:].strip(" .,;")
        if len(name) >= 3:
            return name
    item = ISSUER_ITEM.search(text)
    return item.group(1).strip(" .,;") if item else None


def name_words(text: str) -> list[str]:
    plain = re.sub(r"[^a-z0-9 ]", " ", text.lower().replace("&", " and "))
    return [w for w in plain.split() if w not in NAME_STOP and len(w) > 1]


def issuer_matches(issuer: str | None, registrant: dict) -> bool:
    """Whether a cover's issuer is the registrant (current or former name): the same first
    word and a third of the words, or most of the words. A company's filing list also holds
    the reports it filed about others as a holder (Amgen on BeiGene)."""
    mine = name_words(issuer or "")
    if not mine:
        return False
    for name in [registrant.get("name") or ""] + [f["name"] for f in
                                                  registrant.get("formerNames", [])]:
        theirs = name_words(name)
        if theirs:
            overlap = len(set(mine) & set(theirs)) / len(set(mine) | set(theirs))
            if overlap >= 0.6 or (mine[0] == theirs[0] and overlap >= 0.34) or (
                    set(theirs) <= set(mine) and (len(theirs) >= 2 or len(theirs[0]) >= 5)):
                return True
    return False


def cover_cusips(document: str) -> list[str]:
    """CUSIPs named on a Schedule 13G/13D cover page: in an XML field, or near the word
    CUSIP in the text; only codes whose check digit is right."""
    found = [c.upper() for c in CUSIP_TAG.findall(document)]
    text = cover_text(document)
    for mention in re.finditer("cusip", text, re.IGNORECASE):
        window = text[max(0, mention.start() - 150):mention.end() + 150]
        found += ["".join(m) for m in CUSIP_TEXT.findall(window)]
    return list(dict.fromkeys(c for c in found if cusip_valid(c)))


def pick(filings: list[list[str]], begins: str, ends: str, count: int,
         cik: str = "") -> list[list[str]]:
    """Up to ``count`` filings spread over [begins, ends), Schedules 13G first, then 13D.
    A filing whose accession number starts with the CIK was submitted by the company itself:
    a report on its own holdings of another issuer (JPMorgan, Amgen), skipped."""
    inside = [f for f in filings if begins <= f[0] < ends and not (cik and f[2].startswith(cik))]

    def spread(group: list[list[str]], wanted: int) -> list[list[str]]:
        if len(group) <= wanted:
            return group
        step = (len(group) - 1) / (wanted - 1) if wanted > 1 else 0
        return [group[round(i * step)] for i in range(wanted)]

    chosen = spread([f for f in inside if "13G" in f[1]], count)
    chosen += spread([f for f in inside if "13G" not in f[1]], count - len(chosen))
    return sorted(chosen)


def read_identity(directory: Path) -> list[dict]:
    periods = []
    for prefix, _, _ in INDICES.values():
        with (directory / f"{prefix}-identity.csv").open(encoding="utf-8",
                                                          newline="") as handle:
            periods += list(csv.DictReader(handle))
    return periods


def covers(client: Client, periods: list[dict], registrants: dict, end: date,
           earlier: dict | None = None, checkpoint=None, workers: int = 1) -> dict:
    """The CUSIPs on the cover pages of beneficial ownership reports about each period's
    issuer, filed during the period. Pages read in ``earlier`` are kept; a page that keeps
    failing is recorded with its HTTP status and read again by the next run. ``checkpoint``
    receives the document every 250 pages. With several ``workers`` request starts stay
    ``COVER_SPACING`` seconds apart, well under SEC's ten requests a second."""
    wanted = {}
    for period in periods:
        found = registrants.get(period["cik"]) if period["cik"] else None
        if found:
            for filing in pick(found.get("schedules", []), period["from"],
                               period["to"] or end.isoformat(), COVERS_PER_PERIOD,
                               period["cik"]):
                wanted.setdefault(filing[2], (period["cik"], filing))
    kept = {a: p for a, p in (earlier or {}).get("covers", {}).items()
            if a in wanted and "error" not in p and "text" in p}
    document = {"retrievedAt": None, "license": "public domain (U.S. government)",
                "covers": dict(kept), "responses": list((earlier or {}).get("responses", []))}
    todo = sorted(set(wanted) - set(kept))
    lock, last = threading.Lock(), [0.0]

    def read(accession: str) -> dict:
        cik, filing = wanted[accession]
        url = f"{SEC_ARCHIVES}{int(cik)}/{accession.replace('-', '')}/{filing[3]}"
        page = {"cik": cik, "date": filing[0], "form": filing[1], "url": url}
        if workers > 1:
            with lock:
                wait = last[0] + COVER_SPACING - time.monotonic()
                if wait > 0:
                    client.sleep(wait)
                last[0] = time.monotonic()
        try:
            raw = client.raw(url, 0.12 if workers == 1 else 0)
            if raw is not None:
                document = raw.decode("utf-8", errors="replace")
                page.update(issuer=cover_issuer(document), cusips=cover_cusips(document),
                            text=cover_text(document)[:COVER_TEXT])
            else:
                page["cusips"] = None
        except (urllib.error.URLError, TimeoutError) as error:
            page["error"] = str(getattr(error, "code", "") or error)
        return page

    failures = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for number, (accession, page) in enumerate(zip(todo, pool.map(read, todo),
                                                       strict=True), start=1):
            document["covers"][accession] = page
            failures = failures + 1 if "error" in page else 0
            if failures >= 20:
                pool.shutdown(cancel_futures=True)
                raise RuntimeError("SEC keeps failing; rerun with --earlier to resume")
            if number % 250 == 0:
                print(f"{number}/{len(todo)} cover pages", flush=True)
                if checkpoint:
                    checkpoint(document)
    document["responses"] += client.responses
    document["retrievedAt"] = datetime.now(UTC).replace(microsecond=0).isoformat()
    return document


def provider_cusips(rows: list[dict], renames: list[dict], anchor: str) -> dict:
    """Dated CUSIPs known without the cover pages: the new CUSIP of an Alpaca symbol change,
    for the interval it begins (its old CUSIP is often already the new one: CTL, UTX), and
    the US or Canadian ISIN of a current member, as of the list's date."""
    known: dict[tuple[str, str], dict[str, list[str]]] = {}
    for rename in renames:
        for row in rows:
            if row["symbol"] == rename["new"] and row["from"] == rename["effective"] \
                    and cusip_valid(rename.get("new_cusip") or ""):
                known.setdefault((row["symbol"], row["from"]), {})["ALPACA_SYMBOL_CHANGE"] = [
                    rename["new_cusip"], rename["effective"]]
    for row in rows:
        isin = row.get("isin") or ""
        if isin[:2] in ("US", "CA") and len(isin) == 12 and cusip_valid(isin[2:11]):
            known.setdefault((row["symbol"], row["from"]), {})["CURRENT_ISIN"] = [isin[2:11],
                                                                                 anchor]
    return known


def cusip_of(pages: list[dict], known: dict[str, list[str]], shared: bool) -> dict:
    """CUSIP timeline of one identity period, from the covers about its issuer and the dated
    provider CUSIPs, and its status: SINGLE, SEQUENTIAL (changed during the period), CONCURRENT
    (several classes at once), SHARED_CIK (another member class has the same issuer, so a cover
    does not say which class), PROVIDER (no cover; Alpaca or ISIN only) or NONE. A provider
    CUSIP absent from the covers is flagged when the nearest cover, within 400 days, names
    another."""
    observed: dict[str, dict] = {}
    for page in pages:
        for code in page["cusips"] or []:
            entry = observed.setdefault(code, {"dates": [], "covers": 0, "sources": set()})
            entry["dates"].append(page["date"])
            entry["covers"] += 1
            entry["sources"].add("SCHEDULE_13G_13D")
    covered = {c: sorted(e["dates"]) for c, e in observed.items()}
    for source, (code, day) in known.items():
        entry = observed.setdefault(code, {"dates": [], "covers": 0, "sources": set()})
        entry["dates"].append(day)
        entry["sources"].add(source)
    timeline = [{"cusip": c, "firstSeen": min(e["dates"]), "lastSeen": max(e["dates"]),
                 "covers": e["covers"], "sources": sorted(e["sources"])}
                for c, e in sorted(observed.items(), key=lambda x: (min(x[1]["dates"]), x[0]))]
    flags = []
    for code, day in known.values():
        dates = [(d, c) for c, ds in covered.items() for d in ds]
        if not dates or code in covered:
            continue
        gap = min(abs((date.fromisoformat(d) - date.fromisoformat(day)).days) for d, _ in dates)
        if gap <= PERIODIC_GAP:
            flags.append("CUSIP_SOURCES_DISAGREE")
            break
    providers = sorted({code for code, _ in known.values()})
    if shared:
        status, cusip = "SHARED_CIK", providers[0] if len(providers) == 1 else ""
    elif len(timeline) == 1:
        status = "SINGLE" if timeline[0]["covers"] else "PROVIDER"
        cusip = timeline[0]["cusip"]
    elif timeline and all(a["lastSeen"] < b["firstSeen"]
                          for a, b in zip(timeline, timeline[1:], strict=False)):
        status, cusip = "SEQUENTIAL", ""
    elif timeline:
        status, cusip = "CONCURRENT", ""
    else:
        status, cusip = "NONE", ""
    return {"cusip": cusip, "cusipStatus": status, "cusipTimeline": json.dumps(timeline),
            "cusipFlags": flags}


# --- report ---------------------------------------------------------------------------------

def changes_from_csv(path: Path) -> list[Change]:
    with path.open(encoding="utf-8", newline="") as handle:
        return [Change(index=r["index"], row=int(r["row"]),
                       effective=date.fromisoformat(r["effective"]) if r["effective"] else None,
                       date_text=r["date_text"], added=r["added"], added_name=r["added_name"],
                       added_link=r["added_link"] or None, removed=r["removed"],
                       removed_name=r["removed_name"], removed_link=r["removed_link"] or None,
                       reason=r["reason"]) for r in csv.DictReader(handle)]


def build(directory: Path, sources: dict, output: Path, reviews: Path = REVIEWS,
          cover_pages: dict | None = None) -> dict:
    intervals = read_intervals(directory)
    validation = json.loads((directory / "validation.json").read_text(encoding="utf-8"))
    start = date.fromisoformat(validation["historyStart"])
    identity_reviews = reviewed_entries(reviews, "identityReviews")
    flag_reviews = reviewed_entries(reviews, "identityFlagReviews")
    end = latest_filing(sources["registrants"])
    output.mkdir(parents=True, exist_ok=True)
    report = {"sources": {"retrievedAt": sources["retrievedAt"],
                          "licenses": sources["licenses"],
                          "articles": len(sources["articles"]),
                          "articlesWithItem": sum(1 for q in sources["articles"].values() if q),
                          "itemsWithCik": sum(1 for e in sources["entities"].values()
                                              if e["ciks"]),
                          "registrants": len(sources["registrants"]),
                          "responses": len(sources["responses"])},
              "end": end.isoformat(), "indices": {}}
    used = set()
    for index, rows in intervals.items():
        data = validation["indices"][index]
        periods = assign(index, rows, data["renamesApplied"], sources, end, identity_reviews,
                         flag_reviews)
        if cover_pages is not None:
            known = provider_cusips(rows, data["renamesApplied"], data["anchor"])
            cover_urls: set[str] = set()
            by_cik: dict[str, list[dict]] = {}
            for page in cover_pages["covers"].values():
                if "error" not in page and issuer_matches(
                        page.get("issuer"), sources["registrants"].get(page["cik"]) or {}):
                    by_cik.setdefault(page["cik"], []).append(page)
            for period in periods:
                stops = period["to"] or end.isoformat()
                pages = [x for x in by_cik.get(period["cik"], [])
                         if period["from"] <= x["date"] < stops]
                cover_urls |= {x["url"] for x in pages}
                shared = any(o is not period and o["cik"] == period["cik"]
                             and o["from"] < stops and period["from"] < (o["to"] or end.isoformat())
                             for o in periods)
                given = known.get((period["symbol"], period["intervalFrom"]), {})
                given = {k: v for k, v in given.items()       # the period the code dates
                         if (k == "CURRENT_ISIN" and not period["to"])
                         or (k == "ALPACA_SYMBOL_CHANGE"
                             and period["from"] == period["intervalFrom"])}
                period.update(cusip_of(pages, given, shared))
        used |= {(p["index"], p["symbol"], p["intervalFrom"], f) for p in periods
                 for f in p["reviewed"]}
        prefix, _, companies = INDICES[index]
        keyed = [{"symbol": p["symbol"], "from": p["from"], "to": p["to"],
                  "companyKey": p["cik"] or f"ticker:{p['symbol']}"} for p in periods]
        changes = changes_from_csv(directory / f"{prefix}-changes.csv")
        deviations = company_deviations(keyed, changes, companies, start,
                                        date.fromisoformat(data["anchor"]))
        count_reviews = load_count_reviews(index, reviews)
        for position, period in enumerate(deviations):
            period["explanation"] = explain(period, companies, count_reviews,
                                            deviations[position - 1] if position else None)
        flagged = [p for p in periods if p["flags"]]
        current = [p for p in periods if not p["intervalTo"]]
        proposals = [x for p in flagged if (x := propose(index, p, sources, end))]
        report["indices"][index] = {
            "intervals": len(rows), "identityPeriods": len(periods),
            "withCik": sum(1 for p in periods if p["cik"]),
            "bySource": dict(Counter(p["source"] for p in periods).most_common()),
            "currentListVersusSec": dict(Counter(
                "AGREE" if json.loads(p["candidates"]).get("CURRENT_LIST")
                == json.loads(p["candidates"]).get("SEC_CURRENT_TICKER") else "DIFFER"
                for p in current if "CURRENT_LIST" in json.loads(p["candidates"]))),
            "flags": dict(Counter(f for p in flagged for f in p["flags"]).most_common()),
            "unexplained": [p for p in flagged if set(p["flags"]) - set(p["reviewed"])
                            - {"SOURCES_DISAGREE"}],
            "sourcesDisagree": [p for p in periods if "SOURCES_DISAGREE" in p["flags"]],
            "proposals": proposals,
            "cusip": None if cover_pages is None else {
                "coversUsed": len(cover_urls),
                "withCusip": sum(1 for p in periods if p["cusip"]),
                "byStatus": dict(Counter(p["cusipStatus"] for p in periods).most_common()),
                "flags": dict(Counter(f for p in periods for f in p["cusipFlags"])),
                "disagree": [p for p in periods if p["cusipFlags"]]},
            "monthEndCompanies": company_counts(keyed, month_ends(start, date.fromisoformat(
                data["anchor"]))),
            "companyCountDeviations": deviations}
        with (output / f"{prefix}-identity.csv").open("w", encoding="utf-8",
                                                     newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(periods[0].keys()),
                                    lineterminator="\n")
            writer.writeheader()
            writer.writerows({**p, "flags": "|".join(p["flags"]),
                              "reviewed": "|".join(p["reviewed"]),
                              **({"cusipFlags": "|".join(p["cusipFlags"])}
                                 if "cusipFlags" in p else {})} for p in periods)
    stale = {(r["index"], r["symbol"], r["from"], r["flag"]) for r in flag_reviews} - used
    if stale:
        raise ValueError(f"Identity flag reviews matching no flag: {sorted(stale)}")
    (output / "identity.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def summarize(report: dict) -> dict:
    summary = {"sources": report["sources"], "end": report["end"]}
    for index, data in report["indices"].items():
        companies = data["monthEndCompanies"].values()
        summary[index] = {
            **{k: data[k] for k in ("intervals", "identityPeriods", "withCik", "bySource",
                                    "flags")},
            "unexplained": len(data["unexplained"]),
            "sourcesDisagree": len(data["sourcesDisagree"]),
            "companiesRange": [min(companies), max(companies)],
            "unexplainedCompanyCounts": sum(1 for p in data["companyCountDeviations"]
                                            if p["explanation"] is None)}
        if data["cusip"]:
            summary[index]["cusip"] = {k: v for k, v in data["cusip"].items() if k != "disagree"}
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    retrieve = commands.add_parser("fetch")
    retrieve.add_argument("--intervals", type=Path, required=True)
    retrieve.add_argument("--output", type=Path, required=True)
    retrieve.add_argument("--earlier", type=Path,
                          help="an earlier sources file of the same day whose answers are "
                               "reused; only what it lacks is fetched")
    built = commands.add_parser("build")
    built.add_argument("--intervals", type=Path, required=True)
    built.add_argument("--sources", type=Path, required=True)
    built.add_argument("--output", type=Path, required=True)
    built.add_argument("--covers", type=Path, help="cover pages read by the covers command")
    pages = commands.add_parser("covers")
    pages.add_argument("--identity", type=Path, required=True,
                       help="the output directory of build")
    pages.add_argument("--sources", type=Path, required=True)
    pages.add_argument("--output", type=Path, required=True)
    pages.add_argument("--earlier", type=Path, help="a partial covers file to resume")
    pages.add_argument("--workers", type=int, default=4)
    for command in (retrieve, built):
        command.add_argument("--reviews", type=Path, default=REVIEWS)
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    if args.command in ("fetch", "covers"):
        from .publication.monthly import read_env
        agent = read_env().get("SEC_USER_AGENT", "").strip()
        if not agent:
            raise SystemExit("SEC_USER_AGENT is required by SEC for data.sec.gov requests")
    if args.command == "covers":
        sources = read_sources(args.sources)
        earlier = read_sources(args.earlier) if args.earlier else None
        document = covers(Client(agent), read_identity(args.identity), sources["registrants"],
                          latest_filing(sources["registrants"]), earlier,
                          lambda d: write_sources(d, args.output), args.workers)
        write_sources(document, args.output)
        print(f"{len(document['covers'])} cover pages, "
              f"{sum(1 for c in document['covers'].values() if c.get('cusips'))} with a CUSIP, "
              f"{sum(1 for c in document['covers'].values() if 'error' in c)} failed")
        return
    if args.command == "fetch":
        earlier = read_sources(args.earlier) if args.earlier else None
        document = fetch(read_intervals(args.intervals), Client(agent), args.reviews, earlier)
        write_sources(document, args.output)
        print(f"{len(document['articles'])} articles, {len(document['entities'])} items, "
              f"{len(document['registrants'])} registrants, {len(document['responses'])} "
              "responses")
        return
    report = build(args.intervals, read_sources(args.sources), args.output, args.reviews,
                   read_sources(args.covers) if args.covers else None)
    print(json.dumps(summarize(report), indent=2))


if __name__ == "__main__":
    main()
