"""Issuer identity of membership intervals: sources, filing-history fit, chains and reviews."""

import io
import json
import urllib.error
from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest

from quant_research import membership_identity as mi

EVIDENCE = "Primary evidence that is long enough to be read."


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def registrant(first="2000-01-03", last="2026-11-30", periodic=None, name="Abc Inc",
               succession=()):
    if periodic is None:
        periodic = [f"{y}-{m:02d}-05" for y in range(2015, 2027) for m in (2, 5, 8, 11)
                    if f"{y}-{m:02d}-05" >= first]
    return {"name": name, "formerNames": [], "tickers": [], "exchanges": [],
            "firstFiling": first, "lastFiling": last, "periodic": periodic,
            "deregistration": [], "succession": list(succession)}


def interval(symbol, begins, ends="", link="", cik=""):
    return {"index": "SP500", "symbol": symbol, "from": begins, "to": ends, "name": symbol,
            "companyLink": link, "cik": cik}


# --- retrieval ------------------------------------------------------------------------------

def test_client_sends_the_sec_agent_only_to_sec_retries_and_records_checksums():
    seen, waits = [], []
    answers = [urllib.error.HTTPError("u", 429, "slow", {}, io.BytesIO()), b'{"a": 1}',
               urllib.error.HTTPError("u", 404, "missing", {}, io.BytesIO()), b"{}"]

    def opener(request, timeout):
        seen.append(request)
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return Response(answer)

    client = mi.Client("Research contact@example.org", opener, waits.append)
    assert client.get("https://data.sec.gov/submissions/CIK1.json", 0.1) == {"a": 1}
    assert seen[0].get_header("User-agent") == "Research contact@example.org"
    assert client.get("https://data.sec.gov/submissions/CIK2.json", 0.1) is None
    assert client.get("https://www.wikidata.org/w/api.php?x=1", 0.5) == {}
    assert seen[-1].get_header("User-agent") == mi.USER_AGENT
    assert waits == [3, 0.1, 0.5]
    assert [r.get("status") for r in client.responses] == [None, 404, None]
    assert client.responses[0]["sha256"]


class Fake:
    def __init__(self, answers):
        self.answers, self.urls, self.responses = answers, [], []

    def get(self, url, pause):
        self.urls.append(url)
        for key, answer in self.answers.items():
            if key in url:
                return answer(url) if callable(answer) else answer
        return None


def test_articles_resolve_through_normalization_and_redirects():
    body = {"query": {"normalized": [{"from": "red hat", "to": "Red hat"}],
                      "redirects": [{"from": "Red hat", "to": "Red Hat"},
                                    {"from": "Facebook", "to": "Meta Platforms"}],
                      "pages": [{"title": "Red Hat", "pageprops": {"wikibase_item": "Q1"}},
                                {"title": "Meta Platforms",
                                 "pageprops": {"wikibase_item": "Q2"}},
                                {"title": "Nowhere", "missing": True}]}}
    client = Fake({"en.wikipedia.org": body})
    assert mi.wikidata_items(client, ["red hat", "Facebook", "Nowhere"]) == {
        "red hat": "Q1", "Facebook": "Q2", "Nowhere": None}
    assert parse_qs(urlparse(client.urls[0]).query)["redirects"] == ["1"]


def test_entities_keep_non_deprecated_ciks_padded():
    def claim(value, rank="normal"):
        return {"rank": rank, "mainsnak": {"datavalue": {"value": value}}}

    body = {"entities": {"Q1": {"labels": {"en": {"value": "Abc"}}, "lastrevid": 7,
                                "claims": {"P5531": [claim("320193"),
                                                     claim("999", "deprecated")],
                                           "P946": [claim("US0378331005")]}}}}
    entities = mi.wikidata_entities(Fake({"wikidata.org": body}), ["Q1"])
    assert entities == {"Q1": {"label": "Abc", "lastrevid": 7, "ciks": ["0000320193"],
                               "isins": ["US0378331005"]}}


def test_registrant_reads_older_filing_pages_back_to_2015():
    recent = {"form": ["10-Q", "8-K", "10-K/A", "25", "8-K12B", "SC 13G/A"],
              "filingDate": ["2020-05-01", "2020-03-01", "2020-02-20", "2020-06-30",
                             "2020-01-02", "2020-02-14"],
              "accessionNumber": ["a1", "a2", "a3", "a4", "a5", "0001-20-000001"],
              "primaryDocument": ["q.htm", "k.htm", "a.htm", "d.htm", "s.htm", "g.htm"]}
    main = {"name": "Abc Inc", "tickers": ["ABC"], "formerNames": [],
            "filings": {"recent": recent, "files": [
                {"name": "CIK0000000001-submissions-001.json", "filingFrom": "2016-01-04",
                 "filingTo": "2019-12-31"},
                {"name": "CIK0000000001-submissions-002.json", "filingFrom": "1996-01-02",
                 "filingTo": "2014-06-30"}]}}
    older = {"form": ["10-Q", "10-K"], "filingDate": ["2016-05-02", "2014-12-01"]}
    client = Fake({"CIK0000000001.json": main, "submissions-001": older})
    found = mi.sec_registrant(client, "0000000001")
    assert found["firstFiling"] == "1996-01-02" and found["lastFiling"] == "2020-06-30"
    assert found["periodic"] == ["2016-05-02", "2020-02-20", "2020-05-01"]
    assert found["deregistration"] == ["2020-06-30 25"]
    assert found["succession"] == ["2020-01-02"]
    assert found["schedules"] == [["2020-02-14", "SC 13G/A", "0001-20-000001", "g.htm"]]
    assert not any("submissions-002" in u for u in client.urls)
    assert mi.sec_registrant(Fake({}), "0000000002") is None


# --- assignment -----------------------------------------------------------------------------

def test_fit_flags_a_registrant_that_does_not_cover_the_period():
    begins, ends = date(2016, 1, 1), date(2021, 12, 20)
    assert mi.fit(registrant(), begins, ends) == []
    assert mi.fit(registrant(first="2018-10-10"), begins, ends) == [
        "REGISTRANT_AFTER_START", "PERIODIC_GAP"]
    assert mi.fit(registrant(last="2019-01-10", periodic=["2016-02-01", "2016-11-01",
                                                          "2017-10-01", "2018-09-01"]),
                  begins, ends) == ["REGISTRANT_GONE_BEFORE_END", "PERIODIC_GAP"]
    assert mi.fit(None, begins, ends) == ["NO_SEC_DATA"]


def test_continuations_join_the_intervals_of_a_symbol_change():
    rows = [interval("PCLN", "2016-01-01", "2018-02-27"), interval("BKNG", "2018-02-27"),
            interval("OTHER", "2016-01-01")]
    successor, predecessor = mi.continuations(rows, [
        {"effective": "2018-02-27", "old": "PCLN", "new": "BKNG"},
        {"effective": "2019-01-01", "old": "X", "new": "Y"}])
    assert successor == {0: 1} and predecessor == {1: 0}


SOURCES = {
    "articles": {"Booking Holdings": "Q1", "Twenty-First Century Fox": "Q2",
                 "Fox Corporation": "Q3", "Holding": "Q4"},
    "entities": {"Q1": {"ciks": ["0001075531"]}, "Q2": {"ciks": ["0001308161"]},
                 "Q3": {"ciks": ["0001754301"]}, "Q4": {"ciks": ["0000000001", "0000000002"]}},
    "secCurrentTickers": {"BKNG": "0001075531", "BRK-B": "0001067983"},
    "registrants": {"0001075531": registrant(), "0001067983": registrant(),
                    "0001308161": registrant(last="2019-03-20"),
                    "0001754301": registrant(first="2018-10-10"),
                    "0000000001": registrant(first="2019-01-02"),
                    "0000000002": registrant()},
}


def test_direct_sources_chains_and_disagreements():
    rows = [interval("CBG", "2016-01-01", "2018-03-20"),
            interval("PCLN", "2016-01-01", "2018-02-27"),
            interval("BKNG", "2018-02-27", link="Booking Holdings", cik="0001075531"),
            interval("BRK.B", "2016-01-01", cik="0001067983"),
            interval("HOLD", "2016-01-01", "2020-01-02", link="Holding")]
    renames = [{"effective": "2018-02-27", "old": "PCLN", "new": "BKNG"}]
    periods = mi.assign("SP500", rows, renames, SOURCES, date(2026, 12, 9), [], [])
    by = {p["symbol"]: p for p in periods}
    assert (by["BKNG"]["cik"], by["BKNG"]["source"], by["BKNG"]["flags"]) == (
        "0001075531", "CURRENT_LIST+SEC_CURRENT_TICKER+WIKIDATA", [])
    assert (by["PCLN"]["cik"], by["PCLN"]["source"]) == ("0001075531", "CONTINUATION")
    assert (by["BRK.B"]["source"], by["BRK.B"]["to"]) == ("CURRENT_LIST+SEC_CURRENT_TICKER", "")
    assert (by["CBG"]["cik"], by["CBG"]["flags"]) == ("", ["NO_CIK"])
    assert by["HOLD"]["cik"] == "0000000002"           # the CIK that fits the period
    assert by["HOLD"]["flags"] == ["SOURCES_DISAGREE"]


def test_a_chain_of_symbol_changes_is_followed_link_by_link():
    rows = [interval("CBS", "2016-01-01", "2019-12-05"), interval("VIAC", "2019-12-05",
                                                                  "2022-02-17"),
            interval("BKNG", "2022-02-17", link="Booking Holdings")]
    renames = [{"effective": "2019-12-05", "old": "CBS", "new": "VIAC"},
               {"effective": "2022-02-17", "old": "VIAC", "new": "BKNG"}]
    periods = mi.assign("SP500", rows, renames, SOURCES, date(2026, 12, 9), [], [])
    assert [(p["symbol"], p["cik"], p["source"]) for p in periods] == [
        ("CBS", "0001075531", "CONTINUATION"), ("VIAC", "0001075531", "CONTINUATION"),
        ("BKNG", "0001075531", "SEC_CURRENT_TICKER+WIKIDATA")]


def test_a_review_splits_an_interval_whose_issuer_changed_under_one_ticker():
    rows = [{**interval("FOXA", "2016-01-01", "2021-12-20", link="Fox Corporation"),
             "index": "NASDAQ100"}]
    unreviewed = mi.assign("NASDAQ100", rows, [], SOURCES, date(2026, 12, 9), [], [])
    assert unreviewed[0]["flags"] == ["REGISTRANT_AFTER_START", "PERIODIC_GAP"]
    review = {"index": "NASDAQ100", "symbol": "FOXA", "from": "2016-01-01",
              "periods": [{"from": "2016-01-01", "cik": "0001308161"},
                          {"from": "2019-03-19", "cik": "0001754301"}]}
    periods = mi.assign("NASDAQ100", rows, [], SOURCES, date(2026, 12, 9), [review], [])
    assert [(p["from"], p["to"], p["cik"], p["source"], p["flags"]) for p in periods] == [
        ("2016-01-01", "2019-03-19", "0001308161", "REVIEW", []),
        ("2019-03-19", "2021-12-20", "0001754301", "REVIEW", [])]


def test_flag_reviews_explain_one_flag():
    rows = [interval("NEW", "2016-01-01", link="Fox Corporation")]
    flag = {"index": "SP500", "symbol": "NEW", "from": "2016-01-01",
            "flag": "REGISTRANT_AFTER_START"}
    periods = mi.assign("SP500", rows, [], SOURCES, date(2026, 12, 9), [], [flag])
    assert periods[0]["reviewed"] == ["REGISTRANT_AFTER_START"]


# --- build ----------------------------------------------------------------------------------

def write_csv(path, rows):
    header = list(rows[0].keys())
    lines = [",".join(header)] + [",".join(str(r[h]) for h in header) for r in rows]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def change_row(index, row, effective, added, removed):
    return {"index": index, "row": row, "effective": effective, "date_text": effective,
            "added": added, "added_name": added, "added_link": "", "removed": removed,
            "removed_name": removed, "removed_link": "", "reason": "x"}


def test_build_writes_identity_tables_and_counts_companies_by_cik(tmp_path):
    sp500 = [interval("PCLN", "2016-01-01", "2018-02-27"),
             interval("BKNG", "2018-02-27", link="Booking Holdings", cik="0001075531"),
             interval("BRK.B", "2016-01-01", cik="0001067983")]
    nasdaq = [{**interval("BKNG", "2016-01-01", link="Booking Holdings"),
               "index": "NASDAQ100"}]
    write_csv(tmp_path / "sp500-intervals.csv", sp500)
    write_csv(tmp_path / "nasdaq100-intervals.csv", nasdaq)
    write_csv(tmp_path / "sp500-changes.csv", [change_row("SP500", 1, "2015-01-02", "BRK.B",
                                                          "OLD")])
    write_csv(tmp_path / "nasdaq100-changes.csv", [change_row("NASDAQ100", 1, "2015-01-02",
                                                              "BKNG", "OLD")])
    renames = [{"effective": "2018-02-27", "old": "PCLN", "new": "BKNG"}]
    (tmp_path / "validation.json").write_text(json.dumps({
        "historyStart": "2016-01-01",
        "indices": {"SP500": {"anchor": "2026-12-07", "renamesApplied": renames},
                    "NASDAQ100": {"anchor": "2026-10-24", "renamesApplied": []}}}),
        encoding="utf-8")
    reviews = tmp_path / "reviews.json"
    reviews.write_text(json.dumps({"symbolChanges": []}), encoding="utf-8")
    sources = {**SOURCES, "retrievedAt": "2026-12-10T10:00:00+00:00", "licenses": {},
               "responses": []}
    report = mi.build(tmp_path, sources, tmp_path / "out", reviews)
    sp = report["indices"]["SP500"]
    assert sp["withCik"] == 3 and sp["unexplained"] == []
    assert sp["bySource"] == {"CONTINUATION": 1, "CURRENT_LIST+SEC_CURRENT_TICKER+WIKIDATA": 1,
                              "CURRENT_LIST+SEC_CURRENT_TICKER": 1}
    assert sp["currentListVersusSec"] == {"AGREE": 2}
    assert set(sp["monthEndCompanies"].values()) == {2}
    assert (tmp_path / "out" / "nasdaq100-identity.csv").exists()
    summary = mi.summarize(report)
    assert summary["SP500"]["companiesRange"] == [2, 2]
    assert "cusip" not in summary["SP500"]
    pages = {"covers": {"a1": {"cik": "0001075531", "date": "2017-02-14", "url": "u1",
                               "issuer": "Abc Inc", "cusips": ["741503403"]},
                        "a2": {"cik": "0001075531", "date": "2019-02-14", "url": "u2",
                               "issuer": "Abc Inc", "cusips": ["09857L108"]},
                        "a3": {"cik": "0001075531", "date": "2019-03-14", "url": "u3",
                               "issuer": "Other Holdings", "cusips": ["037833100"]}}}
    report = mi.build(tmp_path, sources, tmp_path / "out", reviews, pages)
    statuses = {p.split(",")[1] + p.split(",")[4]: p for p in (
        tmp_path / "out" / "sp500-identity.csv").read_text(encoding="utf-8").splitlines()[1:]}
    assert report["indices"]["SP500"]["cusip"]["byStatus"] == {"SINGLE": 2, "NONE": 1}
    assert "741503403" in statuses["PCLN2016-01-01"]
    assert "09857L108" in statuses["BKNG2018-02-27"]
    reviews.write_text(json.dumps({"symbolChanges": [], "identityFlagReviews": [
        {"index": "SP500", "symbol": "BKNG", "from": "2018-02-27", "flag": "PERIODIC_GAP",
         "evidence": EVIDENCE, "reviewed": "2026-12-10"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="matching no flag"):
        mi.build(tmp_path, sources, tmp_path / "out", reviews)


def test_queries_use_name_article_and_registrant_names_without_suffixes():
    row = interval("CI", "2016-01-01", link="Cigna (company)#History")
    row["name"] = "Cigna Corporation"
    chosen = {"name": "Cigna Group", "formerNames": [{"name": "Halfmoon Parent, Inc."}]}
    assert mi.queries(row, chosen) == ["Cigna Corporation", "Cigna", "Cigna Group",
                                       "Halfmoon Parent Inc.", "Halfmoon Parent"]


def test_search_keeps_padded_ciks_of_the_first_hits():
    client = Fake({"efts.sec.gov": {"hits": {"hits": [{"_id": "773910"}, {"_id": "x"}]}}})
    assert mi.search(client, "Anadarko Petroleum") == ["0000773910"]
    assert "keysTyped=Anadarko%20Petroleum" in client.urls[0]


def test_needs_search_when_nothing_or_only_later_registrants_are_known():
    later = interval("FOXA", "2016-01-01", "2021-12-20", link="Fox Corporation")
    assert mi.needs_search(later, SOURCES, date(2026, 12, 9))
    assert mi.needs_search(interval("CBG", "2016-01-01", "2018-03-20"), SOURCES,
                           date(2026, 12, 9))
    assert not mi.needs_search(interval("BKNG", "2018-02-27", link="Booking Holdings"),
                               SOURCES, date(2026, 12, 9))


def test_the_current_holder_of_a_ticker_is_a_verified_fallback():
    sources = {**SOURCES, "secCurrentTickers": {**SOURCES["secCurrentTickers"],
                                                "KSS": "0000885639", "Q": "0002060000"},
               "registrants": {**SOURCES["registrants"], "0000885639": registrant(),
                               "0002060000": registrant(first="2025-06-01")}}
    rows = [interval("KSS", "2016-01-01", "2020-09-21"), interval("Q", "2017-01-01",
                                                                  "2017-11-13")]
    periods = mi.assign("SP500", rows, [], sources, date(2026, 12, 9), [], [])
    assert [(p["cik"], p["source"], p["flags"]) for p in periods] == [
        ("0000885639", "SEC_TICKER_NOW", []), ("", "", ["NO_CIK"])]


def test_proposals_offer_whole_interval_matches_and_a_split_at_succession():
    sources = {**SOURCES,
               "registrants": {**SOURCES["registrants"],
                               "0000701221": registrant(last="2019-03-01", name="Cigna Corp"),
                               "0001739940": registrant(first="2018-05-16",
                                                        succession=["2018-12-20"]),
                               "0000000009": registrant(name="Unrelated")},
               "searchQueries": {"SP500|CI|2016-01-01": ["Cigna"]},
               "nameSearch": {"Cigna": ["0001739940", "0000701221", "0000000009"]}}
    period = {"symbol": "CI", "intervalFrom": "2016-01-01", "from": "2016-01-01", "to": "",
              "cik": "0001739940", "flags": ["REGISTRANT_AFTER_START", "PERIODIC_GAP"],
              "reviewed": []}
    proposal = mi.propose("SP500", period, sources, date(2026, 12, 9))
    assert [c["cik"] for c in proposal["whole"]] == ["0000000009"]
    assert proposal["split"]["at"] == "2018-12-20"
    assert proposal["split"]["basis"] == "SUCCESSION_FILING"
    assert [c["cik"] for c in proposal["split"]["before"]] == ["0000701221", "0000000009"]
    assert mi.propose("SP500", {**period, "reviewed": period["flags"]}, sources,
                      date(2026, 12, 9)) is None


# --- CUSIP ----------------------------------------------------------------------------------

def test_cusip_check_digit():
    assert all(mi.cusip_valid(c) for c in ("037833100", "30303M102", "G4923G228"))
    assert not any(mi.cusip_valid(c) for c in ("037833101", "SCHEDULE1", "0378331", "ABCDEFGH5"))


def test_cover_pages_name_cusips_in_text_and_xml():
    text = ("<html><b>SCHEDULE 13G</b><p>Common Stock</p><p>032511&nbsp;10 7</p>"
            "<p>(CUSIP Number)</p><p>Page 1 of 9; filed 2019-02-14 under 13G</p></html>")
    assert mi.cover_cusips(text) == ["032511107"]
    assert mi.cover_cusips("<issuerCusip>30303M102</issuerCusip>") == ["30303M102"]
    assert mi.cover_cusips("CUSIP No. 037833101 and telephone 2125551234") == []


def test_pick_spreads_filings_and_prefers_schedules_13g():
    filings = [[f"20{y}-02-14", "SC 13G/A", f"a{y}", "d.htm"] for y in range(16, 26)]
    filings.append(["2017-05-01", "SC 13D", "d1", "d.htm"])
    chosen = mi.pick(filings, "2016-01-01", "2026-01-01", 4)
    assert [f[2] for f in chosen] == ["a16", "a19", "a22", "a25"]
    assert [f[2] for f in mi.pick(filings, "2017-03-01", "2017-06-01", 4)] == ["d1"]
    assert [f[2] for f in mi.pick(filings, "2016-06-01", "2018-01-01", 4)] == ["a17", "d1"]
    own = [["2017-02-14", "SC 13G", "0000019617-17-000001", "d.htm"],
           ["2018-02-14", "SC 13G", "0000102909-18-000001", "d.htm"]]
    assert [f[2] for f in mi.pick(own, "2016-01-01", "2026-01-01", 4, "0000019617")] == [
        "0000102909-18-000001"]


def test_covers_read_each_filing_once():
    period = {"cik": "0000773910", "from": "2016-01-01", "to": "2019-08-09"}
    registrants = {"0000773910": registrant(name="Anadarko")}
    registrants["0000773910"]["schedules"] = [["2018-02-14", "SC 13G/A", "0001-18-000001",
                                               "g.htm"]]

    class Pages(Fake):
        def raw(self, url, pause):
            self.urls.append(url)
            return b"<p>CUSIP No. 032511 10 7</p>"

    client = Pages({})
    found = mi.covers(client, [period, {**period, "from": "2017-01-01"}], registrants,
                      date(2026, 12, 9))
    assert client.urls == [
        "https://www.sec.gov/Archives/edgar/data/773910/000118000001/g.htm"]
    assert found["covers"]["0001-18-000001"]["cusips"] == ["032511107"]


def page(day, *codes):
    return {"date": day, "cusips": list(codes)}


def test_cusip_status_of_one_period():
    single = mi.cusip_of([page("2017-02-14", "032511107"), page("2019-02-14", "032511107")],
                         {"ALPACA_SYMBOL_CHANGE": ["032511107", "2016-06-01"]}, False)
    assert (single["cusip"], single["cusipStatus"], single["cusipFlags"]) == (
        "032511107", "SINGLE", [])
    assert json.loads(single["cusipTimeline"]) == [
        {"cusip": "032511107", "firstSeen": "2016-06-01", "lastSeen": "2019-02-14",
         "covers": 2, "sources": ["ALPACA_SYMBOL_CHANGE", "SCHEDULE_13G_13D"]}]
    sequential = mi.cusip_of([page("2017-02-14", "037833100"), page("2020-02-14", "30303M102")],
                             {}, False)
    assert (sequential["cusip"], sequential["cusipStatus"]) == ("", "SEQUENTIAL")
    changed_since = mi.cusip_of([page("2026-03-27", "438516106")],
                                {"CURRENT_ISIN": ["438516205", "2026-10-24"]}, False)
    assert changed_since["cusipStatus"] == "SEQUENTIAL"
    concurrent = mi.cusip_of([page("2017-02-14", "037833100", "30303M102")], {}, False)
    assert (concurrent["cusip"], concurrent["cusipStatus"]) == ("", "CONCURRENT")
    provider = mi.cusip_of([], {"CURRENT_ISIN": ["037833100", "2026-10-24"]}, False)
    assert (provider["cusip"], provider["cusipStatus"]) == ("037833100", "PROVIDER")
    shared = mi.cusip_of([page("2017-02-14", "02079K305")],
                         {"CURRENT_ISIN": ["02079K107", "2026-10-24"]}, True)
    assert (shared["cusip"], shared["cusipStatus"]) == ("02079K107", "SHARED_CIK")
    assert mi.cusip_of([], {}, False)["cusipStatus"] == "NONE"


def test_a_provider_cusip_is_flagged_only_against_a_nearby_cover():
    near = mi.cusip_of([page("2026-02-14", "032511107")],
                       {"CURRENT_ISIN": ["037833100", "2026-10-24"]}, False)
    assert near["cusipFlags"] == ["CUSIP_SOURCES_DISAGREE"]
    far = mi.cusip_of([page("2019-02-14", "032511107")],
                      {"CURRENT_ISIN": ["037833100", "2026-10-24"]}, False)
    assert far["cusipFlags"] == []


def test_provider_cusips_take_the_new_cusip_of_a_change_and_current_isins():
    rows = [interval("PCLN", "2016-01-01", "2018-02-27"), interval("BKNG", "2018-02-27"),
            {**interval("AAPL", "2016-01-01"), "isin": "US0378331005"},
            {**interval("LIN", "2018-10-31"), "isin": "IE000S9YS762"}]
    renames = [{"effective": "2018-02-27", "old": "PCLN", "new": "BKNG",
                "old_cusip": "09857L108", "new_cusip": "09857L108"}]
    assert mi.provider_cusips(rows, renames, "2026-10-24") == {
        ("BKNG", "2018-02-27"): {"ALPACA_SYMBOL_CHANGE": ["09857L108", "2018-02-27"]},
        ("AAPL", "2016-01-01"): {"CURRENT_ISIN": ["037833100", "2026-10-24"]}}


def test_the_issuer_of_a_cover_page():
    text = ("<p>SCHEDULE 13G</p><p>Under the Securities Exchange Act of 1934</p>"
            "<p>(Amendment No. 3)*</p><p>Anadarko Petroleum Corporation</p>"
            "<p>(Name of Issuer)</p><p>Common Stock</p><p>032511107</p><p>(CUSIP Number)</p>")
    assert mi.cover_issuer(text) == "Anadarko Petroleum Corporation"
    assert mi.cover_issuer("<issuerName>Dow Inc.</issuerName>") == "Dow Inc."
    assert mi.cover_issuer("Item 1(a). Name of Issuer: Skyworks Solutions, Inc. "
                           "Item 1(b). Address") == "Skyworks Solutions, Inc"
    assert mi.cover_issuer("no cover here") is None


def test_a_cover_counts_only_when_it_is_about_the_registrant():
    amgen = {"name": "AMGEN INC", "formerNames": []}
    assert mi.issuer_matches("AMGEN INC ----------", amgen)
    assert not mi.issuer_matches("KEZAR LIFE SCIENCES, INC", amgen)
    renamed = {"name": "S&P Global Inc.", "formerNames": [{"name": "McGraw Hill Financial Inc"}]}
    assert mi.issuer_matches("McGraw Hill Financial Inc", renamed)
    robinson = {"name": "C. H. ROBINSON WORLDWIDE, INC.", "formerNames": []}
    assert mi.issuer_matches("AMENDED FILING CH ROBINSON WORLDWIDE INC", robinson)
    assert not mi.issuer_matches("American Airlines Group Inc.",
                                 {"name": "AMERICAN INTERNATIONAL GROUP INC"})
    assert not mi.issuer_matches(None, amgen)
    assert mi.issuer_matches("WW Grainger Inc", {"name": "W.W. GRAINGER, INC."})
    assert not mi.issuer_matches("T-MOBILE USA", {"name": "T-Mobile US, Inc."})


def test_a_cik_named_by_more_sources_wins_and_asks_for_a_split():
    sources = {**SOURCES, "secCurrentTickers": {"XOM": "0002115436"},
               "registrants": {"0000034088": registrant(),
                               "0002115436": registrant(first="2026-04-08")},
               "articles": {"ExxonMobil": "Q9"}, "entities": {"Q9": {"ciks": ["0000034088"]}}}
    rows = [interval("XOM", "2016-01-01", link="ExxonMobil", cik="0002115436")]
    period = mi.assign("SP500", rows, [], sources, date(2026, 12, 9), [], [])[0]
    assert period["cik"] == "0002115436"
    assert period["flags"][0] == "REGISTRANT_AFTER_START"
    assert "SOURCES_DISAGREE" in period["flags"]


def test_a_chain_continues_from_the_current_holder_of_a_ticker():
    sources = {**SOURCES, "secCurrentTickers": {"JEF": "0000096223"},
               "registrants": {"0000096223": registrant()}}
    rows = [interval("LUK", "2016-01-01", "2018-05-24"),
            interval("JEF", "2018-05-24", "2019-09-26")]
    renames = [{"effective": "2018-05-24", "old": "LUK", "new": "JEF"}]
    periods = mi.assign("SP500", rows, renames, sources, date(2026, 12, 9), [], [])
    assert [(p["symbol"], p["cik"], p["source"]) for p in periods] == [
        ("LUK", "0000096223", "CONTINUATION"), ("JEF", "0000096223", "SEC_TICKER_NOW")]


def test_reviews_must_match_an_interval_and_stay_inside_it():
    rows = [interval("FOXA", "2016-01-01", "2021-12-20")]
    stale = {"index": "SP500", "symbol": "FOXA", "from": "2017-01-01",
             "periods": [{"from": "2017-01-01", "cik": "0001754301"}]}
    with pytest.raises(ValueError, match="matching no interval"):
        mi.assign("SP500", rows, [], SOURCES, date(2026, 12, 9), [stale], [])
    outside = {"index": "SP500", "symbol": "FOXA", "from": "2016-01-01",
               "periods": [{"from": "2016-01-01", "cik": "0001308161"},
                           {"from": "2022-01-03", "cik": "0001754301"}]}
    with pytest.raises(ValueError, match="outside the interval"):
        mi.assign("SP500", rows, [], SOURCES, date(2026, 12, 9), [outside], [])


def test_a_long_period_without_ownership_reports_is_flagged():
    listed = registrant()
    listed["schedules"] = [["2018-02-14", "SC 13G", "a", "d.htm"]]
    subsidiary = {**registrant(), "schedules": []}
    begins, ends = date(2016, 1, 1), date(2020, 6, 22)
    assert mi.fit(listed, begins, ends) == []
    assert mi.fit(subsidiary, begins, ends) == ["NO_OWNERSHIP_REPORTS"]
    assert mi.fit(subsidiary, date(2020, 1, 2), date(2020, 6, 22)) == []


def test_covers_record_failures_and_resume_from_an_earlier_run():
    period = {"cik": "0000773910", "from": "2016-01-01", "to": "2019-08-09"}
    registrants = {"0000773910": registrant()}
    registrants["0000773910"]["schedules"] = [
        ["2017-02-14", "SC 13G", "0001-17-000001", "a.htm"],
        ["2018-02-14", "SC 13G", "0001-18-000001", "b.htm"]]

    class Flaky(Fake):
        def raw(self, url, pause):
            self.urls.append(url)
            if "a.htm" in url:
                raise urllib.error.HTTPError(url, 504, "timeout", {}, io.BytesIO())
            return b"CUSIP No. 032511107"

    first = mi.covers(Flaky({}), [period], registrants, date(2026, 12, 9))
    assert first["covers"]["0001-17-000001"]["error"] == "504"
    assert first["covers"]["0001-18-000001"]["cusips"] == ["032511107"]
    client = Flaky({})
    client.raw = lambda url, pause: (client.urls.append(url), b"CUSIP 032511107")[1]
    second = mi.covers(client, [period], registrants, date(2026, 12, 9), first)
    assert [u.rsplit("/", 1)[1] for u in client.urls] == ["a.htm"]
    assert all(p.get("cusips") == ["032511107"] for p in second["covers"].values())


def test_covers_with_several_workers_space_their_requests():
    period = {"cik": "0000773910", "from": "2016-01-01", "to": "2019-08-09"}
    registrants = {"0000773910": registrant()}
    registrants["0000773910"]["schedules"] = [
        [f"20{y}-02-14", "SC 13G/A", f"0001-{y}-000001", "g.htm"] for y in (16, 17, 18, 19)]

    class Pages(Fake):
        waits: list = []

        def sleep(self, seconds):
            self.waits.append(seconds)

        def raw(self, url, pause):
            assert pause == 0
            self.urls.append(url)
            return b"CUSIP No. 032511107"

    client = Pages({})
    found = mi.covers(client, [period], registrants, date(2026, 12, 9), workers=3)
    assert len(client.urls) == 4 and len(found["covers"]) == 4
    assert all(p["cusips"] == ["032511107"] for p in found["covers"].values())
    # (t + spacing) - t can exceed the spacing by a rounding error when the clock did not move.
    assert all(0 < w <= mi.COVER_SPACING + 1e-9 for w in client.waits)
