"""Preparation v5 (P3): BANK rows from FR Y-9C facts of the listed holding company.

Pure function over the canonical cross-section. A BANK row receives regulatory values only from
its own ``regulatory`` block (facts of the SAME_LEGAL_ENTITY holding company known at the cutoff);
nothing is inferred from a subsidiary and no anchor is fabricated. The CET1 requirement is the
regulatory minimum from the model manifest plus the buffers the holding company reported.
"""

from __future__ import annotations

from datetime import date, timedelta

from .engine import timestamp

VERSION = "canonical-preparation-v5"
# Policy of preparation v5, repeated in the model 1.6.0 manifest ("bank_policy"; a test keeps
# both equal). Minimum CET1 ratio: 12 CFR 217.10(a)(1)(i). Capital conservation buffer for
# holding companies outside the capital plan rule: 12 CFR 217.11. The window bounds how long a
# reported requirement may serve a signal date (the filing-age limit of the model).
POLICY = {
    "cet1_minimum": 0.045,
    "minimum_rule": "manifest:1.6.0:bank_policy.cet1_minimum",
    "capital_conservation_buffer": 0.025,
    "conservation_buffer_rule": "manifest:1.6.0:bank_policy.capital_conservation_buffer",
    "requirement_window_days": 180,
    "missing_stock_issuance": "ZERO_WHEN_NO_ISSUANCE_REPORTED_IN_TRAILING_YEAR_AND_DIVIDENDS_AND_"
                              "REPURCHASES_TTM_AVAILABLE",
    # Only mappings that read the common issuance concept may treat its absence as zero.
    "issuance_mappings": ["sec-us-gaap-v3"],
    "negative_stock_issuance": "FLOOR_AT_ZERO_REPORTED_VALUE_KEPT_IN_PROVENANCE",
}
# Derivation recorded on an assumed zero STOCK_ISSUANCE_TTM (user decision 2026-11-26): most banks
# have no common issuance line in the cash flow statement. Reported issuance that cannot form a
# TTM is never replaced; the model adds LIMITATION:ASSUMED_ZERO_STOCK_ISSUANCE.
ASSUMED_ZERO_ISSUANCE = "ASSUMED_ZERO_NO_COMMON_ISSUANCE_REPORTED_V1"
# Derivation recorded when a reported STOCK_ISSUANCE_TTM is negative (user decision 2026-12-07):
# some issuers tag ProceedsFromIssuanceOfCommonStock net of taxes withheld on share-based awards
# (TRMB, COP), and a negative issuance would inflate the net payout. The value becomes zero, the
# reported amount stays in provenance and the model adds LIMITATION:NEGATIVE_STOCK_ISSUANCE_FLOORED.
FLOORED_NEGATIVE_ISSUANCE = "NEGATIVE_REPORTED_ISSUANCE_FLOORED_AT_ZERO_V1"
TRAILING_YEAR_DAYS = 380
# Regulatory metric -> engine value key; all are balances in USD at the report date.
BALANCES = {
    "RISK_WEIGHTED_ASSETS": "RISK_WEIGHTED_ASSETS",
    "NONACCRUAL_LOANS": "NONACCRUAL_LOANS",
    "PAST_DUE_90_LOANS": "PAST_DUE_90_LOANS",
    "GROSS_LOANS": "GROSS_LOANS",
}
# Reported buffer components (FR Y-9C HC-R Part I item 60, capital plan rule holding companies).
BUFFERS = {
    "STRESS_CAPITAL_BUFFER": "CET1_REQUIREMENT_STRESS_CAPITAL_BUFFER",
    "GSIB_SURCHARGE": "CET1_REQUIREMENT_GSIB_SURCHARGE",
    "COUNTERCYCLICAL_BUFFER": "CET1_REQUIREMENT_COUNTERCYCLICAL_BUFFER",
}


def _evidence(fact: dict, unit: str, **extra) -> dict:
    return {"unit": unit, "source_ids": [fact["factId"]], "available_at": fact["availableAt"],
            "observed_at": fact["observedAt"], "period_end": fact["periodEnd"],
            "availability_basis": "FR_Y9C_REGULATORY_FACT", "source_concept": fact["concept"],
            **extra}


def _common_equity(row: dict, item: dict, cutoff: str) -> None:
    """The v4 GENERAL rule applied to banks: parent equity minus preferred, same filing/period."""
    from .periods import _result

    limit = timestamp(cutoff)
    facts = [f for f in item["facts"]
             if timestamp(f["availableAt"]) <= limit and timestamp(f["observedAt"]) <= limit
             and f["end"] <= row["score_date"] and f["unit"] == "USD"]
    for suffix in ("", "_PRIOR"):
        key = "COMMON_EQUITY" + suffix
        anchor = row["provenance"].get("TOTAL_ASSETS" + suffix)
        if key in row["values"] or not anchor:
            continue
        end = anchor["period_end"]
        if any(f["metric"] == "COMMON_EQUITY" and f["end"] == end for f in facts):
            continue
        total = [f for f in facts if f["metric"] == "STOCKHOLDERS_EQUITY"
                 and f["end"] == end and f.get("start") is None]
        preferred = [f for f in facts if f["metric"] == "PREFERRED_EQUITY"
                     and f["end"] == end and f.get("start") is None]
        if len(total) != 1 or len(preferred) != 1:
            continue
        total, preferred = total[0], preferred[0]
        if (not total.get("filingId") or total["filingId"] != preferred.get("filingId")
                or preferred["value"] < 0):
            continue
        derived = _result([(total, 1), (preferred, -1)])
        row["values"][key] = derived.pop("value")
        derived["derivation"] = "PARENT_EQUITY_MINUS_PREFERRED_SAME_FILING_PERIOD_V1"
        row["provenance"][key] = derived
        row.setdefault("preparation_diagnostics", {}).pop(key, None)


def _assumed_zero_issuance(row: dict, item: dict, cutoff: str, mapping: str | None,
                           policy: dict) -> None:
    """Zero STOCK_ISSUANCE_TTM when no issuance is reported at all in the trailing year."""
    key = "STOCK_ISSUANCE_TTM"
    if (key in row["values"] or not row.get("period_end")
            or mapping not in policy["issuance_mappings"]):
        return
    end = row["period_end"]
    payouts = [row["provenance"].get(k) for k in ("COMMON_DIVIDENDS_TTM", "COMMON_REPURCHASES_TTM")]
    if not all(p and p["period_end"] == end for p in payouts):
        return
    limit = timestamp(cutoff)
    start = (date.fromisoformat(end) - timedelta(days=TRAILING_YEAR_DAYS)).isoformat()
    if any(f["metric"] == "STOCK_ISSUANCE" and start < f["end"] <= end
           and timestamp(f["availableAt"]) <= limit and timestamp(f["observedAt"]) <= limit
           for f in item["facts"]):
        return
    row["values"][key] = 0.0
    row["provenance"][key] = {
        "unit": "USD",
        "source_ids": sorted({s for p in payouts for s in p["source_ids"]}),
        "available_at": max((p["available_at"] for p in payouts), key=timestamp),
        "observed_at": max((p["observed_at"] for p in payouts), key=timestamp),
        "filed_date": max(p["filed_date"] for p in payouts),
        "period_end": end,
        "derivation": ASSUMED_ZERO_ISSUANCE,
    }
    row.setdefault("preparation_diagnostics", {}).pop(key, None)


def floor_negative_issuance(row: dict) -> None:
    """Preparation v5, every profile: a negative reported STOCK_ISSUANCE_TTM becomes zero."""
    key = "STOCK_ISSUANCE_TTM"
    value = row["values"].get(key)
    if value is None or value >= 0:
        return
    row["values"][key] = 0.0
    row["provenance"][key] = {**row["provenance"][key], "reported_value": value,
                              "derivation": FLOORED_NEGATIVE_ISSUANCE}


def enrich_bank(row: dict, item: dict, cutoff: str, policy: dict,
                mapping: str | None = None) -> None:
    """Add capital, credit and CET1 requirement inputs to a BANK row (no-op for other rows).

    ``mapping`` is the SEC mapping version of the request; it decides whether an absent
    issuance concept may count as zero.
    """
    if row["profile"] != "BANK":
        return
    _common_equity(row, item, cutoff)
    _assumed_zero_issuance(row, item, cutoff, mapping, policy)
    limit = timestamp(cutoff)
    facts = [f for f in item.get("regulatory") or []
             if f["value"] is not None and timestamp(f["availableAt"]) <= limit
             and timestamp(f["observedAt"]) <= limit and f["periodEnd"] <= row["score_date"]]
    diagnostics = row.setdefault("preparation_diagnostics", {})
    if not facts:
        diagnostics["REGULATORY_ANCHOR"] = "NO_REGULATORY_FACTS_AT_CUTOFF"
        return
    periods = sorted({f["periodEnd"] for f in facts})
    # The engine compares balances with the SEC balance date; prefer the same quarter.
    period = row["period_end"] if row["period_end"] in periods else periods[-1]
    selected = [f for f in facts if f["periodEnd"] == period]
    metrics = [f["metric"] for f in selected]
    if len(metrics) != len(set(metrics)):
        diagnostics["REGULATORY_ANCHOR"] = "AMBIGUOUS_REGULATORY_FACTS"
        return
    by = {f["metric"]: f for f in selected}
    values, provenance = row["values"], row["provenance"]
    # Item 19: column A for standardized holding companies, column B for advanced approaches
    # ones ("item 19, column A or B, as applicable"); the ratio uses standardized RWA (46.a).
    capital = by.get("CET1_CAPITAL") or by.get("CET1_CAPITAL_ADVANCED")
    if capital:
        values["CET1_CAPITAL"] = float(capital["value"])
        provenance["CET1_CAPITAL"] = _evidence(capital, "USD")
    for metric, key in BALANCES.items():
        if metric in by:
            values[key] = float(by[metric]["value"])
            provenance[key] = _evidence(by[metric], "USD")
    window_from = date.fromisoformat(period)
    window = {"effective_from": period,
              "effective_to": (window_from + timedelta(days=policy["requirement_window_days"]))
              .isoformat()}
    anchor = capital or selected[0]
    components = ["CET1_REQUIREMENT_MINIMUM"]
    values["CET1_REQUIREMENT_MINIMUM"] = policy["cet1_minimum"]
    provenance["CET1_REQUIREMENT_MINIMUM"] = {
        **_evidence(anchor, "pure", **window),
        "source_ids": [policy["minimum_rule"]], "availability_basis": "MODEL_MANIFEST_RULE",
        "source_concept": None,
    }
    reported = [m for m in BUFFERS if m in by]
    if reported:
        for metric in reported:
            values[BUFFERS[metric]] = float(by[metric]["value"])
            provenance[BUFFERS[metric]] = _evidence(by[metric], "pure", **window)
            components.append(BUFFERS[metric])
    else:
        # Holding companies outside the capital plan rule: fixed capital conservation buffer.
        key = "CET1_REQUIREMENT_CONSERVATION_BUFFER"
        values[key] = policy["capital_conservation_buffer"]
        provenance[key] = {
            **_evidence(anchor, "pure", **window),
            "source_ids": [policy["conservation_buffer_rule"]],
            "availability_basis": "MODEL_MANIFEST_RULE", "source_concept": None,
        }
        components.append(key)
    row["capital_requirement_components"] = components
    row["regulatory_scope"] = "PUBLIC_PARENT"
    row["capital_approach"] = (
        "ADVANCED" if "CET1_CAPITAL_ADVANCED" in by and "CET1_CAPITAL" not in by else "STANDARDIZED"
    )
    row["regulatory_period_end"] = period
    row["profile_supported"] = capital is not None and "RISK_WEIGHTED_ASSETS" in by
    if not row["profile_supported"]:
        diagnostics["REGULATORY_ANCHOR"] = "MISSING_CET1_CAPITAL_OR_RWA"
