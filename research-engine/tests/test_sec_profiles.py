"""Historical SIC from EDGAR headers and the member profiles at month-ends (P4, step 4)."""

from __future__ import annotations

import gzip
import hashlib
import json
import urllib.error
from collections import Counter, defaultdict
from datetime import UTC, date, datetime

from quant_research import sec_profiles as sp

CIK = "0001101239"
OTHER = "0001101240"
FIRST, SECOND, THIRD = "0001101239-15-000010", "0001628280-17-001774", "0001628280-17-005022"

RULES = [sp.Rule(None, 0, 9999, "GENERAL", None),
         sp.Rule(None, 6000, 6999, "FINANCIAL", "FINANCIAL_PROFILE_NOT_SUPPORTED"),
         sp.Rule(None, 6020, 6029, "BANK", None),
         sp.Rule(None, 6798, 6798, "EQUITY_REIT", "EQUITY_REIT_PROFILE_NOT_SUPPORTED"),
         sp.Rule("0000004962", None, None, "BANK", None)]


def header(accession: str, accepted: str, sic: str | None = "6798", form: str = "10-K",
           filers: tuple = ((CIK, "EQUINIX INC"),)) -> str:
    """An EDGAR dissemination header, in the layout of the real ones."""
    blocks = "".join(
        f"<FILER>\n<COMPANY-DATA>\n<CONFORMED-NAME>{name}\n<CIK>{cik}\n"
        + (f"<ASSIGNED-SIC>{sic}\n" if sic is not None else "")
        + "<IRS-NUMBER>770487526\n</COMPANY-DATA>\n<FILING-VALUES>\n<FORM-TYPE>"
        + f"{form}\n</FILING-VALUES>\n</FILER>\n" for cik, name in filers)
    return (f"<SEC-HEADER>{accession}.hdr.sgml : {accepted[:8]}\n"
            f"<ACCEPTANCE-DATETIME>{accepted}\n<ACCESSION-NUMBER>{accession}\n<TYPE>{form}\n"
            f"<PERIOD>20161231\n<FILING-DATE>{accepted[:8]}\n{blocks}</SEC-HEADER>\n")


def filing(accession: str, accepted: datetime, sic: str = "6798", form: str = "10-K"):
    return sp.Filing(accession, form, accepted, sic)


def document(accession: str, text: str, status: int = 200) -> dict:
    found = {"accession": accession, "status": status, "retrievedAt": "2026-12-11T14:00:00+00:00"}
    if status != 200:
        return found
    return {**found, "sha256": hashlib.sha256(text.encode("latin-1")).hexdigest(), "body": text}


def read(bundle: dict, filings: list) -> tuple[list, Counter, dict]:
    findings, examples = Counter(), defaultdict(list)
    return sp.bundle_headers(CIK, bundle, filings, findings, examples), findings, examples


def test_a_header_gives_acceptance_in_new_york_time_and_every_filer():
    parsed = sp.parse_header(header(SECOND, "20170227145907", filers=(
        (CIK, "EQUINIX INC"), (OTHER, "EQUINIX LLC"))).replace("\n", "\r\n"))
    assert parsed["accession"] == SECOND and parsed["form"] == "10-K"
    assert parsed["acceptedAt"] == datetime(2017, 2, 27, 19, 59, 7, tzinfo=UTC)
    assert parsed["filers"] == {CIK: ("6798", "EQUINIX INC"), OTHER: ("6798", "EQUINIX LLC")}
    summer = sp.parse_header(header(THIRD, "20170505141708", sic=None))
    assert summer["acceptedAt"] == datetime(2017, 5, 5, 18, 17, 8, tzinfo=UTC)   # EDT
    assert summer["filers"] == {CIK: (None, "EQUINIX INC")}


def test_headers_that_are_not_the_filings_own_are_findings():
    accepted = datetime(2017, 2, 27, 19, 59, 7, tzinfo=UTC)
    filings = [filing(FIRST, datetime(2015, 3, 2, 21, 0, tzinfo=UTC)), filing(SECOND, accepted),
               filing(THIRD, datetime(2017, 5, 5, 18, 17, 8, tzinfo=UTC), form="10-Q")]
    altered = document(SECOND, header(SECOND, "20170227145907"))
    altered["body"] += " "
    found, findings, _ = read({"documents": [document(FIRST, "", 404), altered,
                                             document(THIRD, header(THIRD, "20170505151708"))]},
                              filings)
    assert [h.accession for h in found] == [THIRD]
    assert findings == Counter({"HEADER_MISSING": 1, "HEADER_CHECKSUM": 1,
                                "HEADER_FORM_DIFFERS": 1, "ACCEPTANCE_DIFFERS": 1})
    found, findings, examples = read({"documents": [
        document(SECOND, header(FIRST, "20170227145907")),
        document(THIRD, header(THIRD, "20170505141708", form="10-Q", filers=((OTHER, "X"),))),
        document("0001628280-17-000001", header("0001628280-17-000001", "20170101120000"))]},
        filings[1:])
    assert found == []
    assert findings == Counter({"UNEXPECTED_HEADER": 1, "HEADER_ACCESSION_DIFFERS": 1,
                                "FILER_MISSING": 1})
    assert examples["FILER_MISSING"] == [{"cik": CIK, "accession": THIRD, "detail": [OTHER]}]
    assert {"UNEXPECTED_HEADER", "HEADER_ACCESSION_DIFFERS", "FILER_MISSING"} <= sp.BLOCKING


def test_a_header_without_sic_or_with_several_filers_is_reported_not_refused():
    filings = [filing(SECOND, datetime(2017, 2, 27, 19, 59, 7, tzinfo=UTC)),
               filing(THIRD, datetime(2017, 5, 5, 18, 17, 8, tzinfo=UTC), form="10-Q")]
    found, findings, _ = read({"documents": [
        document(SECOND, header(SECOND, "20170227145907", sic=None)),
        document(THIRD, header(THIRD, "20170505141708", form="10-Q",
                               filers=((OTHER, "LLC"), (CIK, "EQUINIX INC"))))]}, filings)
    assert [(h.accession, h.sic, h.name) for h in found] == [
        (SECOND, None, "EQUINIX INC"), (THIRD, "6798", "EQUINIX INC")]
    assert findings == Counter({"NO_ASSIGNED_SIC": 1, "SEVERAL_FILERS": 1})
    assert not ({"NO_ASSIGNED_SIC", "SEVERAL_FILERS"} & sp.BLOCKING)
    found, findings, _ = read({"documents": [document(SECOND, header(SECOND, "20170227145907",
                                                                     sic="67"))]}, filings[:1])
    assert found == [] and findings == Counter({"INVALID_SIC": 1})


def test_the_profile_rule_is_the_ciks_own_else_the_narrowest_range():
    assert sp.profile(RULES, CIK, "6798").profile == "EQUITY_REIT"
    assert sp.profile(RULES, CIK, "6022").profile == "BANK"
    assert sp.profile(RULES, CIK, "6211").profile == "FINANCIAL"
    assert sp.profile(RULES, CIK, "4813").profile == "GENERAL"
    assert sp.profile(RULES, "0000004962", "6199").profile == "BANK"     # AXP, by CIK
    assert sp.profile(RULES, "0000004962", None).profile == "BANK"
    assert sp.profile(RULES, CIK, None) is None


def test_month_ends_follow_the_calendar():
    assert sp.month_ends(date(2016, 1, 31), date(2016, 4, 30)) == [
        date(2016, 1, 31), date(2016, 2, 29), date(2016, 3, 31), date(2016, 4, 30)]
    assert sp.known_by(date(2017, 1, 31)) == datetime(2017, 2, 1, 5, tzinfo=UTC)


def headers_of(filings: list, sics: list) -> dict:
    return {CIK: {f.accession: sp.Header(f.accession, sic, "EQUINIX INC", "0" * 64,
                                         "2026-12-11T14:00:00+00:00")
                  for f, sic in zip(filings, sics, strict=True)}}


def test_profiles_follow_the_sic_known_at_each_month_end():
    filings = {CIK: [filing(FIRST, datetime(2015, 3, 2, 21, tzinfo=UTC)),
                     filing(SECOND, datetime(2017, 2, 1, 4, 59, tzinfo=UTC)),   # 23:59 New York
                     filing(THIRD, datetime(2017, 3, 1, 5, 0, tzinfo=UTC))]}    # 00:00 next day
    headers = headers_of(filings[CIK], ["4813", "6798", "6798"])
    months = sp.month_ends(date(2015, 1, 31), date(2017, 2, 28))
    members = {month: {CIK} for month in months}
    history = sp.profile_history(filings, headers, RULES, members)
    assert history["byYear"]["2015"] == {"NO_FILING": 2, "GENERAL": 10}
    assert history["byYear"]["2017"] == {"EQUITY_REIT": 2}
    assert history["pilot"]["memberMonths"] == {"EQUITY_REIT": 2}
    assert history["todaysSicWouldDiffer"]["memberMonths"] == {"GENERAL->EQUITY_REIT": 22}
    assert history["todaysSicWouldDiffer"]["members"] == [{
        "cik": CIK, "historical": "GENERAL", "withTodaysSic": "EQUITY_REIT", "sic": "4813",
        "todaysSic": "6798", "from": "2015-03-31", "months": 22, "through": "2016-12-31"}]
    assert sp.sic_changes(filings, headers, RULES) == [{
        "cik": CIK, "accession": SECOND, "acceptedAt": "2017-02-01T04:59:00+00:00",
        "from": "4813", "to": "6798", "profileFrom": "GENERAL", "profileTo": "EQUITY_REIT"}]


class HeaderClient:
    def __init__(self, answers, errors=()):
        self.answers, self.seen, self.waits = answers, [], []
        self.errors = list(errors)
        self.sleep = self.waits.append

    def raw(self, url, pause):
        self.seen.append(url)
        if self.errors:
            raise self.errors.pop(0)
        answer = self.answers.get(url)
        return None if answer is None else answer.encode("latin-1")


def test_fetch_keeps_every_header_with_its_checksum_and_resumes(tmp_path):
    filings = {CIK: [filing(SECOND, datetime(2017, 2, 27, 19, 59, 7, tzinfo=UTC)),
                     filing(THIRD, datetime(2017, 5, 5, 18, 17, 8, tzinfo=UTC))]}
    text = header(SECOND, "20170227145907", filers=((CIK, "EQUINIX \xc9"),))
    client = HeaderClient({sp.header_url(CIK, SECOND): text})
    assert sp.header_url(CIK, SECOND) == (
        "https://www.sec.gov/Archives/edgar/data/1101239/000162828017001774/"
        "0001628280-17-001774.hdr.sgml")
    manifest = sp.fetch(client, filings, "c0ffee", tmp_path)
    assert manifest["failures"] == {} and manifest["filings"] == 2
    with gzip.open(tmp_path / f"CIK{CIK}.json.gz", "rt", encoding="utf-8") as handle:
        bundle = json.load(handle)
    assert bundle["secCollectionId"] == "c0ffee"
    stored = {d["accession"]: d for d in bundle["documents"]}
    assert stored[THIRD]["status"] == 404
    assert stored[SECOND]["sha256"] == hashlib.sha256(text.encode("latin-1")).hexdigest()
    assert stored[SECOND]["body"] == text
    sp.fetch(client, filings, "c0ffee", tmp_path)          # resumed: nothing is downloaded again
    assert len(client.seen) == 2


def test_fetch_retries_a_dropped_connection_but_not_a_refusal(tmp_path):
    filings = {CIK: [filing(SECOND, datetime(2017, 2, 27, 19, 59, 7, tzinfo=UTC))]}
    text = header(SECOND, "20170227145907")
    client = HeaderClient({sp.header_url(CIK, SECOND): text},
                          [urllib.error.URLError("reset"), TimeoutError("read")])
    logged = []
    assert sp.fetch(client, filings, "c0ffee", tmp_path / "a", logged.append)["failures"] == {}
    assert len(client.seen) == 3 and 3 in client.waits and 6 in client.waits
    refused = urllib.error.HTTPError(sp.header_url(CIK, SECOND), 403, "Forbidden", {}, None)
    client = HeaderClient({}, [refused])
    manifest = sp.fetch(client, filings, "c0ffee", tmp_path / "b", logged.append)
    assert list(manifest["failures"]) == [CIK] and len(client.seen) == 1
    assert logged == [f"{CIK} failed: {manifest['failures'][CIK]}"]
    assert manifest["files"] == {}
