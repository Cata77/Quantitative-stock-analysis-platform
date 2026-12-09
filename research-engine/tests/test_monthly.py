"""Monthly publication command: window, collector overrides and outcome rules (no database)."""

from datetime import UTC, date, datetime

import pytest

from quant_research.publication import monthly


def test_month_bounds_cover_the_calendar_month():
    assert monthly.month_bounds("2026-12") == (date(2026, 12, 1), date(2026, 12, 31))
    assert monthly.month_bounds("2027-02") == (date(2027, 2, 1), date(2027, 2, 28))


def test_window_status_follows_close_delay_and_next_close():
    w = monthly.Window(date(2026, 12, 31), datetime(2026, 12, 31, 21, 16, tzinfo=UTC),
                       datetime(2027, 1, 4, 21, 0, tzinfo=UTC), date(2027, 1, 4))
    assert w.status(datetime(2026, 12, 31, 21, 15, tzinfo=UTC)) == "TOO_EARLY"
    assert w.status(datetime(2027, 1, 2, 9, 0, tzinfo=UTC)) == "OPEN"
    assert w.status(datetime(2027, 1, 4, 21, 0, tzinfo=UTC)) == "MISSED"


def test_collector_overrides_are_explicit_and_secret_free():
    sec = monthly.collector_env("sec", sec_mapping="sec-us-gaap-v3")
    assert sec["INGESTION_MODE"] == "sync-and-exit"
    assert sec["SEC_FUNDAMENTALS_ENABLED"] == "true"
    assert sec["MARKET_DATA_LATEST_BARS_ENABLED"] == "false"
    adjusted = monthly.collector_env("adjusted", start=date(2025, 12, 1), end=date(2026, 12, 31),
                                     universe=date(2026, 12, 31), sec_mapping="sec-us-gaap-v3")
    assert adjusted["DAILY_PRICE_RAW_ENABLED"] == "false"
    assert adjusted["INGESTION_PRICE_HISTORY_UNIVERSE_DATE"] == "2026-12-31"
    raw = monthly.collector_env("raw", start=date(2026, 11, 25), end=date(2026, 12, 31),
                                universe=date(2026, 12, 31), sec_mapping="sec-us-gaap-v3")
    assert raw["INGESTION_PRICE_HISTORY_UNIVERSE_DATE"] == "2026-12-31"
    for env in (sec, adjusted, raw):
        # The .env backfill window and filings must never leak into a step.
        assert {"INGESTION_START_DATE", "INGESTION_END_DATE", "FFIEC_BULK_FILE"} <= env.keys()
        assert env["DAILY_PRICE_CORPORATE_ACTIONS_ENABLED"] == "false"
        assert not any("PASSWORD" in k or "SECRET" in k or "KEY" in k for k in env)
    command = monthly.compose_command(raw)
    assert command[-1] == "market-data-producer" and "--no-deps" in command
    with pytest.raises(ValueError):
        monthly.collector_env("publish")


def test_only_confirmed_missing_sessions_may_fail():
    assert monthly.classify([("COMPLETE", "", 514), ("FAILED", "MISSING_SESSION", 4)])["ok"]
    failed = monthly.classify([("COMPLETE", "", 517), ("FAILED", "HTTP_500", 1)])
    assert not failed["ok"] and failed["problems"] == ["1 item(s) FAILED HTTP_500"]
    assert not monthly.classify([("COMPLETE", "", 500), ("PLANNED", "", 18)])["ok"]
    assert monthly.classify([])["problems"] == ["no runs were touched"]


def test_step_jobs_identify_the_runs_of_each_step():
    today, universe = date(2027, 1, 2), date(2026, 12, 31)
    assert monthly.step_job("adjusted", today, universe, "v3") == {
        "adjustment": "SPLIT_DIVIDEND", "adjustmentAsOf": "2027-01-02", "symbolAsOf": "2026-12-31"}
    assert monthly.step_job("raw", today, universe, "v3") == {"adjustment": "RAW",
                                                              "symbolAsOf": "2026-12-31"}
    assert monthly.step_job("sec", today, universe, "v3") == {"retrievalDate": "2027-01-02",
                                                              "mappingVersion": "v3"}


def test_default_model_is_the_latest_supported():
    assert monthly.default_model() == max(monthly.SUPPORTED,
                                          key=lambda v: tuple(map(int, v.split("."))))


def test_universe_is_the_first_step():
    assert monthly.STEPS[0] == "universe"
    assert monthly.STEPS.index("universe") < monthly.STEPS.index("sec")


def test_snapshot_import_overrides_only_import_and_carry_no_secrets():
    env = monthly.import_env("SP500", "sp500-2026-12-31.csv", date(2026, 12, 31),
                             "2027-01-02T09:00:00Z", "PUBLIC_DATED_SNAPSHOT_20270102",
                             "https://example.test/constituents.csv", 503,
                             "local-sectors-2026-09-26")
    assert env["MARKET_DATA_ENABLED"] == "false"
    assert env["SEC_FUNDAMENTALS_ENABLED"] == "false"
    assert env["REFERENCE_DATA_IMPORT_ENABLED"] == "true"
    assert env["REFERENCE_DATA_IMPORT_FILE"] == "/reference-data/sp500-2026-12-31.csv"
    assert env["REFERENCE_DATA_IMPORT_EFFECTIVE_DATE"] == "2026-12-31"
    assert env["REFERENCE_DATA_IMPORT_OBSERVED_AT"] == env["REFERENCE_DATA_IMPORT_AVAILABLE_AT"]
    assert env["REFERENCE_DATA_IMPORT_EXPECTED_MEMBER_COUNT"] == "503"
    assert env["REFERENCE_DATA_CLASSIFICATION_SOURCE"] == "PUBLIC_SECTOR_LOCAL_REVIEW"
    assert not any(word in key for key in env for word in ("KEY", "SECRET", "PASSWORD", "AGENT"))


def test_an_import_is_confirmed_only_for_the_retrieved_snapshot():
    retrieved = {"generated_at": "2027-01-02T09:00:00Z",
                 "outputs": {"sp500": {"members": 503}, "nasdaq100": {"members": 101}}}
    same = {"observedAt": "2027-01-02T09:00:00+00:00"}
    assert monthly.unconfirmed_imports(
        {"SP500": {**same, "members": 503}, "NASDAQ100": {**same, "members": 101}},
        retrieved) == []
    assert monthly.unconfirmed_imports(
        {"SP500": {"observedAt": "2026-09-26T11:13:10+00:00", "members": 503}}, retrieved
    ) == ["SP500", "NASDAQ100"]
