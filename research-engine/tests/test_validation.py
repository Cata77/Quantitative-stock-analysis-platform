from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from quant_research.model.flexible import manifest
from quant_research.model.manifest import checksum
from quant_research.validation import (
    calendar_partitions,
    chronological_partitions,
    evaluate,
    portfolio_series,
    targets,
    validate_panel,
    walk_forward_windows,
)


def panel():
    dates = pd.date_range("2010-01-31", periods=120, freq="ME", tz="UTC")
    rows = []
    for i, date in enumerate(dates):
        for stock in range(25):
            rows.append({"signal_at": date, "knowledge_at": date,
                         "execution_at": date + pd.Timedelta(days=1),
                         "next_session_open": date + pd.Timedelta(days=1),
                         "exit_at": date + pd.offsets.MonthEnd(1) + pd.Timedelta(days=1),
                         "forward_end": date + pd.offsets.MonthEnd(6) + pd.Timedelta(days=1),
                         "instrument_id": f"id-{stock:02}", "sector": str(stock % 3),
                         "profile": "GENERAL", "score": stock, "market_cap": 100 + stock,
                         "expected_count": 25, "total_return": stock / 1000 + (i % 3) / 1000,
                         "forward_6m": stock / 100,})
    return pd.DataFrame(rows)


def evidence():
    sha = (Path(__file__).parents[1] / "src/quant_research/model/manifest.sha256").read_text()
    return {"model_manifest_sha256": sha.strip(), "candidate": "primary",
            "synthetic": True, "universe_mode": "CURRENT_CONSTITUENTS_BACKTEST"}


def test_reports_all_costs_views_and_never_certifies_synthetic_history():
    result = evaluate(panel(), evidence())
    assert set(result["performance_by_cost_bps_per_side"]) == {"5", "10", "25", "50"}
    assert not result["production_ready"]
    assert not result["final_test_opened"]
    assert result["rank_ic_6m"]["observations"] < 24  # six-month boundary purging
    assert any("synthetic" in gate for gate in result["unmet_evidence_gates"])


@pytest.mark.parametrize("column", ["knowledge_at", "execution_at", "next_session_open"])
def test_rejects_future_knowledge_and_same_bar_or_wrong_session_execution(column):
    data = panel()
    data.loc[0, column] = data.loc[0, "signal_at"] + pd.Timedelta(days=10)
    with pytest.raises(ValueError):
        validate_panel(data)


def test_final_test_requires_explicit_opening_and_frozen_manifest():
    with pytest.raises(ValueError, match="sealed"):
        evaluate(panel(), evidence(), partition="final")
    with pytest.raises(ValueError, match="frozen model"):
        evaluate(panel(), {**evidence(), "model_manifest_sha256": "wrong"})


def test_splits_and_walk_forward_keep_training_before_embargo():
    data = panel()
    splits = chronological_partitions(data.signal_at.tolist())
    assert [len(splits[k]) for k in ("development", "validation", "final")] == [72, 24, 24]
    for window in walk_forward_windows(splits["development"] + splits["validation"]):
        assert pd.Timestamp(window["train_end"]) < (
            pd.Timestamp(window["test_start"]) - pd.DateOffset(months=6))


def test_costs_penalize_trades_and_missing_months_and_duplicates_are_rejected():
    data = panel()
    assert sum(portfolio_series(data, "top20", 50)) < sum(portfolio_series(data, "top20", 5))
    with pytest.raises(ValueError, match="duplicate"):
        validate_panel(pd.concat([data, data.iloc[:1]]))
    with pytest.raises(ValueError, match="contiguous"):
        validate_panel(data[data.signal_at != data.signal_at.unique()[1]])


def test_validation_does_not_inspect_sealed_final_outcomes():
    data = panel()
    splits = chronological_partitions(data.signal_at.tolist())
    data.loc[data.signal_at.isin(splits["final"]), "total_return"] = float("nan")
    assert not evaluate(data, evidence())["final_test_opened"]


@pytest.mark.parametrize("column", ["signal_at", "knowledge_at", "execution_at",
                                    "next_session_open", "exit_at", "forward_end"])
def test_rejects_naive_timestamps(column):
    data = panel()
    data[column] = data[column].dt.tz_localize(None)
    with pytest.raises(ValueError, match="timezone-aware"):
        validate_panel(data)


def test_evaluation_does_not_normalize_naive_signals_before_validation():
    data = panel()
    data["signal_at"] = data.signal_at.dt.tz_localize(None)
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate(data, evidence())


def test_rejects_impossible_forward_returns_and_nonfinite_expected_membership():
    data = panel()
    data.loc[0, "forward_6m"] = -1.01
    with pytest.raises(ValueError, match="total return"):
        validate_panel(data)
    data = panel()
    data["expected_count"] = float("inf")
    with pytest.raises(ValueError, match="expected universe"):
        validate_panel(data)


def history_gate(result):
    return [g for g in result["unmet_evidence_gates"] if "months" in g]


def membership_gate(result):
    return [g for g in result["unmet_evidence_gates"] if "point-in-time membership" in g]


def test_ten_years_of_monthly_signals_meet_the_history_gate():
    data = panel()
    assert history_gate(evaluate(data, evidence())) == []
    shorter = data[data.signal_at < data.signal_at.max()]
    assert history_gate(evaluate(shorter, evidence())) == [
        "at least 120 months (about 10 years) of complete history"]


def test_reconstructed_membership_needs_a_validation_report():
    assert membership_gate(evaluate(panel(), evidence()))
    reconstructed = {**evidence(), "universe_mode": "POINT_IN_TIME_RECONSTRUCTED_VALIDATED"}
    assert membership_gate(evaluate(panel(), reconstructed))
    assert membership_gate(evaluate(panel(), {**reconstructed,
                                              "membership_validation_sha256": "a" * 64})) == []
    licensed = {**evidence(), "universe_mode": "POINT_IN_TIME_LICENSED"}
    assert membership_gate(evaluate(panel(), licensed)) == []


def test_missing_capitalization_leaves_only_the_cap_weighted_view():
    data = panel()
    data.loc[data.instrument_id == "id-00", "market_cap"] = None
    result = evaluate(data, evidence())
    assert result["market_cap_coverage"] == pytest.approx(24 / 25)
    month = data[data.signal_at == data.signal_at.iloc[0]]
    assert "id-00" not in targets(month, "cap_weight")
    assert sum(targets(month, "cap_weight").values()) == pytest.approx(1)
    assert "id-00" in targets(month, "equal_weight")
    data.loc[1, "market_cap"] = 0
    with pytest.raises(ValueError, match="market value"):
        validate_panel(data)


def test_a_flexible_model_is_identified_by_version_and_sec_mapping():
    model = manifest("1.7.0")
    flexible = {**evidence(), "model_version": "1.7.0", "model_manifest_sha256": checksum(model),
                "sec_mapping": model["bank_policy"]["sec_mapping"]}
    result = evaluate(panel(), flexible)
    assert result["model_manifest_sha256"] == checksum(model)
    assert not any("an experiment" in gate for gate in result["unmet_evidence_gates"])
    result = evaluate(panel(), {**flexible, "sec_mapping": "sec-us-gaap-v4"})
    assert any("an experiment" in gate for gate in result["unmet_evidence_gates"])
    with pytest.raises(ValueError, match="frozen model"):
        evaluate(panel(), {**evidence(), "model_version": "1.7.0"})


def calendar_panel():
    """Month-ends 2017-01 to 2026-12 whose signal is on the first day of the next month."""
    data = panel()
    score = {old: new for old, new in zip(
        sorted(data.signal_at.unique()),
        pd.date_range("2017-01-31", periods=120, freq="ME", tz="UTC"), strict=True)}
    end = data.signal_at.map(score)
    data["score_date"] = end.dt.strftime("%Y-%m-%d")
    start = end + pd.Timedelta(days=1)
    data["signal_at"] = data["knowledge_at"] = start
    data["execution_at"] = data["next_session_open"] = start + pd.Timedelta(minutes=30)
    for column, months in (("exit_at", 1), ("forward_end", 6)):
        data[column] = start + pd.DateOffset(months=months) + pd.Timedelta(minutes=30)
    return data


def calendar_evidence():
    return {**evidence(), "partition_policy": "P4_CALENDAR_V1"}


def test_calendar_partitions_follow_the_score_date_not_the_signal():
    data = calendar_panel()
    splits = calendar_partitions(data, "P4_CALENDAR_V1")
    assert {k: len(v) for k, v in splits.items()} == {
        "development": 72, "validation": 24, "final": 24}
    # The signal of December 2022 is in January 2023, and stays in development.
    assert pd.Timestamp(splits["development"][-1]).year == 2023
    with pytest.raises(ValueError, match="unknown partition policy"):
        calendar_partitions(data, "OTHER")
    with pytest.raises(ValueError, match="need the score date"):
        calendar_partitions(data.drop(columns="score_date"), "P4_CALENDAR_V1")
    data.loc[0, "score_date"] = "2017-02-28"
    with pytest.raises(ValueError, match="exactly one score date"):
        calendar_partitions(data, "P4_CALENDAR_V1")


def test_calendar_partitions_do_not_move_with_the_length_of_the_panel():
    data = calendar_panel()
    short = data[data.score_date <= "2022-12-31"]
    result = evaluate(short, calendar_evidence(), "development")
    assert result["partition_score_dates"] == ["2017-01-31", "2022-12-31"]
    whole = evaluate(data, calendar_evidence(), "development")
    assert result["rank_ic_6m"] == whole["rank_ic_6m"]
    assert result["performance_by_cost_bps_per_side"] == whole["performance_by_cost_bps_per_side"]
    with pytest.raises(ValueError, match="no months of the validation partition"):
        evaluate(short, calendar_evidence(), "validation")
    with pytest.raises(ValueError, match="sealed"):
        evaluate(data, calendar_evidence(), "final")
    early = data.assign(score_date=data.score_date.str.replace("2017-", "2016-"))
    with pytest.raises(ValueError, match="outside the declared partitions"):
        evaluate(early, calendar_evidence(), "development")


def test_development_reports_the_seen_and_the_new_years_apart():
    result = evaluate(calendar_panel(), calendar_evidence(), "development")
    parts = result["subperiods"]
    assert list(parts) == ["evaluated_before_2017_2019", "new_2020_2022"]
    for part in parts.values():
        # 36 months; the last five outcomes cross the end of the subperiod and are purged.
        assert part["performance_by_cost_bps_per_side"]["10"]["top_minus_bottom"][
            "observations"] == 36
        assert part["rank_ic_6m"]["observations"] == 31
    assert result["rank_ic_6m"]["observations"] == 67
    assert evaluate(calendar_panel(), calendar_evidence())["subperiods"] == {}
    assert "subperiods" not in evaluate(panel(), evidence())


def scored(quality, seed):
    """A calendar panel with noisy outcomes; a higher quality gives a better ranking."""
    data = calendar_panel()
    random = np.random.default_rng(1)
    data["forward_6m"] = random.normal(0, .1, len(data))
    noise = np.random.default_rng(seed).normal(0, .1, len(data))
    data["score"] = quality * data.forward_6m + noise
    return data


def flexible_evidence(version):
    return {**calendar_evidence(), "model_version": version,
            "model_manifest_sha256": checksum(manifest(version))}


def test_the_paired_difference_compares_two_models_month_by_month():
    better, worse = scored(1, 2), scored(0, 2)
    new, old = flexible_evidence("1.11.0"), flexible_evidence("1.10.0")
    result = evaluate(better, new, "development", baseline=worse, baseline_evidence=old)
    paired = result["paired_rank_ic_6m"]
    alone = evaluate(worse, old, "development")
    assert paired["baseline_model"] == "1.10.0" and paired["supported"] is True
    assert paired["observations"] == 67 and paired["t"] > 2
    assert paired["mean"] == pytest.approx(
        result["rank_ic_6m"]["mean"] - alone["rank_ic_6m"]["mean"])
    for name, part in result["subperiods"].items():
        assert part["paired_rank_ic_6m"]["observations"] == 31
        assert part["paired_rank_ic_6m"]["mean"] == pytest.approx(
            part["rank_ic_6m"]["mean"] - alone["subperiods"][name]["rank_ic_6m"]["mean"])
    # The gates of the model itself do not depend on the baseline.
    without = evaluate(better, new, "development")
    assert without["computed_checks"] == result["computed_checks"]
    assert "paired_rank_ic_6m" not in without
    reverse = evaluate(worse, new, "development", baseline=better, baseline_evidence=old)
    assert reverse["paired_rank_ic_6m"]["supported"] is False


def test_the_paired_difference_must_be_positive_in_both_subperiods():
    base, mixed = scored(0, 2), scored(3, 2)
    late = mixed.score_date >= "2020"
    mixed.loc[late, "score"] = base.score[late] - .3 * mixed.forward_6m[late]
    result = evaluate(mixed, flexible_evidence("1.11.0"), "development", baseline=base,
                      baseline_evidence=flexible_evidence("1.10.0"))
    paired = result["paired_rank_ic_6m"]
    assert paired["mean"] > 0 and paired["supported"] is False
    assert result["subperiods"]["new_2020_2022"]["paired_rank_ic_6m"]["mean"] < 0


def test_the_baseline_must_be_another_frozen_model_on_the_same_returns():
    data, new, old = scored(1, 2), flexible_evidence("1.11.0"), flexible_evidence("1.10.0")

    def run(baseline=data, baseline_evidence=old, evidence=new):
        return evaluate(data, evidence, "development", baseline=baseline,
                        baseline_evidence=baseline_evidence)

    with pytest.raises(ValueError, match="another model"):
        run(baseline_evidence=new)
    with pytest.raises(ValueError, match="frozen model manifest"):
        run(baseline_evidence={**old, "model_manifest_sha256": "wrong"})
    with pytest.raises(ValueError, match="fixed by date"):
        run(evidence={k: v for k, v in new.items() if k != "partition_policy"})
    changed = data.copy()
    changed.loc[changed.index[0], "forward_6m"] += .01
    with pytest.raises(ValueError, match="other securities, dates or returns"):
        run(baseline=changed)
    with pytest.raises(ValueError, match="other securities, dates or returns"):
        run(baseline=data[data.instrument_id != "id-00"].assign(expected_count=24))
