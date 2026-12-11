"""Historical price lines and adjustment (P4, step 2); the database steps are integration tests.

Every price here is invented: round numbers on made-up tickers."""

import gzip
import json
import math
import urllib.parse
from datetime import date, datetime, timedelta

import pytest

from quant_research import price_history as ph
from quant_research.membership_history import Rename

START, THROUGH = date(2016, 1, 1), date(2020, 12, 31)


def period(symbol, start, end=None, cik="0000000001", index="SP500", reconstruction="r1"):
    return ph.Period(reconstruction, index, symbol, start, end, cik)


def renames(*changes):
    return ph.Renames([Rename(date.fromisoformat(d), old, new) for d, old, new in changes])


def sessions(first=date(2016, 1, 4), last=date(2020, 12, 31)):
    days, day = [], first
    while day <= last:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


SESSIONS = sessions()


def ticker(symbol, closes, adjusted=None, placeholders=0):
    """A ticker from {date: close}; open = close, high/low around it, 100 trades."""
    bars = [ph.Bar(d, c, c * 1.01, c * 0.99, c, 1000, 100, c) for d, c in sorted(closes.items())]
    return ph.Ticker(symbol, bars, placeholders, adjusted or {}, dict(closes), "2026-12-11")


def flat(first, last, close=100.0):
    return {d: close for d in SESSIONS if first <= d <= last}


def loader(*tickers):
    found = {t.symbol: t for t in tickers}
    return lambda symbol: found.get(symbol, ph.Ticker(symbol, [], 0, {}, {}, ""))


def action(kind, day, symbol, ident=None, **content):
    field = ph.SUBJECT[kind]
    row = {"id": ident or f"{kind}-{symbol}-{day}", field: symbol, **content}
    row.setdefault("ex_date" if kind in ph.ADJUSTING else "process_date", day.isoformat())
    return ph.Action(row["id"], kind, symbol, row.get(ph.OTHER.get(kind, "")), day, row)


def no_reviews(**overrides):
    return ph.Reviews(**{"renames": [], "cuts": {}, "continuations": {}, "actions": {},
                         "flags": {}, **overrides})


def build(line, tickers, actions=(), reviews=None, filings=None):
    by_symbol = {}
    for item in actions:
        by_symbol.setdefault(item.subject, []).append(item)
    return ph.build_line(line, tickers, by_symbol, SESSIONS, reviews or no_reviews(),
                         filings or {})


def single_line(symbol, start, end, tickers, cik="0000000001"):
    plans = ph.plan([period(symbol, start, end, cik)], renames(), {}, START, THROUGH)
    return ph.merge_lines(plans, tickers, SESSIONS)


# --- planning -------------------------------------------------------------------------------

def test_a_period_follows_its_security_across_symbol_changes_both_ways():
    plans = ph.plan([period("NEW", date(2018, 3, 1), date(2019, 1, 2))],
                    renames(("2017-06-01", "OLD", "NEW"), ("2019-03-01", "NEW", "LATER")), {},
                    START, THROUGH)
    assert [(s.symbol, s.start, s.end) for s in plans[0].segments] == [
        ("OLD", date(2017, 1, 25), date(2017, 6, 1)),          # 400 days before the period
        ("NEW", date(2017, 6, 1), date(2019, 3, 1)),
        ("LATER", date(2019, 3, 1), date(2019, 8, 10))]          # 220 days after it


def test_a_period_stops_where_its_ticker_belonged_to_another_security():
    # XYZ was renamed away in 2017; the period's XYZ is a newer security that took the ticker.
    plans = ph.plan([period("XYZ", date(2018, 1, 2))],
                    renames(("2017-05-01", "XYZ", "XYZB"), ("2018-01-02", "XYZ.WI", "XYZ")), {},
                    START, THROUGH)
    assert [(s.symbol, s.start) for s in plans[0].segments] == [("XYZ", date(2018, 1, 2))]


def test_a_reviewed_new_security_stops_a_line_at_a_symbol_change():
    plans = ph.plan([period("WRK", date(2016, 1, 1), date(2018, 7, 9))],
                    renames(("2018-07-09", "WRK", "SWX")), {"SWX": [date(2018, 7, 9)]}, START,
                    THROUGH)
    assert [(s.symbol, s.end) for s in plans[0].segments] == [("WRK", date(2018, 7, 9))]


def test_a_period_whose_ticker_changed_security_inside_it_is_split():
    # S&P 500's UA: class A until the day class A became UAA and class C took UA.
    changes = renames(("2016-12-07", "UA", "UAA"), ("2016-12-07", "UA.C", "UA"))
    plans = ph.plan([period("UA", date(2016, 1, 1), date(2019, 6, 21))], changes, {}, START,
                    THROUGH)
    assert [p.period.part for p in plans] == [(date(2016, 1, 1), date(2016, 12, 7)),
                                              (date(2016, 12, 7), date(2019, 6, 21))]
    assert [s.symbol for s in plans[0].segments] == ["UA", "UAA"]
    assert [s.symbol for s in plans[1].segments] == ["UA.C", "UA"]


def test_a_period_renamed_inside_it_continues_under_the_new_ticker():
    # Wikipedia kept FBHS until 2022-12-19; the security traded as FBIN from 2022-12-15. The
    # same change from Alpaca and from a review counts once.
    changes = renames(("2022-12-15", "FBHS", "FBIN"), ("2022-12-15", "FBHS", "FBIN"))
    plans = ph.plan([period("FBHS", date(2016, 6, 22), date(2022, 12, 19))], changes, {},
                    START, date(2023, 6, 30))
    assert [[s.symbol for s in p.segments] for p in plans] == [["FBHS", "FBIN"],
                                                               ["FBHS", "FBIN"]]


def test_an_action_dated_on_a_symbol_change_counts_under_the_old_symbol():
    change = date(2016, 11, 1)
    tickers = loader(ticker("AA", {d: 90.0 for d in SESSIONS if d < change}),
                     ticker("ARNC", {d: 60.0 for d in SESSIONS if d >= change}),
                     ticker("NEWAA", {d: 90.0 for d in SESSIONS if d >= change}))
    plans = ph.plan([period("AA", date(2016, 1, 1), change), period("ARNC", change)],
                    renames(("2016-11-01", "AA", "ARNC")), {}, START, THROUGH)
    (line,) = ph.merge_lines(plans, tickers, SESSIONS)
    spin = action("spin_offs", change, "AA", source_rate=3, new_rate=1, new_symbol="NEWAA")
    duplicate = action("spin_offs", change, "AA", "again", source_rate=3, new_rate=1,
                       new_symbol="NEWAA")
    result = build(line, tickers, [spin, duplicate])
    applied, again = result.actions
    assert (applied.treatment, again.treatment) == ("APPLIED", "NOT_APPLIED")
    assert applied.factor == pytest.approx(2 / 3) and again.detail == {"duplicateOf": spin.id}
    assert result.findings == [] and any(n.startswith("DUPLICATE_ACTION") for n in line.notes)


def test_periods_of_one_security_form_one_line_and_reused_tickers_two():
    # One security in two indices, renamed once; another security takes DOW after a long gap.
    tickers = loader(ticker("OLD", flat(date(2016, 1, 4), date(2017, 5, 31))),
                     ticker("NEW", flat(date(2017, 6, 1), THROUGH)),
                     ticker("DOW", {**flat(date(2016, 1, 4), date(2017, 8, 31)),
                                    **flat(date(2018, 1, 2), THROUGH, 50.0)}))
    plans = ph.plan([period("OLD", date(2016, 1, 1), date(2017, 6, 1)),
                     period("NEW", date(2017, 6, 1)),
                     period("NEW", date(2018, 1, 2), index="NASDAQ100", reconstruction="r2"),
                     period("DOW", date(2016, 1, 1), date(2017, 9, 1), cik="0000000002"),
                     period("DOW", date(2018, 1, 2), cik="0000000003")],
                    renames(("2017-06-01", "OLD", "NEW")), {}, START, THROUGH)
    lines = ph.merge_lines(plans, tickers, SESSIONS)
    assert [([s.symbol for s in line.segments], len(line.periods), line.ciks)
            for line in lines] == [(["DOW"], 1, ["0000000002"]),
                                   (["OLD", "NEW"], 3, ["0000000001"]),
                                   (["DOW"], 1, ["0000000003"])]
    assert lines[0].segments[0].end == date(2017, 9, 1)
    assert lines[2].segments[0].start == date(2018, 1, 2)
    assert any(n.startswith("LEADING_GAP:DOW") for n in lines[2].notes)
    assert any(n.startswith("TRAILING_GAP:DOW") for n in lines[0].notes)


def test_a_line_holding_two_issuers_needs_a_reviewed_continuation():
    tickers = loader(ticker("HC", flat(date(2016, 1, 4), THROUGH)))
    plans = ph.plan([period("HC", date(2016, 1, 1), date(2018, 3, 1), cik="0000000001"),
                     period("HC", date(2018, 3, 1), cik="0000000002")], renames(), {}, START,
                    THROUGH)
    (line,) = ph.merge_lines(plans, tickers, SESSIONS)
    assert [f.key for f in build(line, tickers).findings] == [
        ("ISSUER_CHANGE", "HC", "2018-03-01")]
    reviewed = no_reviews(continuations={("HC", "2018-03-01"): {}})
    result = build(line, tickers, reviews=reviewed)
    assert result.findings == [] and result.used_reviews == {("issuer", "HC", "2018-03-01")}


def test_a_line_starting_long_after_its_issuer_filed_is_flagged():
    tickers = loader(ticker("LATE", flat(date(2018, 6, 1), THROUGH)))
    (line,) = single_line("LATE", date(2018, 6, 1), None, tickers)
    filed = {"0000000001": datetime(2012, 3, 1)}
    assert [f.flag for f in build(line, tickers, filings=filed).findings] == [
        "STARTS_AFTER_FILINGS"]
    assert build(line, tickers).findings == []           # a new listing: noted, not flagged
    assert any(n.startswith("LISTED_IN_WINDOW") for n in line.notes)


# --- adjustment -----------------------------------------------------------------------------

def test_a_cash_dividend_uses_the_previous_close_and_matches_the_provider():
    ex = date(2018, 6, 4)
    closes = flat(date(2016, 1, 4), THROUGH)
    adjusted = {d: c * (0.98 if d < ex else 1) for d, c in closes.items()}
    tickers = loader(ticker("DIV", closes, adjusted))
    (line,) = single_line("DIV", date(2016, 1, 1), None, tickers)
    result = build(line, tickers, [action("cash_dividends", ex, "DIV", rate=2.0)])
    (treated,) = result.actions
    assert treated.treatment == "APPLIED" and treated.factor == pytest.approx(0.98)
    days = [bar.day for _, bar in result.bars]
    assert result.factors[days.index(ex) - 1] == pytest.approx(0.98)
    assert result.factors[days.index(ex)] == 1.0
    assert result.findings == [] and result.comparison["differences"] == 0
    assert result.comparison["steps"] == len(days) - 1


def test_a_dividend_listed_under_two_cusips_is_applied_once():
    # Alpaca lists SLG's dividends under the old and the new CUSIP and adjusts for both.
    ex = date(2018, 6, 4)
    closes = {d: 100.0 for d in SESSIONS}
    tickers = loader(ticker("DUP", closes, {d: c * (0.98 ** 2 if d < ex else 1)
                                            for d, c in closes.items()}))
    (line,) = single_line("DUP", date(2016, 1, 1), None, tickers)
    result = build(line, tickers, [
        action("cash_dividends", ex, "DUP", "old", rate=2.0, cusip="000000001"),
        action("cash_dividends", ex, "DUP", "new", rate=2.0, cusip="000000002")])
    assert [(t.treatment, t.detail) for t in result.actions] == [
        ("APPLIED", {"previousSession": "2018-06-01"}), ("NOT_APPLIED", {"duplicateOf": "old"})]
    assert result.findings == [] and result.comparison["providerCountsDuplicates"] == 1


def test_a_split_applies_only_when_the_raw_closes_move_by_it():
    split = date(2018, 6, 4)
    closes = {d: (100.0 if d < split else 25.0) for d in SESSIONS}
    adjusted = {d: 25.0 for d in SESSIONS}
    tickers = loader(ticker("SPL", closes, adjusted))
    (line,) = single_line("SPL", date(2016, 1, 1), None, tickers)
    result = build(line, tickers, [action("forward_splits", split, "SPL", old_rate=1,
                                          new_rate=4)])
    assert result.actions[0].factor == pytest.approx(0.25)
    assert result.findings == [] and result.comparison["differences"] == 0


def test_a_spin_off_recorded_as_a_reverse_split_is_refused_until_reviewed():
    ex = date(2017, 6, 1)
    parent = {d: (90.0 if d < ex else 60.0) for d in SESSIONS}
    provider = {d: (270.0 if d < ex else 60.0) for d in SESSIONS}   # the provider's tripling
    child = {d: 90.0 for d in SESSIONS if d >= ex}
    tickers = loader(ticker("PAR", parent, provider), ticker("KID", child))
    (line,) = single_line("PAR", date(2016, 1, 1), None, tickers)
    fake = action("reverse_splits", ex, "PAR", old_rate=1, new_rate=0.33333)
    result = build(line, tickers, [fake])
    assert [f.key for f in result.findings] == [
        ("SPLIT_NOT_IN_PRICES", "PAR", "2017-06-01"), ("ADJUSTMENT_DIFFERS", "PAR", "2017-06-01")]
    review = {"symbol": "PAR", "date": "2017-06-01", "type": "reverse_splits",
              "treatment": "SPIN_OFF",
              "children": [{"symbol": "KID", "perShare": "0.3333333333"}]}
    reviewed = build(line, tickers, [fake], no_reviews(actions={
        ("PAR", "2017-06-01", "reverse_splits"): review}))
    (treated,) = reviewed.actions
    assert treated.treatment == "APPLIED"
    assert treated.factor == pytest.approx(60.0 / (60.0 + 90.0 / 3))
    assert treated.detail["children"] == [
        {"symbol": "KID", "perShare": pytest.approx(1 / 3), "session": "2017-06-01"}]
    assert treated.detail["review"] == "SPIN_OFF"
    assert reviewed.findings == []
    assert reviewed.comparison["reviewedDifferences"] == 1
    assert reviewed.used_reviews == {("action", "PAR", "2017-06-01", "reverse_splits")}


def test_a_reviewed_spin_off_values_several_children_a_later_day_or_the_issuers_value():
    # UTX: one Carrier and half an Otis per share, recorded by Alpaca as a reverse split.
    ex = date(2020, 4, 3)
    parent = {d: (100.0 if d < ex else 60.0) for d in SESSIONS}
    tickers = loader(ticker("UT", parent), ticker("CA", {d: 25.0 for d in SESSIONS if d >= ex}),
                     ticker("OT", {d: 30.0 for d in SESSIONS if d >= ex}),
                     ticker("LATE", {d: 40.0 for d in SESSIONS if d >= date(2020, 4, 20)}))
    (line,) = single_line("UT", date(2016, 1, 1), None, tickers)
    fake = action("reverse_splits", ex, "UT", old_rate=1, new_rate=0.5)
    key = ("UT", "2020-04-03", "reverse_splits")
    def reviewed(**entry):
        return build(line, tickers, [fake], no_reviews(actions={key: {
            "treatment": "SPIN_OFF", **entry}}))
    both = reviewed(children=[{"symbol": "CA", "perShare": 1}, {"symbol": "OT", "perShare": 0.5}])
    assert both.actions[0].factor == pytest.approx(60 / (60 + 25 + 15)) and both.findings == []
    # A child first trading two weeks after the ex-date (Millrose) is valued with its parent then.
    assert [f.flag for f in reviewed(children=[{"symbol": "LATE", "perShare": 1}]).findings] == [
        "SPIN_OFF_WITHOUT_PRICE", "JUMP"]               # unvalued, the parent's fall remains
    later = reviewed(children=[{"symbol": "LATE", "perShare": 1}], valuedOn="2020-04-20")
    assert later.actions[0].factor == pytest.approx(60 / 100) and later.findings == []
    # A child listed only abroad (Technip Energies) is valued at the issuer's stated value.
    abroad = reviewed(children=[{"symbol": "FOREIGN", "perShare": 0.5, "issuerValue": {
        "amount": 40, "currency": "EUR", "usdPerUnit": 1.25}}])
    assert abroad.actions[0].factor == pytest.approx(60 / 85)
    # A wrong rate shows as an implausible holder's return over the ex-date.
    wrong = reviewed(children=[{"symbol": "CA", "perShare": 4}])
    assert [f.flag for f in wrong.findings] == ["JUMP", "SPIN_OFF_RETURN"]


def test_a_reviewed_action_alpaca_lacks_is_added():
    # Under Armour's class C dividend: class A halved, and Alpaca lists nothing.
    ex = date(2016, 4, 8)
    parent = {d: (100.0 if d < ex else 50.0) for d in SESSIONS}
    tickers = loader(ticker("UA", parent, dict(parent)),
                     ticker("UA.C", {d: 49.0 for d in SESSIONS if d >= ex}))
    (line,) = single_line("UA", date(2016, 1, 1), None, tickers)
    assert [f.flag for f in build(line, tickers).findings] == ["JUMP"]
    entry = {"symbol": "UA", "date": "2016-04-08", "type": "spin_offs",
             "children": [{"symbol": "UA.C", "perShare": 1}]}
    reviews = no_reviews(actions={("UA", "2016-04-08", "spin_offs"): {
        **entry, "treatment": "SPIN_OFF"}}, added=[ph.Action(
            "review:spin_offs:UA:2016-04-08", "spin_offs", "UA", None, ex,
            {"symbol": "UA", "ex_date": "2016-04-08", "addedByReview": True})])
    actions = ph.with_added({}, reviews)
    result = ph.build_line(line, tickers, actions, SESSIONS, reviews, {})
    assert result.actions[0].factor == pytest.approx(50 / 99) and result.findings == []
    assert result.comparison["reviewedDifferences"] == 1
    with pytest.raises(ValueError, match="already lists"):
        ph.with_added({"UA": [action("spin_offs", ex, "UA", source_rate=1, new_rate=1,
                                     new_symbol="UA.C")]}, reviews)


def test_a_share_exchange_under_the_same_ticker_is_priced_like_a_split():
    # AstraZeneca's ADRs (half an ordinary share each) became ordinary shares on the NYSE.
    day = date(2019, 2, 4)
    closes = {d: (50.0 if d < day else 100.0) for d in SESSIONS}
    tickers = loader(ticker("AZ", closes, {d: 100.0 for d in SESSIONS}))
    (line,) = single_line("AZ", date(2016, 1, 1), None, tickers)
    exchange = action("stock_mergers", day, "AZ", acquirer_symbol="AZ", acquiree_rate=1,
                      acquirer_rate=0.5, effective_date=day.isoformat())
    result = build(line, tickers, [exchange])
    assert result.actions[0].treatment == "APPLIED" and result.actions[0].factor == 2
    assert result.findings == [] and result.comparison["differences"] == 0


def test_a_spin_off_without_a_child_price_is_not_applied():
    ex = date(2019, 3, 1)
    tickers = loader(ticker("PAR", flat(date(2016, 1, 4), THROUGH)))
    (line,) = single_line("PAR", date(2016, 1, 1), None, tickers)
    spin = action("spin_offs", ex, "PAR", source_rate=1, new_rate=1, new_symbol="GONE")
    result = build(line, tickers, [spin])
    assert result.actions[0].treatment == "NOT_APPLIED"
    assert [f.flag for f in result.findings] == ["SPIN_OFF_WITHOUT_PRICE"]


def test_a_spin_off_the_provider_does_not_adjust_is_explained():
    ex = date(2019, 3, 1)
    parent = {d: (100.0 if d < ex else 80.0) for d in SESSIONS}
    tickers = loader(ticker("PAR", parent, dict(parent)),
                     ticker("KID", {d: 20.0 for d in SESSIONS if d >= ex}))
    (line,) = single_line("PAR", date(2016, 1, 1), None, tickers)
    spin = action("spin_offs", ex, "PAR", source_rate=1, new_rate=1, new_symbol="KID")
    result = build(line, tickers, [spin])
    assert result.actions[0].factor == pytest.approx(0.8)
    assert result.findings == []
    assert result.comparison["spinOffsNotAdjustedByProvider"] == 1


def test_a_provider_step_without_an_action_is_a_finding():
    day = date(2018, 1, 2)
    closes = flat(date(2016, 1, 4), THROUGH)
    adjusted = {d: c * (0.9 if d < day else 1) for d, c in closes.items()}
    tickers = loader(ticker("STP", closes, adjusted))
    (line,) = single_line("STP", date(2016, 1, 1), None, tickers)
    result = build(line, tickers)
    assert [f.key for f in result.findings] == [("ADJUSTMENT_DIFFERS", "STP", "2018-01-02")]


def test_mergers_and_acquirer_actions_are_kept_without_adjusting():
    tickers = loader(ticker("TGT", flat(date(2016, 1, 4), date(2018, 6, 29))))
    (line,) = single_line("TGT", date(2016, 1, 1), date(2018, 7, 2), tickers)
    merger = action("cash_mergers", date(2018, 7, 2), "TGT", acquirer_symbol="BUY", rate=10)
    result = build(line, tickers, [merger])
    assert [(t.treatment, t.factor) for t in result.actions] == [("TERMINAL", None)]
    assert set(result.factors) == {1.0}


def test_cumulative_factors_multiply_the_later_actions():
    days = [date(2018, 1, d) for d in (2, 3, 4, 5)]
    applied = [ph.Treated(action("cash_dividends", date(2018, 1, 4), "X"), "APPLIED", 0.5),
               ph.Treated(action("cash_dividends", date(2018, 1, 3), "X", "b"), "APPLIED", 0.8)]
    assert ph.cumulative_factors(days, applied) == pytest.approx([0.4, 0.5, 1.0, 1.0])


def test_long_runs_without_trades_inside_a_line_are_flagged():
    closes = {d: 100.0 for d in SESSIONS if not date(2018, 3, 1) <= d < date(2018, 4, 2)}
    tickers = loader(ticker("GAP", closes))
    (line,) = single_line("GAP", date(2016, 1, 1), None, tickers)
    assert [f.flag for f in build(line, tickers).findings] == ["GAP"]


# --- download and bundles -------------------------------------------------------------------

class FakeResponse:
    def __init__(self, raw):
        self.raw = raw

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.raw


class FakeOpener:
    def __init__(self):
        self.urls = []

    def __call__(self, request, timeout):
        url = request.full_url
        self.urls.append(url)
        query = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(url).query))
        if "/v2/calendar" in url:
            body = [{"date": "2016-01-04", "open": "09:30", "close": "16:00"},
                    {"date": "2016-01-05", "open": "09:30", "close": "13:00"}]
        elif "corporate-actions" in url:
            body = {"corporate_actions": {"spin_offs": [
                {"id": "s1", "source_symbol": "AAA", "new_symbol": "KID", "source_rate": 1,
                 "new_rate": 1, "ex_date": "2016-01-05", "process_date": "2016-01-05"}]}}
        else:
            body = {"bars": [{"t": "2016-01-04T05:00:00Z", "o": 10, "h": 11, "l": 9, "c": 10,
                              "v": 5, "n": 3, "vw": 10},
                             {"t": "2016-01-05T05:00:00Z", "o": 10, "h": 10, "l": 10, "c": 10,
                              "v": 0, "n": 0}], "next_page_token": None}
            assert query["adjustment"] in ("raw", "all") and query["asof"] == "-"
        return FakeResponse(json.dumps(body).encode())


ENV = {"ALPACA_API_KEY_ID": "id", "ALPACA_API_SECRET_KEY": "secret"}


def test_fetch_downloads_calendar_actions_bars_and_spin_off_children(tmp_path):
    opener = FakeOpener()
    client = ph.Alpaca(ENV, opener, sleep=lambda seconds: None)
    manifest = ph.fetch(client, ["AAA", "BBB"], tmp_path, START, date(2016, 1, 5),
                        no_reviews())
    assert sorted(manifest["bars"]) == ["AAA", "BBB", "KID"]
    assert list(manifest["actionBatches"].values()) == [["AAA", "BBB"]]
    assert manifest["failures"] == {} and len(manifest["files"]) == 5
    assert all("secret" not in url for url in opener.urls)
    requests = len(opener.urls)
    again = ph.fetch(client, ["AAA", "BBB"], tmp_path, START, date(2016, 1, 5), no_reviews())
    assert len(opener.urls) == requests and again["files"] == manifest["files"]
    loaded = ph.read_ticker(tmp_path / manifest["bars"]["AAA"])
    assert [b.day for b in loaded.bars] == [date(2016, 1, 4)] and loaded.placeholders == 1
    days, calendar = ph.read_calendar(tmp_path)
    assert days == [date(2016, 1, 4), date(2016, 1, 5)]
    assert calendar[date(2016, 1, 5)][1].hour == 13            # an early close
    actions = ph.read_actions(tmp_path, manifest["actionBatches"])
    assert [a.id for a in actions["AAA"]] == ["s1"] == [a.id for a in actions["KID"]]


def test_an_altered_bundle_is_refused(tmp_path):
    client = ph.Alpaca(ENV, FakeOpener(), sleep=lambda seconds: None)
    manifest = ph.fetch(client, ["AAA"], tmp_path, START, date(2016, 1, 5), no_reviews())
    path = tmp_path / manifest["bars"]["AAA"]
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        bundle = json.load(handle)
    bundle["documents"][0]["body"] = bundle["documents"][0]["body"].replace('"c": 10', '"c": 12')
    ph.write_bundle(path, bundle)
    with pytest.raises(ValueError, match="checksum mismatch"):
        ph.read_ticker(path)


def test_reviews_need_evidence_and_known_treatments(tmp_path):
    path = tmp_path / "reviews.json"
    path.write_text(json.dumps({"actionReviews": [
        {"symbol": "X", "date": "2017-01-03", "type": "reverse_splits", "treatment": "SPIN_OFF",
         "evidence": "a spin-off recorded as a reverse split", "reviewed": "2026-12-11"}]}),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid action review"):
        ph.load_price_reviews(path)
    path.write_text(json.dumps({"addedActions": [
        {"symbol": "X", "date": "2017-01-03", "type": "cash_dividends", "rate": 1,
         "evidence": "a dividend Alpaca does not list", "reviewed": "2026-12-11"}]}),
                    encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid added action"):
        ph.load_price_reviews(path)
    path.write_text(json.dumps({"addedActions": [
        {"symbol": "X", "date": "2017-01-03", "type": "reverse_splits", "oldRate": 4,
         "newRate": 1, "evidence": "a consolidation Alpaca does not list",
         "reviewed": "2026-12-11"}]}), encoding="utf-8")
    loaded = ph.load_price_reviews(path)
    assert [(a.id, a.content["old_rate"]) for a in loaded.added] == [
        ("review:reverse_splits:X:2017-01-03", 4.0)]
    assert loaded.actions[("X", "2017-01-03", "reverse_splits")]["treatment"] == "APPLY"
    path.write_text(json.dumps({"issuerChanges": [
        {"symbol": "X", "date": "2017-01-03", "treatment": "NEW_SECURITY",
         "evidence": "holders received cash and shares", "reviewed": "2026-12-11"}]}),
                    encoding="utf-8")
    assert ph.load_price_reviews(path).cuts == {"X": [date(2017, 1, 3)]}


def test_a_reviewed_rejection_removes_an_alpaca_symbol_change(tmp_path):
    # WBDWV, the when-issued Warner Bros. Discovery, became WBD; the member came from DISCA.
    provider = tmp_path / "renames.json"
    provider.write_text(json.dumps({"renames": [
        {"effective": "2022-04-11", "old": "WBDWV", "new": "WBD"}]}), encoding="utf-8")
    membership = tmp_path / "membership-reviews.json"
    membership.write_text("{}", encoding="utf-8")
    path = tmp_path / "reviews.json"
    entries = [{"effective": "2022-04-11", "old": "WBDWV", "new": "WBD", "treatment": "REJECT"},
               {"effective": "2022-04-11", "old": "DISCA", "new": "WBD"}]
    path.write_text(json.dumps({"symbolChanges": [
        {**e, "evidence": "Discovery Series A became WBD 1:1", "reviewed": "2026-12-11"}
        for e in entries]}), encoding="utf-8")
    reviews = ph.load_price_reviews(path)
    assert [(r.old, r.new) for r in ph.all_renames(provider, reviews, membership)] == [
        ("DISCA", "WBD")]
    provider.write_text(json.dumps({"renames": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="does not list"):
        ph.all_renames(provider, reviews, membership)


def test_the_factor_of_a_bar_gives_the_close_adjusted_as_of_any_later_date():
    # close * factor(t) / factor(d): only the actions with ex-dates in (t, d] count.
    days = [date(2018, 1, d) for d in (2, 3, 4)]
    applied = [ph.Treated(action("cash_dividends", date(2018, 1, 3), "X"), "APPLIED", 0.9),
               ph.Treated(action("cash_dividends", date(2018, 1, 4), "X", "b"), "APPLIED", 0.5)]
    factors = ph.cumulative_factors(days, applied)
    assert factors[0] / factors[1] == pytest.approx(0.9)       # as of Jan 3
    assert math.isclose(factors[0] / factors[2], 0.45)          # as of Jan 4


class MarketOpener:
    """A fake Alpaca: weekday sessions, invented closes per ticker, adjusted closes, actions."""

    def __init__(self, closes, adjusted=None, actions=(), first=date(2016, 1, 4),
                 last=THROUGH):
        self.closes, self.adjusted, self.actions = closes, adjusted or {}, list(actions)
        self.days = sessions(first, last)
        self.urls = []

    def bar(self, day, close):
        return {"t": f"{day.isoformat()}T05:00:00Z", "o": close, "h": close, "l": close,
                "c": close, "v": 1000, "n": 10, "vw": close}

    def __call__(self, request, timeout):
        url = request.full_url
        self.urls.append(url)
        parts = urllib.parse.urlsplit(url)
        query = dict(urllib.parse.parse_qsl(parts.query))
        if parts.path == "/v2/calendar":
            body = [{"date": d.isoformat(), "open": "09:30", "close": "16:00"} for d in self.days]
        elif parts.path == "/v1/corporate-actions":
            symbols = set(query["symbols"].split(","))
            found = {}
            for kind, row in self.actions:
                if row.get(ph.SUBJECT[kind]) in symbols:
                    found.setdefault(kind, []).append(row)
            body = {"corporate_actions": found, "next_page_token": None}
        else:
            symbol = urllib.parse.unquote(parts.path.split("/")[3])
            series = (self.adjusted if query["adjustment"] == "all" else {}).get(
                symbol, self.closes.get(symbol, {}))
            body = {"bars": [self.bar(d, c) for d, c in sorted(series.items())],
                    "symbol": symbol, "next_page_token": None}
        return FakeResponse(json.dumps(body).encode())
