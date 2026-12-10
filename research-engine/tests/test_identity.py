"""Identity continuity of new index members: proposal rule, review checks and acceptance."""

import io
import json
from datetime import date, timedelta
from urllib.parse import parse_qs, urlparse

import pytest

from quant_research.publication import identity, monthly

MEMBER = identity.Member("0001447669", "TWLO", "XNYS", "COMMON_STOCK", "CLASS_A", "Twilio Inc.")
END = date(2026, 12, 31)


def weekdays(start: date, end: date) -> list[date]:
    days, day = [], start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


SESSIONS = weekdays(identity.IDENTITY_FLOOR, END)


def closes(days):
    return {d: 50.0 + i * 0.01 for i, d in enumerate(days)}


def evidence(**overrides):
    bars = closes(SESSIONS)
    values = {"window_end": END, "sessions": SESSIONS, "listing": date(2016, 6, 23),
              "mapped": bars, "literal": dict(bars), "actions": [],
              "sec": {"name": "Twilio Inc.", "tickers": ["TWLO"], "exchanges": ["NYSE"],
                      "formerNames": [], "registrations": []}}
    values.update(overrides)
    return values


def test_an_established_member_is_valid_from_the_identity_floor_without_flags():
    proposal = identity.assess(MEMBER, **evidence())
    assert proposal["validFrom"] == "2025-08-01"
    assert proposal["listingSession"] == "2016-06-23"
    assert proposal["flags"] == []
    assert proposal["evidence"]["windowSessions"] == proposal["evidence"]["windowBars"]


def test_a_recent_listing_is_valid_from_its_first_session():
    listing = date(2026, 3, 2)
    days = [d for d in SESSIONS if d >= listing]
    proposal = identity.assess(MEMBER, **evidence(listing=listing, mapped=closes(days),
                                                  literal=closes(days)))
    assert proposal["validFrom"] == "2026-03-02"
    assert proposal["flags"] == []          # sessions before the listing are not missing


def test_a_registration_filed_with_the_listing_is_not_a_flag():
    listing = date(2026, 3, 2)
    days = [d for d in SESSIONS if d >= listing]
    sec = {**evidence()["sec"], "registrations": [{"form": "8-A12B", "filingDate": "2026-03-02"}]}
    proposal = identity.assess(MEMBER, **evidence(listing=listing, mapped=closes(days),
                                                  literal=closes(days), sec=sec))
    assert proposal["flags"] == []


@pytest.mark.parametrize(("change", "flag"), [
    ({"literal": {}}, "SYMBOL_HISTORY_DIFFERS"),
    ({"actions": [{"type": "name_changes", "process_date": "2026-05-04"}]},
     "IDENTITY_ACTIONS_IN_WINDOW"),
    ({"sec": {"tickers": ["TWLO"], "registrations": [
        {"form": "25-NSE", "filingDate": "2026-05-04"}]}}, "EXCHANGE_REGISTRATION_IN_WINDOW"),
    ({"sec": {"tickers": ["TWLO"], "formerNames": [
        {"name": "Old Name", "from": "2010-01-01T00:00:00.000Z",
         "to": "2026-02-01T00:00:00.000Z"}]}}, "RENAMED_IN_WINDOW"),
    ({"sec": {"tickers": ["TWLOX"]}}, "TICKER_NOT_REGISTERED_TO_CIK"),
])
def test_identity_doubts_are_flagged_for_the_reviewer(change, flag):
    assert flag in identity.assess(MEMBER, **evidence(**change))["flags"]


def test_bars_older_than_the_registrant_are_flagged():
    sec = {**evidence()["sec"], "firstFiling": "2023-06-01"}
    proposal = identity.assess(MEMBER, **evidence(listing=date(2016, 1, 4), sec=sec))
    assert proposal["flags"] == ["BARS_PREDATE_SEC_REGISTRANT"]
    assert proposal["validFrom"] == "2025-08-01"
    later = {**sec, "firstFiling": "2015-11-02"}
    assert identity.assess(MEMBER, **evidence(sec=later))["flags"] == []


def test_surviving_acquirers_and_distributing_parents_are_not_identity_doubts():
    member = identity.Member("0001805284", "RKT", "XNYS", "COMMON_STOCK", "UNSPECIFIED", "Rocket")
    acquirer = {"type": "stock_mergers", "acquirer_symbol": "RKT", "acquiree_symbol": "COOP",
                "process_date": "2025-10-01"}
    acquiree = {**acquirer, "acquirer_symbol": "XYZ", "acquiree_symbol": "RKT"}
    parent = {"type": "spin_offs", "source_symbol": "RKT", "new_symbol": "NEW",
              "ex_date": "2026-03-02", "process_date": "2026-03-02"}
    assert identity.identity_doubts(member, [acquirer, parent], date(2020, 8, 6)) == []
    assert identity.identity_doubts(member, [acquiree], date(2020, 8, 6)) == [acquiree]
    spun = identity.Member("0002080000", "VYLR", "XNYS", "COMMON_STOCK", "UNSPECIFIED", "Vylor")
    created = {"type": "spin_offs", "source_symbol": "CTVA", "new_symbol": "VYLR",
               "ex_date": "2026-10-01", "process_date": "2026-10-01"}
    assert identity.identity_doubts(spun, [created], date(2026, 10, 1)) == []
    assert identity.identity_doubts(spun, [created], date(2026, 9, 1)) == [created]


def test_a_ticker_change_proposes_the_earlier_symbol():
    member = identity.Member("0001474432", "P", "XNYS", "COMMON_STOCK", "UNSPECIFIED", "Everpure")
    rename = {"type": "name_changes", "old_symbol": "PSTG", "new_symbol": "P",
              "old_cusip": "74624M102", "new_cusip": "74624M102", "process_date": "2026-04-17"}
    proposal = identity.assess(member, **evidence(actions=[rename], sec={"tickers": ["P"]}))
    assert proposal["priorSymbols"] == [{"symbol": "PSTG", "exchangeMic": "XNYS",
                                         "from": "2025-08-01", "to": "2026-04-17"}]
    assert "IDENTITY_ACTIONS_IN_WINDOW" in proposal["flags"]
    chain = [{**rename, "old_symbol": "AAA", "new_symbol": "PSTG", "process_date": "2026-01-05"},
             rename]
    assert [r["symbol"] for r in identity.prior_symbols(member, chain, date(2025, 8, 1))] == [
        "AAA", "PSTG"]
    broken = [{**rename, "old_symbol": "AAA", "new_symbol": "BBB", "process_date": "2026-01-05"},
              rename]
    assert identity.prior_symbols(member, broken, date(2025, 8, 1)) == []
    cusip_only = {**rename, "old_symbol": "P", "process_date": "2026-06-01"}
    assert identity.prior_symbols(member, [rename, cusip_only], date(2025, 8, 1))[0][
        "symbol"] == "PSTG"


def test_symbol_history_covers_the_extension():
    review = {"symbol": "P", "exchangeMic": "XNYS", "validFrom": "2025-08-01",
              "priorSymbols": [{"symbol": "PSTG", "exchangeMic": "XNYS", "from": "2025-08-01",
                                "to": "2026-04-17"}]}
    assert identity.symbol_history(review, END) == [
        ("PSTG", "XNYS", date(2025, 8, 1), date(2026, 4, 17)),
        ("P", "XNYS", date(2026, 4, 17), END)]
    assert identity.symbol_history({**review, "priorSymbols": []}, END) == [
        ("P", "XNYS", date(2025, 8, 1), END)]
    with pytest.raises(ValueError, match="month end"):
        identity.symbol_history(review, date(2026, 4, 17))


def test_missing_sessions_and_absent_history_are_flagged():
    bars = closes(SESSIONS[:-3])
    gaps = identity.assess(MEMBER, **evidence(mapped=bars, literal=dict(bars)))
    assert gaps["flags"] == ["MISSING_SESSIONS"]
    assert gaps["evidence"]["missingSessions"] == [d.isoformat() for d in SESSIONS[-3:]]
    none = identity.assess(MEMBER, **evidence(listing=None, mapped={}, literal={}))
    assert none["validFrom"] is None
    assert "NO_ALPACA_BARS" in none["flags"]


def test_class_punctuation_does_not_hide_a_registered_ticker():
    member = identity.Member("0001067983", "BRK.B", "XNYS", "COMMON_STOCK", "CLASS_B", "B")
    sec = {**evidence()["sec"], "tickers": ["BRK-A", "BRK-B"]}
    assert "TICKER_NOT_REGISTERED_TO_CIK" not in identity.assess(member,
                                                                 **evidence(sec=sec))["flags"]


def accepted(**overrides):
    entry = {**identity.assess(MEMBER, **evidence()), "reviewed": "2026-12-10"}
    entry.update(overrides)
    return entry


def test_review_checks():
    key = MEMBER.key
    assert identity.review_problems(key, accepted()) == []
    assert "validFrom precedes 2025-08-01" in identity.review_problems(
        key, accepted(validFrom="2025-07-31"))
    assert "validFrom precedes the listing session" in identity.review_problems(
        key, accepted(listingSession="2026-03-02", validFrom="2026-01-02"))
    assert "key is not CIK/symbol" in identity.review_problems("0000000001/TWLO", accepted())
    flagged = accepted(flags=["MISSING_SESSIONS"])
    assert any("reviewNote" in p for p in identity.review_problems(key, flagged))
    assert identity.review_problems(key, {**flagged, "reviewNote": "x" * 20}) == []
    assert "missing reviewed" in identity.review_problems(key, accepted(reviewed=""))
    gap = [{"symbol": "PSTG", "exchangeMic": "XNYS", "from": "2025-09-01", "to": "2026-04-17"}]
    assert any("contiguous" in p for p in identity.review_problems(key, accepted(
        priorSymbols=gap)))
    partial = [{"symbol": "PSTG", "from": "2025-08-01", "to": "2026-04-17"}]
    assert any("need symbol" in p for p in identity.review_problems(key, accepted(
        priorSymbols=partial)))


def test_accept_copies_only_named_proposals_and_requires_notes_for_flags(tmp_path):
    path = tmp_path / "reviews.json"
    clean = identity.assess(MEMBER, **evidence())
    other = identity.Member("0001660134", "OKTA", "XNAS", "COMMON_STOCK", "CLASS_A", "Okta")
    flagged = {**identity.assess(other, **evidence()), "flags": ["MISSING_SESSIONS"]}
    proposals = {MEMBER.key: clean, other.key: flagged}
    assert identity.accept(proposals, ["twlo"], "", date(2026, 12, 10), path) == [MEMBER.key]
    stored = json.loads(path.read_text(encoding="utf-8"))
    assert list(stored["reviews"]) == [MEMBER.key]
    assert stored["reviews"][MEMBER.key]["reviewed"] == "2026-12-10"
    with pytest.raises(ValueError, match="reviewNote"):
        identity.accept(proposals, ["OKTA"], "", date(2026, 12, 10), path)
    with pytest.raises(ValueError, match="No proposal"):
        identity.accept(proposals, ["ANT"], "", date(2026, 12, 10), path)
    identity.accept(proposals, ["OKTA"], "Gaps checked against the exchange halt notices",
                    date(2026, 12, 11), path)
    assert identity.load_reviews(path).keys() == {MEMBER.key, other.key}


def test_a_reviewed_listing_correction_recomputes_valid_from(tmp_path):
    path = tmp_path / "reviews.json"
    proposal = identity.assess(MEMBER, **evidence(listing=date(2016, 1, 4)))
    proposals = {MEMBER.key: {**proposal, "flags": ["BARS_PREDATE_SEC_REGISTRANT"]}}
    identity.accept(proposals, ["TWLO"], "Provider history starts with another company",
                    date(2026, 12, 10), path, listing_session=date(2026, 2, 2))
    entry = identity.load_reviews(path)[MEMBER.key]
    assert entry["listingSession"] == "2026-02-02" and entry["validFrom"] == "2026-02-02"
    assert entry["proposedListingSession"] == "2016-01-04"
    two = {**proposals, "other": {**proposal, "symbol": "OKTA"}}
    with pytest.raises(ValueError, match="exactly one"):
        identity.accept(two, ["TWLO", "OKTA"], "note " * 5, date(2026, 12, 10), path,
                        listing_session=date(2026, 2, 2))


class FakeSources:
    def __init__(self, actions):
        self.calls, self.result = [], actions

    def actions(self, symbol, start, end):
        self.calls.append((symbol, start, end))
        return self.result


def test_recheck_looks_only_after_the_review_evidence():
    entry = accepted()                                # evidence through 2026-12-31 (END)
    early = {**entry, "evidence": {**entry["evidence"], "windowEnd": "2026-12-09"}}
    merger = {"type": "stock_mergers", "acquiree_symbol": "TWLO", "acquirer_symbol": "XYZ",
              "process_date": "2026-12-20"}
    fake = FakeSources([merger])
    assert identity.recheck(lambda: fake, [MEMBER], {MEMBER.key: early}, END) == [
        f"TWLO: {[merger]}"]
    assert fake.calls == [("TWLO", date(2026, 12, 10), END)]
    quiet = FakeSources([])
    assert identity.recheck(lambda: quiet, [MEMBER], {MEMBER.key: early}, END) == []

    def unused():
        raise AssertionError("no request when the evidence reaches the month end")
    assert identity.recheck(unused, [MEMBER], {MEMBER.key: entry}, END) == []
    assert identity.recheck(unused, [MEMBER], {}, END) == []


def test_invalid_reviews_file_is_refused(tmp_path):
    path = tmp_path / "reviews.json"
    path.write_text(json.dumps({"reviews": {MEMBER.key: accepted(validFrom="2024-01-02")}}))
    with pytest.raises(ValueError, match="Invalid identity review"):
        identity.load_reviews(path)
    assert identity.load_reviews(tmp_path / "absent.json") == {}


def test_the_committed_reviews_file_is_valid():
    identity.load_reviews()


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_sources_send_keys_only_in_headers_and_follow_pages():
    requests = []
    pages = [{"bars": [{"t": "2025-08-01T04:00:00Z", "c": 10.0}], "next_page_token": "p2"},
             {"bars": [{"t": "2025-08-04T04:00:00Z", "c": 11.0}], "next_page_token": None}]

    def opener(request, timeout):
        requests.append(request)
        return Response(json.dumps(pages[len(requests) - 1]).encode())

    env = {"ALPACA_API_KEY_ID": "key-id", "ALPACA_API_SECRET_KEY": "secret",
           "SEC_USER_AGENT": "Research contact@example.test"}
    sources = identity.Sources(env, opener)
    bars = sources.bars("TWLO", date(2025, 8, 1), date(2025, 8, 4), "2025-08-04")
    assert bars == {date(2025, 8, 1): 10.0, date(2025, 8, 4): 11.0}
    query = parse_qs(urlparse(requests[0].full_url).query)
    assert query["start"] == ["2025-08-01T04:00:00Z"] and query["end"] == ["2025-08-05T03:59:59Z"]
    assert query["adjustment"] == ["raw"] and query["asof"] == ["2025-08-04"]
    assert parse_qs(urlparse(requests[1].full_url).query)["page_token"] == ["p2"]
    assert requests[0].get_header("Apca-api-secret-key") == "secret"
    assert all("secret" not in url and "key-id" not in url for url in sources.retrieved)
    with pytest.raises(SystemExit, match="SEC_USER_AGENT"):
        identity.Sources({**env, "SEC_USER_AGENT": " "}, opener)


def test_identity_runs_between_the_universe_import_and_the_collection():
    assert monthly.STEPS.index("universe") < monthly.STEPS.index("identity")
    assert monthly.STEPS.index("identity") < monthly.STEPS.index("sec")
