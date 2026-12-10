"""Applying identity reviews of new members to the reference data (QUANT_DB_TESTS=1)."""

from __future__ import annotations

from datetime import date

import psycopg
import pytest

from quant_research.publication import identity

pytestmark = pytest.mark.integration

MONTH_END = date(2026, 12, 31)


def one(db, sql, params=None):
    return db.execute(sql, params).fetchone()[0]


def instrument(db, cik: str, symbol: str, valid_from: date, symbol_from: date | None = None):
    issuer = one(db, "INSERT INTO reference.issuers (cik, legal_name) VALUES (%s, %s) "
                     "RETURNING issuer_id", (cik, symbol + " Inc."))
    instrument_id = one(db, """
        INSERT INTO reference.instruments (issuer_id, security_type, share_class, currency,
            primary_exchange_mic, valid_from)
        VALUES (%s, 'COMMON_STOCK', 'UNSPECIFIED', 'USD', 'XNYS', %s) RETURNING instrument_id""",
                        (issuer, valid_from))
    db.execute("""
        INSERT INTO reference.instrument_symbols (instrument_id, symbol, exchange_mic,
            effective_from, source, available_at, observed_at)
        VALUES (%s, %s, 'XNYS', %s, 'PUBLIC_DATED_SNAPSHOT_20270102', '2027-01-02T09:00:00Z',
            '2027-01-02T09:00:00Z')""", (instrument_id, symbol, symbol_from or valid_from))
    return instrument_id


def snapshot(db, *instruments) -> None:
    sid = one(db, """
        INSERT INTO reference.universe_snapshots (universe_id, effective_date, observed_at, source,
            source_checksum, import_mode, completeness_status, expected_member_count,
            imported_member_count)
        SELECT universe_id, %s, '2027-01-02T09:00:00Z', 'fixture', repeat('f', 64),
            'CURRENT_SNAPSHOT_FORWARD', 'COMPLETE', %s, %s
        FROM reference.universes WHERE code = 'SP500' RETURNING universe_snapshot_id""",
              (MONTH_END, len(instruments), len(instruments)))
    for instrument_id, symbol in instruments:
        db.execute("INSERT INTO reference.universe_memberships (universe_snapshot_id, "
                   "instrument_id, source_symbol, source_exchange_mic) VALUES (%s, %s, %s, "
                   "'XNYS')", (sid, instrument_id, symbol))


def review(cik: str, symbol: str, valid_from: str = "2025-08-01") -> dict:
    return {"symbol": symbol, "cik": cik, "exchangeMic": "XNYS", "securityType": "COMMON_STOCK",
            "shareClass": "UNSPECIFIED", "validFrom": valid_from,
            "listingSession": "2016-06-23", "flags": [], "reviewed": "2027-01-02"}


def test_reviews_extend_validity_and_symbol_history_once(db):
    old = instrument(db, "0000000001", "OLD", date(2025, 8, 1))
    new = instrument(db, "0001447669", "TWLO", MONTH_END)
    snapshot(db, (old, "OLD"), (new, "TWLO"))
    reviews = {"0001447669/TWLO": review("0001447669", "TWLO")}
    assert [m.symbol for m in identity.pending(db, MONTH_END, {})] == ["TWLO"]

    result = identity.apply(db, MONTH_END, reviews)

    assert result == {"applied": [{"symbol": "TWLO", "instrumentId": str(new),
                                   "validFrom": "2025-08-01",
                                   "symbols": [["TWLO", "XNYS", "2025-08-01", "2026-12-31"]]}],
                      "unchanged": []}
    assert one(db, "SELECT valid_from FROM reference.instruments WHERE instrument_id = %s",
               (new,)) == date(2025, 8, 1)
    history = db.execute("""
        SELECT symbol, effective_from, effective_to, source FROM reference.instrument_symbols
        WHERE instrument_id = %s ORDER BY effective_from""", (new,)).fetchall()
    assert history == [("TWLO", date(2025, 8, 1), MONTH_END, identity.SOURCE),
                       ("TWLO", MONTH_END, None, "PUBLIC_DATED_SNAPSHOT_20270102")]
    assert identity.pending(db, MONTH_END, reviews) == []
    assert identity.apply(db, MONTH_END, reviews) == {"applied": [], "unchanged": []}
    assert one(db, "SELECT count(*) FROM reference.instrument_symbols WHERE instrument_id = %s",
               (new,)) == 2
    assert one(db, "SELECT count(*) FROM reference.universe_memberships m "
                   "JOIN reference.universe_snapshots s USING (universe_snapshot_id) "
                   "WHERE m.instrument_id = %s AND s.effective_date < %s", (new, MONTH_END)) == 0


def test_a_ticker_change_keeps_the_earlier_symbol_in_the_history(db):
    new = instrument(db, "0001474432", "P", MONTH_END)
    snapshot(db, (new, "P"))
    prior = [{"symbol": "PSTG", "exchangeMic": "XNYS", "from": "2025-08-01", "to": "2026-04-17"}]
    reviews = {"0001474432/P": review("0001474432", "P") | {"priorSymbols": prior}}
    identity.apply(db, MONTH_END, reviews)
    history = db.execute("""
        SELECT symbol, effective_from, effective_to FROM reference.instrument_symbols
        WHERE instrument_id = %s ORDER BY effective_from""", (new,)).fetchall()
    assert history == [("PSTG", date(2025, 8, 1), date(2026, 4, 17)),
                       ("P", date(2026, 4, 17), MONTH_END), ("P", MONTH_END, None)]


def test_a_member_without_review_stops_and_nothing_is_written(db):
    first = instrument(db, "0001447669", "TWLO", MONTH_END)
    second = instrument(db, "0001660134", "OKTA", MONTH_END)
    snapshot(db, (first, "TWLO"), (second, "OKTA"))
    with pytest.raises(identity.IdentityReviewRequired, match="OKTA"):
        identity.apply(db, MONTH_END, {"0001447669/TWLO": review("0001447669", "TWLO")})
    assert one(db, "SELECT count(*) FROM reference.instruments WHERE valid_from = %s",
               (MONTH_END,)) == 2


def test_a_listing_on_the_month_end_is_reviewed_without_change(db):
    new = instrument(db, "0001447669", "TWLO", MONTH_END)
    snapshot(db, (new, "TWLO"))
    reviews = {"0001447669/TWLO": review("0001447669", "TWLO", MONTH_END.isoformat())
               | {"listingSession": MONTH_END.isoformat()}}
    assert identity.pending(db, MONTH_END, reviews) == []
    assert identity.apply(db, MONTH_END, reviews) == {"applied": [], "unchanged": ["TWLO"]}


def test_a_listing_used_by_another_instrument_is_refused(db):
    retired = instrument(db, "0000000002", "TWLO", date(2025, 8, 1))
    db.execute("UPDATE reference.instrument_symbols SET effective_to = '2026-06-01' "
               "WHERE instrument_id = %s", (retired,))
    new = instrument(db, "0001447669", "TWLO", MONTH_END)
    snapshot(db, (new, "TWLO"))
    with pytest.raises(ValueError, match="overlaps"):
        identity.apply(db, MONTH_END, {"0001447669/TWLO": review("0001447669", "TWLO")})
    assert one(db, "SELECT valid_from FROM reference.instruments WHERE instrument_id = %s",
               (new,)) == MONTH_END


def test_a_review_of_another_listing_is_refused(db):
    new = instrument(db, "0001447669", "TWLO", MONTH_END)
    snapshot(db, (new, "TWLO"))
    wrong = review("0001447669", "TWLO") | {"exchangeMic": "XNAS"}
    with pytest.raises(ValueError, match="does not match"):
        identity.apply(db, MONTH_END, {"0001447669/TWLO": wrong})


def test_apply_needs_its_own_transaction(database):
    with psycopg.connect(database) as connection, pytest.raises(ValueError, match="autocommit"):
        identity.apply(connection, MONTH_END, {})
