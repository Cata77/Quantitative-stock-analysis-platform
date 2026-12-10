"""Importing the reconstructed index membership into research tables (QUANT_DB_TESTS=1)."""

from __future__ import annotations

import sys
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg
import pytest

from quant_research import membership_import as mi

# The evidence files of the unit tests: a small set that passes every check.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_membership_import import files, load  # noqa: E402

pytestmark = pytest.mark.integration

PERIOD_COLUMNS = ("source_symbol, interval_from, interval_to, from_history_start, period_from, "
                  "period_to, cik, cik_source, identity_flags, reviewed_flags, sec_name, "
                  "index_name, cusip, cusip_status, cusip_timeline, cusip_flags")


def test_both_universes_are_imported_once(db, tmp_path):
    evidence = load(files(tmp_path))
    first = mi.store(db, evidence)
    assert first["unchanged"] == {}
    assert {c: (r["intervals"], r["periods"]) for c, r in first["imported"].items()} == {
        "SP500": (3, 4), "NASDAQ100": (1, 1)}
    again = mi.store(db, evidence)
    assert again["imported"] == {}
    assert again["unchanged"]["SP500"]["reconstructionId"] == \
        first["imported"]["SP500"]["reconstructionId"]
    assert db.execute("SELECT count(*) FROM research.membership_periods").fetchone()[0] == 5
    rows = db.execute("""
        SELECT p.source_symbol, p.period_from, p.period_to, p.cik, p.from_history_start,
            p.identity_flags, p.cusip, p.cusip_status
        FROM research.membership_periods p JOIN research.membership_reconstructions r
            USING (reconstruction_id) JOIN reference.universes u USING (universe_id)
        WHERE u.code = 'SP500' ORDER BY 1, 2""").fetchall()
    assert rows == [
        ("AAPL", date(2016, 1, 1), None, "0000320193", True, [], "037833100", "SINGLE"),
        ("ACE", date(2016, 1, 1), date(2016, 1, 19), "0000896159", True, [], "037833100",
         "SINGLE"),
        ("FOXA", date(2016, 2, 1), date(2019, 3, 19), "0001308161", False,
         ["SOURCES_DISAGREE"], None, "SHARED_CIK"),
        ("FOXA", date(2019, 3, 19), date(2019, 6, 1), "0001754301", False, [], "037833100",
         "SINGLE")]
    stored = db.execute("""
        SELECT r.method, r.anchor_date, r.sources_retrieved_at, r.interval_count,
            r.artifacts ? 'build/validation.json', r.validation->'bars'->>'end',
            r.source_pages->1->>'revid', r.evidence_sha256
        FROM research.membership_reconstructions r JOIN reference.universes u
            USING (universe_id) WHERE u.code = 'NASDAQ100'""").fetchone()
    assert stored == ("WIKIPEDIA_CHANGES_SEC_IDENTITY_V1", date(2026, 12, 4),
                      datetime(2026, 12, 10, 10, 16, 28, tzinfo=UTC), 1, True, "2026-12-09",
                      "22", evidence["evidenceSha256"])


def test_a_reconstruction_is_immutable_and_complete(db, tmp_path):
    imported = mi.store(db, load(files(tmp_path)))["imported"]["SP500"]["reconstructionId"]
    for sql in ("UPDATE research.membership_periods SET cik = '0000000001'",
                "DELETE FROM research.membership_periods",
                "UPDATE research.membership_reconstructions SET license = license",
                "DELETE FROM research.membership_reconstructions"):
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(sql)
    with pytest.raises(psycopg.errors.RaiseException, match="has 5 periods, expected 4"):
        db.execute(f"""
            INSERT INTO research.membership_periods (reconstruction_id, {PERIOD_COLUMNS})
            SELECT reconstruction_id, 'LATE', interval_from, interval_to, from_history_start,
                period_from, period_to, cik, cik_source, identity_flags, reviewed_flags,
                sec_name, index_name, cusip, cusip_status, cusip_timeline, cusip_flags
            FROM research.membership_periods
            WHERE reconstruction_id = %s AND source_symbol = 'AAPL'""", (imported,))
    with pytest.raises(psycopg.errors.RaiseException, match="has 1 periods, expected 2"), \
            db.transaction():
        partial = db.execute("""
            INSERT INTO research.membership_reconstructions (universe_id, method,
                history_from, anchor_date, sources_retrieved_at, source_pages, license,
                attribution, artifacts, evidence_sha256, validation, interval_count,
                period_count)
            SELECT universe_id, method, history_from, anchor_date, sources_retrieved_at,
                source_pages, license, attribution, artifacts, repeat('b', 64), validation, 1, 2
            FROM research.membership_reconstructions WHERE reconstruction_id = %s
            RETURNING reconstruction_id""", (imported,)).fetchone()[0]
        db.execute(f"""
            INSERT INTO research.membership_periods (reconstruction_id, {PERIOD_COLUMNS})
            SELECT %s, {PERIOD_COLUMNS} FROM research.membership_periods
            WHERE reconstruction_id = %s AND source_symbol = 'AAPL'""", (partial, imported))
    assert db.execute("SELECT count(*) FROM research.membership_reconstructions").fetchone()[0] \
        == 2


def test_the_schema_refuses_membership_known_after_its_sources(db, tmp_path):
    imported = mi.store(db, load(files(tmp_path)))["imported"]["SP500"]["reconstructionId"]
    with pytest.raises(psycopg.errors.CheckViolation):
        db.execute("""
            INSERT INTO research.membership_reconstructions (universe_id, method, history_from,
                anchor_date, sources_retrieved_at, source_pages, license, attribution, artifacts,
                evidence_sha256, validation, interval_count, period_count)
            SELECT universe_id, method, history_from, DATE '2026-12-11', sources_retrieved_at,
                source_pages, license, attribution, artifacts, repeat('c', 64), validation, 1, 1
            FROM research.membership_reconstructions WHERE reconstruction_id = %s""",
                   (imported,))
