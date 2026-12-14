"""EDGAR headers of the historical SEC filings: check and import into V038 (QUANT_DB_TESTS=1)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import psycopg
import pytest

from quant_research import sec_history as sh
from quant_research import sec_profiles as sp

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_sec_history import ACCESSION, CIK, OLD  # noqa: E402
from test_sec_history_db import bundles  # noqa: E402
from test_sec_profiles import HeaderClient, header  # noqa: E402

pytestmark = pytest.mark.integration

# The acceptance times of test_sec_history, in New York time (EDT on both days).
ACCEPTED = {ACCESSION: "20231103080000", OLD: "20121031123000"}


def sec_collection(db, tmp_path) -> str:
    directory = bundles(db, tmp_path)
    return sh.store(db, directory, "sec-us-gaap-v3",
                    sh.check(db, directory, "sec-us-gaap-v3"))["collectionId"]


def headers(db, tmp_path, answers=None) -> Path:
    collection = sec_collection(db, tmp_path)
    with db.cursor() as cursor:
        filings = sp.collection_filings(cursor, collection)
    assert list(filings) == [CIK]
    answers = answers or {
        sp.header_url(CIK, accession): header(accession, accepted, sic="3571",
                                              filers=((CIK, "APPLE INC"),))
        for accession, accepted in ACCEPTED.items()}
    directory = tmp_path / "headers"
    sp.fetch(HeaderClient(answers), filings, collection, directory)
    return directory


def test_headers_are_checked_imported_once_with_the_sic_of_each_filing(db, tmp_path):
    directory = headers(db, tmp_path)
    result = sp.check(db, directory)
    assert result["problems"] == [] and result["findings"] == {}
    assert result["counts"] == {"ciks": 1, "filings": 2, "headers": 2, "ciksWithSicChange": 0,
                                "sicDiffersFromSubmissions": 0, "sicChanges": 0}
    assert result["evidence"]["profileMapping"]["version"] == "sec-sic-profiles-v2"
    first = sp.store(db, result)
    assert first == {"collectionId": first["collectionId"], "imported": True, "filings": 2}
    assert sp.store(db, result) == {"collectionId": first["collectionId"], "imported": False}
    rows = db.execute("""
        SELECT h.accession, h.assigned_sic, h.conformed_name, f.accepted_at < h.retrieved_at
        FROM research.sec_filing_headers h
        JOIN research.sec_filings f ON f.collection_id = h.sec_collection_id
            AND f.cik = h.cik AND f.accession = h.accession
        ORDER BY f.accepted_at""").fetchall()
    assert rows == [(OLD, "3571", "APPLE INC", True), (ACCESSION, "3571", "APPLE INC", True)]
    stored = db.execute("""
        SELECT profile_mapping, filing_count, manifest->>'sourceSha256',
            validation->'counts'->>'headers'
        FROM research.sec_header_collections""").fetchone()
    assert stored == ("sec-sic-profiles-v2", 2, sp.source_sha256(), "2")


def test_a_header_collection_is_immutable_and_covers_every_filing(db, tmp_path):
    collection = sp.store(db, sp.check(db, headers(db, tmp_path)))["collectionId"]
    for sql in ("UPDATE research.sec_filing_headers SET assigned_sic = '6798'",
                "DELETE FROM research.sec_header_collections",
                "TRUNCATE research.sec_filing_headers"):
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(sql)
    # Another SEC collection, with a filing the committed header collection does not hold.
    with db.transaction():
        db.execute("""
            INSERT INTO research.sec_collections (mapping_version, parser_version, filed_from,
                filed_through, retrieved_from, retrieved_to, manifest, evidence_sha256,
                issuer_count, filing_count, fact_count, issues)
            SELECT mapping_version, parser_version, filed_from, filed_through, retrieved_from,
                retrieved_to, manifest, repeat('e', 64), issuer_count, 1, 0, issues
            FROM research.sec_collections""")
        db.execute("""
            INSERT INTO research.sec_filings SELECT c.collection_id, f.cik, '0000320193-24-000001',
                f.revision_hash, f.form, f.fiscal_period_end, f.filed_date, f.accepted_at, NULL,
                f.primary_document, f.sic, f.source_sha256, f.retrieved_at
            FROM research.sec_filings f, research.sec_collections c
            WHERE f.accession = %s AND c.evidence_sha256 = repeat('e', 64)""", (ACCESSION,))
    with pytest.raises(psycopg.errors.RaiseException, match="one transaction"):
        db.execute("""
            INSERT INTO research.sec_filing_headers SELECT h.collection_id, c.collection_id,
                h.cik, '0000320193-24-000001', '6798', h.conformed_name, h.header_sha256,
                h.retrieved_at
            FROM research.sec_filing_headers h, research.sec_collections c
            WHERE h.collection_id = %s AND c.evidence_sha256 = repeat('e', 64)
            LIMIT 1""", (collection,))
    with pytest.raises(psycopg.errors.RaiseException, match="expected"), db.transaction():
        db.execute("""
            INSERT INTO research.sec_header_collections (sec_collection_id, profile_mapping,
                retrieved_from, retrieved_to, manifest, evidence_sha256, filing_count, validation)
            SELECT sec_collection_id, profile_mapping, retrieved_from, retrieved_to, manifest,
                repeat('d', 64), 1, validation
            FROM research.sec_header_collections WHERE collection_id = %s
            RETURNING collection_id""", (collection,))
        db.execute("""
            INSERT INTO research.sec_filing_headers SELECT c.collection_id, h.sec_collection_id,
                h.cik, h.accession, h.assigned_sic, h.conformed_name, h.header_sha256,
                h.retrieved_at
            FROM research.sec_filing_headers h, research.sec_header_collections c
            WHERE h.collection_id = %s AND c.evidence_sha256 = repeat('d', 64) LIMIT 1""",
                   (collection,))


def test_check_stops_on_another_acceptance_a_missing_header_or_an_altered_bundle(db, tmp_path):
    answers = {sp.header_url(CIK, ACCESSION): header(ACCESSION, "20231103090000",
                                                     filers=((CIK, "APPLE INC"),))}
    directory = headers(db, tmp_path, answers)
    problems = sp.check(db, directory)["problems"]
    assert [p.split(":")[0] for p in problems] == ["ACCEPTANCE_DIFFERS", "HEADER_MISSING"]
    path = directory / f"CIK{CIK}.json.gz"
    path.write_bytes(b"altered")
    assert sp.check(db, directory)["problems"] == [f"CHECKSUM_MISMATCH: CIK{CIK}.json.gz"]
    manifest = directory / "manifest.json"
    document = json.loads(manifest.read_text())
    document["files"] = {}
    manifest.write_text(json.dumps(document))
    assert [p.split(":")[0] for p in sp.check(db, directory)["problems"]] == ["MISSING_BUNDLES"]
