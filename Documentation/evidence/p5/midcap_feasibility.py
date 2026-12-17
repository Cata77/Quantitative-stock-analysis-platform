"""P5: can the cash formula be tested on mid-size companies, 2017-2022, from free sources?

Reads the Wikipedia list of S&P 400 companies (month-end revisions and the changes table of a
pinned revision), the S&P 600 list, and Alpaca monthly bars for a sample of former S&P 400
members. Writes counts, dates and month spans only: no prices. Run from the repository root:

  $env:PYTHONPATH = "research-engine/src"
  python Documentation/evidence/p5/midcap_feasibility.py <download-dir> infrastructure/.env `
      > report.json
"""
import collections
import json
import random
import sys
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

from quant_research.membership_history import clean, parse_date, symbol, wikitables
from quant_research.sector_history import Wiki, cutoff, listed, live_at, month_ends, parse_revisions

PAGES = {"SP400": "List of S&P 400 companies", "SP600": "List of S&P 600 companies"}
PINNED = 1391183195                     # S&P 400 list, 2026-12-12T21:41:07Z: the changes table read
FROM, THROUGH = date(2016, 12, 1), date(2022, 12, 31)
SAMPLE, SEED = 40, 1
BARS = "https://data.alpaca.markets/v2/stocks/bars"


def norm(ticker: str) -> str:
    return ticker.strip().upper().replace(".", "-").replace("/", "-")


def members(text: str) -> set[str] | None:
    """Tickers of the constituents table; older revisions name the columns differently."""
    for rows in wikitables(text).values():
        if not rows:
            continue
        head = [h for c in rows[0] for h in clean(c.text).lower().split("||")]
        if not any("gics" in h for h in head):
            continue
        tick = next((i for i, h in enumerate(head) if "ticker" in h or h.strip() == "symbol"), 0)
        found = {norm(symbol(r[tick].text)) for r in rows[1:]
                 if r and not all(c.header for c in r) and len(r) > tick and symbol(r[tick].text)}
        if len(found) > 300:
            return found
    return None


def changes(text: str) -> list[tuple[date, str, str, str]]:
    """(date, added, removed, reason); a row without a date shares the one above (rowspan)."""
    found, current = [], None
    for row in wikitables(text)["changes"][1:]:
        cells = [c.text for c in row]
        if not cells or all(c.header for c in row):
            continue
        if len(cells) >= 5 and (day := parse_date(clean(cells[0]))):
            current, cells = day, cells[1:]
        if current is None or len(cells) < 3:
            continue
        found.append((current, norm(symbol(cells[0])), norm(symbol(cells[2])),
                      clean(" ".join(cells[4:])).lower()))
    return found


def month_end_lists(wiki: Wiki, directory: Path) -> dict[str, dict[str, dict]]:
    months = month_ends(FROM, THROUGH)
    result = {}
    for key, title in PAGES.items():
        revisions = [r for raw in wiki.history(title, cutoff(months[0])) for r in listed(raw)]
        chosen = {m: live_at(revisions, cutoff(m)) for m in months}
        ids = sorted({r["revid"] for r in chosen.values() if r})
        texts = {}
        for i in range(0, len(ids), 10):
            raw = wiki.contents(ids[i:i + 10])
            (directory / f"{key}-{i // 10}.json").write_bytes(raw)
            texts.update(parse_revisions(raw))
        result[key] = {m.isoformat(): {"revid": r["revid"], "timestamp": r["timestamp"],
                                       "members": members(texts[r["revid"]]["text"])}
                       for m, r in chosen.items() if r}
    return result


def alpaca_sample(removed: list[tuple[str, str]], env_file: Path) -> dict:
    env = dict(line.split("=", 1) for line in env_file.read_text(encoding="utf-8").splitlines()
               if "=" in line and not line.lstrip().startswith("#"))
    headers = {"APCA-API-KEY-ID": env["ALPACA_API_KEY_ID"].strip().strip('"'),
               "APCA-API-SECRET-KEY": env["ALPACA_API_SECRET_KEY"].strip().strip('"')}
    rows = []
    for day, ticker in random.Random(SEED).sample(removed, min(SAMPLE, len(removed))):
        query = urllib.parse.urlencode({"symbols": ticker, "timeframe": "1Month",
                                        "start": "2016-01-01", "end": "2023-01-01",
                                        "adjustment": "raw", "feed": "sip", "limit": 10000})
        request = urllib.request.Request(f"{BARS}?{query}", headers=headers)
        with urllib.request.urlopen(request, timeout=60) as response:
            bars = json.load(response).get("bars", {}).get(ticker, [])
        # Zero-volume bars follow a delisting: they are not trades.
        traded = [b["t"][:7] for b in bars if b.get("v", 0) > 0]
        rows.append({"removed": day, "ticker": ticker, "tradedMonths": len(traded),
                     "first": traded[0] if traded else None,
                     "last": traded[-1] if traded else None})
    return {"sampled": len(rows), "withTrades": sum(r["tradedMonths"] > 0 for r in rows),
            "rows": sorted(rows, key=lambda r: r["removed"])}


def main(directory: Path, env_file: Path) -> dict:
    directory.mkdir(parents=True, exist_ok=True)
    wiki = Wiki()
    pinned = wiki.get({"action": "query", "prop": "revisions", "revids": str(PINNED),
                       "rvslots": "main", "rvprop": "ids|timestamp|content"})
    (directory / "SP400-pinned.json").write_bytes(pinned)
    pinned_revision = json.loads(pinned)["query"]["pages"][0]["revisions"][0]
    table = changes(pinned_revision["slots"]["main"]["content"])
    lists = month_end_lists(wiki, directory)

    monthly = {}
    for key, months in lists.items():
        previous, rows = None, {}
        for month, revision in months.items():
            current = revision["members"]
            rows[month] = {"revision": revision["timestamp"],
                           "members": len(current) if current else None,
                           "added": len(current - previous) if current and previous else None,
                           "removed": len(previous - current) if current and previous else None}
            previous = current
        monthly[key] = rows

    # Backward from the last 2022 list: undo each dated change, compare with each older list.
    sp400 = {r["timestamp"]: r["members"] for r in lists["SP400"].values() if r["members"]}
    anchor = max(t for t in sp400 if t <= "2023-01-02")
    rebuilt, since = set(sp400[anchor]), date.fromisoformat(anchor[:10])
    backward = []
    for stamp in sorted((t for t in sp400 if t < anchor), reverse=True):
        day = date.fromisoformat(stamp[:10])
        for _, added, removed, _ in sorted((c for c in table if day < c[0] <= since), reverse=True):
            rebuilt.discard(added)
            if removed:
                rebuilt.add(removed)
        since, listed_then = day, sp400[stamp]
        backward.append({"revision": stamp, "rebuilt": len(rebuilt), "listed": len(listed_then),
                         "onlyRebuilt": len(rebuilt - listed_then),
                         "onlyListed": len(listed_then - rebuilt)})

    window = [c for c in table if date(2017, 1, 1) <= c[0] <= THROUGH]
    tickers = set().union(*sp400.values()) | {t for c in window for t in c[1:3] if t}
    removed = sorted({(c[0].isoformat(), c[2]) for c in table
                      if 2017 <= c[0].year <= 2020 and c[2]})
    return {
        "pinnedRevision": PINNED,
        "changesByYear": dict(sorted(collections.Counter(c[0].year for c in table).items())),
        "changes2017to2022": len(window),
        "distinctTickers2016to2022": len(tickers),
        "monthEndLists": monthly,
        "backwardReconstruction": backward,
        "alpacaRemoved2017to2020": alpaca_sample(removed, env_file),
    }


if __name__ == "__main__":
    print(json.dumps(main(Path(sys.argv[1]), Path(sys.argv[2])), indent=1))
