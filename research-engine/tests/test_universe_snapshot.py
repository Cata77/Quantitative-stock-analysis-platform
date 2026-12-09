"""Universe snapshot preparation: sector assignment, membership changes and count ranges.

The script lives in infrastructure/reference-data (it is run, not imported by the package).
"""

import importlib.util
from datetime import date
from pathlib import Path

import pytest

SCRIPT = (Path(__file__).resolve().parents[2] / "infrastructure" / "reference-data"
          / "prepare-current-snapshots.py")
spec = importlib.util.spec_from_file_location("prepare_current_snapshots", SCRIPT)
snapshots = importlib.util.module_from_spec(spec)
spec.loader.exec_module(snapshots)


def row(symbol, cik, classification=""):
    return {"symbol": symbol, "cik": cik, "legal_name": f"{symbol} Inc.",
            "source_classification": classification, "mapped_sector": ""}


def test_sp500_sector_is_used_for_members_of_both_indices_and_reviews_for_nasdaq_only():
    sp500 = [row("AAPL", "0000320193", "Information Technology")]
    nasdaq = [row("AAPL", "0000320193", "Technology"), row("ASML", "0000937966", "Technology")]
    reviews = {"0000937966": {"symbol": "ASML", "sector": "Information Technology"}}
    applied = snapshots.assign_sectors(sp500, nasdaq, reviews, {})
    assert sp500[0]["mapped_sector"] == "Information Technology"
    assert nasdaq[0]["source_classification"] == "Information Technology"
    assert nasdaq[1]["source_classification"] == "LOCAL_REVIEW:Information Technology"
    assert nasdaq[1]["mapped_sector"] == "Information Technology"
    assert applied == {"ASML": "Information Technology"}


def test_a_nasdaq_only_member_without_review_stops_the_snapshot():
    nasdaq = [row("ANT", "0001234567", "Technology")]
    with pytest.raises(ValueError, match="SECTOR_REVIEW_REQUIRED.*ANT"):
        snapshots.assign_sectors([], nasdaq, {}, {"ANT": "Technology"})


def test_sector_names_must_be_gics_names():
    with pytest.raises(ValueError, match="not a GICS sector"):
        snapshots.assign_sectors([row("X", "0000000001", "Tech")], [], {}, {})


def test_membership_changes_against_the_previous_snapshot(tmp_path):
    previous = tmp_path / "sp500-2026-09-26.csv"
    previous.write_text("symbol,cik\nAES,1\nAAPL,2\n", encoding="utf-8")
    (tmp_path / "sp500-2026-12-31.csv").write_text("symbol\nAAPL\n", encoding="utf-8")
    found = snapshots.previous_snapshot(tmp_path, "sp500", date(2026, 12, 31))
    assert found == previous
    changes = snapshots.membership_changes(found, [{"symbol": "AAPL"}, {"symbol": "TWLO"}])
    assert changes == {"previous": "sp500-2026-09-26.csv", "added": ["TWLO"], "removed": ["AES"]}


def test_member_counts_accept_a_number_or_a_range():
    assert snapshots.count_range("503") == (503, 503)
    assert snapshots.count_range("500-506") == (500, 506)
    with pytest.raises(ValueError, match="expected 500-506"):
        snapshots.validate("SP500", [], (500, 506))
