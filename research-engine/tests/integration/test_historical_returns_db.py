"""Forward returns and exits on an imported price collection (QUANT_DB_TESTS=1).

Every price here is invented."""

from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

import pytest

from quant_research import historical_returns as hr

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_price_history_db import EX, run, setup  # noqa: E402

pytestmark = pytest.mark.integration

ACE_EXIT = date(2016, 1, 15)


def collection(db, tmp_path) -> str:
    inputs = setup(db, tmp_path)
    return str(run(db, inputs, "store", run(db, inputs, "check"))["collectionId"])


def line_of(db, prices: str, symbol: str, day: date) -> int:
    return db.execute("SELECT line_id FROM research.price_bars WHERE collection_id = %s "
                      "AND symbol = %s AND session_date = %s", (prices, symbol, day)).fetchone()[0]


def test_returns_include_the_dividends_of_their_interval_only(db, tmp_path):
    found = collection(db, tmp_path)
    may, june = date(2018, 5, 31), date(2018, 6, 29)
    with db.cursor() as cursor:
        prices = hr.load_prices(cursor, found, [may, june])
    aapl, returns = line_of(db, found, "AAPL", may), hr.Returns(prices, {})
    entry, leave = (hr.execution(prices.sessions, may, n) for n in (0, 1))
    assert entry < EX < leave
    total, exited = returns.between(aapl, entry, leave)
    raw = [db.execute("SELECT open::float8 FROM research.price_bars WHERE collection_id = %s AND "
                      "line_id = %s AND session_date = %s", (found, aapl, d)).fetchone()[0]
           for d in (entry, leave)]
    assert total == pytest.approx(raw[1] / raw[0] / 0.98 - 1) and not exited
    later, _ = returns.between(aapl, leave, hr.execution(prices.sessions, june, 1))
    assert later == pytest.approx(0)


def test_a_delisted_security_needs_a_review_then_keeps_its_last_close(db, tmp_path):
    found = collection(db, tmp_path)
    with db.cursor() as cursor:
        prices = hr.load_prices(cursor, found, [date(2016, 1, 29)])
        ace = line_of(db, found, "ACE", ACE_EXIT)
        assert prices.last[ace][0] == ACE_EXIT
        exits, problems = hr.load_exits(cursor, found, prices, {ace}, {})
        assert exits == {}
        assert problems == [{"problem": "EXIT_REVIEW_REQUIRED", "symbol": "ACE",
                             "lastSession": "2016-01-15"}]
        review = {"kind": "MERGER", "terms": {"cashPerShare": "25", "shares": [
            {"symbol": "AAPL", "perShare": "0.25"}]}}
        exits, problems = hr.load_exits(cursor, found, prices, {ace},
                                        {("ACE", ACE_EXIT): review})
    assert problems == []
    assert (exits[ace].source, exits[ace].terms_ratio) == ("REVIEW", 1.0)


def test_the_membership_evidence_names_both_reconstructions(db, tmp_path):
    collection(db, tmp_path)
    ids = [str(r[0]) for r in db.execute(
        "SELECT reconstruction_id FROM research.membership_reconstructions").fetchall()]
    with db.cursor() as cursor:
        sha, found = hr.membership_evidence(cursor, ids)
        assert set(found) == set(ids) and len(sha) == 64
        with pytest.raises(ValueError, match="not in the database"):
            hr.membership_evidence(cursor, [*ids, "00000000-0000-0000-0000-000000000000"])
