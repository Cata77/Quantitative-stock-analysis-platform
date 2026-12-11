"""Historical SEC download and bundle reading (P4); the database steps are integration tests."""

import gzip
import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from quant_research import sec_canonical as sec
from quant_research import sec_history as sh

CIK = "0000320193"
ACCESSION = "0000320193-23-000106"
OLD = "0000320193-12-000010"


def submissions(pages=()):
    return {"cik": "320193", "sic": "3571", "filings": {
        "recent": {"accessionNumber": [ACCESSION], "filingDate": ["2023-11-03"],
                   "reportDate": ["2023-09-30"],
                   "acceptanceDateTime": ["2023-11-03T12:00:00.000Z"], "form": ["10-K"],
                   "primaryDocument": ["aapl-20230930.htm"]},
        "files": list(pages)}}


def page():
    return {"accessionNumber": [OLD], "filingDate": ["2012-10-31"], "reportDate": ["2012-09-29"],
            "acceptanceDateTime": ["2012-10-31T16:30:00.000Z"], "form": ["10-K"],
            "primaryDocument": ["aapl-20120929.htm"]}


def companyfacts():
    return {"cik": 320193, "facts": {"us-gaap": {"Revenues": {"units": {"USD": [
        {"accn": ACCESSION, "filed": "2023-11-03", "form": "10-K", "start": "2022-09-25",
         "end": "2023-09-30", "val": 383285000000, "fy": 2023, "fp": "FY"},
        {"accn": OLD, "filed": "2012-10-31", "form": "10-K", "start": "2011-09-25",
         "end": "2012-09-29", "val": 156508000000, "fy": 2012, "fp": "FY"}]}}}}}


class FakeClient:
    def __init__(self, answers):
        self.answers, self.seen, self.waits = answers, [], []
        self.sleep = self.waits.append

    def raw(self, url, pause):
        self.seen.append(url)
        answer = self.answers.get(url)
        return None if answer is None else json.dumps(answer).encode()


def responses(pages=(), with_facts=True):
    old_page = {"name": f"CIK{CIK}-submissions-001.json", "filingFrom": "2010-02-01",
                "filingTo": "2015-12-31"}
    answers = {f"{sh.SEC_DATA}/submissions/CIK{CIK}.json": submissions([old_page, *pages]),
               f"{sh.SEC_DATA}/submissions/CIK{CIK}-submissions-001.json": page()}
    if with_facts:
        answers[f"{sh.SEC_DATA}/api/xbrl/companyfacts/CIK{CIK}.json"] = companyfacts()
    return answers


def test_fetch_reads_overlapping_pages_and_companyfacts_with_checksums():
    ancient = {"name": f"CIK{CIK}-submissions-002.json", "filingFrom": "1994-01-01",
               "filingTo": "2009-12-31"}
    client = FakeClient(responses([ancient]))
    bundle = sh.fetch_cik(client, CIK, date(2010, 1, 1), date(2026, 12, 11))
    assert [d["url"].rsplit("/", 1)[1] for d in bundle["documents"]] == [
        f"CIK{CIK}.json", f"CIK{CIK}-submissions-001.json", f"CIK{CIK}.json"]
    assert all(len(d["sha256"]) == 64 and d["status"] == 200 for d in bundle["documents"])
    assert not any("002" in url for url in client.seen)


def test_fetch_rejects_another_issuer_and_unsafe_pages():
    answers = responses()
    answers[f"{sh.SEC_DATA}/submissions/CIK{CIK}.json"]["cik"] = "1"
    with pytest.raises(sec.SecDataError, match="differs"):
        sh.fetch_cik(FakeClient(answers), CIK, date(2010, 1, 1), date(2026, 12, 11))
    unsafe = {"name": "../other.json", "filingFrom": "2011-01-01", "filingTo": "2012-01-01"}
    with pytest.raises(sec.SecDataError, match="page"):
        sh.fetch_cik(FakeClient(responses([unsafe])), CIK, date(2010, 1, 1),
                     date(2026, 12, 11))


def test_the_page_limit_refuses_an_issuer_and_is_recorded(tmp_path):
    second = {"name": f"CIK{CIK}-submissions-002.json", "filingFrom": "2016-01-01",
              "filingTo": "2017-12-31"}
    answers = responses([second])
    answers[f"{sh.SEC_DATA}/submissions/CIK{CIK}-submissions-002.json"] = page()
    with pytest.raises(sec.SecDataError, match="excessive"):
        sh.fetch_cik(FakeClient(answers), CIK, date(2010, 1, 1), date(2026, 12, 11),
                     max_pages=1)
    manifest = sh.fetch(FakeClient(answers), [CIK], tmp_path, date(2010, 1, 1),
                        date(2026, 12, 11), max_pages=2)
    assert manifest["failures"] == {} and manifest["maxSubmissionPages"] == 2


def test_a_missing_issuer_is_recorded_not_fetched_further():
    client = FakeClient({})
    bundle = sh.fetch_cik(client, CIK, date(2010, 1, 1), date(2026, 12, 11))
    assert [d["status"] for d in bundle["documents"]] == [404]
    assert len(client.seen) == 1


def test_spacing_keeps_request_starts_apart_across_workers():
    waits = []
    spacing = sh.Spacing(0.5, waits.append)
    spacing.wait()
    spacing.wait()
    assert waits and 0 < waits[0] <= 0.5


def test_workers_download_every_cik_and_failures_are_recorded(tmp_path):
    other = "0000000002"
    answers = responses()
    answers[f"{sh.SEC_DATA}/submissions/CIK{other}.json"] = {"cik": "2", "filings": {
        "recent": {}, "files": [{"name": "../x.json", "filingFrom": "2011-01-01",
                                 "filingTo": "2012-01-01"}]}}
    manifest = sh.fetch(FakeClient(answers), [CIK, other], tmp_path, date(2010, 1, 1),
                        date(2026, 12, 11), workers=3)
    assert list(manifest["files"]) == [f"CIK{CIK}.json.gz"]
    assert manifest["failures"] == {other: "SecDataError: invalid/repeated/excessive "
                                           "submissions page"}


def test_fetch_resumes_and_the_manifest_lists_every_file(tmp_path):
    client = FakeClient(responses())
    manifest = sh.fetch(client, [CIK], tmp_path, date(2010, 1, 1), date(2026, 12, 11))
    assert list(manifest["files"]) == [f"CIK{CIK}.json.gz"] and manifest["failures"] == {}
    seen = len(client.seen)
    sh.fetch(client, [CIK], tmp_path, date(2010, 1, 1), date(2026, 12, 11))
    assert len(client.seen) == seen
    stored = json.loads((tmp_path / "manifest.json").read_text())
    assert stored["files"][f"CIK{CIK}.json.gz"] == sh.file_sha256(
        tmp_path / f"CIK{CIK}.json.gz")


def test_bundle_parses_like_the_collector_and_checks_its_checksums(tmp_path):
    sh.fetch(FakeClient(responses()), [CIK], tmp_path, date(2010, 1, 1), date(2026, 12, 11))
    bundle = sh.read_bundle_file(tmp_path / f"CIK{CIK}.json.gz")
    assert bundle["sic"] == "3571" and len(bundle["catalogs"]) == 2
    filings = sec.parse(CIK, bundle["company"], bundle["catalogs"], date(2010, 1, 1),
                        date(2026, 12, 11), bundle["sic"], {"us-gaap:Revenues"},
                        "sec-us-gaap-v3")
    assert [f.accession for f in filings] == [OLD, ACCESSION]
    assert filings[0].facts[0].value == Decimal("156508000000")
    path = tmp_path / f"CIK{CIK}.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        document = json.load(handle)
    document["documents"][0]["body"] = document["documents"][0]["body"].replace("3571", "3572")
    sh.write_bundle(path, document)
    with pytest.raises(sec.SecDataError, match="checksum"):
        sh.read_bundle_file(path)


def test_collection_rows_report_why_a_cik_has_no_filings(tmp_path):
    sh.fetch(FakeClient(responses(with_facts=False)), [CIK], tmp_path, date(2010, 1, 1),
             date(2026, 12, 11))
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    ((cik, _, rows, issue),) = sh.collection_rows(tmp_path, manifest, {}, set(),
                                                  "sec-us-gaap-v3")
    assert (cik, rows, issue) == (CIK, [], "NO_COMPANYFACTS")


class FakeConnection:
    read_only, commits = False, 0

    def __enter__(self):
        return self

    def __exit__(self, *error):
        return False

    def commit(self):
        self.commits += 1


@pytest.mark.parametrize("problems", [[], ["FETCH_FAILURES: {}"]])
def test_check_and_import_commands(monkeypatch, tmp_path, capsys, problems):
    connection = FakeConnection()
    result = {"evidenceSha256": "a" * 64, "counts": {"issuers": 1}, "issueKinds": {},
              "productionOverlap": None, "problems": problems}
    stored = []
    monkeypatch.setattr(sh, "read_env", lambda: {})
    monkeypatch.setattr(sh, "dsn", lambda env: "")
    monkeypatch.setattr(sh.psycopg, "connect", lambda dsn: connection)
    monkeypatch.setattr(sh, "check", lambda c, d, v, p: result)
    monkeypatch.setattr(sh, "store", lambda c, d, v, r, p: stored.append(v) or {"imported": 1})
    report = tmp_path / "report.json"
    assert sh.main(["check", "--bundles", str(tmp_path), "--report", str(report)]) == \
        (1 if problems else 0)
    assert connection.read_only and json.loads(report.read_text()) == result
    assert json.loads(capsys.readouterr().out)["problems"] == problems
    assert sh.main(["import", "--bundles", str(tmp_path)]) == (1 if problems else 0)
    assert stored == ([] if problems else ["sec-us-gaap-v3"])
    assert not connection.read_only


def filing(accession=ACCESSION, frame="CY2023", value="383285000000", accepted=12):
    context = {"accn": accession, "form": "10-K"} | ({"frame": frame} if frame else {})
    fact = sec.Fact("us-gaap", "Revenues", date(2022, 9, 25), date(2023, 9, 30), "USD",
                    Decimal(value), {}, context)
    return sec.Filing(CIK, accession, "10-K", date(2023, 11, 3),
                      datetime(2023, 11, 3, accepted, tzinfo=UTC), date(2023, 9, 30), None,
                      "a.htm", "3571", "sec-us-gaap-v3", (fact,))


def test_the_production_overlap_tells_sec_frame_moves_from_disagreements():
    stored = filing()
    known = {ACCESSION: sec.revision_hash(stored)}
    retrieved = datetime(2023, 11, 3, 13, tzinfo=UTC)

    def state(mine, production=None, accession=ACCESSION, known=known):
        return sh.overlap_state(accession, {f.accession: f for f in mine}, known,
                                {stored.accession: stored} if production is None else production,
                                retrieved)

    assert state([filing()]) == "equal"
    assert state([filing(frame=None)]) == "frameOnly"
    assert state([filing(frame=None)], production={}) == "revisionDiffers"
    assert state([filing(value="1")]) == "revisionDiffers"
    assert state([]) == "onlyProduction"
    late = "0000320193-23-000200"
    assert state([filing(late, accepted=14)], accession=late) == "acceptedAfterProduction"
    assert state([filing(late, accepted=12)], accession=late) == "onlyHistory"
    assert sh.frame_free(filing()) == sh.frame_free(filing(frame="CY2023Q4I"))


def test_rejected_filings_are_recorded_and_the_rest_of_the_issuer_is_kept(tmp_path):
    answers = responses()
    facts = answers[f"{sh.SEC_DATA}/api/xbrl/companyfacts/CIK{CIK}.json"]
    facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"][1]["filed"] = "2012-11-01"
    sh.fetch(FakeClient(answers), [CIK], tmp_path, date(2010, 1, 1), date(2026, 12, 11))
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    ((cik, _, rows, issue),) = sh.collection_rows(tmp_path, manifest, {}, {"us-gaap:Revenues"},
                                                  "sec-us-gaap-v3")
    assert [f.accession for f, _ in rows] == [ACCESSION]
    assert issue == (f"FILINGS_REJECTED: {OLD} fact/submission identity mismatch (fact 10-K "
                     "filed 2012-11-01, submissions 10-K filed 2012-10-31)")


def test_evidence_hashes_ignore_line_endings_and_follow_the_mapping_rows():
    mapping = sec.Mapping("REVENUE", "USD", Decimal("1.0"), 1, "DURATION", date(2009, 1, 1),
                          None)
    same = sec.Mapping("REVENUE", "USD", Decimal("1"), 1, "DURATION", date(2009, 1, 1), None)
    other = sec.Mapping("REVENUE", "USD", Decimal("1"), 2, "DURATION", date(2009, 1, 1), None)
    assert sh.mapping_rows_sha256({"a": mapping}) == sh.mapping_rows_sha256({"a": same})
    assert sh.mapping_rows_sha256({"a": mapping}) != sh.mapping_rows_sha256({"a": other})
    assert len(sh.parser_source_sha256()) == 64
