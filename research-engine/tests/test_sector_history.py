"""Historical GICS sectors of the members from month-end Wikipedia list revisions (P4, step 3)."""

from __future__ import annotations

import io
import json
import urllib.error
from datetime import UTC, date, datetime

import pytest

from quant_research import sector_history as sh

SP_TABLE = """{| class="wikitable sortable" id="constituents"
! Symbol !! Security !! GICS Sector !! GICS Sub-Industry !! CIK
|-
| {{NyseSymbol|MMM}} || [[3M]] || Industrials || Industrial Conglomerates || 0000066740
|-
| {{NasdaqSymbol|GOOGL}} || [[Alphabet Inc.]] (Class A) || Information Technology || Web || 1652044
|-
| {{NasdaqSymbol|GOOG}} || [[Alphabet Inc.]] (Class C) || Information Technology || Web || 1652044
|-
| {{NyseSymbol|T}} || [[AT&T]] || Telecommunications Services || Integrated || 0000732717
|}"""

NASDAQ_TABLE = """{| class="wikitable sortable" id="constituents"
!Company|| Ticker|| GICS Sector|| GICS Sub-Industry
|-
| [[Baidu]] || BIDU || Communication Services || Interactive Media
|}"""


def revision(text: str, revid: int = 1, timestamp: str = "2018-01-20T10:00:00Z") -> dict:
    return {"revid": revid, "timestamp": timestamp, "text": text}


def table(key: str, text: str, revid: int = 1) -> sh.Table:
    rows, _ = sh.constituents(text)
    return sh.Table(key, revision(text, revid), rows)


def test_month_ends_and_cutoff():
    assert sh.month_ends(date(2015, 12, 31), date(2016, 3, 31)) == [
        date(2015, 12, 31), date(2016, 1, 31), date(2016, 2, 29), date(2016, 3, 31)]
    # the end of the month-end day in New York: 05:00 UTC in winter, 04:00 UTC in summer
    assert sh.cutoff(date(2016, 1, 31)) == datetime(2016, 2, 1, 5, tzinfo=UTC)
    assert sh.cutoff(date(2016, 6, 30)) == datetime(2016, 7, 1, 4, tzinfo=UTC)


def test_constituents_reads_the_sector_and_cik_columns():
    rows, name = sh.constituents(SP_TABLE)
    assert name == "constituents"
    assert [(r.symbol, r.sector, r.cik) for r in rows] == [
        ("MMM", "Industrials", "0000066740"),
        ("GOOGL", "Information Technology", "0001652044"),
        ("GOOG", "Information Technology", "0001652044"),
        ("T", "Telecommunications Services", "0000732717")]


def test_constituents_splits_a_header_written_with_double_bars():
    rows, _ = sh.constituents(NASDAQ_TABLE)
    assert [(r.symbol, r.sector, r.cik) for r in rows] == [
        ("BIDU", "Communication Services", None)]


def test_a_table_without_a_sector_column_is_not_used():
    assert sh.constituents("{|\n! Company !! Ticker\n|-\n| Apple || AAPL\n|}") is None


def test_sector_names_are_gics_names_or_explicit_aliases():
    assert sh.canonical_sector("Telecommunications Services") == "Telecommunication Services"
    assert sh.canonical_sector("information  technology") == "Information Technology"
    assert sh.canonical_sector("Technology") is None


def period(index: str, symbol: str, cik: str, start: str, end: str | None = None) -> sh.Period:
    return sh.Period(index, symbol, cik, symbol, date.fromisoformat(start),
                     date.fromisoformat(end) if end else None)


JAN, FEB, MAR = date(2018, 1, 31), date(2018, 2, 28), date(2018, 3, 31)


def test_sp500_members_match_by_cik_then_symbol():
    tables = {JAN.isoformat(): {"SP500": table("SP500", SP_TABLE)}}
    periods = [period("SP500", "GOOGL", "0001652044", "2016-01-01"),
               period("SP500", "MMM", "0000000001", "2016-01-01")]   # CIK unknown to the list
    assigned, issues = sh.assign(periods, tables, [], [JAN])
    assert assigned[(JAN, "0001652044")].match == "CIK"
    assert assigned[(JAN, "0000000001")].match == "SYMBOL"
    assert assigned[(JAN, "0000000001")].sector == "Industrials"
    assert not issues["gaps"]


def test_a_member_removed_early_keeps_the_sector_of_an_earlier_list():
    without_mmm = SP_TABLE.replace("| {{NyseSymbol|MMM}} || [[3M]] || Industrials || "
                                   "Industrial Conglomerates || 0000066740\n|-\n", "")
    tables = {JAN.isoformat(): {"SP500": table("SP500", SP_TABLE, 1)},
              FEB.isoformat(): {"SP500": table("SP500", without_mmm, 2)}}
    periods = [period("SP500", "MMM", "0000066740", "2016-01-01", "2018-03-02")]
    assigned, _ = sh.assign(periods, tables, [], [JAN, FEB])
    assert assigned[(FEB, "0000066740")].month == JAN.isoformat()
    assert assigned[(FEB, "0000066740")].revid == 1


def test_a_later_list_is_never_used():
    tables = {MAR.isoformat(): {"SP500": table("SP500", SP_TABLE)}}
    periods = [period("SP500", "MMM", "0000066740", "2018-01-01")]
    assigned, issues = sh.assign(periods, tables, [], [JAN, FEB, MAR])
    assert (JAN, "0000066740") not in assigned and (MAR, "0000066740") in assigned
    assert issues["gaps"][0]["memberMonths"] == 2


def test_nasdaq_only_members_use_the_nasdaq_table_then_a_dated_review():
    tables = {MAR.isoformat(): {"NASDAQ100_ARTICLE": table("NASDAQ100_ARTICLE", NASDAQ_TABLE)}}
    periods = [period("NASDAQ100", "BIDU", "0001329099", "2016-01-01")]
    reviews = [sh.Review("0001329099", date(2016, 1, 1), date(2018, 2, 1),
                         "Information Technology", "BIDU", "GICS_CHANGE", "test", "2026-12-14")]
    assigned, issues = sh.assign(periods, tables, reviews, [JAN, FEB, MAR])
    assert assigned[(JAN, "0001329099")].source == "LOCAL_REVIEW"
    assert assigned[(JAN, "0001329099")].available_at is None
    assert assigned[(MAR, "0001329099")].source == "NASDAQ100_ARTICLE"
    assert issues["gaps"] == [{"cik": "0001329099", "symbols": ["BIDU"], "name": "BIDU",
                               "indices": ["NASDAQ100"], "from": FEB.isoformat(),
                               "through": FEB.isoformat(), "memberMonths": 1}]


def test_share_classes_with_different_sectors_are_a_conflict():
    split = SP_TABLE.replace("(Class C) || Information Technology", "(Class C) || Industrials")
    tables = {JAN.isoformat(): {"SP500": table("SP500", split)}}
    periods = [period("SP500", "GOOGL", "0001652044", "2016-01-01")]
    _, issues = sh.assign(periods, tables, [], [JAN])
    assert issues["conflicts"][0]["sectors"] == ["Industrials", "Information Technology"]


def test_sector_changes_compare_gics_names():
    first = sh.Assignment("Telecommunications Services", "SP500", 1, "t", "CIK")
    second = sh.Assignment("Telecommunication Services", "SP500", 2, "t", "CIK")
    third = sh.Assignment("Communication Services", "SP500", 3, "t", "CIK")
    changes = sh.sector_changes({(JAN, "1"): first, (FEB, "1"): second, (MAR, "1"): third})
    assert [(c["from"], c["to"]) for c in changes] == [
        ("Telecommunication Services", "Communication Services")]


def test_reviews_must_name_a_gics_sector(tmp_path):
    path = tmp_path / "reviews.json"
    path.write_text(json.dumps({"reviews": [{
        "cik": "1", "symbol": "X", "from": "2016-01-01", "to": None, "sector": "Tech",
        "basis": "LATER_LIST", "evidence": "e", "reviewed": "2026-12-14"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a GICS sector"):
        sh.load_reviews(path)


def review_entry(start: str, end: str | None, sector: str | None, basis: str) -> dict:
    return {"cik": "1", "symbol": "X", "from": start, "to": end, "sector": sector,
            "basis": basis, "evidence": "e", "reviewed": "2026-12-14"}


def test_a_review_without_a_sector_needs_the_no_source_basis(tmp_path):
    path = tmp_path / "reviews.json"
    path.write_text(json.dumps({"reviews": [
        review_entry("2016-01-01", "2016-09-01", None, "LATER_LIST")]}), encoding="utf-8")
    with pytest.raises(ValueError, match="basis"):
        sh.load_reviews(path)
    path.write_text(json.dumps({"reviews": [
        review_entry("2016-01-01", "2016-09-01", None, "NO_SOURCE")]}), encoding="utf-8")
    assert sh.load_reviews(path)[1][0].sector is None


def test_reviews_of_one_company_must_not_overlap(tmp_path):
    path = tmp_path / "reviews.json"
    path.write_text(json.dumps({"reviews": [
        review_entry("2016-01-01", "2018-09-29", "Information Technology", "GICS_CHANGE"),
        review_entry("2018-09-01", None, "Communication Services", "LATER_LIST")]}),
        encoding="utf-8")
    with pytest.raises(ValueError, match="overlap"):
        sh.load_reviews(path)


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_wiki_retries_a_429_after_the_requested_wait():
    calls, sleeps = [], []
    body = json.dumps({"query": {"pages": [{"title": "x"}]}}).encode()

    def opener(request, timeout):
        calls.append(request.full_url)
        if len(calls) == 1:
            raise urllib.error.HTTPError(request.full_url, 429, "Too Many Requests",
                                         {"Retry-After": "7"}, None)
        return Response(body)

    wiki = sh.Wiki(opener=opener, sleep=sleeps.append, spacing=0)
    assert wiki.get({"action": "query"}) == body
    assert 7 in sleeps and len(calls) == 2


def test_an_earlier_list_matches_a_reused_symbol_only_within_the_member_period():
    old = SP_TABLE.replace("0000066740", "0000000099")     # MMM held by another issuer then
    tables = {JAN.isoformat(): {"SP500": table("SP500", old)}}
    periods = [period("SP500", "MMM", "0000066740", "2018-02-15")]
    assigned, issues = sh.assign(periods, tables, [], [JAN, FEB])
    assert (FEB, "0000066740") not in assigned
    assert issues["gaps"][0]["memberMonths"] == 1


def test_a_correction_replaces_a_list_value_only_for_its_months():
    tables = {JAN.isoformat(): {"SP500": table("SP500", SP_TABLE, 1)},
              FEB.isoformat(): {"SP500": table("SP500", SP_TABLE, 2)}}
    periods = [period("SP500", "MMM", "0000066740", "2016-01-01")]
    fix = sh.Review("0000066740", date(2018, 2, 1), date(2018, 3, 1), "Materials", "MMM",
                    "CORRECTION", "e", "2026-12-14")
    assigned, issues = sh.assign(periods, tables, [fix], [JAN, FEB])
    assert assigned[(JAN, "0000066740")].sector == "Industrials"
    assert assigned[(FEB, "0000066740")].match == "CORRECTION"
    assert issues["corrections"] == [{"month": FEB.isoformat(), "cik": "0000066740",
                                      "listed": "Industrials", "revid": 2,
                                      "corrected": "Materials"}]


def test_a_change_reverted_within_two_months_is_reported():
    def change(month, before, after):
        return {"cik": "1", "month": month, "from": before, "to": after, "revid": 9}
    flips = sh.transient_changes([change("2019-03-31", "Information Technology", "Financials"),
                                  change("2019-04-30", "Financials", "Information Technology")])
    assert flips == [{"cik": "1", "from": "2019-03-31", "until": "2019-04-30",
                      "sector": "Information Technology", "listed": "Financials", "revid": 9}]
    slow = [change("2016-09-30", "Industrials", "Consumer Discretionary"),
            change("2016-12-31", "Consumer Discretionary", "Industrials")]
    assert sh.transient_changes(slow) == []
