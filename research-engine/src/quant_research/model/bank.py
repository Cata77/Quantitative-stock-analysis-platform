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
        # FR Y-9C dividends (preparation v6) carry no SEC filing date; the repurchases do.
        "filed_date": max(p["filed_date"] for p in payouts if "filed_date" in p),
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
    facts = _visible(row, item, cutoff)
    diagnostics = row.setdefault("preparation_diagnostics", {})
    if not facts:
        diagnostics["REGULATORY_ANCHOR"] = "NO_REGULATORY_FACTS_AT_CUTOFF"
        return
    periods = sorted({f["periodEnd"] for f in facts})
    # The engine compares balances with the SEC balance date; prefer the same quarter.
    period = row["period_end"] if row["period_end"] in periods else periods[-1]
    by = _period(facts, period)
    if by is None:
        diagnostics["REGULATORY_ANCHOR"] = "AMBIGUOUS_REGULATORY_FACTS"
        return
    _anchor(row, by, period, policy)


def _visible(row: dict, item: dict, cutoff: str) -> list[dict]:
    """Regulatory facts known at the cutoff for periods up to the score date."""
    limit = timestamp(cutoff)
    return [f for f in item.get("regulatory") or []
            if f["value"] is not None and timestamp(f["availableAt"]) <= limit
            and timestamp(f["observedAt"]) <= limit and f["periodEnd"] <= row["score_date"]]


def _period(facts: list[dict], period: str) -> dict | None:
    """Facts of one report date by metric; None when a metric appears twice."""
    selected = [f for f in facts if f["periodEnd"] == period]
    metrics = [f["metric"] for f in selected]
    if len(metrics) != len(set(metrics)):
        return None
    return {f["metric"]: f for f in selected}


def _anchor(row: dict, by: dict, period: str, policy: dict) -> None:
    """CET1 anchor, credit balances and the dated CET1 requirement of one report date."""
    diagnostics = row.setdefault("preparation_diagnostics", {})
    selected = list(by.values())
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


# Preparation v6 (P3, model 1.7.0, user decision 2026-12-07): the accounting inputs of a BANK row
# come from the FR Y-9C of the listed holding company (mapping ffiec-y9c-v2), at the latest report
# date known at the cutoff, so every mapped bank is measured from one source at its CET1 date
# (Citigroup's SEC companyfacts stop at the 2025 10-K). Repurchases and issuance stay on SEC: the
# Y-9C reports only treasury purchases without retirement (HI-A item 8), so banks that retire
# repurchased shares would show none. Their SEC TTM is rebuilt at the Y-9C report date.
VERSION_V6 = "canonical-preparation-v6"
POLICY_V6 = {
    **POLICY,
    "minimum_rule": "manifest:1.7.0:bank_policy.cet1_minimum",
    "conservation_buffer_rule": "manifest:1.7.0:bank_policy.capital_conservation_buffer",
    "regulatory_mapping": "ffiec-y9c-v2",
}
# Preparation v7 (P4, model 1.8.0, user decision 2026-12-15): v6 on SEC mapping sec-us-gaap-v4,
# which is v3 plus fallback concepts. Both read the same issuance concepts, so an absent issuance
# counts as zero under v4 exactly as it did under v3. Nothing else changes.
VERSION_V7 = "canonical-preparation-v7"
POLICY_V7 = {
    **POLICY_V6,
    "minimum_rule": "manifest:1.8.0:bank_policy.cet1_minimum",
    "conservation_buffer_rule": "manifest:1.8.0:bank_policy.capital_conservation_buffer",
    "issuance_mappings": ["sec-us-gaap-v4"],
}
# Preparation v8 (P4, model 1.9.0, user decision 2026-12-15): v7 on SEC mapping sec-us-gaap-v5,
# plus the zero balances of GENERAL rows (balances.py). The issuance concepts are again the same.
VERSION_V8 = "canonical-preparation-v8"
POLICY_V8 = {
    **POLICY_V7,
    "minimum_rule": "manifest:1.9.0:bank_policy.cet1_minimum",
    "conservation_buffer_rule": "manifest:1.9.0:bank_policy.capital_conservation_buffer",
    "issuance_mappings": ["sec-us-gaap-v5"],
}
# Preparation v9 (P4, model 1.10.0, user decision 2026-12-15): v8 on SEC mapping sec-us-gaap-v6,
# plus the long-term debt of GENERAL rows (debt.py). The issuance concepts are again the same.
VERSION_V9 = "canonical-preparation-v9"
POLICY_V9 = {
    **POLICY_V8,
    "minimum_rule": "manifest:1.10.0:bank_policy.cet1_minimum",
    "conservation_buffer_rule": "manifest:1.10.0:bank_policy.capital_conservation_buffer",
    "issuance_mappings": ["sec-us-gaap-v6"],
}
Y9C_TTM = "FR_Y9C_YTD_PLUS_PRIOR_YEAR_MINUS_PRIOR_YTD_V1"
Y9C_COMMON_EQUITY = "FR_Y9C_HOLDING_COMPANY_EQUITY_MINUS_PERPETUAL_PREFERRED_V1"
Y9C_NET_INCOME_COMMON = "FR_Y9C_NET_INCOME_MINUS_PREFERRED_DIVIDENDS_DECLARED_V1"
# Engine keys a v6 BANK row takes from the FR Y-9C (balances at the report date, TTM from YTD).
Y9C_BALANCES = {
    "TOTAL_ASSETS": "REGULATORY_TOTAL_ASSETS",
    "GOODWILL": "REGULATORY_GOODWILL",
    "INTANGIBLES": "REGULATORY_OTHER_INTANGIBLES",
}
Y9C_YTD = {
    "NET_INCOME_TTM": "NET_INCOME_HOLDING_COMPANY_YTD",
    "COMMON_DIVIDENDS_TTM": "COMMON_DIVIDENDS_DECLARED_YTD",
}
SEC_PAYOUT = ("COMMON_REPURCHASES", "STOCK_ISSUANCE")
# Every accounting key a BANK formula reads; v6 removes the SEC values of these first, so a bank
# never mixes an SEC balance date with the FR Y-9C report date.
BANK_ACCOUNTING = (
    "TOTAL_ASSETS", "TOTAL_ASSETS_PRIOR", "COMMON_EQUITY", "GOODWILL", "INTANGIBLES",
    "NET_INCOME_TTM", "NET_INCOME_COMMON_TTM", "COMMON_DIVIDENDS_TTM", "COMMON_REPURCHASES_TTM",
    "STOCK_ISSUANCE_TTM",
)


def _shift_year(day: str, years: int) -> str:
    value = date.fromisoformat(day)
    return value.replace(year=value.year + years).isoformat()


def _combined(parts: list[tuple[dict, int]], period: str, derivation: str) -> dict:
    """Evidence of a value combined from FR Y-9C facts, dated at the report date."""
    return {
        "value": sum(float(fact["value"]) * sign for fact, sign in parts),
        "unit": "USD", "source_ids": sorted({fact["factId"] for fact, _ in parts}),
        "available_at": max((fact["availableAt"] for fact, _ in parts), key=timestamp),
        "observed_at": max((fact["observedAt"] for fact, _ in parts), key=timestamp),
        "period_end": period, "availability_basis": "FR_Y9C_REGULATORY_FACT",
        "source_concept": sorted({fact["concept"] for fact, _ in parts}),
        "derivation": derivation,
    }


def _y9c_ttm(reports: dict, metric: str, period: str) -> dict | None:
    """Trailing year from calendar year-to-date amounts (FR Y-9C Schedules HI and HI-A)."""
    current = reports.get(period, {}).get(metric)
    if current is None:
        return None
    if period[5:] == "12-31":
        return _combined([(current, 1)], period, Y9C_TTM)
    year_end = f"{int(period[:4]) - 1}-12-31"
    annual = reports.get(year_end, {}).get(metric)
    prior = reports.get(_shift_year(period, -1), {}).get(metric)
    if annual is None or prior is None:
        return None
    return _combined([(current, 1), (annual, 1), (prior, -1)], period, Y9C_TTM)


def _put(row: dict, key: str, evidence: dict | None) -> None:
    if evidence is None:
        row["preparation_diagnostics"][key] = "FR_Y9C_ITEM_NOT_AVAILABLE"
        return
    evidence = dict(evidence)
    row["values"][key] = evidence.pop("value")
    row["provenance"][key] = evidence


def _sec_payout(row: dict, item: dict, cutoff: str, period: str, mapping: str | None,
                policy: dict) -> None:
    """SEC repurchases and issuance TTM at the FR Y-9C report date (v5 rules otherwise)."""
    from .periods import ttm

    limit = timestamp(cutoff)
    facts = [f for f in item["facts"]
             if timestamp(f["availableAt"]) <= limit and timestamp(f["observedAt"]) <= limit
             and f["end"] <= row["score_date"] and f["unit"] == "USD"]
    for metric in SEC_PAYOUT:
        result = ttm(facts, metric, period)
        if result is not None:
            evidence = dict(result)
            row["values"][metric + "_TTM"] = evidence.pop("value")
            row["provenance"][metric + "_TTM"] = evidence
        else:
            row["preparation_diagnostics"][metric + "_TTM"] = "SEC_TTM_NOT_AVAILABLE_AT_FR_Y9C_DATE"
    # The v5 zero-issuance rule, against the FR Y-9C report date (row period_end is set first).
    _assumed_zero_issuance(row, item, cutoff, mapping, policy)
    floor_negative_issuance(row)


def enrich_bank_v6(row: dict, item: dict, cutoff: str, policy: dict,
                   mapping: str | None = None) -> None:
    """Preparation v6: a BANK row measured from its FR Y-9C at the latest report date."""
    if row["profile"] != "BANK":
        return
    diagnostics = row.setdefault("preparation_diagnostics", {})
    for key in BANK_ACCOUNTING:
        row["values"].pop(key, None)
        row["provenance"].pop(key, None)
        diagnostics.pop(key, None)
    facts = _visible(row, item, cutoff)
    if not facts:
        diagnostics["REGULATORY_ANCHOR"] = "NO_REGULATORY_FACTS_AT_CUTOFF"
        return
    reports = {}
    for period in sorted({f["periodEnd"] for f in facts}):
        by = _period(facts, period)
        if by is None:
            diagnostics["REGULATORY_ANCHOR"] = "AMBIGUOUS_REGULATORY_FACTS"
            return
        reports[period] = by
    period = max(reports)
    current = reports[period]
    # The row is dated at the FR Y-9C report: balances and TTM must share this date, and the
    # filing age counts from the day the report became available to the platform.
    row["period_end"] = period
    row["filing_date"] = timestamp(max((f["availableAt"] for f in current.values()),
                                       key=timestamp)).date().isoformat()
    _anchor(row, current, period, policy)
    for key, metric in Y9C_BALANCES.items():
        fact = current.get(metric)
        _put(row, key, None if fact is None else _combined([(fact, 1)], period, "FR_Y9C_ITEM_V1"))
    prior = reports.get(_shift_year(period, -1), {}).get("REGULATORY_TOTAL_ASSETS")
    if prior is None:
        diagnostics["TOTAL_ASSETS_PRIOR"] = "FR_Y9C_ITEM_NOT_AVAILABLE"
    else:
        evidence = _combined([(prior, 1)], prior["periodEnd"], "FR_Y9C_ITEM_V1")
        row["values"]["TOTAL_ASSETS_PRIOR"] = evidence.pop("value")
        row["provenance"]["TOTAL_ASSETS_PRIOR"] = evidence
    equity = current.get("HOLDING_COMPANY_EQUITY")
    preferred = current.get("PERPETUAL_PREFERRED_EQUITY")
    _put(row, "COMMON_EQUITY", None if equity is None or preferred is None else
         _combined([(equity, 1), (preferred, -1)], period, Y9C_COMMON_EQUITY))
    for key, metric in Y9C_YTD.items():
        _put(row, key, _y9c_ttm(reports, metric, period))
    income = _y9c_ttm(reports, "NET_INCOME_HOLDING_COMPANY_YTD", period)
    preferred_dividends = _y9c_ttm(reports, "PREFERRED_DIVIDENDS_DECLARED_YTD", period)
    if income is None or preferred_dividends is None:
        _put(row, "NET_INCOME_COMMON_TTM", None)
    else:
        both = (income, preferred_dividends)
        _put(row, "NET_INCOME_COMMON_TTM", {
            **income, "value": income["value"] - preferred_dividends["value"],
            "source_ids": sorted({s for e in both for s in e["source_ids"]}),
            "available_at": max((e["available_at"] for e in both), key=timestamp),
            "observed_at": max((e["observed_at"] for e in both), key=timestamp),
            "source_concept": sorted({c for e in both for c in e["source_concept"]}),
            "derivation": Y9C_NET_INCOME_COMMON,
        })
    _sec_payout(row, item, cutoff, period, mapping, policy)
