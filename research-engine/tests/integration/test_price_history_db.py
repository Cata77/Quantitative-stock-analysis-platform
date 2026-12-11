"""Historical prices: check and import into the V037 research tables (QUANT_DB_TESTS=1).

Every price here is invented."""

from __future__ import annotations

import gzip
import json
import sys
from datetime import date
from pathlib import Path

import psycopg
import pytest

from quant_research import membership_import as mi
from quant_research import price_history as ph

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_membership_import import files, load  # noqa: E402
from test_price_history import ENV, MarketOpener, sessions  # noqa: E402

pytestmark = pytest.mark.integration

START, THROUGH = date(2016, 1, 1), date(2019, 12, 31)
EX = date(2018, 6, 4)


def market() -> MarketOpener:
    days = sessions(date(2016, 1, 4), THROUGH)
    aapl = {d: 100.0 for d in days}
    closes = {"AAPL": aapl,
              "ACE": {d: 50.0 for d in days if d <= date(2016, 1, 15)},
              # 21st Century Fox until 2019-03-18, then Fox Corporation under the same ticker.
              "FOXA": {d: (30.0 if d < date(2019, 3, 19) else 40.0) for d in days},
              "TFCFA": {date(2019, 3, 19): 30.0}}
    adjusted = {"AAPL": {d: c * (0.98 if d < EX else 1) for d, c in aapl.items()}}
    dividend = ("cash_dividends", {"id": "div-1", "symbol": "AAPL", "rate": 2.0,
                                   "ex_date": EX.isoformat(), "process_date": "2018-06-14"})
    return MarketOpener(closes, adjusted, [dividend], date(2016, 1, 4), THROUGH)


def setup(db, tmp_path) -> dict:
    """The imported test membership, its symbol changes and a downloaded collection."""
    renames = tmp_path / "renames.json"
    renames.write_text(json.dumps({"renames": [
        {"effective": "2019-03-19", "old": "FOXA", "new": "TFCFA"}]}), encoding="utf-8")
    paths = files(tmp_path / "membership")
    mi.store(db, load(paths, [renames]))
    reviews = tmp_path / "price-reviews.json"
    reviews.write_text("{}", encoding="utf-8")
    directory = tmp_path / "bundles"
    with db.cursor() as cursor:
        periods = ph.membership_periods(cursor)
    plans = ph.plan(periods, ph.Renames(ph.all_renames(renames, ph.load_price_reviews(reviews),
                                                       paths["reviews"])), {}, START, THROUGH)
    client = ph.Alpaca(ENV, market(), sleep=lambda seconds: None)
    ph.fetch(client, ph.plan_symbols(plans), directory, START, THROUGH, ph.Reviews(
        [], {}, {}, {}, {}))
    return {"directory": directory, "renames": renames, "reviews": reviews,
            "membership": paths["reviews"]}


def run(db, inputs, command, result=None):
    if command == "check":
        return ph.check(db, inputs["directory"], inputs["renames"], inputs["reviews"],
                        membership_reviews=inputs["membership"])
    return ph.store(db, inputs["directory"], inputs["renames"], result, inputs["reviews"],
                    membership_reviews=inputs["membership"])


def test_a_collection_is_checked_imported_once_and_adjusts_point_in_time(db, tmp_path):
    inputs = setup(db, tmp_path)
    result = run(db, inputs, "check")
    assert result["problems"] == []
    assert result["counts"]["lines"] == 4 and result["counts"]["linePeriods"] == 5
    assert result["treatments"] == {"cash_dividends:APPLIED": 1}
    assert result["providerComparison"]["differences"] == 0
    first = run(db, inputs, "store", result)
    assert first["imported"] and first["lines"] == 4
    assert run(db, inputs, "store", result) == {"collectionId": first["collectionId"],
                                                "imported": False}
    lines = db.execute("""
        SELECT l.line_id, l.ciks, l.segments, l.first_session, l.last_session,
            array_agg(p.source_symbol || ':' || p.serves_from ORDER BY p.serves_from)
        FROM research.price_lines l JOIN research.price_line_periods p USING (collection_id, line_id)
        GROUP BY 1, 2, 3, 4, 5 ORDER BY 1""").fetchall()
    assert [(row[1], [s["symbol"] for s in row[2]], row[5]) for row in lines] == [
        (["0000320193"], ["AAPL"], ["AAPL:2016-01-01", "AAPL:2016-01-01"]),
        (["0000896159"], ["ACE"], ["ACE:2016-01-01"]),
        (["0001308161"], ["FOXA", "TFCFA"], ["FOXA:2016-02-01"]),
        (["0001754301"], ["FOXA"], ["FOXA:2019-03-19"])]
    assert lines[3][3] == date(2019, 3, 19)            # Fox Corporation starts that day
    assert db.execute("""
        SELECT count(*) FROM research.price_bars b
        JOIN research.price_sessions s USING (collection_id, session_date)
        WHERE b.available_at <> s.closes_at + interval '16 minutes'""").fetchone()[0] == 0

    def adjusted(day, as_of):
        """The close of ``day`` adjusted as of ``as_of``: close * factor(day) / factor(as_of)."""
        return float(db.execute("""
            SELECT b.close * b.adjustment_factor / d.adjustment_factor FROM research.price_bars b
            JOIN research.price_bars d USING (collection_id, line_id)
            WHERE b.line_id = 1 AND b.session_date = %s AND d.session_date = %s""",
                                (day, as_of)).fetchone()[0])

    assert adjusted(date(2018, 6, 1), date(2018, 6, 1)) == pytest.approx(100.0)
    assert adjusted(date(2018, 6, 1), EX) == pytest.approx(98.0)   # the dividend counts from EX
    action = db.execute("SELECT treatment, price_factor, detail->>'previousSession' "
                        "FROM research.price_actions").fetchone()
    assert action[0] == "APPLIED" and float(action[1]) == pytest.approx(0.98)
    assert action[2] == "2018-06-01"


def test_a_collection_is_immutable_and_cannot_grow(db, tmp_path):
    inputs = setup(db, tmp_path)
    collection = run(db, inputs, "store", run(db, inputs, "check"))["collectionId"]
    for sql in ("UPDATE research.price_bars SET close = close",
                "DELETE FROM research.price_lines",
                "UPDATE research.price_collections SET validation = validation",
                "TRUNCATE research.price_actions"):
        with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
            db.execute(sql)
    with pytest.raises(psycopg.errors.RaiseException, match="one transaction"):
        db.execute("""
            INSERT INTO research.price_bars SELECT collection_id, line_id, '2019-12-31', symbol,
                open, high, low, close, volume, vwap, trade_count, adjustment_factor,
                available_at FROM research.price_bars WHERE collection_id = %s AND line_id = 2
            LIMIT 1""", (collection,))
    with pytest.raises(psycopg.errors.RaiseException, match="expected"), db.transaction():
        db.execute("""
            INSERT INTO research.price_collections (method, reconstruction_ids, history_from,
                history_through, retrieved_from, retrieved_to, feed, manifest, evidence_sha256,
                validation, session_count, line_count, period_count, bar_count, action_count)
            SELECT method, reconstruction_ids, history_from, history_through, retrieved_from,
                retrieved_to, feed, manifest, repeat('d', 64), validation, 1, 1, 1, 0, 0
            FROM research.price_collections WHERE collection_id = %s""", (collection,))


def test_a_bar_is_available_only_sixteen_minutes_after_its_close(db, tmp_path):
    inputs = setup(db, tmp_path)
    collection = run(db, inputs, "store", run(db, inputs, "check"))["collectionId"]
    with pytest.raises(psycopg.errors.RaiseException, match="16 minutes"), db.transaction():
        db.execute("""
            INSERT INTO research.price_collections (method, reconstruction_ids, history_from,
                history_through, retrieved_from, retrieved_to, feed, manifest, evidence_sha256,
                validation, session_count, line_count, period_count, bar_count, action_count)
            SELECT method, reconstruction_ids, history_from, history_through, retrieved_from,
                retrieved_to, feed, manifest, repeat('e', 64), validation, 1, 1, 1, 1, 0
            FROM research.price_collections WHERE collection_id = %s""", (collection,))
        db.execute("""
            INSERT INTO research.price_sessions SELECT c.collection_id, s.session_date,
                s.opens_at, s.closes_at FROM research.price_sessions s, research.price_collections c
            WHERE s.collection_id = %s AND c.evidence_sha256 = repeat('e', 64)
              AND s.session_date = '2016-01-04'""", (collection,))
        db.execute("""
            INSERT INTO research.price_lines SELECT c.collection_id, 1, ciks, segments,
                first_session, last_session, 1, reviewed_flags, notes
            FROM research.price_lines l, research.price_collections c
            WHERE l.collection_id = %s AND l.line_id = 1
              AND c.evidence_sha256 = repeat('e', 64)""", (collection,))
        db.execute("""
            INSERT INTO research.price_bars SELECT c.collection_id, 1, b.session_date, b.symbol,
                b.open, b.high, b.low, b.close, b.volume, b.vwap, b.trade_count,
                b.adjustment_factor, b.available_at - interval '1 minute'
            FROM research.price_bars b, research.price_collections c
            WHERE b.collection_id = %s AND b.line_id = 1 AND b.session_date = '2016-01-04'
              AND c.evidence_sha256 = repeat('e', 64)""", (collection,))


def test_check_stops_on_altered_bundles_and_foreign_symbol_changes(db, tmp_path):
    inputs = setup(db, tmp_path)
    path = inputs["directory"] / "bars-AAPL.json.gz"
    original = path.read_bytes()
    with gzip.open(path, "wt", encoding="utf-8") as handle:
        json.dump({"altered": True}, handle)
    assert run(db, inputs, "check")["problems"] == ["CHECKSUM_MISMATCH: bars-AAPL.json.gz"]
    path.write_bytes(original)
    inputs["renames"].write_text(json.dumps({"renames": []}), encoding="utf-8")
    problems = run(db, inputs, "check")["problems"]
    assert [p.split(":")[0] for p in problems] == ["RENAMES_NOT_IN_RECONSTRUCTION"]
