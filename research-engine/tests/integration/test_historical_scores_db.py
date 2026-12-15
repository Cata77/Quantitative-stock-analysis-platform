"""The historical input query on an imported price collection (QUANT_DB_TESTS=1)."""

from __future__ import annotations

import sys
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from quant_research import historical_scores as hs
from quant_research.publication.inputs import PRE_OPEN

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_price_history_db import EX, run, setup  # noqa: E402

pytestmark = pytest.mark.integration


def imported(db, tmp_path) -> hs.Collections:
    """The test membership and price collection; no SEC, header or sector collection."""
    inputs = setup(db, tmp_path)
    prices = run(db, inputs, "store", run(db, inputs, "check"))["collectionId"]
    sp500, nasdaq100 = (str(db.execute("""
        SELECT r.reconstruction_id FROM research.membership_reconstructions r
        JOIN reference.universes u USING (universe_id) WHERE u.code = %s""",
                                         (code,)).fetchone()[0]) for code in ("SP500", "NASDAQ100"))
    (profiles,) = db.execute("SELECT profile_mapping_version_id::text FROM "
                             "reference.profile_mapping_versions WHERE version = "
                             "'sec-sic-profiles-v2'").fetchone()
    missing = str(uuid.uuid4())
    return hs.Collections(missing, sp500, nasdaq100, str(prices), missing, missing,
                          "sec-us-gaap-v3", "sec-companyfacts-v2", profiles)


def timing(db, found, day: date, knowledge: datetime | None = None) -> hs.Timing:
    close, = db.execute("SELECT closes_at FROM research.price_sessions WHERE collection_id = %s "
                        "AND session_date = %s", (found.prices, day)).fetchone()
    following, opens = db.execute("""
        SELECT session_date, opens_at FROM research.price_sessions
        WHERE collection_id = %s AND session_date > %s ORDER BY 1 LIMIT 1""",
                                  (found.prices, day)).fetchone()
    return hs.Timing(day, close.astimezone(UTC),
                     knowledge or (opens - timedelta(minutes=30)).astimezone(UTC),
                     following, PRE_OPEN)


def cross_section(db, found, when: hs.Timing) -> dict:
    with db.cursor() as cursor:
        membership = hs.load_membership(cursor, found)
    rows, problems = hs.members(membership, when.score_date, when.basis, found.prices,
                                {"0001308161": ["FOXA"]})
    assert problems == []
    with db.transaction():
        section = hs.section(db, found, when, rows, when.score_date, date(2013, 6, 1), "0" * 64)
    return {i["symbol"]: i for i in section["inputs"]}


def test_prices_are_adjusted_as_of_the_next_session_and_known_after_the_close(db, tmp_path):
    found = imported(db, tmp_path)
    # Friday 2018-06-01: the dividend goes ex on Monday 2018-06-04, the adjustment basis.
    when = timing(db, found, date(2018, 6, 1))
    assert when.basis == EX
    inputs = cross_section(db, found, when)
    assert sorted(inputs) == ["AAPL", "FOXA"]
    aapl = inputs["AAPL"]
    assert (aapl["inSp500"], aapl["inNasdaq100"], aapl["primaryClass"]) == (True, True, True)
    assert float(aapl["rawClose"]) == pytest.approx(100.0)
    assert float(aapl["adjustedClose"]) == pytest.approx(98.0)     # the dividend of the basis
    assert float(aapl["momentumOld"]) == pytest.approx(98.0)
    assert (aapl["historyCount"], aapl["liquidityCount"]) == (252, 20)
    assert len(aapl["priceLineage"]) == 23                        # 20 raw + 3 adjusted bars
    # No SEC filing, header or sector (and a thin test volume): the reasons production gives.
    assert {r["code"] for r in aapl["reasons"]} == {
        "MISSING_SECTOR", "MODEL_NOT_SUPPORTED", "MISSING_INSTRUMENT_SHARES",
        "STALE_OR_MISSING_FILING", "MISSING_REQUIRED_METRIC", "ILLIQUID"}
    assert aapl["profile"] == "UNKNOWN" and aapl["facts"] == []
    # A day earlier the dividend is not yet known: the adjusted close is the raw one.
    earlier = cross_section(db, found, timing(db, found, date(2018, 5, 31)))
    assert float(earlier["AAPL"]["adjustedClose"]) == pytest.approx(100.0)
    # Ten minutes after the close the score-date bar is not yet available (close + 16 minutes).
    early = cross_section(db, found, timing(db, found, date(2018, 6, 1),
                                            when.market_cutoff + timedelta(minutes=10)))
    assert early["AAPL"]["rawClose"] is None
    assert "MISSING_SCORE_DATE_PRICE" in {r["code"] for r in early["AAPL"]["reasons"]}


def test_the_section_is_prepared_and_scored_by_the_model(db, tmp_path):
    found = imported(db, tmp_path)
    inputs = cross_section(db, found, timing(db, found, date(2018, 6, 1)))
    section = {"request": hs.request_json(found, timing(db, found, date(2018, 6, 1)),
                                          date(2018, 5, 31), date(2013, 6, 1), "0" * 64),
               "inputs": list(inputs.values())}
    document, prepared, report = hs.score(section)
    assert prepared["preprocessing_version"] == "canonical-preparation-v6"
    assert {r["instrument_id"] for r in report["rows"]} == {
        i["instrumentId"] for i in inputs.values()}
    assert len(hs.canonical_json.sha256(document)) == 64
