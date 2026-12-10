"""Checks before importing the reconstructed index membership (no database)."""

from __future__ import annotations

import csv
import gzip
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from quant_research import membership_import as mi

INTERVAL_FIELDS = ["index", "symbol", "companyLink", "from", "to", "fromIsHistoryStart", "addedRow",
                   "removedRow", "name", "removalReason", "cik", "isin", "companyKey"]
PERIOD_FIELDS = ["index", "symbol", "intervalFrom", "intervalTo", "from", "to", "cik", "source",
                 "secName", "name", "companyLink", "candidates", "flags", "reviewed", "cusip",
                 "cusipStatus", "cusipTimeline", "cusipFlags"]


def interval(index, symbol, begins, ends="", start=False):
    return {"index": index, "symbol": symbol, "companyLink": symbol + " Inc", "from": begins,
            "to": ends, "fromIsHistoryStart": str(start), "addedRow": "", "removedRow": "",
            "name": "", "removalReason": "", "cik": "", "isin": "", "companyKey": ""}


def period(index, symbol, interval_from, interval_to, begins, ends, cik="0000320193", **extra):
    row = {"index": index, "symbol": symbol, "intervalFrom": interval_from,
           "intervalTo": interval_to, "from": begins, "to": ends, "cik": cik,
           "source": "WIKIDATA", "secName": symbol + " INC", "name": symbol + " Inc",
           "companyLink": symbol + " Inc", "candidates": "{}", "flags": "", "reviewed": "",
           "cusip": "037833100", "cusipStatus": "SINGLE",
           "cusipTimeline": json.dumps([{"cusip": "037833100", "firstSeen": "2017-02-14",
                                         "lastSeen": "2020-02-14", "covers": 2,
                                         "sources": ["SCHEDULE_13G_13D"]}]),
           "cusipFlags": ""}
    return {**row, **extra}


def index_report(anchor="2026-12-07"):
    return {"anchor": anchor, "anomalies": [], "afterAnchor": [], "undated": [],
            "monthEndsOutsideExpected": {},
            "companyCountDeviations": [{"from": "2016-01-01", "to": "2016-01-19",
                                        "explanation": "SPIN_OFF"}],
            "snapshotComparisons": {"2026-09-26": {"reconstructed": 2, "snapshot": 2,
                                                   "onlyReconstructed": [],
                                                   "onlySnapshot": []}},
            "monthEndCounts": {"2016-01-31": 2, "2016-02-29": 3},
            "monthEndCompanies": {"2016-01-31": 2, "2016-02-29": 2}}


def page(title, revid):
    return {"title": title, "revid": revid, "timestamp": "2026-12-07T04:52:57Z",
            "sha256": "a" * 64, "uri": f"https://en.wikipedia.org/w/index.php?oldid={revid}"}


def write_csv(path: Path, fields, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def identity_report(sp_intervals=3, sp_periods=4, nq_intervals=1, nq_periods=1):
    def one(intervals, periods):
        return {"intervals": intervals, "identityPeriods": periods, "withCik": periods,
                "unexplained": [], "proposals": [], "bySource": {"WIKIDATA": periods},
                "flags": {}, "cusip": {"byStatus": {"SINGLE": periods}}}
    return {"sources": {"retrievedAt": "2026-12-10T10:16:28+00:00",
                        "licenses": {"wikipedia": "CC BY-SA 4.0", "wikidata": "CC0 1.0",
                                     "sec": "public domain (U.S. government)"}},
            "end": "2026-12-09",
            "indices": {"SP500": one(sp_intervals, sp_periods),
                        "NASDAQ100": one(nq_intervals, nq_periods)}}


def files(tmp_path: Path, intervals=None, periods=None, validation=None, bars=None,
          identity=None) -> dict:
    """A small set of evidence files that passes every check, with optional replacements."""
    intervals = intervals or [
        interval("SP500", "AAPL", "2016-01-01", start=True),
        interval("SP500", "ACE", "2016-01-01", "2016-01-19", start=True),
        interval("SP500", "FOXA", "2016-02-01", "2019-06-01"),
        interval("NASDAQ100", "AAPL", "2016-01-01", start=True)]
    periods = periods or [
        period("SP500", "AAPL", "2016-01-01", "", "2016-01-01", ""),
        period("SP500", "ACE", "2016-01-01", "2016-01-19", "2016-01-01", "2016-01-19",
               "0000896159"),
        period("SP500", "FOXA", "2016-02-01", "2019-06-01", "2016-02-01", "2019-03-19",
               "0001308161", cusip="", cusipStatus="SHARED_CIK", flags="SOURCES_DISAGREE"),
        period("SP500", "FOXA", "2016-02-01", "2019-06-01", "2019-03-19", "2019-06-01",
               "0001754301", source="REVIEW"),
        period("NASDAQ100", "AAPL", "2016-01-01", "", "2016-01-01", "")]
    build, ident = tmp_path / "build", tmp_path / "identity"
    write_csv(build / "sp500-intervals.csv", INTERVAL_FIELDS,
              [r for r in intervals if r["index"] == "SP500"])
    write_csv(build / "nasdaq100-intervals.csv", INTERVAL_FIELDS,
              [r for r in intervals if r["index"] == "NASDAQ100"])
    write_csv(ident / "sp500-identity.csv", PERIOD_FIELDS,
              [r for r in periods if r["index"] == "SP500"])
    write_csv(ident / "nasdaq100-identity.csv", PERIOD_FIELDS,
              [r for r in periods if r["index"] == "NASDAQ100"])
    validation = validation or {
        "sources": {"retrievedAt": "2026-12-10T08:11:53+00:00", "license": "CC BY-SA 4.0",
                    "pages": {"sp500_changes": page("Historical components of the S&P 500", 11),
                              "sp500_current": page("List of S&P 500 companies", 12),
                              "nasdaq100_changes": page("Historical components of the "
                                                        "Nasdaq-100", 21),
                              "nasdaq100_current": page("List of NASDAQ-100 companies", 22)}},
        "historyStart": "2016-01-01",
        "indices": {"SP500": index_report(), "NASDAQ100": index_report("2026-12-04")},
        "unknownTemplates": {}}
    (build / "validation.json").write_text(json.dumps(validation), encoding="utf-8")
    bars = bars or {"end": "2026-12-09", "intervals": 4, "unexplainedIntervals": 0,
                    "byIndex": {"SP500": {"JUMP": 1}, "NASDAQ100": {}}}
    (tmp_path / "bars-check.json").write_text(json.dumps(bars), encoding="utf-8")
    (ident / "identity.json").write_text(json.dumps(identity or identity_report()),
                                         encoding="utf-8")
    reviews = tmp_path / "membership-history-reviews.json"
    reviews.write_text("{}", encoding="utf-8")
    return {"build": build, "bars_check": tmp_path / "bars-check.json", "identity": ident,
            "reviews": reviews}


def load(paths: dict, sources=()) -> dict:
    return mi.load(paths["build"], paths["bars_check"], paths["identity"], list(sources),
                   paths["reviews"])


def test_valid_evidence_passes_and_every_file_is_hashed(tmp_path):
    archive = tmp_path / "covers.json.gz"
    with gzip.open(archive, "wt", encoding="utf-8") as handle:
        json.dump({"retrievedAt": "2026-12-10T10:48:32+00:00", "covers": {}}, handle)
    evidence = load(files(tmp_path), [archive])
    assert mi.problems(evidence) == []
    assert sorted(evidence["artifacts"]) == [
        "bars-check.json", "build/nasdaq100-intervals.csv", "build/sp500-intervals.csv",
        "build/validation.json", "identity/identity.json", "identity/nasdaq100-identity.csv",
        "identity/sp500-identity.csv", "reviews/membership-history-reviews.json",
        "sources/covers.json.gz"]
    assert evidence["retrievedAt"] == datetime(2026, 12, 10, 10, 48, 32, tzinfo=UTC)
    assert load(files(tmp_path), [archive])["evidenceSha256"] == evidence["evidenceSha256"]
    other_bars = {"end": "2026-12-09", "intervals": 4, "unexplainedIntervals": 0,
                  "byIndex": {"SP500": {}, "NASDAQ100": {}}}
    assert load(files(tmp_path, bars=other_bars), [archive])["evidenceSha256"] \
        != evidence["evidenceSha256"]


def test_every_failed_report_check_is_a_problem(tmp_path):
    paths = files(tmp_path)
    validation = json.loads((paths["build"] / "validation.json").read_text())
    sp = validation["indices"]["SP500"]
    sp["anomalies"] = [{"kind": "ADDED_NOT_MEMBER"}]
    sp["companyCountDeviations"].append({"from": "2020-01-01", "to": "2020-02-01",
                                         "explanation": None})
    sp["snapshotComparisons"]["2026-09-26"]["onlySnapshot"] = ["XYZ"]
    validation["indices"]["NASDAQ100"]["snapshotComparisons"] = {}
    validation["unknownTemplates"] = {"{{Foo}}": 1}
    identity = identity_report()
    identity["indices"]["SP500"]["unexplained"] = [{"symbol": "UAL"}]
    identity["indices"]["SP500"]["proposals"] = [{"symbol": "X"}]
    identity["indices"]["NASDAQ100"]["withCik"] = 0
    bars = {"end": "2026-12-01", "intervals": 3, "unexplainedIntervals": 2,
            "byIndex": {"SP500": {}, "NASDAQ100": {}}}
    found = mi.problems(load(files(tmp_path, validation=validation, bars=bars,
                                   identity=identity)))
    assert found == [
        "unknown Wikipedia templates: ['{{Foo}}']",
        "SP500: reconstruction anomalies: 1",
        "SP500: 1 company counts without an explanation",
        "SP500: differs from the snapshot of 2026-09-26",
        "SP500: bars checked to 2026-12-01, before the anchor 2026-12-07",
        "SP500: 1 unexplained identity flags",
        "SP500: 1 open identity proposals",
        "NASDAQ100: no comparison with a dated snapshot",
        "NASDAQ100: bars checked to 2026-12-01, before the anchor 2026-12-04",
        "NASDAQ100: 1 periods without a CIK",
        "bars: 2 unexplained intervals",
        "bars: 3 intervals checked, the build has 4"]


def test_identity_periods_must_cover_each_interval_exactly(tmp_path):
    periods = [
        period("SP500", "AAPL", "2016-01-01", "", "2016-01-01", "2020-01-01"),    # open end lost
        period("SP500", "ACE", "2016-01-01", "2016-01-19", "2016-01-01", "2016-01-10"),
        period("SP500", "ACE", "2016-01-01", "2016-01-19", "2016-01-12", "2016-01-19"),  # gap
        period("SP500", "FOXA", "2016-02-01", "2019-06-01", "2016-02-01", "2019-03-19"),
        period("SP500", "FOXA", "2016-02-01", "2019-06-01", "2019-03-01", "2019-06-01"),  # overlap
        period("SP500", "MSFT", "2016-01-01", "", "2016-01-01", ""),                # no interval
        period("NASDAQ100", "AAPL", "2016-01-01", "", "2016-01-01", "")]
    identity = identity_report(sp_periods=6)
    found = mi.problems(load(files(tmp_path, periods=periods, identity=identity)))
    assert found == [
        "SP500 MSFT 2016-01-01: period of no interval",
        "SP500 AAPL 2016-01-01: periods do not cover the interval exactly",
        "SP500 ACE 2016-01-01: periods do not cover the interval exactly",
        "SP500 FOXA 2016-02-01: periods do not cover the interval exactly"]
    lost = [p for p in periods if p["symbol"] != "AAPL" or p["index"] == "NASDAQ100"]
    found = mi.problems(load(files(tmp_path, periods=lost, identity=identity_report(sp_periods=5))))
    assert "SP500 AAPL 2016-01-01: interval without identity periods" in found


def test_values_the_schema_refuses_and_unreviewed_flags_are_problems(tmp_path):
    periods = [
        period("SP500", "AAPL", "2016-01-01", "", "2016-01-01", "", cik="320193"),
        period("SP500", "ACE", "2016-01-01", "2016-01-19", "2016-01-01", "2016-01-19",
               cusip="037833101"),                                       # wrong check digit
        period("SP500", "FOXA", "2016-02-01", "2019-06-01", "2016-02-01", "2019-03-19",
               cusipStatus="SEQUENTIAL", flags="PERIODIC_GAP|SOURCES_DISAGREE"),
        period("SP500", "FOXA", "2016-02-01", "2019-06-01", "2019-03-19", "2019-06-01",
               cusip="", flags="NO_OWNERSHIP_REPORTS", reviewed="NO_OWNERSHIP_REPORTS"),
        period("NASDAQ100", "AAPL", "2016-01-01", "", "2016-01-01", "", secName="")]
    found = mi.problems(load(files(tmp_path, periods=periods)))
    assert found == [
        "SP500 AAPL 2016-01-01: CIK '320193'",
        "SP500 ACE 2016-01-01: CUSIP '037833101' with status SINGLE",
        "SP500 FOXA 2016-02-01: unreviewed flags ['PERIODIC_GAP', 'SOURCES_DISAGREE']",
        "SP500 FOXA 2016-02-01: CUSIP '037833100' with status SEQUENTIAL",
        "SP500 FOXA 2019-03-19: CUSIP '' with status SINGLE",
        "NASDAQ100 AAPL 2016-01-01: no SEC name"]


def test_overlapping_intervals_and_dates_outside_the_history_are_problems(tmp_path):
    intervals = [interval("SP500", "AAPL", "2016-01-01", start=True),
                 interval("SP500", "ACE", "2016-01-01", "2016-01-19", start=True),
                 interval("SP500", "ACE", "2016-01-10", "2016-02-01"),
                 interval("SP500", "FOXA", "2016-02-01", "2026-12-08"),
                 interval("NASDAQ100", "AAPL", "2015-06-01")]
    periods = [period("SP500", "AAPL", "2016-01-01", "", "2016-01-01", ""),
               period("SP500", "ACE", "2016-01-01", "2016-01-19", "2016-01-01", "2016-01-19"),
               period("SP500", "ACE", "2016-01-10", "2016-02-01", "2016-01-10", "2016-02-01"),
               period("SP500", "FOXA", "2016-02-01", "2026-12-08", "2016-02-01", "2026-12-08"),
               period("NASDAQ100", "AAPL", "2015-06-01", "", "2015-06-01", "")]
    identity = identity_report(sp_intervals=4)
    bars = {"end": "2026-12-09", "intervals": 5, "unexplainedIntervals": 0,
            "byIndex": {"SP500": {}, "NASDAQ100": {}}}
    found = mi.problems(load(files(tmp_path, intervals=intervals, periods=periods,
                                   identity=identity, bars=bars)))
    assert found == ["SP500 FOXA 2016-02-01: interval dates",
                     "SP500 ACE: overlapping intervals at 2016-01-10",
                     "NASDAQ100 AAPL 2015-06-01: interval dates"]


def test_reconstruction_row_carries_attribution_licenses_and_the_validation(tmp_path):
    evidence = load(files(tmp_path))
    row = mi.reconstruction(evidence, "SP500")
    assert (row["history_from"], row["anchor_date"], row["interval_count"],
            row["period_count"]) == ("2016-01-01", "2026-12-07", 3, 4)
    assert [p["revid"] for p in row["source_pages"]] == [11, 12]
    assert row["attribution"] == (
        "Membership derived from the Wikipedia articles \"Historical components of the S&P 500\" "
        "(revision 11, https://en.wikipedia.org/w/index.php?oldid=11) and \"List of S&P 500 "
        "companies\" (revision 12, https://en.wikipedia.org/w/index.php?oldid=12), licensed CC "
        "BY-SA 4.0; issuer identifiers from SEC EDGAR (public domain (U.S. government)) and "
        "Wikidata (CC0 1.0).")
    assert row["license"] == ("Wikipedia: CC BY-SA 4.0; Wikidata: CC0 1.0; SEC: public domain "
                              "(U.S. government)")
    assert row["validation"]["monthEndSecurities"] == [2, 3]
    assert row["validation"]["bars"] == {"end": "2026-12-09", "flags": {"JUMP": 1},
                                         "unexplainedIntervals": 0}
    assert row["evidence_sha256"] == evidence["evidenceSha256"]
    rows = mi.period_rows(evidence, "SP500")
    assert rows[0][:7] == ("AAPL", "2016-01-01", None, True, "2016-01-01", None, "0000320193")
    assert rows[2][3] is False and rows[2][8] == ["SOURCES_DISAGREE"] and rows[2][12] is None
    assert [r[4] for r in rows if r[0] == "FOXA"] == ["2016-02-01", "2019-03-19"]


def test_store_refuses_evidence_that_did_not_pass(tmp_path):
    validation_failed = load(files(tmp_path, bars={
        "end": "2026-12-09", "intervals": 4, "unexplainedIntervals": 1,
        "byIndex": {"SP500": {}, "NASDAQ100": {}}}))

    class Connection:
        autocommit = True
    with pytest.raises(ValueError, match="Validation not passed"):
        mi.store(Connection(), validation_failed)
