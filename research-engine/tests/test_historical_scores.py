"""P4 pilot step 5: members of a date, primary classes, adjustment basis and timing helpers."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime

import pytest

from quant_research import historical_scores as hs

AAPL, ALPHABET, FOX = "0000320193", "0001652044", "0001754301"


def membership(periods, lines=None, actions=None) -> hs.Membership:
    return hs.Membership(periods, lines or {}, actions or {})


def period(code, symbol, start, end, cik, *served):
    return (code, symbol, date.fromisoformat(start), date.fromisoformat(end) if end else None,
            cik, [(date.fromisoformat(a), date.fromisoformat(b) if b else None, line)
                  for a, b, line in served])


def test_a_security_in_both_indices_is_one_member_with_its_issuer():
    found = membership([
        period("SP500", "AAPL", "2016-01-01", None, AAPL, ("2016-01-01", None, 1)),
        period("NASDAQ100", "AAPL", "2016-01-01", None, AAPL, ("2016-01-01", None, 1)),
        period("SP500", "XYZ", "2016-01-01", "2017-01-15", "0000000002",
               ("2016-01-01", "2017-01-15", 2))], {1: date(2026, 12, 9), 2: date(2017, 1, 13)})
    rows, problems = hs.members(found, date(2017, 1, 31), date(2017, 2, 1), "prices", {})
    assert problems == []
    assert [(r["symbol"], r["in_sp500"], r["in_nasdaq"], r["primary_class"], r["line_id"])
            for r in rows] == [("AAPL", True, True, True, 1)]
    assert rows[0]["instrument_id"] == hs.uuid_of("research-line:prices:1")
    assert rows[0]["issuer_id"] == hs.uuid_of(f"research-cik:{AAPL}")
    assert rows[0]["last_session"] == "2026-12-09"


def test_the_reviewed_primary_class_is_the_only_primary_of_its_issuer():
    found = membership([
        period("SP500", "GOOG", "2016-01-01", None, ALPHABET, ("2016-01-01", None, 7)),
        period("SP500", "GOOGL", "2016-01-01", None, ALPHABET, ("2016-01-01", None, 8))])
    rows, problems = hs.members(found, date(2020, 6, 30), date(2020, 7, 1), "p",
                                {ALPHABET: ["GOOGL"]})
    assert problems == []
    assert {r["symbol"]: r["primary_class"] for r in rows} == {"GOOG": False, "GOOGL": True}
    # Without a review, the issuer is a problem and no class is primary.
    rows, problems = hs.members(found, date(2020, 6, 30), date(2020, 7, 1), "p", {})
    assert [p["problem"] for p in problems] == ["PRIMARY_CLASS_REVIEW_REQUIRED"]
    assert not any(r["primary_class"] for r in rows)


def test_the_first_listed_symbol_present_at_the_date_is_primary():
    # Under Armour: class A traded as UA until 2016-12-07, then as UAA; class C took UA.
    found = membership([
        period("SP500", "UA", "2016-01-01", None, "0001336917",
               ("2016-01-01", "2016-12-07", 474), ("2016-12-07", None, 538)),
        period("SP500", "UA.C", "2016-04-08", "2016-12-07", "0001336917",
               ("2016-04-08", "2016-12-07", 538)),
        period("SP500", "UAA", "2016-12-07", None, "0001336917", ("2016-12-07", None, 474))])
    primaries = {"0001336917": ["UAA", "UA"]}
    before, _ = hs.members(found, date(2016, 10, 31), date(2016, 11, 1), "p", primaries)
    after, _ = hs.members(found, date(2017, 1, 31), date(2017, 2, 1), "p", primaries)
    assert {r["line_id"] for r in before if r["primary_class"]} == {474}
    assert {r["line_id"] for r in after if r["primary_class"]} == {474}


def test_a_line_shared_by_two_issuers_is_a_problem():
    found = membership([
        period("SP500", "FOXA", "2016-01-01", None, FOX, ("2016-01-01", None, 3)),
        period("NASDAQ100", "FOXA", "2016-01-01", None, "0001308161", ("2016-01-01", None, 3))])
    rows, problems = hs.members(found, date(2018, 1, 31), date(2018, 2, 1), "p", {})
    assert rows == [] and problems[0]["problem"] == "SECURITY_WITH_SEVERAL_CIKS"


def test_the_basis_factor_counts_only_actions_after_the_basis():
    actions = [(date(2018, 6, 4), 0.98), (date(2018, 3, 1), 0.5)]     # ex-date descending
    assert hs.basis_factor(actions, date(2018, 6, 1)) == pytest.approx(0.98)
    assert hs.basis_factor(actions, date(2018, 6, 4)) == 1.0    # the ex-date counts from itself
    assert hs.basis_factor(actions, date(2018, 2, 28)) == pytest.approx(0.49)
    found = membership([period("SP500", "AAPL", "2016-01-01", None, AAPL,
                               ("2016-01-01", None, 1))], actions={1: actions})
    rows, _ = hs.members(found, date(2018, 5, 31), date(2018, 6, 1), "p", {})
    assert rows[0]["basis_factor"] == pytest.approx(0.98)


def test_month_ends_and_the_fact_window():
    assert hs.month_ends(date(2019, 11, 30), date(2020, 2, 29)) == [
        date(2019, 11, 30), date(2019, 12, 31), date(2020, 1, 31), date(2020, 2, 29)]
    assert hs.years_before(date(2020, 2, 29), 5) == date(2015, 2, 28)
    assert hs.years_before(date(2021, 12, 31), 5) == date(2016, 12, 31)


def test_primary_class_reviews_are_validated(tmp_path):
    path = tmp_path / "primaries.json"
    path.write_text(json.dumps({"issuers": [{"cik": AAPL, "primary": ["AAPL"]},
                                            {"cik": AAPL, "primary": ["X"]}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid primary class"):
        hs.load_primaries(path)
    sha, primaries = hs.load_primaries()
    assert len(sha) == 64 and primaries[ALPHABET] == ["GOOGL"]


def test_spearman_ranks_ties_by_their_mean():
    assert hs.spearman([1.0, 2.0, 3.0, 4.0], [10.0, 20.0, 30.0, 40.0]) == 1.0
    assert hs.spearman([1.0, 2.0, 3.0], [3.0, 2.0, 1.0]) == -1.0
    assert hs.spearman([1.0, 1.0, 2.0, 3.0], [1.0, 2.0, 3.0, 4.0]) == pytest.approx(0.948683)
    assert hs.spearman([1.0, 2.0], [1.0, 2.0]) is None


class Cursor:
    def execute(self, sql, parameters):
        self.candidate = parameters[1]

    def fetchone(self):
        return (self.candidate,)


def test_the_sector_month_is_the_calendar_month_end_known_at_the_cutoff():
    cursor = Cursor()
    # Last session Friday 2017-04-28; the cutoff on Monday 2017-05-01 knows the 30th.
    monday = datetime(2017, 5, 1, 13, 0, tzinfo=UTC)
    assert hs.sector_month(cursor, "s", date(2017, 4, 28), monday) == date(2017, 4, 30)
    # A mid-month score (a production comparison) only knows the previous month-end.
    assert hs.sector_month(cursor, "s", date(2026, 12, 8),
                           datetime(2026, 12, 9, 10, 48, tzinfo=UTC)) == date(2026, 12, 8)


def stored_build(directory, version="1.10.0"):
    """A build of one month on the golden rows, without prices or facts."""
    prepared = json.loads((hs.ROOT / "research-engine/fixtures/model-v1.10/prepared.json")
                          .read_text(encoding="utf-8"))
    canonical = {"request": {
        "scoreDate": "2021-01-29", "marketCutoff": "2021-01-29T21:00:00Z",
        "knowledgeCutoff": "2021-02-01T14:00:00Z", "adjustmentBasis": "2021-02-01",
        "timingPolicy": hs.PRE_OPEN},
        "inputs": [{"issuerId": r["issuer_id"], "inSp500": True, "inNasdaq100": False,
                    "facts": []} for r in prepared["rows"]]}
    for folder in ("inputs", "scores", "months"):
        (directory / folder).mkdir(parents=True)
    document = hs.canonical_json.write({"canonical": canonical, "prepared": prepared})
    report = hs.flexible_score(json.loads(document)["prepared"]["rows"],
                               as_of=prepared["as_of"], candidate="primary", version=version)
    summary = {"scoreDate": "2021-01-29", "problems": [],
               "inputFileSha256": hs._write_gz(directory / "inputs/2021-01-29.json.gz", document),
               "scoresSha256": hs._write_gz(directory / "scores/2021-01-29.json.gz",
                                            hs.canonical_json.write(hs.serialize(report)))}
    (directory / "manifest.json").write_text(json.dumps({
        "model": version, "preparation": hs.manifest(version)["preparation_version"],
        "secMapping": hs.manifest(version)["bank_policy"]["sec_mapping"],
        "collections": {}, "months": {"2021-01-31": summary}}), encoding="utf-8")
    return summary


def test_rescoring_keeps_the_inputs_and_reproduces_the_same_model(tmp_path):
    before = stored_build(tmp_path / "old")
    same = hs.rescore(tmp_path / "old", tmp_path / "same", "1.10.0")["months"]["2021-01-31"]
    assert same["scoresSha256"] == before["scoresSha256"]
    result = hs.rescore(tmp_path / "old", tmp_path / "new", "1.11.0")
    new = result["months"]["2021-01-31"]
    assert new["scoresSha256"] != before["scoresSha256"]
    assert new["inputFileSha256"] == before["inputFileSha256"]
    assert (new["eligible"], new["excluded"]) == (same["eligible"], same["excluded"])
    assert result["model"] == "1.11.0" and result["rescoredFrom"]["model"] == "1.10.0"
    assert (tmp_path / "new/inputs/2021-01-29.json.gz").read_bytes() == (
        tmp_path / "old/inputs/2021-01-29.json.gz").read_bytes()


def test_rescoring_needs_the_same_preparation_and_untouched_inputs(tmp_path):
    stored_build(tmp_path / "old")
    with pytest.raises(ValueError, match="needs other inputs"):
        hs.rescore(tmp_path / "old", tmp_path / "new", "1.9.0")
    path = tmp_path / "old/inputs/2021-01-29.json.gz"
    path.write_bytes(path.read_bytes() + b"x")
    with pytest.raises(ValueError, match="differ from their summary"):
        hs.rescore(tmp_path / "old", tmp_path / "new", "1.11.0")
