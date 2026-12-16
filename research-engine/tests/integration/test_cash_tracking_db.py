"""P5 tracking on a migrated database: a publication, its saved ranking and the month after it."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest
from test_publication_runs import CLOSE, runs, sha  # noqa: F401  (runs is a fixture)
from test_scoring_inputs import calendar

from quant_research import cash_tracking as ct
from quant_research.publication import performance

pytestmark = pytest.mark.integration
ENTRY, EXIT, VINTAGE = date(2026, 10, 1), date(2026, 10, 30), date(2026, 10, 31)
IN_TIME = datetime(2026, 10, 1, 19, 59, tzinfo=UTC)


def package(runs, cik, retrieved, cash):  # noqa: F811
    """One SEC package: an annual report whose operating cash flow is the given number."""
    def report(value, start=None):
        fact = {"end": "2025-12-31", "val": value, "filed": "2026-08-01", "form": "10-K"}
        return {"units": {"USD": [fact | ({"start": start} if start else {})]}}
    gaap = {"Assets": report(100), "NetIncomeLoss": report(10, "2025-01-01"),
            "NetCashProvidedByUsedInOperatingActivities": report(cash, "2025-01-01"),
            "NetCashProvidedByUsedInInvestingActivities": report(0, "2025-01-01")}
    runs.db.execute("""
        INSERT INTO operations.source_artifacts(dataset_id,request_key,source_uri,retrieved_at,
            content_hash,media_type,parser_version,inline_content)
        VALUES(%s,%s,'test://sec',%s,%s,'application/json','fixture',CAST(%s AS jsonb))""",
                    (runs.dataset, f"sec:{cik}:{retrieved:%Y%m%d}", retrieved,
                     sha(f"{cik}{retrieved}"),
                     json.dumps({"companyFacts": {"facts": {"us-gaap": gaap}}})))


def bars(runs, day, closes):  # noqa: F811
    """Adjusted closes of one session, collected after the month."""
    observed = datetime(2026, 10, 31, 12, tzinfo=UTC)
    for instrument, close in closes.items():
        key = sha(f"{instrument}{day}")
        runs.db.execute("""
            INSERT INTO market_data.observations(observation_key,dataset_id,instrument_id,event_type,
                economic_time,adjustment_mode,payload,source_artifact_id,observed_at)
            VALUES(%s,%s,%s,'DAILY_PRICE',%s,'SPLIT_DIVIDEND','{}',%s,%s)""",
                        (key, runs.dataset, instrument, day, runs.artifact, observed))
        runs.db.execute("""
            INSERT INTO market_data.daily_bar_observations(session_date,observation_key,
                instrument_id,provider_id,dataset_id,exchange_mic,feed,adjustment_mode,
                adjustment_as_of,currency,bar_time,open,high,low,close,volume,trade_count,
                source_revision,source_artifact_id,available_at,observed_at)
            SELECT %s,%s,%s,provider_id,dataset_id,'XNYS','sip','SPLIT_DIVIDEND',%s,'USD',%s,%s,%s,
                %s,%s,1000,10,repeat('d',64),%s,%s,%s FROM operations.datasets WHERE dataset_id=%s""",
                        (day, key, instrument, VINTAGE, day, close, close, close, close,
                         runs.artifact, observed, observed, runs.dataset))


def test_a_month_is_saved_once_before_its_first_price_and_measured_after_it(
        runs, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(ct, "FIRST_MONTH", "2026-09")
    calendar(runs.db, date(2026, 9, 28), date(2026, 11, 3))
    names = [row["instrumentId"] for row in runs.rows]
    for i, row in enumerate(runs.rows):
        cik = f"{i + 1:010d}"
        runs.db.execute("UPDATE reference.issuers SET cik=%s WHERE issuer_id=%s",
                        (cik, row["issuerId"]))
        package(runs, cik, CLOSE - timedelta(days=30), cash=50)       # replaced by the next one
        package(runs, cik, CLOSE - timedelta(days=1), cash=10 + i)    # the last before the cutoff
        package(runs, cik, CLOSE + timedelta(days=1), cash=90 - i)    # not known at the cutoff

    def call(action, *args, **options):
        with psycopg.connect(runs.database) as connection:
            connection.read_only = True
            return action(connection, *args, **options)

    with pytest.raises(SystemExit, match="no month-end publication"):
        call(ct.save, "2026-09", tmp_path, IN_TIME)
    run_id = runs.publish()
    waiting = call(ct.report, tmp_path)
    assert [m["ranking"] for m in waiting["months"]] == ["NOT_SAVED"]

    saved = call(ct.save, "2026-09", tmp_path, IN_TIME)
    path = tmp_path / "2026-09" / f"cash-ranking-{str(run_id)[:8]}.json"
    content = path.read_bytes()
    assert (saved["state"], saved["file"], saved["scored"]) == ("SAVED", str(path), 11)
    stored = json.loads(content)
    # More cash from the same profit: both indicators give the companies the same order, and the
    # twelfth company has another profile.
    assert {c["instrument_id"]: c["score"] for c in stored["companies"]} == {
        name: pytest.approx((i + .5) / 11) for i, name in enumerate(names[:11])}
    assert stored["secPackages"]["newest"] == (CLOSE - timedelta(days=1)).isoformat()
    assert set(stored["companies"][0]) == {"instrument_id", "symbol", "cik", "sector", "score",
                                           "cash", "growth"}

    later = IN_TIME + timedelta(days=60)
    again = call(ct.save, "2026-09", tmp_path, later)
    assert again["state"] == "ALREADY_SAVED_AND_REBUILT_IDENTICALLY"
    assert again["savedAt"] == IN_TIME.isoformat() and path.read_bytes() == content
    with pytest.raises(SystemExit, match="Too late"):
        call(ct.save, "2026-09", tmp_path / "elsewhere", IN_TIME + timedelta(minutes=1))
    assert call(ct.report, tmp_path)["completeMonths"] == 0

    growth = {name: .01 * i for i, name in enumerate(names)}
    bars(runs, ENTRY, dict.fromkeys(names, 50))
    bars(runs, EXIT, {name: 50 * (1 + value) for name, value in growth.items()})
    published = call(performance.months)[0]
    assert (published["entry"], published["exit"], published["status"]) == (ENTRY, EXIT, "COMPLETE")
    result = call(ct.report, tmp_path)
    assert result["months"][0]["ranking"] == "SAVED" and result["completeMonths"] == 1
    ranks = dict(runs.db.execute("SELECT instrument_id::text, ordinal_rank FROM "
                                 "research.stock_scores WHERE eligible").fetchall())
    common = sorted((name for name in names[:11] if name in ranks), key=ranks.get)
    size = len(common)
    best = [name for i, name in enumerate(common) if 1 - (i + .5) / size >= .8]
    cash = [name for i, name in enumerate(names[:11]) if (i + .5) / 11 >= .8 and name in ranks]
    month = result["results"][0]
    assert month["companies"] == size >= 10
    assert month["publishedBest"] == pytest.approx(
        100 * sum(growth[name] for name in best) / len(best) - .1, abs=1e-4)
    assert month["cashBest"] == pytest.approx(
        100 * sum(growth[name] for name in cash) / len(cash) - .1, abs=1e-4)
    assert month["mean"] == pytest.approx(100 * sum(growth[n] for n in common) / size, abs=1e-4)
    assert result["soFar"]["overPublishedBest"] == pytest.approx(
        month["cashBest"] - month["publishedBest"], abs=2e-4)
    assert result["soFar"]["overMarket"] is None and result["checks"] == []

    # A file changed by hand is neither accepted nor replaced.
    path.write_bytes(content.replace(b'"2.0.0"', b'"2.0.1"'))
    with pytest.raises(SystemExit, match="differs in \\['version'\\]"):
        call(ct.save, "2026-09", tmp_path, later)
