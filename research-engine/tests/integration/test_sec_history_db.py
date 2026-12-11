"""Historical SEC collection: check and import into the V036 research tables (QUANT_DB_TESTS=1)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg
import pytest

from quant_research import membership_import as mi
from quant_research import sec_history as sh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_membership_import import files, load  # noqa: E402
from test_sec_history import CIK, FakeClient, responses  # noqa: E402

pytestmark = pytest.mark.integration

START, THROUGH = date(2010, 1, 1), date(2026, 12, 11)


def bundles(db, tmp_path) -> Path:
    """A downloaded collection for every CIK of the imported test membership."""
    mi.store(db, load(files(tmp_path / "membership")))
    with db.cursor() as cursor:
        ciks = sh.membership_ciks(cursor)
    assert CIK in ciks and len(ciks) > 1
    directory = tmp_path / "bundles"
    sh.fetch(FakeClient(responses()), ciks, directory, START, THROUGH)
    return directory


def test_a_collection_is_checked_imported_once_and_read_by_acceptance_time(db, tmp_path):
    directory = bundles(db, tmp_path)
    result = sh.check(db, directory, "sec-us-gaap-v3")
    assert result["problems"] == []
    assert result["counts"]["filings"] == 2 and result["counts"]["facts"] == 2
    assert set(result["issueKinds"]) == {"NO_SUBMISSIONS"}
    assert result["productionOverlap"]["window"] is None
    first = sh.store(db, directory, "sec-us-gaap-v3", result)
    assert first["imported"] and first["filings"] == 2
    assert sh.store(db, directory, "sec-us-gaap-v3", result) == {
        "collectionId": first["collectionId"], "imported": False}
    rows = db.execute("""
        SELECT f.accession, f.accepted_at, f.form, x.metric_code, x.numeric_value,
            x.quality_state, f.retrieved_at > f.accepted_at
        FROM research.sec_filings f JOIN research.sec_facts x USING (collection_id, cik, accession)
        ORDER BY f.accepted_at""").fetchall()
    assert rows == [
        ("0000320193-12-000010", datetime(2012, 10, 31, 16, 30, tzinfo=UTC), "10-K", "REVENUE",
         Decimal("156508000000"), "VALID", True),
        ("0000320193-23-000106", datetime(2023, 11, 3, 12, tzinfo=UTC), "10-K", "REVENUE",
         Decimal("383285000000"), "VALID", True)]
    stored = db.execute("""
        SELECT filed_from, filed_through, issuer_count, manifest->>'parserSourceSha256',
            issues->>%s FROM research.sec_collections""", ("0000896159",)).fetchone()
    assert stored == (START, THROUGH, result["counts"]["issuers"], sh.parser_source_sha256(),
                      "NO_SUBMISSIONS")


def test_a_collection_is_immutable_and_cannot_grow(db, tmp_path):
    directory = bundles(db, tmp_path)
    collection = sh.store(db, directory, "sec-us-gaap-v3",
                          sh.check(db, directory, "sec-us-gaap-v3"))["collectionId"]
    for sql in ("UPDATE research.sec_facts SET priority = 2",
                "DELETE FROM research.sec_filings",
                "UPDATE research.sec_collections SET issues = issues",
                "TRUNCATE research.sec_facts"):
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(sql)
    with pytest.raises(psycopg.errors.RaiseException, match="one transaction"):
        db.execute("""
            INSERT INTO research.sec_filings SELECT collection_id, cik, '0000320193-24-000001',
                revision_hash, form, fiscal_period_end, filed_date, accepted_at, NULL,
                primary_document, sic, source_sha256, retrieved_at
            FROM research.sec_filings WHERE collection_id = %s LIMIT 1""", (collection,))
    with pytest.raises(psycopg.errors.RaiseException, match="expected"), db.transaction():
        db.execute("""
            INSERT INTO research.sec_collections (mapping_version, parser_version, filed_from,
                filed_through, retrieved_from, retrieved_to, manifest, evidence_sha256,
                issuer_count, filing_count, fact_count, issues)
            SELECT mapping_version, parser_version, filed_from, filed_through, retrieved_from,
                retrieved_to, manifest, repeat('d', 64), issuer_count, 1, 0, issues
            FROM research.sec_collections WHERE collection_id = %s""", (collection,))


def test_check_stops_on_missing_or_altered_bundles(db, tmp_path):
    directory = bundles(db, tmp_path)
    path = directory / f"CIK{CIK}.json.gz"
    original = path.read_bytes()
    path.write_bytes(b"altered")
    assert sh.check(db, directory, "sec-us-gaap-v3")["problems"] == [
        f"CHECKSUM_MISMATCH: CIK{CIK}.json.gz"]
    path.write_bytes(original)
    manifest = directory / "manifest.json"
    document = json.loads(manifest.read_text())
    del document["files"][f"CIK{CIK}.json.gz"]
    document["failures"] = {CIK: "HTTPError: 503"}
    manifest.write_text(json.dumps(document))
    problems = sh.check(db, directory, "sec-us-gaap-v3")["problems"]
    assert [p.split(":")[0] for p in problems] == ["MISSING_BUNDLES", "FETCH_FAILURES"]


def test_the_schema_refuses_a_filing_known_before_its_acceptance(db, tmp_path):
    directory = bundles(db, tmp_path)
    collection = sh.store(db, directory, "sec-us-gaap-v3",
                          sh.check(db, directory, "sec-us-gaap-v3"))["collectionId"]
    with pytest.raises(psycopg.errors.CheckViolation), db.transaction():
        db.execute("""
            INSERT INTO research.sec_collections (mapping_version, parser_version, filed_from,
                filed_through, retrieved_from, retrieved_to, manifest, evidence_sha256,
                issuer_count, filing_count, fact_count, issues)
            SELECT mapping_version, parser_version, filed_from, filed_through, retrieved_from,
                retrieved_to, manifest, repeat('e', 64), issuer_count, 1, 0, issues
            FROM research.sec_collections WHERE collection_id = %s
            RETURNING collection_id""", (collection,))
        db.execute("""
            INSERT INTO research.sec_filings SELECT c.collection_id, f.cik, f.accession,
                f.revision_hash, f.form, f.fiscal_period_end, f.filed_date,
                f.retrieved_at + interval '1 day', NULL, f.primary_document, f.sic,
                f.source_sha256, f.retrieved_at
            FROM research.sec_filings f, research.sec_collections c
            WHERE f.collection_id = %s AND c.evidence_sha256 = repeat('e', 64) LIMIT 1""",
                   (collection,))
