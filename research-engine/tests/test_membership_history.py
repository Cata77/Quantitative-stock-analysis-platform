"""Historical index membership from Wikipedia: parsing, reconstruction, reviews and validation."""

import csv
import hashlib
import io
import json
from collections import Counter
from datetime import date
from urllib.parse import parse_qs, urlparse

import pytest

from quant_research import membership_history as mh

CHANGES = """
Intro text.
{| class="wikitable sortable" id="changes"
|-
! rowspan="2" |Effective Date
! colspan="2" |Added
! colspan="2" |Removed
! rowspan="2" |Reason
|-
!Ticker
!Security
!Ticker
!Security
|-
|March 2, 2026
|{{NyseSymbol|NEW}}
|[[New Co|New Company]]
|{{NasdaqSymbol|OLD}}
|[[Old Corp]]
|Old Corp was acquired.<ref>{{cite web|url=https://example.org|title=x}}</ref>
|-
| February 1, 2026 || {{NyseSymbol|SPIN}} || [[Spin Inc]] || || || Parent spun off Spin.
|-
|January 5, 2026
|
|
|DROP
|[[Drop Co
|Drop]]
|Market capitalization changes.<!-- reviewer note -->
|-
|To be announced
|LATE
|Late Co
|GONE
|Gone Co
|{{Unknown template|x}}Announced.
|}
"""

SP500_CURRENT = """
{| class="wikitable sortable" id="constituents"
|-
!Symbol !! Security !! GICS Sector !! CIK
|-
|{{NyseSymbol|NEW}} || [[New Co|New Company]] || Industrials || 0000012345
|-
|{{NyseSymbol|SPIN}} || [[Spin Inc]] || Industrials || 777
|-
|{{NyseSymbol|BRK.B}} || [[Berkshire Hathaway]] || Financials || n/a
|}
"""

NASDAQ_CURRENT = """
{| class="wikitable sortable" id="constituents"
|-
! Ticker !! Company !! ISIN
|-
| GOOGL || [[Alphabet Inc.]] (Class A) || US02079K3059
|-
| GOOG || [[Alphabet Inc.]] (Class C) || US02079K1079
|-
| XYZ || [[Xyz Corp]] || not an isin
|}
"""


def change(effective, added="", removed="", row=1, index="SP500", added_link=None,
           removed_link=None, reason=""):
    return mh.Change(index, row, effective, effective.isoformat() if effective else "TBD",
                     added, f"{added} Inc" if added else "", added_link, removed,
                     f"{removed} Inc" if removed else "", removed_link, reason)


# --- wikitext -------------------------------------------------------------------------------

def test_clean_keeps_symbols_and_link_labels_and_counts_unknown_templates():
    unknown = Counter()
    assert mh.clean("{{NyseSymbol|BRK.B}}") == "BRK.B"
    assert mh.clean("[[Alphabet Inc.|Alphabet]] &amp; [[Google]]") == "Alphabet & Google"
    assert mh.clean("{{nowrap|{{NasdaqSymbol|AAPL}}}}") == "AAPL"
    assert mh.clean("{{Citation needed|date=x}}Text", unknown) == "Text"
    assert unknown == Counter({"citation needed": 1})
    assert mh.symbol("{{NyseSymbol|brk b}}") == "BRKB"
    assert mh.plain("BRK.B") == mh.plain("BRK-B") == "BRKB"


def test_parse_date_accepts_the_wikipedia_formats_and_rejects_others():
    assert mh.parse_date("March 2, 2026") == date(2026, 3, 2)
    assert mh.parse_date("2 March 2026") == date(2026, 3, 2)
    assert mh.parse_date("2026-03-02") == date(2026, 3, 2)
    assert mh.parse_date("Mar 2, 2026.") == date(2026, 3, 2)
    assert mh.parse_date("To be announced") is None


def test_change_rows_are_parsed_without_headers_refs_or_comments():
    unknown = Counter()
    rows = mh.wikitables(CHANGES)["changes"]
    changes = mh.parse_changes("SP500", rows, unknown)
    assert [c.row for c in changes] == [1, 2, 3, 4]
    first, spin, drop, late = changes
    assert (first.effective, first.added, first.added_name, first.added_link) == (
        date(2026, 3, 2), "NEW", "New Company", "New Co")
    assert (first.removed, first.removed_link, first.reason) == ("OLD", "Old Corp",
                                                                 "Old Corp was acquired.")
    assert (spin.added, spin.removed, spin.reason) == ("SPIN", "", "Parent spun off Spin.")
    assert (drop.added, drop.removed, drop.removed_name, drop.removed_link) == (
        "", "DROP", "Drop", "Drop Co")
    assert drop.reason == "Market capitalization changes."
    assert late.effective is None and late.date_text == "To be announced"
    assert late.reason == "Announced." and unknown == Counter({"unknown template": 1})


def test_a_short_change_row_is_refused():
    rows = [[mh.Cell("March 2, 2026", False), mh.Cell("NEW", False)]]
    with pytest.raises(ValueError, match="2 cells"):
        mh.parse_changes("SP500", rows, Counter())


def test_current_lists_keep_cik_isin_and_article():
    sp500 = mh.parse_sp500_current(mh.wikitables(SP500_CURRENT)["constituents"])
    assert [(c.symbol, c.cik, c.link) for c in sp500] == [
        ("NEW", "0000012345", "New Co"), ("SPIN", "0000000777", "Spin Inc"),
        ("BRK.B", None, "Berkshire Hathaway")]
    nasdaq = mh.parse_nasdaq100_current(mh.wikitables(NASDAQ_CURRENT)["constituents"])
    assert [(c.symbol, c.isin, c.link) for c in nasdaq] == [
        ("GOOGL", "US02079K3059", "Alphabet Inc."), ("GOOG", "US02079K1079", "Alphabet Inc."),
        ("XYZ", None, "Xyz Corp")]


# --- reconstruction -------------------------------------------------------------------------

def test_reconstruction_walks_back_from_the_current_list():
    changes = [change(date(2026, 3, 2), "NEW", "OLD", row=1),
               change(date(2026, 2, 1), "SPIN", row=2),
               change(date(2026, 1, 5), removed="DROP", row=3)]
    result = mh.reconstruct("SP500", date(2026, 3, 10), {"A", "NEW", "SPIN"}, changes,
                            start=date(2026, 1, 1))
    assert result.members(date(2026, 1, 2)) == {"A", "OLD", "DROP"}
    assert result.members(date(2026, 1, 5)) == {"A", "OLD"}
    assert result.members(date(2026, 2, 1)) == {"A", "OLD", "SPIN"}
    assert result.members(date(2026, 3, 1)) == {"A", "OLD", "SPIN"}
    assert result.members(date(2026, 3, 2)) == {"A", "NEW", "SPIN"}
    assert result.anomalies == []


def test_inconsistencies_are_reported_not_repaired():
    changes = [change(date(2026, 3, 2), "GHOST", "A", row=7),
               change(date(2026, 4, 1), "LATER", "B", row=8),
               change(None, "UNDATED", row=9)]
    result = mh.reconstruct("SP500", date(2026, 3, 10), {"A", "B"}, changes,
                            start=date(2026, 1, 1))
    assert [(a["kind"], a["ticker"], a["row"]) for a in result.anomalies] == [
        ("ADDED_NOT_MEMBER", "GHOST", 7), ("REMOVED_STILL_MEMBER", "A", 7)]
    assert result.members(date(2026, 3, 1)) == {"A", "B"}
    assert [c.row for c in result.after_anchor] == [8]
    assert [c.row for c in result.undated] == [9]


def test_symbol_changes_are_undone_on_their_effective_day():
    renames = [mh.Rename(date(2022, 6, 9), "FB", "META"),
               mh.Rename(date(2022, 3, 1), "ZZZ", "YYY")]           # not a member: ignored
    result = mh.reconstruct("NASDAQ100", date(2022, 12, 1), {"META", "AAPL"}, [], renames,
                            start=date(2022, 1, 1))
    assert result.members(date(2022, 6, 8)) == {"FB", "AAPL"}
    assert result.members(date(2022, 6, 9)) == {"META", "AAPL"}
    assert result.renames_applied == [renames[0]]


def test_the_symbol_changes_of_one_day_act_together():
    renames = [mh.Rename(date(2016, 12, 7), "UA", "UAA", "LOCAL_REVIEW"),
               mh.Rename(date(2016, 12, 7), "UA.C", "UA", "LOCAL_REVIEW")]
    changes = [change(date(2016, 4, 8), "UA.C", row=241)]
    result = mh.reconstruct("SP500", date(2017, 1, 31), {"UAA", "UA"}, changes, renames,
                            start=date(2016, 1, 1))
    assert result.members(date(2016, 12, 6)) == {"UA", "UA.C"}
    assert result.members(date(2016, 4, 7)) == {"UA"}
    assert result.anomalies == []


def test_two_symbol_changes_into_one_member_are_ambiguous():
    renames = [mh.Rename(date(2023, 5, 1), "A1", "X"), mh.Rename(date(2023, 5, 1), "A2", "X")]
    result = mh.reconstruct("SP500", date(2023, 6, 1), {"X"}, [], renames,
                            start=date(2023, 1, 1))
    assert result.members(date(2023, 4, 30)) == {"X"}
    assert result.anomalies == [{"kind": "AMBIGUOUS_SYMBOL_CHANGE", "index": "SP500",
                                 "effective": "2023-05-01", "ticker": "X",
                                 "olds": ["A1", "A2"]}]


def test_when_issued_symbols_are_not_symbol_changes():
    day = date(2020, 4, 1)
    assert mh.when_issued(mh.Rename(day, "HWM.WI", "HWM"))
    assert mh.when_issued(mh.Rename(day, "BBWIWI", "BBWI"))
    assert mh.when_issued(mh.Rename(day, "VTRSV", "VTRS"))
    assert not mh.when_issued(mh.Rename(day, "FB", "META"))
    assert not mh.when_issued(mh.Rename(day, "TV", "T"))


def test_intervals_name_the_rows_that_open_and_close_them():
    changes = [change(date(2026, 3, 2), "NEW", "OLD", row=1, added_link="New Co",
                      removed_link="Old Corp", reason="Acquired.")]
    result = mh.reconstruct("SP500", date(2026, 3, 10), {"A", "NEW"}, changes,
                            start=date(2026, 1, 1))
    rows = {r["symbol"]: r for r in mh.intervals(result, changes, date(2026, 1, 1))}
    assert rows["OLD"] == {
        "index": "SP500", "symbol": "OLD", "companyLink": "Old Corp", "from": "2026-01-01",
        "to": "2026-03-02", "fromIsHistoryStart": True, "addedRow": "", "removedRow": 1,
        "name": "OLD Inc", "removalReason": "Acquired."}
    assert (rows["NEW"]["from"], rows["NEW"]["to"], rows["NEW"]["addedRow"]) == (
        "2026-03-02", "", 1)
    assert rows["A"]["fromIsHistoryStart"] is True and rows["A"]["to"] == ""


# --- reviews --------------------------------------------------------------------------------

def write_reviews(path, **sections):
    path.write_text(json.dumps({"symbolChanges": [], **sections}), encoding="utf-8")
    return path


EVIDENCE = "Primary evidence that is long enough to be read."


def test_reviewed_symbol_changes_need_evidence(tmp_path):
    path = write_reviews(tmp_path / "r.json", symbolChanges=[
        {"effective": "2016-12-07", "old": "UA", "new": "UAA", "evidence": EVIDENCE,
         "reviewed": "2026-12-10"}])
    assert mh.load_reviews(path) == [mh.Rename(date(2016, 12, 7), "UA", "UAA", "LOCAL_REVIEW")]
    write_reviews(path, symbolChanges=[{"effective": "2016-12-07", "old": "UA", "new": "UAA",
                                        "evidence": "short", "reviewed": "2026-12-10"}])
    with pytest.raises(ValueError, match="evidence"):
        mh.load_reviews(path)
    assert mh.load_reviews(tmp_path / "missing.json") == []


def test_row_corrections_must_match_exactly_one_row(tmp_path):
    correction = {"index": "NASDAQ100", "effective": "2016-02-01", "added": "AVGO",
                  "removed": "", "setRemoved": "AVGO", "removedName": "Avago Technologies",
                  "evidence": EVIDENCE, "reviewed": "2026-12-10"}
    path = write_reviews(tmp_path / "r.json", rowCorrections=[correction])
    changes = [change(date(2016, 2, 1), "AVGO", row=118, index="NASDAQ100"),
               change(date(2016, 3, 16), "NTES", "SNDK", row=116, index="NASDAQ100")]
    corrected, applied = mh.correct_rows(changes, path)
    assert (corrected[0].removed, corrected[0].removed_name) == ("AVGO", "Avago Technologies")
    assert corrected[1] == changes[1] and applied == [{**correction, "row": 118}]
    assert mh.correct_rows([change(date(2016, 2, 1), "X")], path)[1] == []    # other index
    with pytest.raises(ValueError, match="matches 0 rows"):
        mh.correct_rows(changes[1:], path)
    write_reviews(path, rowCorrections=[{**correction, "evidence": ""}])
    with pytest.raises(ValueError, match="evidence"):
        mh.correct_rows(changes, path)


# --- companies ------------------------------------------------------------------------------

def test_share_classes_and_former_members_are_keyed_by_issuer():
    current = [mh.Constituent("GOOGL", "Alphabet", isin="US02079K3059", link="Alphabet Inc."),
               mh.Constituent("GOOG", "Alphabet", isin="US02079K1079", link="Alphabet Inc."),
               mh.Constituent("NEW", "New", cik="0000012345")]
    rows = [{"symbol": "GOOGL", "companyLink": "", "from": "2016-01-01", "to": ""},
            {"symbol": "GOOG", "companyLink": "", "from": "2016-01-01", "to": ""},
            {"symbol": "GOOG", "companyLink": "Alphabet Inc.", "from": "2014-01-01",
             "to": "2015-01-01"},
            {"symbol": "NEW", "companyLink": "", "from": "2016-01-01", "to": ""},
            {"symbol": "OLD", "companyLink": "Old Corp", "from": "2016-01-01",
             "to": "2016-02-01"},
            {"symbol": "ANON", "companyLink": "", "from": "2016-01-01", "to": "2016-02-01"}]
    mh.company_keys(rows, current)
    assert [r["companyKey"] for r in rows] == [
        "cusip6:02079K", "cusip6:02079K", "cusip6:02079K", "cik:0000012345",
        "wiki:old corp", "ticker:ANON"]
    assert rows[0]["isin"] == "US02079K3059" and rows[3]["cik"] == "0000012345"
    assert mh.company_counts(rows, [date(2016, 1, 15), date(2016, 2, 1)]) == {
        "2016-01-15": 4, "2016-02-01": 2}


def period(begins, ends, companies, opened=(), closed=()):
    def summary(text):
        added, removed = text.split("/")
        return {"added": added if added != "-" else "", "removed": removed if removed != "-"
                else ""}
    return {"from": begins, "to": ends, "companies": companies,
            "openedBy": [summary(t) for t in opened], "closedBy": [summary(t) for t in closed]}


def test_company_count_deviations_are_explained_or_flagged():
    spin = period("2026-02-01", "2026-02-03", 101, ["SPIN/-"], ["-/DROP"])
    assert mh.explain(spin, 100, []) == "SPIN_OFF_WINDOW"
    shrinking = period("2026-02-03", "2026-02-09", 101, ["-/DROP"], ["-/OTHER"])
    wider = period("2026-01-20", "2026-02-03", 102, ["S1/-", "S2/-"], ["-/DROP"])
    wider["explanation"] = "SPIN_OFF_WINDOW"
    assert mh.explain(shrinking, 100, [], wider) == "SPIN_OFF_WINDOW"
    assert mh.explain(shrinking, 100, []) is None
    delayed = period("2025-07-17", "2025-07-28", 99, ["-/ANSS"], ["TRI/-"])
    assert mh.explain(delayed, 100, []) == "DELAYED_REPLACEMENT"
    odd = period("2016-01-01", "2016-01-19", 499, [], ["EXR/ACE"])
    assert mh.explain(odd, 500, []) is None
    review = {"from": "2016-01-01", "to": "2016-01-19", "companies": 499}
    assert mh.explain(odd, 500, [review]) == "REVIEWED"
    assert mh.explain(period("2026-01-01", "", 101, ["X/Y"]), 100, []) is None


def test_deviation_periods_carry_the_rows_of_their_first_and_last_day():
    rows = [{"symbol": "A", "from": "2026-01-01", "to": "", "companyKey": "a"},
            {"symbol": "S", "from": "2026-02-01", "to": "2026-02-03", "companyKey": "s"},
            {"symbol": "B", "from": "2026-01-01", "to": "2026-03-01", "companyKey": "b"},
            {"symbol": "C", "from": "2026-03-05", "to": "", "companyKey": "c"}]
    changes = [change(date(2026, 2, 1), "S", row=1), change(date(2026, 2, 3), removed="S", row=2),
               change(date(2026, 3, 1), removed="B", row=3), change(date(2026, 3, 5), "C", row=4)]
    periods = mh.company_deviations(rows, changes, 2, date(2026, 1, 1), date(2026, 4, 1))
    assert [(p["from"], p["to"], p["companies"]) for p in periods] == [
        ("2026-02-01", "2026-02-03", 3), ("2026-03-01", "2026-03-05", 1)]
    assert [c["row"] for c in periods[0]["openedBy"]] == [1]
    assert [c["row"] for c in periods[1]["closedBy"]] == [4]


# --- validation -----------------------------------------------------------------------------

def test_validation_counts_month_ends_and_compares_snapshots(tmp_path):
    (tmp_path / "sp500-2026-02-15.csv").write_text("symbol,name\nBRK-B,x\nNEW,y\n",
                                                   encoding="utf-8")
    changes = [change(date(2026, 2, 10), "NEW", "OLD")]
    result = mh.reconstruct("SP500", date(2026, 3, 10), {"BRK.B", "NEW"}, changes,
                            start=date(2026, 1, 1))
    report = mh.validate(result, (2, 2), date(2026, 1, 1),
                         [date(2026, 2, 15), date(2026, 1, 20)], "sp500", tmp_path)
    assert report["monthEndCounts"] == {"2026-01-31": 2, "2026-02-28": 2}
    assert report["monthEndsOutsideExpected"] == {}
    assert report["snapshotComparisons"] == {"2026-02-15": {
        "reconstructed": 2, "snapshot": 2, "onlyReconstructed": [], "onlySnapshot": []}}
    assert mh.compare({"A", "B"}, {"B", "C"}) == {
        "reconstructed": 2, "snapshot": 2, "onlyReconstructed": ["A"], "onlySnapshot": ["C"]}


def test_ambiguous_rows_list_one_sided_changes_and_reused_tickers():
    changes = [change(date(2026, 2, 1), "SPIN"),
               change(date(2016, 3, 1), "Q", "X", added_link="QuintilesIMS"),
               change(date(2025, 11, 3), "Q", "Y", added_link="Qnity Electronics")]
    found = mh.ambiguous_rows(changes)
    assert [f["kind"] for f in found] == ["ONE_SIDED", "TICKER_WITH_SEVERAL_COMPANIES"]
    assert found[1]["companies"] == ["Qnity Electronics", "QuintilesIMS"]


def test_month_ends():
    assert mh.month_ends(date(2016, 1, 1), date(2016, 3, 30)) == [date(2016, 1, 31),
                                                                 date(2016, 2, 29)]


# --- retrieval and build --------------------------------------------------------------------

def page(title, revid, text, timestamp="2026-03-10T12:00:00Z"):
    return json.dumps({"query": {"pages": [{"title": title, "revisions": [{
        "revid": revid, "timestamp": timestamp,
        "slots": {"main": {"content": text}}}]}]}}).encode()


def test_fetch_page_pins_the_revision_and_sends_a_generic_user_agent():
    seen = []

    class Response(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def opener(request, timeout):
        seen.append(request)
        return Response(b"{}")

    assert mh.fetch_page("Title", 123, opener) == b"{}"
    query = parse_qs(urlparse(seen[0].full_url).query)
    assert query["revids"] == ["123"] and "titles" not in query
    assert seen[0].get_header("User-agent") == mh.USER_AGENT
    mh.fetch_page("Some Title", None, opener)
    assert parse_qs(urlparse(seen[1].full_url).query)["titles"] == ["Some Title"]


def test_fetch_keeps_checksums_and_load_pages_checks_them(tmp_path, monkeypatch):
    bodies = {title: page(title, 100 + i, f"text {i}")
              for i, title in enumerate(mh.PAGES.values())}
    pinned_seen = []

    def fake(title, revision=None):
        pinned_seen.append(revision)
        return bodies[title]

    monkeypatch.setattr(mh, "fetch_page", fake)
    manifest = mh.fetch(tmp_path, {"sp500_changes": 100})
    assert pinned_seen == [100, None, None, None]
    entry = manifest["pages"]["sp500_changes"]
    assert entry["sha256"] == hashlib.sha256(bodies[entry["title"]]).hexdigest()
    assert entry["uri"].endswith("oldid=100") and manifest["license"] == mh.LICENSE
    _, pages = mh.load_pages(tmp_path)
    assert pages["nasdaq100_current"]["text"] == "text 3"
    (tmp_path / entry["file"]).write_bytes(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        mh.load_pages(tmp_path)


def test_build_writes_intervals_changes_and_the_report(tmp_path, monkeypatch):
    nasdaq_changes = CHANGES.replace("NEW}}", "GOOG}}", 1).replace("OLD}}", "GOOGL}}", 1)
    texts = {"sp500_changes": CHANGES, "sp500_current": SP500_CURRENT,
             "nasdaq100_changes": nasdaq_changes, "nasdaq100_current": NASDAQ_CURRENT}
    source = tmp_path / "source"
    monkeypatch.setattr(mh, "fetch_page",
                        lambda title, revision=None: page(title, 1, texts[next(
                            k for k, v in mh.PAGES.items() if v == title)]))
    mh.fetch(source)
    snapshots = tmp_path / "snapshots"
    snapshots.mkdir()
    (snapshots / "sp500-2026-02-15.csv").write_text("symbol\nOLD\nSPIN\nBRK-B\n",
                                                    encoding="utf-8")
    (snapshots / "sp500-2026-02-15-notes.csv").write_text("symbol\n", encoding="utf-8")
    reviews = write_reviews(tmp_path / "reviews.json")
    output = tmp_path / "build"
    report = mh.build(source, output, [mh.Rename(date(2026, 2, 20), "BRK.B.WI", "BRK.B")],
                      date(2026, 1, 1), reviews, snapshots)
    sp500 = report["indices"]["SP500"]
    # The current S&P list has NEW, SPIN and BRK.B; NEW replaced OLD on 2026-03-02.
    assert sp500["snapshotComparisons"] == {"2026-02-15": {
        "reconstructed": 3, "snapshot": 3, "onlyReconstructed": [], "onlySnapshot": []}}
    assert sp500["monthEndCounts"] == {"2026-01-31": 2, "2026-02-28": 3}
    assert [c["row"] for c in sp500["undated"]] == [4]
    assert report["symbolChanges"]["ignoredWhenIssued"][0]["old"] == "BRK.B.WI"
    with (output / "sp500-intervals.csv").open(encoding="utf-8") as handle:
        rows = {r["symbol"]: r for r in csv.DictReader(handle)}
    assert rows["NEW"]["cik"] == "0000012345" and rows["OLD"]["to"] == "2026-03-02"
    assert (output / "nasdaq100-changes.csv").exists()
    stored = json.loads((output / "validation.json").read_text(encoding="utf-8"))
    assert stored["sources"]["license"] == mh.LICENSE
    summary = mh.summarize(sp500)
    assert summary["anomalies"] == 0 and summary["undated"] == 1
    assert "monthEndCounts" not in summary and summary["securitiesRange"] == [2, 3]


def test_fetch_renames_follows_pages_and_drops_unchanged_symbols():
    class Sources:
        base, alpaca = "https://data.example", {}

        def __init__(self):
            self.retrieved = {}

        def get(self, url, headers):
            token = parse_qs(urlparse(url).query).get("page_token", [None])[0]
            self.retrieved[url] = f"sha-{token}"
            if token is None:
                return {"corporate_actions": {"name_changes": [
                    {"process_date": "2026-02-02", "old_symbol": "FB", "new_symbol": "META",
                     "old_cusip": "1", "new_cusip": "1"},
                    {"process_date": "2026-01-15", "old_symbol": "SAME",
                     "new_symbol": "SAME"}]}, "next_page_token": "p2"}
            return {"corporate_actions": {"name_changes": [
                {"process_date": "2026-01-10", "old_symbol": "A1", "new_symbol": "B1"}]}}

    document = mh.fetch_renames(Sources(), date(2026, 1, 1), date(2026, 3, 31))
    assert [(r["effective"], r["old"], r["new"]) for r in document["renames"]] == [
        ("2026-01-10", "A1", "B1"), ("2026-02-02", "FB", "META")]
    assert [r["sha256"] for r in document["responses"]] == ["sha-None", "sha-p2"]
    assert {r["end"] for r in document["responses"]} == {"2026-03-31"}


def test_rejected_provider_symbol_changes_are_dropped_and_must_exist(tmp_path):
    rejection = {"effective": "2026-05-08", "old": "CUK", "new": "CCL", "evidence": EVIDENCE,
                 "reviewed": "2026-12-10"}
    path = write_reviews(tmp_path / "r.json", rejectedSymbolChanges=[rejection])
    merge = mh.Rename(date(2026, 5, 8), "CUK", "CCL", old_cusip="14365C103",
                      new_cusip="G2004J103")
    rename = mh.Rename(date(2022, 6, 9), "FB", "META")
    kept, rejected = mh.reject_renames([merge, rename], path)
    assert kept == [rename] and rejected == [rejection]
    with pytest.raises(ValueError, match="absent from the provider"):
        mh.reject_renames([rename], path)
    result = mh.reconstruct("SP500", date(2026, 6, 1), {"CCL"}, [], [merge],
                            start=date(2026, 1, 1))
    assert result.members(date(2026, 5, 7)) == {"CUK"}          # what the rejection prevents
    report = mh.validate(result, (1, 1), date(2026, 1, 1), [], "sp500", tmp_path)
    assert [r["old"] for r in report["renamesWithCusipChange"]] == ["CUK"]


def test_a_row_correction_can_restore_the_added_ticker_of_the_day(tmp_path):
    correction = {"index": "SP500", "effective": "2017-07-07", "added": "BKR",
                  "removed": "BHI", "setAdded": "BHGE", "evidence": EVIDENCE,
                  "reviewed": "2026-12-10"}
    path = write_reviews(tmp_path / "r.json", rowCorrections=[correction])
    row = change(date(2017, 7, 7), "BKR", "BHI", row=205, added_link="Baker Hughes")
    corrected, applied = mh.correct_rows([row], path)
    assert (corrected[0].added, corrected[0].removed, corrected[0].added_link) == (
        "BHGE", "BHI", "Baker Hughes")
    renames = [mh.Rename(date(2019, 10, 18), "BHGE", "BKR", "LOCAL_REVIEW")]
    result = mh.reconstruct("SP500", date(2020, 1, 1), {"BKR"}, corrected, renames,
                            start=date(2017, 1, 1))
    assert result.anomalies == [] and result.members(date(2017, 7, 6)) == {"BHI"}
    assert result.members(date(2018, 1, 2)) == {"BHGE"}


def test_a_ticker_added_while_it_was_a_member_starts_a_new_interval():
    changes = [change(date(2019, 3, 20), removed="TFCFA", row=162),
               change(date(2019, 3, 19), "FOXA", row=164)]
    renames = [mh.Rename(date(2019, 3, 19), "FOXA", "TFCFA", "LOCAL_REVIEW")]
    result = mh.reconstruct("SP500", date(2019, 6, 1), {"FOXA"}, changes, renames,
                            start=date(2019, 1, 1))
    assert result.members(date(2019, 3, 18)) == {"FOXA"}
    assert result.members(date(2019, 3, 19)) == {"FOXA", "TFCFA"}
    rows = [(r["symbol"], r["from"], r["to"], r["addedRow"])
            for r in mh.intervals(result, changes, date(2019, 1, 1))]
    assert rows == [("FOXA", "2019-01-01", "2019-03-19", ""), ("FOXA", "2019-03-19", "", 164),
                    ("TFCFA", "2019-03-19", "2019-03-20", "")]


def test_intervals_joined_by_a_symbol_change_share_their_article():
    rows = [{"symbol": "PCLN", "companyLink": "", "from": "2016-01-01", "to": "2018-02-27"},
            {"symbol": "BKNG", "companyLink": "", "from": "2018-02-27", "to": ""},
            {"symbol": "FOXA", "companyLink": "", "from": "2016-01-01", "to": "2019-03-19"},
            {"symbol": "TFCFA", "companyLink": "21st Century Fox", "from": "2019-03-19",
             "to": "2019-03-20"}]
    current = [mh.Constituent("BKNG", "Booking", cik="0001075531", link="Booking Holdings")]
    renames = [mh.Rename(date(2018, 2, 27), "PCLN", "BKNG"),
               mh.Rename(date(2019, 3, 19), "FOXA", "TFCFA")]
    mh.company_keys(rows, current, renames)
    assert [r["companyLink"] for r in rows] == ["Booking Holdings", "Booking Holdings",
                                                "21st Century Fox", "21st Century Fox"]
    assert rows[0]["companyKey"] == rows[1]["companyKey"] == "cik:0001075531"
    assert rows[2]["companyKey"] == rows[3]["companyKey"] == "wiki:21st century fox"
