"""The public repository must not carry Alpaca market data (Documentation/evidence/p4/README.md).

Alpaca's terms forbid redistributing prices and values from which a price can be recalculated
(market capitalization, ratios to it). Evidence and reference data keep dates, counts, ratios
of two prices and normalized scores instead. Removed values read "REDACTED".
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCANNED = ("Documentation", "infrastructure/reference-data", "research-engine/fixtures")
# Synthetic model fixtures: invented instruments and round prices.
SYNTHETIC = re.compile(r"^research-engine/fixtures/model-v1")
# Part of the frozen model 1.7.0 (research-engine/fixtures/model-v1/freeze.json): changing it
# breaks the freeze that monthly publication verifies. It leaves with the next model version.
FROZEN = {"research-engine/fixtures/preparation-v4/canonical.json"}

PRICE_KEYS = {
    "close", "open", "high", "low", "vwap", "price", "lastprice", "closeprice", "rawclose",
    "adjustedclose", "momentumold", "momentumrecent", "high52w", "low52w", "marketcap",
    "enterprisevalue", "pricetoearnings", "pricetosales", "pricetobook", "pricetofreecashflow",
    "evtoebit", "freecashflowyield", "dividendyield", "earningsyield", "fcfyield", "bookmarket",
    "tangiblebook", "netpayout", "ebitev", "ebitdareyield", "ffoyield", "affoyield",
}
VALUE_HOLDERS = {"value", "before", "after", "published", "recomputed", "current", "previous"}
COUNTS = re.compile(r"(available|warnings|cohorts|counts?)$")
PRICE_TEXT = re.compile(r"\((?:close|open) \d|instead of the raw \d|closes? (?:fall )?from \d"
                        r"|\bclose \d+(?:\.\d+)? USD\b|about \d+(?:\.\d+)? USD until"
                        # Romanian prose: "P/E 12,34 = …", "cotații OTC de ~0,12 USD",
                        # "(de la 2020-01-02, 12,34 USD"
                        r"|\bP/E \d|cotații[^.;)]*\d+,\d+ USD|\d{4}-\d{2}-\d{2}, ~?\d+,\d+ USD")


def norm(key):
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def normalized_score(parent, index):
    """Slot 0 of [normalized score, reason, cohort, raw value] in the P3 comparisons."""
    return (index == 0 and isinstance(parent, list) and len(parent) == 4
            and all(v is None or isinstance(v, str) for v in parent[1:3]))


def price_numbers(node, trail=(), parent=None, index=None):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from price_numbers(value, (*trail, key), node, key)
    elif isinstance(node, list):
        for position, value in enumerate(node):
            yield from price_numbers(value, trail, node, position)
    elif isinstance(node, (int, float)) and not isinstance(node, bool):
        keys = [norm(k) for k in trail]
        if not keys or any(COUNTS.search(k) for k in keys) or normalized_score(parent, index):
            return
        key = keys[-1] if keys[-1] not in VALUE_HOLDERS or len(keys) < 2 else keys[-2]
        if key in PRICE_KEYS:
            yield "/".join(map(str, trail)), node


def strings(node):
    if isinstance(node, dict):
        for value in node.values():
            yield from strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from strings(value)
    elif isinstance(node, str):
        yield node


def scanned_files():
    for folder in SCANNED:
        for path in sorted((ROOT / folder).rglob("*")):
            name = path.relative_to(ROOT).as_posix()
            if path.suffix in (".json", ".md") and not SYNTHETIC.match(name) and name not in FROZEN:
                yield name


@pytest.mark.parametrize("name", list(scanned_files()))
def test_no_market_data(name):
    path = ROOT / name
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        tree = json.loads(text)
        assert list(price_numbers(tree))[:3] == [], name
        assert [s for s in strings(tree) if PRICE_TEXT.search(s)][:3] == [], name
    else:
        assert PRICE_TEXT.findall(text) == [], name


def test_the_scan_finds_prices():
    sample = {"market": {"price": {"value": 100.0}}, "banks": [{"metrics": {
        "earnings_yield": [1.0, None, "PROFILE:BANK", 0.5]}}],
        "fallback_warnings": {"fcf_yield": 20}}
    assert list(price_numbers(sample)) == [("market/price/value", 100.0),
                                           ("banks/metrics/earnings_yield", 0.5)]
    assert PRICE_TEXT.search("BBB first traded 2020-01-02 (open 12.5, ratio 1.25)")
    assert not PRICE_TEXT.search("BBB first traded 2020-01-02 (open-to-last-close ratio 1.25)")
