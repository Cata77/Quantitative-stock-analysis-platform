"""Versions 1.3-1.5: metric-local missingness and explicit available-component scores."""

import copy
import json
import statistics
from pathlib import Path
from uuid import UUID

from .balances import ASSUMED
from .bank import ASSUMED_ZERO_ISSUANCE, FLOORED_NEGATIVE_ISSUANCE
from .debt import LIMITED
from .engine import percentile
from .engine import score as legacy_score
from .manifest import checksum

FAMILIES = ("value", "quality", "momentum")
SOFT = {
    "INSUFFICIENT_VALUE_COVERAGE", "INSUFFICIENT_QUALITY_COVERAGE",
    "INSUFFICIENT_NORMALIZED_VALUE", "INSUFFICIENT_NORMALIZED_QUALITY",
    "INSUFFICIENT_NORMALIZED_MOMENTUM", "MISSING_MOMENTUM_BOUNDARY",
    "INVALID_MARKET_CAP", "MISSING_INSTRUMENT_SHARES", "STALE_SHARES", "STALE",
    "INSUFFICIENT_HISTORY", "INSUFFICIENT_PRICE_HISTORY", "MISSING_PROFILE_ANCHOR",
    "NON_POSITIVE_EBITDARE", "MISSING_REQUIRED_METRIC:TOTAL_ASSETS",
}
# Version 1.5 security policy: secondary share classes and depositary receipts are
# scored from their own price/liquidity; delisted, not-yet-listed and other security
# types stay blocking. A multi-class issuer never receives a single-class capitalization.
SOFT_V15 = {
    "NON_PRIMARY_SHARE_CLASS", "INACTIVE_OR_UNSUPPORTED_SECURITY:DEPOSITARY_RECEIPT",
    "MULTI_CLASS_ISSUER_CAPITALIZATION_UNAVAILABLE",
}
DIRECTORIES = {"1.3.0": "flexible", "1.4.0": "flexible_v14", "1.5.0": "flexible_v15",
               "1.6.0": "flexible_v16", "1.7.0": "flexible_v17",
               "1.8.0": "flexible_v18", "1.9.0": "flexible_v19",
               "1.10.0": "flexible_v110", "1.11.0": "flexible_v111"}
# Version 1.6 = 1.5 plus BANK formulas anchored on FR Y-9C capital (P3). A bank whose CET1
# anchor or requirement is unavailable keeps price momentum only; a requirement breach blocks.
# Version 1.7 = 1.6 scored identically, on preparation v6 (bank accounting from the FR Y-9C).
# Version 1.8 = 1.7 scored identically, on SEC mapping sec-us-gaap-v4 and preparation v7 (P4).
# Version 1.9 = 1.8 scored identically, on SEC mapping sec-us-gaap-v5 and preparation v8, which sets
# omitted preferred equity and minority interest to zero; an assumed zero carries a LIMITATION.
# Version 1.10 = 1.9 scored identically, on SEC mapping sec-us-gaap-v6 and preparation v9, which
# fills a missing part of the long-term debt; a line combined with finance leases carries a
# LIMITATION.
# Version 1.11 (P5) = 1.10 on the same prepared rows, but a missing family's weight is no longer
# redistributed and a family with fewer metrics counts less (missing_component_policy).
BANK_MODELS = {"1.6.0", "1.7.0", "1.8.0", "1.9.0", "1.10.0", "1.11.0"}
DERIVATION_LIMITATIONS = {"1.9.0": ASSUMED, "1.10.0": {**ASSUMED, **LIMITED},
                          "1.11.0": {**ASSUMED, **LIMITED}}
V15_POLICY = {"1.5.0", *BANK_MODELS}
BANK_ANCHOR = {"MISSING_PROFILE_ANCHOR", "MISSING_CET1_REQUIREMENT"}


def manifest(version="1.3.0"):
    if version not in DIRECTORIES:
        raise ValueError("Unsupported flexible model version")
    directory = Path(__file__).parent / DIRECTORIES[version]
    result = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if checksum(result) != (directory / "manifest.sha256").read_text().strip():
        raise ValueError("Flexible manifest checksum mismatch")
    return result


def soft(reason, version="1.3.0"):
    if version in {"1.4.0", *V15_POLICY} and reason == "STALE_OR_MISSING_FILING":
        return True
    if version in V15_POLICY and reason in SOFT_V15:
        return True
    if version in BANK_MODELS and reason in BANK_ANCHOR:
        return True
    return reason in SOFT or reason.startswith((
        "MODEL_NOT_SUPPORTED", "MISSING_SESSION:", "MISSING_RISK_INPUT:",
    ))


def issuer_capitalization(rows):
    """Remove class-level shares for issuers with several universe instruments (1.5)."""
    counts = {}
    for row in rows:
        counts[row["issuer_id"]] = counts.get(row["issuer_id"], 0) + 1
    result = []
    for row in rows:
        if counts[row["issuer_id"]] > 1:
            row = copy.deepcopy(row)
            row["values"].pop("SHARES_OUTSTANDING", None)
            row["provenance"].pop("SHARES_OUTSTANDING", None)
            row["blocking_reasons"] = [*row["blocking_reasons"],
                                       "MULTI_CLASS_ISSUER_CAPITALIZATION_UNAVAILABLE"]
        result.append(row)
    return result


def representatives(rows, inputs):
    """One fitting row per issuer: primary classes, or the only class of an issuer."""
    primary = {inputs[r["instrument_id"]]["issuer_id"] for r in rows
               if inputs[r["instrument_id"]].get("primary_class")}
    return [r for r in rows if inputs[r["instrument_id"]].get("primary_class")
            or inputs[r["instrument_id"]]["issuer_id"] not in primary]


def effective_weights(contract, parts):
    """The weight of each family's mean in the composite, given its normalized metrics."""
    weights = dict(zip(FAMILIES, contract["weights"]["primary"], strict=True))
    policy = contract.get("missing_component_policy")
    if policy is None:
        # Up to 1.10 the available families share the weight of the missing ones.
        denominator = sum(weights[f] for f in FAMILIES if parts[f])
        return {f: weights[f] / denominator if parts[f] else 0.0 for f in FAMILIES}
    return {f: weights[f] * policy["family_factors"][f][str(len(parts[f]))] if parts[f] else 0.0
            for f in FAMILIES}


def score(rows, *, as_of, candidate="primary", version="1.3.0"):
    contract = manifest(version)
    if candidate != "primary":
        raise ValueError("Flexible model supports only primary")
    if version in V15_POLICY:
        rows = issuer_capitalization(rows)
    report = legacy_score(rows, as_of=as_of, candidate=candidate)
    inputs = {str(UUID(r["instrument_id"])): r for r in rows}
    for row in report["rows"]:
        source = inputs[row["instrument_id"]]
        original = row["reasons"]
        if (version in BANK_MODELS and source["profile"] == "BANK"
                and "NON_POSITIVE_TANGIBLE_COMMON_EQUITY" in original
                and row["derived"].get("tce") is None):
            # Missing is not zero: an unavailable tangible equity disables tangible_book only;
            # a computed non-positive value still blocks.
            original = [r for r in original if r != "NON_POSITIVE_TANGIBLE_COMMON_EQUITY"]
            row["warnings"].append("LIMITATION:MISSING_TANGIBLE_COMMON_EQUITY")
        if (version in BANK_MODELS and source["profile"] == "BANK"
                and source["provenance"].get("STOCK_ISSUANCE_TTM", {}).get("derivation")
                == ASSUMED_ZERO_ISSUANCE):
            row["warnings"].append("LIMITATION:ASSUMED_ZERO_STOCK_ISSUANCE")
        if (version in BANK_MODELS
                and "net_payout" in contract["profiles"].get(source["profile"], {}).get("value", [])
                and source["provenance"].get("STOCK_ISSUANCE_TTM", {}).get("derivation")
                == FLOORED_NEGATIVE_ISSUANCE):
            # Only profiles whose Value family uses the net payout carry the limitation.
            row["warnings"].append("LIMITATION:NEGATIVE_STOCK_ISSUANCE_FLOORED")
        limitations = DERIVATION_LIMITATIONS.get(version)
        if limitations and source["profile"] == "GENERAL":
            row["warnings"] += sorted({"LIMITATION:" + limitations[e["derivation"]]
                                       for e in source["provenance"].values()
                                       if e.get("derivation") in limitations})
        row["reasons"] = [r for r in original if not soft(r, version)]
        row["warnings"] = [w for w in row["warnings"] if not w.startswith("PEER_FALLBACK:")]
        row["warnings"] += ["LIMITATION:" + r for r in original if soft(r, version)]
        row.update(eligible=False, rank=None, percentile=None, composite=None,
                   families=None, contributions=None, score_status="UNAVAILABLE")
        row["effective_weights"] = dict.fromkeys(FAMILIES, 0.0)
        # Unsupported accounting profiles may expose price momentum only. Never
        # apply industrial-company formulas to a bank or infer a solvency anchor.
        scored = contract.get("scored_profiles", ["GENERAL"])
        financial_supported = source["profile_supported"] and source["profile"] in scored
        if source["profile"] == "BANK" and any(r in BANK_ANCHOR for r in original):
            financial_supported = False
            row["warnings"].append("LIMITATION:PRICE_ONLY_MISSING_BANK_CAPITAL_ANCHOR")
        if not financial_supported:
            row["metrics"] = {"momentum": {
                "family": "momentum", "raw": row["derived"].get("momentum"),
                "directed": row["derived"].get("momentum"),
                "reason": row["input_reasons"].get("momentum"),
            }}
            row["warnings"].append("LIMITATION:PRICE_ONLY_UNSUPPORTED_ACCOUNTING_PROFILE")
        gaps = any(r.startswith("MISSING_SESSION:") for r in original)
        for metric in row["metrics"].values():
            reason = None
            if metric["family"] == "value" and "STALE_SHARES" in original:
                reason = "STALE_SHARES"
            if metric["family"] != "momentum" and ("STALE" in original or (
                version in {"1.4.0", *V15_POLICY} and "STALE_OR_MISSING_FILING" in original
            )):
                reason = "STALE_FILING"
            if metric["family"] == "momentum" and (
                gaps or source["history_count"] < 252
            ):
                reason = "INSUFFICIENT_HISTORY"
            if reason:
                metric.update(raw=None, directed=None, reason=reason)
            for key in ("winsorized", "cohort", "lower", "upper", "mean", "sigma",
                        "z", "clipped_z"):
                metric[key] = None
            metric.update(cohort_count=0, effective_weight=0.0, contribution=None)
        row["coverage"] = {"normalized_metrics": 0, "expected_metrics": 7,
                           "available_families": 0}
    base = [r for r in report["rows"] if not r["reasons"]]
    for row in base:
        for name, metric in row["metrics"].items():
            if metric["raw"] is None:
                continue
            price_cohort = version in {"1.4.0", *V15_POLICY} and name == "momentum"
            compatible = [r for r in base if (price_cohort or r["profile"] == row["profile"])
                          and r["metrics"].get(name, {}).get("raw") is not None]
            if version in V15_POLICY:
                compatible = representatives(compatible, inputs)
            primary = [r for r in compatible if r["peer_group"] == row["peer_group"]]
            if row["peer_group"] and len(primary) >= 10:
                cohort, label = primary, "PRIMARY:" + row["peer_group"]
            elif len(compatible) >= contract["preprocessing"].get("profile_minimum", {}).get(
                    row["profile"], 20):
                cohort, label = compatible, (
                    "PRICE_UNIVERSE" if price_cohort else "PROFILE:" + row["profile"]
                )
                row["warnings"].append("PEER_FALLBACK:" + name)
            else:
                metric["reason"] = "NO_COMPATIBLE_COHORT"
                continue
            values = [r["metrics"][name]["raw"] for r in cohort]
            lower, upper = percentile(values, .025), percentile(values, .975)
            wins = [min(upper, max(lower, v)) for v in values]
            mean, sigma = statistics.mean(wins), statistics.pstdev(wins)
            value = min(upper, max(lower, metric["raw"]))
            z = 0.0 if sigma < 1e-12 else (value - mean) / sigma
            metric.update(winsorized=value, cohort=label, cohort_count=len(cohort),
                          lower=lower, upper=upper, mean=mean, sigma=sigma, z=z,
                          clipped_z=min(3, max(-3, z)),
                          reason="NO_DISPERSION" if sigma < 1e-12 else None)
        parts = {f: [m for m in row["metrics"].values()
                     if m["family"] == f and m["clipped_z"] is not None] for f in FAMILIES}
        families = {f: sum(m["clipped_z"] for m in parts[f]) / len(parts[f])
                    if parts[f] else None for f in FAMILIES}
        row["families"] = families
        row["coverage"] = {"normalized_metrics": sum(map(len, parts.values())),
                           "expected_metrics": 7,
                           "available_families": sum(bool(p) for p in parts.values())}
        if not any(parts.values()):
            row["reasons"].append("NO_VALID_NORMALIZED_METRICS")
            continue
        row["effective_weights"] = effective_weights(contract, parts)
        row["contributions"] = {
            f: families[f] * row["effective_weights"][f] if parts[f] else None for f in FAMILIES
        }
        for f in FAMILIES:
            for metric in parts[f]:
                metric["effective_weight"] = row["effective_weights"][f] / len(parts[f])
                metric["contribution"] = metric["clipped_z"] * metric["effective_weight"]
        row["composite"] = sum(v for v in row["contributions"].values() if v is not None)
        row["eligible"] = True
        row["score_status"] = (
            "COMPLETE" if row["coverage"]["normalized_metrics"] == 7 else "PARTIAL"
        )
        if row["score_status"] == "PARTIAL":
            row["warnings"].append("PARTIAL_SCORE:AVAILABLE_COMPONENTS_ONLY")
    eligible = sorted((r for r in report["rows"] if r["eligible"]),
                      key=lambda r: (-r["composite"], UUID(r["instrument_id"])))
    if len(eligible) >= 2:
        for rank, row in enumerate(eligible, 1):
            ties = [i for i, r in enumerate(eligible, 1) if r["composite"] == row["composite"]]
            row["rank"] = rank
            row["percentile"] = 100 * (len(eligible) - statistics.mean(ties)) / (len(eligible) - 1)
    for row in report["rows"]:
        row["reasons"] = sorted(set(row["reasons"]))
        row["warnings"] = sorted(set(row["warnings"]))
    report.update(model_version=contract["version"], manifest_sha256=checksum(contract),
                  eligible_count=len(eligible), excluded_count=len(rows) - len(eligible),
                  status="COMPLETE" if len(eligible) >= 2 else "FAILED",
                  reasons=[] if len(eligible) >= 2 else ["INSUFFICIENT_UNIVERSE"])
    return report
