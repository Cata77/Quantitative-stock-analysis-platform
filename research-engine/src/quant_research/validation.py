"""Monthly next-open research diagnostics. Never promotes a model to production."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import statsmodels.api as sm
from scipy.stats import spearmanr

from .model.flexible import manifest
from .model.manifest import checksum

COSTS = (5, 10, 25, 50)
# Project gate, not a statistical guarantee (user decision 2026-12-10): about 10 years, since the
# price source with delisted companies (Alpaca) starts in January 2016.
MIN_HISTORY_MONTHS = 120
# Point-in-time membership: licensed, or reconstructed from dated public changes (Wikipedia,
# user decision 2026-12-10) with a passed quantitative validation identified by its SHA-256.
POINT_IN_TIME_MODES = ("POINT_IN_TIME_LICENSED", "POINT_IN_TIME_RECONSTRUCTED_VALIDATED")
# Partitions fixed by score date before any result (user decision 2026-12-16), instead of shares of
# the months a panel happens to hold. The subperiods are reported next to their partition, with
# their own purging: 2017-2019 was already evaluated three times, 2020-2022 never.
PARTITION_POLICIES = {
    "P4_CALENDAR_V1": {
        "partitions": {"development": (date(2017, 1, 1), date(2022, 12, 31)),
                       "validation": (date(2023, 1, 1), date(2024, 12, 31)),
                       "final": (date(2025, 1, 1), date(2026, 12, 31))},
        "subperiods": {"development": {
            "evaluated_before_2017_2019": (date(2017, 1, 1), date(2019, 12, 31)),
            "new_2020_2022": (date(2020, 1, 1), date(2022, 12, 31))}}},
}
PROPORTIONAL = "PROPORTIONAL_60_20_20"
TIME_COLUMNS = ("signal_at", "knowledge_at", "execution_at", "next_session_open", "exit_at",
                "forward_end")
VALUE_COLUMNS = ("score", "total_return", "forward_6m")


def aware_timestamps(values: pd.Series) -> pd.Series:
    """Reject implicit local/UTC assumptions before normalizing explicit offsets."""
    for value in values:
        stamp = pd.Timestamp(value)
        if pd.isna(stamp) or stamp.tzinfo is None:
            raise ValueError("research timestamps must be explicitly timezone-aware")
    return pd.to_datetime(values, utc=True, errors="raise")


def validate_panel(frame: pd.DataFrame) -> pd.DataFrame:
    """The checked panel. Only market_cap may be missing: an issuer with several share classes
    has no single-class capitalization (model 1.5+), and only the cap_weight view uses it."""
    required = {*TIME_COLUMNS, *VALUE_COLUMNS, "instrument_id", "sector", "profile",
                "expected_count"}
    if missing := (required | {"market_cap"}) - set(frame.columns):
        raise ValueError(f"missing panel columns: {sorted(missing)}")
    frame = frame.copy()
    for name in TIME_COLUMNS:
        frame[name] = aware_timestamps(frame[name])
    if frame.empty or frame[list(required)].isna().any().any():
        raise ValueError("missing observations cannot be silently dropped")
    if frame.duplicated(["signal_at", "instrument_id"]).any():
        raise ValueError("duplicate signal/instrument identity")
    if not np.isfinite(frame[list(VALUE_COLUMNS)].to_numpy(dtype=float)).all():
        raise ValueError("non-finite research input")
    if ((frame.knowledge_at > frame.signal_at)
            | (frame.execution_at <= frame.signal_at)
            | (frame.execution_at != frame.next_session_open)
            | (frame.exit_at <= frame.execution_at)
            | (frame.forward_end < frame.exit_at)).any():
        raise ValueError("look-ahead or same-bar execution, or invalid return horizon")
    caps = frame.market_cap.dropna().astype(float)
    if ((caps <= 0).any() or not np.isfinite(caps).all() or (frame.total_return < -1).any()
            or (frame.forward_6m < -1).any()):
        raise ValueError("invalid market value or total return")
    for _, group in frame.groupby("signal_at"):
        for column in ("execution_at", "exit_at", "next_session_open", "expected_count"):
            if group[column].nunique() != 1:
                raise ValueError("cross-section dates/counts disagree")
        expected = float(group.expected_count.iloc[0])
        if not math.isfinite(expected) or expected < len(group) or expected != int(expected):
            raise ValueError("expected universe cannot be smaller than the scored cross-section")
    dates = sorted(frame.signal_at.unique())
    months = [pd.Timestamp(date).year * 12 + pd.Timestamp(date).month for date in dates]
    if any(b - a != 1 for a, b in zip(months, months[1:], strict=False)):
        raise ValueError("signals must be one contiguous monthly cross-section")
    groups = [g for _, g in frame.groupby("signal_at", sort=True)]
    for before, after in zip(groups, groups[1:], strict=False):
        if before.exit_at.iloc[0] != after.execution_at.iloc[0]:
            raise ValueError("return intervals must join at the next rebalance open")
    return frame.sort_values(["signal_at", "instrument_id"])


def chronological_partitions(dates: list) -> dict[str, list]:
    dates = sorted(set(dates))
    if len(dates) < 30:
        raise ValueError("at least 30 monthly signals are required for chronological splits")
    first, second = int(len(dates) * .6), int(len(dates) * .8)
    return {"development": dates[:first], "validation": dates[first:second],
            "final": dates[second:]}


def signals_between(frame: pd.DataFrame, start: date, end: date) -> list:
    """The signals of the score dates in the interval. The signal of a December month-end is in
    January, so a calendar partition must never be cut by the signal's own date."""
    inside = [start <= date.fromisoformat(str(day)) <= end for day in frame.score_date]
    return sorted(frame.signal_at[inside].unique())


def calendar_partitions(frame: pd.DataFrame, policy: str) -> dict[str, list]:
    if policy not in PARTITION_POLICIES:
        raise ValueError(f"unknown partition policy {policy}")
    if "score_date" not in frame.columns:
        raise ValueError("calendar partitions need the score date of every signal")
    if (frame.groupby("signal_at").score_date.nunique() != 1).any() or (
            frame.groupby("score_date").signal_at.nunique() != 1).any():
        raise ValueError("each signal needs exactly one score date")
    splits = {name: signals_between(frame, *interval)
              for name, interval in PARTITION_POLICIES[policy]["partitions"].items()}
    if sum(map(len, splits.values())) != frame.signal_at.nunique():
        raise ValueError("a score date is outside the declared partitions")
    return splits


def walk_forward_windows(dates: list) -> list[dict]:
    """Annual validation windows; training labels need a six-month embargo."""
    dates = sorted(set(dates))
    result = []
    for year in sorted({pd.Timestamp(d).year for d in dates})[2:]:
        test = [d for d in dates if pd.Timestamp(d).year == year]
        boundary = pd.Timestamp(test[0]) - pd.DateOffset(months=6)
        train = [d for d in dates if pd.Timestamp(d) < boundary]
        if len(train) >= 12:
            result.append({"train_start": str(train[0]), "train_end": str(train[-1]),
                           "test_start": str(test[0]), "test_end": str(test[-1])})
    return result


def hac_mean(values: list[float], lags: int = 6) -> dict:
    values = np.asarray(values, dtype=float)
    if len(values) <= lags + 1 or not np.isfinite(values).all():
        return {"mean": None, "t": None, "observations": len(values)}
    result = sm.OLS(values, np.ones((len(values), 1))).fit(
        cov_type="HAC", cov_kwds={"maxlags": lags})
    t = float(result.tvalues[0])
    return {"mean": float(result.params[0]), "t": t if math.isfinite(t) else None,
            "observations": len(values)}


def targets(group: pd.DataFrame, view: str) -> dict[str, float]:
    ranked = group.sort_values(["score", "instrument_id"], ascending=[False, True])
    if view == "sector_neutral":
        result = {}
        for _, sector in ranked.groupby("sector"):
            selected = sector.head(max(1, math.ceil(len(sector) / 5)))
            result.update(dict.fromkeys(selected.instrument_id, len(sector) / len(group)
                                        / len(selected)))
        return result
    if view == "top20":
        ranked = ranked.head(20)
    elif view.startswith("q"):
        quintile = int(view[1]) - 1
        ranked = ranked.iloc[np.array_split(np.arange(len(ranked)), 5)[quintile]]
    elif view == "cap_weight":
        ranked = ranked[ranked.market_cap.notna()]
    if ranked.empty:
        raise ValueError("each view needs at least one instrument")
    weights = ranked.market_cap / ranked.market_cap.sum() if view == "cap_weight" else (
        np.ones(len(ranked)) / len(ranked))
    return dict(zip(ranked.instrument_id, weights, strict=True))


def portfolio_series(frame: pd.DataFrame, view: str, bps: int) -> list[float]:
    previous: dict[str, float] = {}
    series = []
    for _, group in frame.groupby("signal_at", sort=True):
        weights = targets(group, view)
        # Cost on both buys and sells. Solve post-cost invested wealth before weighting.
        fraction = 1.0
        for _ in range(50):
            turnover = sum(abs(fraction * weights.get(k, 0) - previous.get(k, 0))
                           for k in weights.keys() | previous.keys())
            updated = 1 - bps / 10_000 * turnover
            if abs(updated - fraction) < 1e-14:
                break
            fraction = updated
        returns = dict(zip(group.instrument_id, group.total_return, strict=True))
        gross = sum(w * (1 + returns[k]) for k, w in weights.items())
        wealth = fraction * gross
        series.append(wealth - 1)
        if gross <= 0:
            raise ValueError("portfolio lost all capital")
        previous = {k: w * (1 + returns[k]) / gross for k, w in weights.items()}
    return series


def frozen_model(version: str | None) -> tuple[str, str | None]:
    """The manifest checksum and the SEC mapping of a frozen model; version one by default."""
    if version is None:
        path = Path(__file__).with_name("model") / "manifest.sha256"
        return path.read_text().strip(), None
    model = manifest(version)
    return checksum(model), model.get("bank_policy", {}).get("sec_mapping")


def evaluate(frame: pd.DataFrame, evidence: dict, partition: str = "validation",
             open_final: bool = False, baseline: pd.DataFrame | None = None,
             baseline_evidence: dict | None = None) -> dict:
    """``baseline`` is the panel of an already evaluated model on the same securities: the report
    then holds the paired difference of the monthly rank IC (P5, protocol of 2026-12-16)."""
    frame = frame.copy()
    frame["signal_at"] = aware_timestamps(frame["signal_at"])
    policy = evidence.get("partition_policy", PROPORTIONAL)
    splits = (chronological_partitions(frame.signal_at.tolist()) if policy == PROPORTIONAL
              else calendar_partitions(frame, policy))
    if partition == "final" and not open_final:
        raise ValueError("final test is sealed; explicit --open-final-test is required")
    if not splits[partition]:
        raise ValueError(f"the panel has no months of the {partition} partition")
    frozen_hash, frozen_mapping = frozen_model(evidence.get("model_version"))
    if evidence.get("model_manifest_sha256") != frozen_hash:
        raise ValueError("dataset must identify the frozen model manifest")
    if evidence.get("candidate") != "primary":
        raise ValueError("predeclare a different candidate before opening a final test")
    selected = validate_panel(frame[frame.signal_at.isin(splits[partition])])
    report = performance_report(selected)
    other = None
    if baseline is not None:
        other = baseline_panel(selected, baseline, baseline_evidence or {}, evidence)
        report["paired_rank_ic_6m"] = {"baseline_model": baseline_evidence["model_version"],
                                       **paired_rank_ic(selected, other)}
    missing = ["reviewed point-in-time corporate-action and delisting lineage",
               "profile-specific expected membership and coverage evidence",
               "sector/peer/regime concentration and predefined partition robustness",
               "liquidity/winsorization/peer/REIT/weight sensitivity experiments",
               "out-of-sample parity evidence and independent bias audit"]
    if len(splits["development"] + splits["validation"] + splits["final"]) < MIN_HISTORY_MONTHS:
        missing.append(f"at least {MIN_HISTORY_MONTHS} months (about 10 years) of complete "
                       "history")
    mode = evidence.get("universe_mode")
    validated = re.fullmatch(r"[0-9a-f]{64}", str(evidence.get("membership_validation_sha256")))
    if mode not in POINT_IN_TIME_MODES or (
            mode == "POINT_IN_TIME_RECONSTRUCTED_VALIDATED" and not validated):
        missing.append("point-in-time membership (licensed, or reconstructed with a passed "
                       "validation report); current constituents are biased")
    if frozen_mapping is not None and evidence.get("sec_mapping") != frozen_mapping:
        missing.append(f"scores on the model's SEC mapping {frozen_mapping}; these use "
                       f"{evidence.get('sec_mapping')}, an experiment")
    if evidence.get("synthetic", True):
        missing.append("real observations; synthetic fixtures cannot establish performance")
    if partition != "final":
        missing.append("sealed final out-of-sample evaluation")
    result = {"status": "DIAGNOSTIC_ONLY", "production_ready": False,
              "partition": partition, "model_manifest_sha256": frozen_hash,
              "final_test_opened": partition == "final", **report,
              "unmet_evidence_gates": missing,
              "walk_forward_windows": walk_forward_windows(splits["development"]
                                                           + splits["validation"])}
    if policy != PROPORTIONAL:
        declared = PARTITION_POLICIES[policy]
        result["partition_policy"] = policy
        result["partition_score_dates"] = [str(selected.score_date.min()),
                                           str(selected.score_date.max())]
        result["subperiods"] = {}
        for name, interval in declared["subperiods"].get(partition, {}).items():
            months = signals_between(selected, *interval)
            part = performance_report(selected[selected.signal_at.isin(months)])
            if other is not None:
                part["paired_rank_ic_6m"] = paired_rank_ic(
                    selected[selected.signal_at.isin(months)], other[other.signal_at.isin(months)])
            result["subperiods"][name] = part
        if other is not None:
            whole = result["paired_rank_ic_6m"]
            parts = [p["paired_rank_ic_6m"]["mean"] for p in result["subperiods"].values()]
            whole["supported"] = bool(
                parts and whole["t"] is not None and whole["mean"] > 0 and whole["t"] >= 2
                and all(mean is not None and mean > 0 for mean in parts))
    return result


def baseline_panel(selected: pd.DataFrame, baseline: pd.DataFrame, baseline_evidence: dict,
                   evidence: dict) -> pd.DataFrame:
    """The baseline's rows of the same months; everything but the score must be the same."""
    if evidence.get("partition_policy", PROPORTIONAL) == PROPORTIONAL:
        raise ValueError("a paired comparison needs partitions fixed by date")
    if baseline_evidence.get("model_manifest_sha256") != frozen_model(
            baseline_evidence.get("model_version"))[0]:
        raise ValueError("the baseline must identify its frozen model manifest")
    if baseline_evidence.get("model_version") == evidence.get("model_version"):
        raise ValueError("the baseline must be another model")
    baseline = baseline.copy()
    baseline["signal_at"] = aware_timestamps(baseline["signal_at"])
    other = validate_panel(baseline[baseline.signal_at.isin(selected.signal_at.unique())])
    same = [*TIME_COLUMNS, "score_date", "instrument_id", "total_return", "forward_6m"]
    if not selected[same].reset_index(drop=True).equals(other[same].reset_index(drop=True)):
        raise ValueError("the baseline holds other securities, dates or returns")
    return other


def paired_rank_ic(selected: pd.DataFrame, baseline: pd.DataFrame) -> dict:
    """Mean and HAC t of the monthly difference between two models' rank IC."""
    ours, theirs = monthly_rank_ic(selected), monthly_rank_ic(baseline)
    if ours.keys() != theirs.keys():
        raise ValueError("a month has the rank IC of one model only")
    return hac_mean([ours[month] - theirs[month] for month in ours])


def monthly_rank_ic(selected: pd.DataFrame) -> dict:
    """The six-month rank IC of each signal whose outcomes end inside the given months."""
    boundary = selected.exit_at.max()
    ic = {}
    for month, group in selected.groupby("signal_at", sort=True):
        if (group.forward_end > boundary).any():
            continue  # Purge outcomes crossing into the next chronological partition.
        if group.score.nunique() > 1 and group.forward_6m.nunique() > 1:
            ic[month] = float(spearmanr(group.score, group.forward_6m).statistic)
    return ic


def performance_report(selected: pd.DataFrame) -> dict:
    """Rank IC, net portfolios and the project's gates of consecutive validated months."""
    ic = list(monthly_rank_ic(selected).values())
    views = ("top20", "q1", "q2", "q3", "q4", "q5", "equal_weight", "cap_weight",
             "sector_neutral")
    performance = {}
    for cost in COSTS:
        series = {view: portfolio_series(selected, view, cost) for view in views}
        active = np.array(series["top20"]) - np.array(series["equal_weight"])
        spread = np.array(series["q1"]) - np.array(series["q5"])
        deviation = float(np.std(active, ddof=1))
        performance[str(cost)] = {
            "mean_monthly_return": {view: float(np.mean(values))
                                    for view, values in series.items()},
            "top20_active_mean": float(np.mean(active)),
            "top20_information_ratio": float(np.mean(active) / deviation * np.sqrt(12))
            if deviation > 0 else None,
            "top_minus_bottom": hac_mean(spread.tolist()),
        }
    base = performance["10"]
    ic_report = hac_mean(ic)
    means = base["mean_monthly_return"]
    checks = {
        "rank_ic": ic_report["mean"] is not None and ic_report["mean"] >= .02,
        "rank_ic_t": ic_report["t"] is not None and ic_report["t"] >= 2,
        "spread_t": base["top_minus_bottom"]["t"] is not None
        and base["top_minus_bottom"]["t"] >= 2,
        "quintile_monotonicity": all(means[f"q{i}"] >= means[f"q{i+1}"]
                                     for i in range(1, 5)),
        "top20_active": base["top20_active_mean"] > 0,
        "information_ratio": base["top20_information_ratio"] is not None
        and base["top20_information_ratio"] > 0,
        "cost_25bps": performance["25"]["top20_active_mean"] > 0
        and performance["25"]["top_minus_bottom"]["mean"] is not None
        and performance["25"]["top_minus_bottom"]["mean"] > 0,
        "union_coverage": all(len(g) / g.expected_count.iloc[0] >= .9
                              for _, g in selected.groupby("signal_at")),
    }
    return {"rank_ic_6m": ic_report,
            "market_cap_coverage": float(selected.market_cap.notna().mean()),
            "performance_by_cost_bps_per_side": performance, "computed_checks": checks}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--panel", required=True)
    parser.add_argument("--evidence", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--partition", choices=["development", "validation", "final"],
                        default="validation")
    parser.add_argument("--open-final-test", action="store_true")
    parser.add_argument("--baseline", type=Path,
                        help="directory with the panel and evidence of an evaluated model")
    args = parser.parse_args(argv)
    panel = Path(args.panel)
    evidence_path = Path(args.evidence)
    baseline = baseline_evidence = None
    if args.baseline:
        baseline = pd.read_csv(args.baseline / "panel.csv")
        baseline_evidence = json.loads((args.baseline / "evidence.json").read_text())
    result = evaluate(pd.read_csv(panel), json.loads(evidence_path.read_text()),
                      args.partition, args.open_final_test, baseline, baseline_evidence)
    if args.baseline:
        result["baseline_panel_sha256"] = hashlib.sha256(
            (args.baseline / "panel.csv").read_bytes()).hexdigest()
    result["panel_sha256"] = hashlib.sha256(panel.read_bytes()).hexdigest()
    result["evidence_sha256"] = hashlib.sha256(evidence_path.read_bytes()).hexdigest()
    Path(args.output).write_text(json.dumps(result, indent=2, allow_nan=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
