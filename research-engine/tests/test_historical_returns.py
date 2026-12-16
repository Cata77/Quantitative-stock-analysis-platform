"""P4 pilot step 6: executions, total returns, proven exits and the panel's coverage."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from quant_research import historical_returns as hr

SESSIONS = [date(2020, m, d) for m in range(1, 10) for d in (2, 15, 28)]
OPENS_AT = {d: datetime(d.year, d.month, d.day, 14, 30, tzinfo=UTC) for d in SESSIONS}
JANUARY = date(2020, 1, 28)
ENTRY, LEAVE, HORIZON = date(2020, 2, 2), date(2020, 3, 2), date(2020, 8, 2)


def prices(opens, last):
    return hr.Prices(SESSIONS, OPENS_AT, last, opens)


def merger(symbol="OLD", last=date(2020, 2, 15)):
    return hr.Exit(symbol, last, "REVIEW", "MERGER", 1.0, None)


def test_execution_is_the_first_session_of_the_following_month():
    assert hr.execution(SESSIONS, JANUARY) == ENTRY
    assert hr.execution(SESSIONS, JANUARY, 1) == LEAVE
    assert hr.execution(SESSIONS, JANUARY, 6) == HORIZON
    assert hr.execution([date(2020, 12, 31), date(2021, 1, 4)], date(2020, 11, 30), 1) == date(
        2021, 1, 4)
    with pytest.raises(ValueError, match="No session in 2020-10"):
        hr.execution(SESSIONS, JANUARY, 8)


def test_a_return_runs_from_opening_to_opening():
    returns = hr.Returns(prices({(1, ENTRY): 10.0, (1, LEAVE): 11.0},
                                {1: (SESSIONS[-1], 99.0)}), {})
    assert returns.between(1, ENTRY, LEAVE) == (pytest.approx(0.1), False)
    assert returns.used == set()


def test_an_exit_is_valued_at_the_last_close_and_held_in_cash():
    returns = hr.Returns(prices({(1, ENTRY): 10.0}, {1: (date(2020, 2, 15), 12.0)}),
                         {1: merger()})
    assert returns.between(1, ENTRY, LEAVE) == (pytest.approx(0.2), True)
    assert returns.between(1, ENTRY, HORIZON) == (pytest.approx(0.2), True)
    assert returns.used == {1}


def test_a_failed_issuer_is_worth_nothing_whatever_its_last_close():
    failed = hr.Exit("OLD", date(2020, 2, 15), "REVIEW", "FAILURE", None, "FAILED_VALUED_AT_ZERO")
    returns = hr.Returns(prices({(1, ENTRY): 10.0}, {1: (date(2020, 2, 15), 12.0)}), {1: failed})
    assert returns.between(1, ENTRY, LEAVE) == (-1.0, True)
    assert returns.between(1, ENTRY, HORIZON) == (-1.0, True)


def test_an_unproven_exit_or_a_missing_trade_stops_the_build():
    with pytest.raises(ValueError, match="without a proven exit"):
        hr.Returns(prices({(1, ENTRY): 10.0}, {1: (date(2020, 2, 15), 12.0)}),
                   {}).between(1, ENTRY, LEAVE)
    with pytest.raises(ValueError, match="trades later"):
        hr.Returns(prices({(1, ENTRY): 10.0}, {1: (HORIZON, 12.0)}), {}).between(
            1, ENTRY, LEAVE)


def prove(close, actions=(), review=None, quotes=None):
    """quotes: (symbol, day, field) -> price; the exit is on 15 February."""
    return hr.prove_exit("OLD", date(2020, 2, 15), close, list(actions), review,
                         lambda *key: (quotes or {}).get(key), date(2020, 2, 28))


def review(**fields):
    return {"kind": "MERGER", **fields}


def test_terms_of_alpaca_actions_are_per_share_of_the_acquired_security():
    assert hr.action_terms("cash_mergers", {"rate": 25}) == {"cashPerShare": "25"}
    assert hr.action_terms("stock_and_cash_mergers", {
        "cash_rate": 10, "acquirer_rate": 1, "acquiree_rate": 2, "acquirer_symbol": "NEW"}) == {
        "cashPerShare": "5", "shares": [{"symbol": "NEW", "perShare": "0.5"}]}
    with pytest.raises(ValueError, match="no valuation rule"):
        hr.action_terms("worthless_removals", {})


def test_an_exit_is_checked_against_its_terms():
    day, following = date(2020, 2, 15), date(2020, 2, 28)
    action = ("stock_mergers", {"acquirer_rate": 2, "acquiree_rate": 1,
                                "acquirer_symbol": "NEW"})
    found, problem = prove(20.2, [action], quotes={("NEW", day, "close"): 10.0})
    assert problem is None
    assert (found.source, found.kind, found.terms_ratio) == ("ALPACA", "stock_mergers", 1.01)
    assert found.check == "WITHIN_TOLERANCE"

    terms = {"cashPerShare": "5", "shares": [{"symbol": "NEW", "perShare": "1"}],
             "valued": "NEXT_SESSION"}
    found, problem = prove(15.0, review=review(terms=terms),
                           quotes={("NEW", following, "open"): 10.0,
                                   ("NEW", day, "close"): 99.0})
    assert problem is None and found.terms_ratio == 1.0


@pytest.mark.parametrize("close,fields,expected", [
    (10.0, None, "EXIT_REVIEW_REQUIRED"),
    (11.0, {"terms": {"cashPerShare": "10"}}, "LAST_CLOSE_DIFFERS_FROM_TERMS:1.1000"),
    (10.0, {"terms": {"cashPerShare": "10"}, "difference": "why"},
     "DIFFERENCE_REVIEW_NOT_NEEDED"),
    (10.0, {"terms": {"shares": [{"symbol": "NEW", "perShare": "1"}]}},
     "SUCCESSOR_WITHOUT_PRICE"),
    (10.0, {"terms": {"cashPerShare": "10"}, "unpriced": "why"}, "UNPRICED_REVIEW_HAS_A_PRICE"),
])
def test_unproven_exits(close, fields, expected):
    assert prove(close, review=fields and review(**fields)) == (None, expected)


def test_explained_differences_and_exits_without_a_priced_successor():
    found, _ = prove(11.0, review=review(terms={"cashPerShare": "10"}, difference="dividend"))
    assert (found.terms_ratio, found.note) == (1.1, "dividend")
    assert found.check == "EXPLAINED_DIFFERENCE"
    found, _ = prove(10.0, review=review(
        terms={"shares": [{"symbol": "NEW", "perShare": "1"}]}, unpriced="not collected"))
    assert (found.terms_ratio, found.note) == (None, "SUCCESSOR_NOT_IN_COLLECTION")
    found, _ = prove(10.0, review={"kind": "CONTINUES"})
    assert found.check == "CONTINUES_OUTSIDE_LINE"
    found, _ = prove(10.0, review={"kind": "FAILURE"})
    assert (found.kind, found.check) == ("FAILURE", "FAILED_VALUED_AT_ZERO")


def test_the_committed_reviews_are_valid(tmp_path):
    _, reviews = hr.load_reviews()
    assert len(reviews) > 30
    entry = {"symbol": "OLD", "lastSession": "2020-02-15", "kind": "MERGER", "accession": "a",
             "reviewed": "2026-12-15", "evidence": "e"}
    path = tmp_path / "reviews.json"
    path.write_text(json.dumps({"exits": [entry]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid or duplicate"):      # a merger without terms
        hr.load_reviews(path)
    failure = {**entry, "kind": "FAILURE"}
    path.write_text(json.dumps({"exits": [failure]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid or duplicate"):      # no regulator's statement
        hr.load_reviews(path)
    path.write_text(json.dumps({"exits": [{**failure, "source": "https://x"}]}), encoding="utf-8")
    assert len(hr.load_reviews(path)[1]) == 1


def member(name, profile="GENERAL", eligible=True, cap=100.0):
    return {"instrument_id": name, "issuer_id": f"issuer-{name}", "symbol": name.upper(),
            "sector": "Energy", "profile": profile, "eligible": eligible,
            "reasons": [] if eligible else ["ILLIQUID:detail"], "score": 1.0 if eligible else None,
            "score_status": "COMPLETE", "families": "value+momentum", "market_cap": cap}


def month(rows, knowledge=datetime(2020, 2, 2, 14, 0, tzinfo=UTC)):
    return hr.Month(JANUARY, knowledge, rows)


def test_the_panel_counts_every_member_it_leaves_out():
    lines = {"kept": 1, "gone": 2, "bank": 3, "bad": 4}
    book = prices({(1, ENTRY): 10.0, (1, LEAVE): 11.0, (1, HORIZON): 12.0, (3, ENTRY): 5.0},
                  {n: (SESSIONS[-1], 1.0) for n in (1, 3, 4)} | {2: (JANUARY, 1.0)})
    members = [member("kept", cap=None), member("gone"), member("bank", "BANK"),
               member("bad", eligible=False)]
    assert hr.crossing([month(members)], lines, book) == set()
    rows, counts = hr.panel_rows(month(members), lines, hr.Returns(book, {}))
    (row,) = rows
    assert (row["instrument_id"], row["expected_count"]) == ("kept", 3)
    assert row["total_return"] == pytest.approx(0.1)
    assert row["forward_6m"] == pytest.approx(0.2)
    assert set(row) == set(hr.PANEL_COLUMNS)
    assert counts["outcomes"] == {"BANK_WITHOUT_HISTORICAL_FR_Y9C": 1, "NOT_SCORED": 1,
                                  "NOT_TRADABLE_AT_EXECUTION": 1, "PANEL": 1}
    assert counts["notScoredReasons"] == {"ILLIQUID": 1}
    assert counts["withoutMarketCap"] == 1


def test_lines_that_stop_inside_the_horizon_need_a_proof():
    book = prices({}, {1: (date(2020, 7, 28), 1.0), 2: (HORIZON, 1.0)})
    assert hr.crossing([month([member("a"), member("b")])], {"a": 1, "b": 2}, book) == {1}


def test_a_cutoff_after_the_execution_is_refused():
    with pytest.raises(ValueError, match="after the execution"):
        hr.panel_rows(month([], datetime(2020, 2, 2, 15, 0, tzinfo=UTC)), {},
                      hr.Returns(prices({}, {}), {}))


def test_later_information_is_counted():
    canonical = {"request": {"knowledgeCutoff": "2020-02-02T14:00:00Z",
                             "scoreDate": "2020-01-28"},
                 "inputs": [{"facts": [
                     {"availableAt": "2020-02-02T14:00:00Z", "end": "2019-12-31"},
                     {"availableAt": "2020-02-02T14:00:01Z", "end": "2020-01-31"}],
                     "priceLineage": [{"date": "2020-01-28"}, {"date": "2020-02-02"}]}]}
    assert dict(hr.late_information(canonical)) == {
        "FACT_AVAILABLE_AFTER_CUTOFF": 1, "FACT_PERIOD_AFTER_SCORE_DATE": 1,
        "PRICE_AFTER_SCORE_DATE": 1}
