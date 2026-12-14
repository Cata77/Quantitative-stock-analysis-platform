"""Historical GICS sectors of the members: check and import into V039 (QUANT_DB_TESTS=1)."""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg
import pytest

from quant_research import membership_import as mi
from quant_research import sector_history as sh

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_membership_import import files, load  # noqa: E402

pytestmark = pytest.mark.integration

# The membership of test_membership_import: AAPL in both indices from 2016-01-01, FOXA in the
# S&P 500 from 2016-02-01 (CIK 0001308161), ACE until 2016-01-19 (no month-end).
AAPL, FOXA = "0000320193", "0001308161"
MONTHS = ["2015-12-31", "2016-01-31", "2016-02-29", "2016-03-31"]


def sp500_table(with_foxa: bool) -> str:
    rows = ["| {{NasdaqSymbol|AAPL}} || [[Apple Inc.]] || Information Technology || "
            "Computer Hardware || 320193"]
    if with_foxa:   # no CIK in the row: matched by symbol
        rows.append("| {{NasdaqSymbol|FOXA}} || [[21st Century Fox]] || Consumer Discretionary"
                    " || Movies & Entertainment || ")
    body = "\n|-\n".join(rows)
    return ('{| class="wikitable sortable" id="constituents"\n! Symbol !! Security !! '
            f"GICS Sector !! GICS Sub Industry !! CIK\n|-\n{body}\n|}}")


def download(tmp_path: Path, monkeypatch) -> Path:
    """A month-end download in the layout of ``fetch``, one S&P revision per month."""
    monkeypatch.setitem(sh.MINIMUM_ROWS, "SP500", 1)
    directory = tmp_path / "revisions"
    (directory / "revisions").mkdir(parents=True)
    files_, months = {}, {}
    for number, month in enumerate(MONTHS):
        revid = 100 + number
        stamp = f"{month}T12:00:00Z"
        raw = json.dumps({"query": {"pages": [{"title": sh.PAGES["SP500"], "revisions": [{
            "revid": revid, "parentid": revid - 1, "timestamp": stamp,
            "slots": {"main": {"content": sp500_table(month == "2016-02-29")}}}]}]}}).encode()
        name = f"revisions/{revid}-1.json"
        (directory / name).write_bytes(raw)
        files_[name] = hashlib.sha256(raw).hexdigest()
        months[month] = {"SP500": {"title": sh.PAGES["SP500"], "revid": revid, "timestamp": stamp,
                                   "file": name},
                         "NASDAQ100_LIST": {"revid": None}, "NASDAQ100_ARTICLE": {"revid": None}}
    (directory / "manifest.json").write_text(json.dumps({
        "source": sh.API, "license": sh.LICENSE, "months": months, "files": files_,
        "retrievedFrom": "2026-12-14T09:00:00+00:00", "retrievedTo": "2026-12-14T09:01:00+00:00"}),
        encoding="utf-8")
    return directory


def checked(db, tmp_path, monkeypatch) -> dict:
    mi.store(db, load(files(tmp_path / "membership")))
    return sh.check(db, download(tmp_path, monkeypatch), tmp_path / "no-reviews.json")


def test_sectors_are_checked_and_imported_once(db, tmp_path, monkeypatch):
    result = checked(db, tmp_path, monkeypatch)
    assert result["problems"] == []
    assert result["counts"]["byMatch"] == {"CIK": 3, "SYMBOL": 1, "SYMBOL_EARLIER_LIST": 1}
    first = sh.store(db, result)
    assert first == {"collectionId": first["collectionId"], "imported": True, "memberMonths": 5}
    assert sh.store(db, result) == {"collectionId": first["collectionId"], "imported": False}
    rows = db.execute("""
        SELECT month_end, cik, sector, source, match, revid, list_month
        FROM research.member_sectors ORDER BY month_end, cik""").fetchall()
    assert rows == [
        (date(2016, 1, 31), AAPL, "Information Technology", "SP500", "CIK", 101, None),
        (date(2016, 2, 29), AAPL, "Information Technology", "SP500", "CIK", 102, None),
        (date(2016, 2, 29), FOXA, "Consumer Discretionary", "SP500", "SYMBOL", 102, None),
        (date(2016, 3, 31), AAPL, "Information Technology", "SP500", "CIK", 103, None),
        # FOXA is missing from the March list: the February list, within its own period.
        (date(2016, 3, 31), FOXA, "Consumer Discretionary", "SP500", "SYMBOL", 102,
         date(2016, 2, 29))]
    stored = db.execute("""
        SELECT months_from, months_through, member_month_count, manifest->>'sourceSha256',
            validation->'counts'->>'assigned'
        FROM research.sector_collections""").fetchone()
    assert stored == (date(2015, 12, 31), date(2016, 3, 31), 5, sh.source_sha256(), "5")


def test_a_sector_collection_is_immutable_and_covers_every_member_month(db, tmp_path,
                                                                         monkeypatch):
    result = checked(db, tmp_path, monkeypatch)
    collection = sh.store(db, result)["collectionId"]
    for sql in ("UPDATE research.member_sectors SET sector = 'Energy'",
                "DELETE FROM research.sector_collections",
                "TRUNCATE research.member_sectors"):
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(sql)
    with pytest.raises(psycopg.errors.RaiseException, match="in one transaction"):
        db.execute("""
            INSERT INTO research.member_sectors (collection_id, month_end, cik, sector,
                listed_sector, source, match, revid, available_at)
            VALUES (%s, '2016-04-30', %s, 'Energy', 'Energy', 'SP500', 'CIK', 9,
                '2016-04-30T12:00:00Z')""", (collection, AAPL))
    # A new collection that leaves out one member-month is refused at commit.
    with pytest.raises(psycopg.errors.RaiseException, match="1 member-months missing"), \
            db.transaction():
        partial = db.execute("""
            INSERT INTO research.sector_collections (sp500_reconstruction_id,
                nasdaq100_reconstruction_id, months_from, months_through, retrieved_from,
                retrieved_to, license, manifest, reviews, evidence_sha256, member_month_count,
                validation)
            SELECT sp500_reconstruction_id, nasdaq100_reconstruction_id, months_from,
                months_through, retrieved_from, retrieved_to, license, manifest, reviews,
                repeat('b', 64), 5, validation
            FROM research.sector_collections RETURNING collection_id""").fetchone()[0]
        db.execute("""
            INSERT INTO research.member_sectors (collection_id, month_end, cik, sector,
                listed_sector, source, match, revid, available_at, list_month)
            SELECT %s, month_end, cik, sector, listed_sector, source, match, revid,
                available_at, list_month
            FROM research.member_sectors WHERE month_end < '2016-03-31'
                OR cik = %s""", (partial, AAPL))
    assert db.execute("SELECT count(*) FROM research.sector_collections").fetchone()[0] == 1


def test_the_schema_refuses_a_list_revision_saved_after_the_month_end(db, tmp_path,
                                                                       monkeypatch):
    result = checked(db, tmp_path, monkeypatch)
    late = sh.Assignment("Information Technology", "SP500", 101, "2016-02-01T05:00:00Z", "CIK")
    result["assignments"][(date(2016, 1, 31), AAPL)] = late   # the next day in New York
    with pytest.raises(psycopg.errors.CheckViolation):
        sh.store(db, result)
    review = sh.Assignment(None, "LOCAL_REVIEW", None, None, "CORRECTION")
    result["assignments"][(date(2016, 1, 31), AAPL)] = review  # a correction needs a sector
    with pytest.raises(psycopg.errors.CheckViolation):
        sh.store(db, result)
    assert datetime(2016, 2, 1, 4, 59, tzinfo=UTC) < sh.cutoff(date(2016, 1, 31))
