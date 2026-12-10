"""Alpaca bars against membership intervals: retrieval, coverage checks and flags."""

import io
import urllib.error
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from quant_research import membership_bars as mb


def sessions(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


CALENDAR = sessions(date(2024, 1, 1), date(2024, 3, 29))


def interval(symbol="ABC", begins="2024-01-15", ends="2024-03-01", reason=""):
    return {"index": "SP500", "symbol": symbol, "from": begins, "to": ends, "name": "Abc",
            "removalReason": reason}


def closes(days, price=50.0):
    return {d: price for d in days}


def between(begins: str, ends: str) -> list[date]:
    return [d for d in CALENDAR if date.fromisoformat(begins) <= d < date.fromisoformat(ends)]


def test_symbol_ranges_cover_every_interval_with_a_margin():
    rows = [interval("ABC", "2016-01-01", "2016-06-01"), interval("ABC", "2020-01-10", ""),
            interval("XYZ", "2024-02-01", "2024-03-01")]
    ranges = mb.symbol_ranges(rows, date(2026, 12, 9))
    assert ranges["ABC"] == (date(2016, 1, 1), date(2026, 12, 9))
    assert ranges["XYZ"] == (date(2024, 1, 2), date(2024, 3, 31))


def test_a_fully_traded_interval_has_no_flags():
    finding = mb.check_interval(interval(), CALENDAR, closes(CALENDAR), CALENDAR[-1])
    assert finding["flags"] == [] and finding["sessions"] == finding["withBars"] == 34
    assert (finding["firstBar"], finding["lastBar"]) == ("2024-01-15", "2024-02-29")
    assert finding["tradedAfterRemoval"] == mb.GAP_TOLERANCE + 1


def test_late_start_early_end_and_gaps_are_flagged():
    days = between("2024-01-25", "2024-02-20")
    days = [d for d in days if not date(2024, 2, 1) <= d <= date(2024, 2, 9)]
    finding = mb.check_interval(interval(), CALENDAR, closes(days), CALENDAR[-1])
    assert finding["flags"] == ["LATE_START", "EARLY_END", "GAP"]
    assert (finding["missingAtStart"], finding["missingAtEnd"], finding["longestGap"]) == (
        8, 8, 7)
    assert finding["tradedAfterRemoval"] == 0


def test_edges_within_tolerance_are_not_flagged():
    days = between("2024-01-18", "2024-02-27")
    finding = mb.check_interval(interval(), CALENDAR, closes(days), CALENDAR[-1])
    assert finding["flags"] == [] and finding["missingAtStart"] == 3


def test_price_jumps_and_open_intervals():
    days = between("2024-01-15", "2024-03-30")
    prices = {d: (10.0 if d < date(2024, 2, 15) else 42.0) for d in days}
    finding = mb.check_interval(interval(ends=""), CALENDAR, prices, CALENDAR[-1])
    assert finding["flags"] == ["JUMP"] and finding["tradedAfterRemoval"] is None
    assert finding["jumps"] == [{"date": "2024-02-15", "from": 10.0, "to": 42.0}]


def test_no_bars_and_no_sessions():
    assert mb.check_interval(interval(), CALENDAR, {}, CALENDAR[-1])["flags"] == ["NO_BARS"]
    assert mb.check_interval(interval(begins="2025-01-01", ends="2025-02-01"), CALENDAR, {},
                             CALENDAR[-1]) is None


def test_acquisition_notes_explain_without_flagging():
    row = interval(reason="Abc was acquired by Xyz.")
    finding = mb.check_interval(row, CALENDAR, closes(CALENDAR), CALENDAR[-1])
    assert (finding["flags"], finding["notes"]) == ([], ["ACQUIRED_STILL_TRADING"])
    held = closes(between("2024-01-15", "2024-02-23"))          # delisted, replaced later
    finding = mb.check_interval(row, CALENDAR, held, CALENDAR[-1])
    assert (finding["flags"], finding["notes"]) == ([], ["HELD_AFTER_DELISTING"])
    assert finding["missingAtEnd"] == 5
    finding = mb.check_interval(interval(), CALENDAR, held, CALENDAR[-1])
    assert (finding["flags"], finding["notes"]) == (["EARLY_END"], [])


def test_reviews_explain_one_flag_of_one_interval_and_must_match():
    rows = [interval(), interval("XYZ")]
    review = {"index": "SP500", "symbol": "XYZ", "from": "2024-01-15", "flag": "NO_BARS"}
    report = mb.check(rows, CALENDAR, {"ABC": closes(CALENDAR)}, CALENDAR[-1], [review])
    assert report["reviewedFlags"] == 1 and report["unexplainedIntervals"] == 0
    assert report["flagged"][0]["reviewed"] == ["NO_BARS"]
    stale = {**review, "flag": "JUMP"}
    with pytest.raises(ValueError, match="matching no flag"):
        mb.check(rows, CALENDAR, {"ABC": closes(CALENDAR)}, CALENDAR[-1], [stale])


def test_check_counts_flags_per_index():
    rows = [interval(), {**interval("XYZ"), "index": "NASDAQ100"}]
    report = mb.check(rows, CALENDAR, {"ABC": closes(CALENDAR)}, CALENDAR[-1])
    assert report["intervals"] == 2 and report["intervalsWithoutFlags"] == 1
    assert report["flags"] == {"NO_BARS": 1} and report["unexplainedIntervals"] == 1
    assert report["byIndex"] == {"NASDAQ100": {"NO_BARS": 1}, "SP500": {}}
    assert [f["symbol"] for f in report["flagged"]] == ["XYZ"]


class Sources:
    base, alpaca = "https://data.example", {"APCA-API-KEY-ID": "k"}

    def __init__(self, failures=0):
        self.retrieved, self.urls, self.failures = {}, [], failures

    def get(self, url, headers):
        if self.failures:
            self.failures -= 1
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, io.BytesIO())
        self.urls.append(url)
        self.retrieved[url] = f"sha{len(self.urls)}"
        token = parse_qs(urlparse(url).query).get("page_token", [None])[0]
        if token is None:
            return {"bars": [{"t": "2024-01-02T05:00:00Z", "c": 10.0, "v": 900, "n": 12}],
                    "next_page_token": "n"}
        return {"bars": [{"t": "2024-01-03T05:00:00Z", "c": 11.0, "v": 0, "n": 0}]}


def test_fetch_bars_is_literal_split_adjusted_paged_and_retried():
    waits = []
    sources = Sources(failures=1)
    document = mb.fetch_bars(sources, {"BRK.B": (date(2024, 1, 1), date(2024, 1, 31))},
                             sleep=waits.append)
    assert document["bars"] == {"BRK.B": [["2024-01-02", 10.0, 900, 12],
                                          ["2024-01-03", 11.0, 0, 0]]}
    assert [r["page"] for r in document["responses"]] == [None, "n"]
    assert [r["sha256"] for r in document["responses"]] == ["sha1", "sha2"]
    query = parse_qs(urlparse(sources.urls[0]).query)
    assert (query["asof"], query["adjustment"], query["feed"]) == (["-"], ["split"], ["sip"])
    assert "/v2/stocks/BRK.B/bars" in sources.urls[0]
    assert waits[0] == 3 and waits.count(0.32) == 2


def test_other_http_errors_are_not_retried():
    class Failing(Sources):
        def get(self, url, headers):
            raise urllib.error.HTTPError(url, 403, "Forbidden", {}, io.BytesIO())

    with pytest.raises(urllib.error.HTTPError):
        mb.fetch_bars(Failing(), {"ABC": (date(2024, 1, 1), date(2024, 1, 31))},
                      sleep=lambda _: None)


def test_bars_round_trip_without_the_placeholders_after_a_delisting(tmp_path):
    document = {"calendarSymbol": "SPY", "bars": {
        "SPY": [["2024-01-03", 1.0, 5, 3], ["2024-01-02", 1.0, 5, 3]],
        "ABC": [["2024-01-02", 5.5, 100, 7], ["2024-01-03", 5.5, 0, 0]]}}
    path = tmp_path / "bars.json.gz"
    mb.write_bars(document, path)
    calendar, bars = mb.load_bars(path)
    assert calendar == [date(2024, 1, 2), date(2024, 1, 3)]
    assert bars["ABC"] == {date(2024, 1, 2): 5.5}


def test_read_intervals_joins_both_indices(tmp_path):
    for name, symbol in zip(mb.INTERVAL_FILES, ("ABC", "XYZ"), strict=True):
        (tmp_path / name).write_text(f"index,symbol,from,to\nI,{symbol},2024-01-02,\n",
                                     encoding="utf-8")
    assert [r["symbol"] for r in mb.read_intervals(tmp_path)] == ["ABC", "XYZ"]


def test_an_update_fetches_only_uncovered_tickers_and_keeps_the_rest():
    earlier = {"retrievedAt": "2026-12-10T08:00:00+00:00",
               "ranges": {"ABC": ["2016-01-01", "2026-12-09"], "XYZ": ["2020-01-01", "2020-06-01"]},
               "responses": [{"symbol": "ABC"}], "bars": {"ABC": [["2016-01-04", 1.0, 5, 2]],
                                                          "XYZ": []}}
    wanted = {"ABC": (date(2017, 1, 1), date(2018, 1, 1)), "XYZ": (date(2019, 12, 1),
                                                                    date(2020, 6, 1)),
              "NEW": (date(2018, 1, 1), date(2018, 3, 1))}
    assert sorted(mb.missing_ranges(wanted, earlier)) == ["NEW", "XYZ"]
    update = {"retrievedAt": "2026-12-10T09:00:00+00:00", "ranges": {"NEW": ["2018-01-01",
                                                                             "2018-03-01"]},
              "responses": [{"symbol": "NEW"}], "bars": {"NEW": [["2018-01-02", 2.0, 5, 2]]}}
    merged = mb.merge(earlier, update)
    assert merged["retrievedAt"] == earlier["retrievedAt"]
    assert merged["updatedAt"] == update["retrievedAt"]
    assert sorted(merged["bars"]) == ["ABC", "NEW", "XYZ"]
    assert [r["symbol"] for r in merged["responses"]] == ["ABC", "NEW"]


def bar(day, open_, close):
    return {"date": day, "open": open_, "close": close}


def test_verify_change_accepts_one_security_changing_ticker():
    result = mb.verify_change(date(2018, 2, 27), [bar("2018-02-23", 1, 1907.0),
                                                   bar("2018-02-26", 1, 1905.6)],
                              [bar("2018-02-27", 1884.0, 1905.0), bar("2018-02-28", 1, 1)])
    assert result["flags"] == [] and result["firstOpenOverLastClose"] == 0.9887
    assert result["oldLastTrade"]["date"] == "2018-02-26"


def test_verify_change_flags_what_contradicts_a_ticker_change():
    old = [bar("2019-11-20", 1, 40.0), bar("2019-12-04", 1, 40.8), bar("2019-12-09", 1, 41)]
    late = [bar("2019-12-06", 30.0, 30.0)]
    result = mb.verify_change(date(2019, 12, 5), old, late)
    assert result["flags"] == ["NEW_STARTS_OTHER_DAY", "PRICE_BREAK"]
    assert result["oldTradesFromEffective"] == 1
    early = mb.verify_change(date(2019, 12, 5), old[:1], [bar("2019-12-02", 1, 1),
                                                          bar("2019-12-05", 40, 40)])
    assert early["flags"] == ["OLD_STOPS_EARLY", "NEW_TRADED_BEFORE"]
    assert mb.verify_change(date(2019, 12, 5), [], [])["flags"] == [
        "NEW_STARTS_OTHER_DAY", "OLD_STOPS_EARLY"]


def test_verify_changes_reads_raw_literal_bars_with_trades(monkeypatch):
    monkeypatch.setattr(mb.time, "sleep", lambda _: None)

    class Raw(Sources):
        def get(self, url, headers):
            self.urls.append(url)
            self.retrieved[url] = f"sha{len(self.urls)}"
            if "/PCLN/" in url:
                return {"bars": [{"t": "2018-02-26T05:00:00Z", "o": 1, "c": 1905.6, "n": 9},
                                 {"t": "2018-02-27T05:00:00Z", "o": 1, "c": 1905.6, "n": 0}]}
            return {"bars": [{"t": "2018-02-27T05:00:00Z", "o": 1884.0, "c": 1905.0, "n": 9}]}

    sources = Raw()
    results = mb.verify_changes(sources, [{"effective": "2018-02-27", "old": "PCLN",
                                           "new": "BKNG"}])
    assert results[0]["flags"] == [] and results[0]["oldTradesFromEffective"] == 0
    assert results[0]["sha256"] == {"PCLN": "sha1", "BKNG": "sha2"}
    query = parse_qs(urlparse(sources.urls[0]).query)
    assert (query["adjustment"], query["asof"]) == (["raw"], ["-"])
