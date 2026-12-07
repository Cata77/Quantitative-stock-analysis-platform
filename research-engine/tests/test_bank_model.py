"""P3 banks: preparation v5 (FR Y-9C inputs) and model 1.6.0."""

import copy
import json
from pathlib import Path

from test_model_periods import fact, section

from quant_research.model.bank import (
    ASSUMED_ZERO_ISSUANCE,
    FLOORED_NEGATIVE_ISSUANCE,
    POLICY,
    VERSION,
)
from quant_research.model.flexible import manifest, score
from quant_research.model.periods import from_cross_section

FIXTURE = Path(__file__).parents[1] / "fixtures/model-v1.6"


def regulatory(metric, value, unit="USD", period="2026-06-30", available="2026-08-20T00:00:00Z"):
    return {"factId": f"y9c:{metric}:{period}", "regulatedEntityId": "entity", "metric": metric,
            "concept": "BHC" + metric[:4], "periodEnd": period, "value": value, "unit": unit,
            "availableAt": available, "observedAt": available, "sourceArtifactId": "artifact",
            "mappingVersion": "ffiec-y9c-v1"}


def bank_section(*facts):
    doc = section()
    item = doc["inputs"][0]
    item.update(profile="BANK", peerGroup=None)  # TOTAL_ASSETS at 2026-06-30 from the helper
    item["regulatory"] = list(facts)
    return doc


def prepare(doc):
    return from_cross_section(doc, preprocessing_version=VERSION)[1][0]


def standard_facts():
    return [regulatory("CET1_CAPITAL", 60), regulatory("RISK_WEIGHTED_ASSETS", 500),
            regulatory("NONACCRUAL_LOANS", 2), regulatory("PAST_DUE_90_LOANS", 1),
            regulatory("GROSS_LOANS", 400), regulatory("STRESS_CAPITAL_BUFFER", 0.025, "pure"),
            regulatory("GSIB_SURCHARGE", 0.01, "pure")]


def test_manifest_repeats_the_preparation_policy():
    contract = manifest("1.6.0")
    assert contract["preparation_version"] == VERSION
    assert contract["scored_profiles"] == ["GENERAL", "BANK"]
    assert contract["preprocessing"]["profile_minimum"] == {"BANK": 10}
    for key in ("cet1_minimum", "capital_conservation_buffer", "requirement_window_days",
                "missing_stock_issuance", "issuance_mappings", "negative_stock_issuance"):
        assert contract["bank_policy"][key] == POLICY[key]


def test_bank_row_receives_anchor_balances_and_reported_buffers():
    row = prepare(bank_section(*standard_facts()))
    assert row["profile_supported"] and row["regulatory_scope"] == "PUBLIC_PARENT"
    assert row["capital_approach"] == "STANDARDIZED"
    assert row["values"]["CET1_CAPITAL"] == 60 and row["values"]["GROSS_LOANS"] == 400
    assert row["provenance"]["CET1_CAPITAL"]["source_ids"] == ["y9c:CET1_CAPITAL:2026-06-30"]
    assert row["capital_requirement_components"] == [
        "CET1_REQUIREMENT_MINIMUM", "CET1_REQUIREMENT_STRESS_CAPITAL_BUFFER",
        "CET1_REQUIREMENT_GSIB_SURCHARGE"]
    assert row["values"]["CET1_REQUIREMENT_MINIMUM"] == 0.045
    assert row["provenance"]["CET1_REQUIREMENT_GSIB_SURCHARGE"]["effective_to"] == "2026-12-27"


def test_advanced_holding_company_uses_column_b_and_fixed_buffer_without_report():
    facts = [regulatory("CET1_CAPITAL_ADVANCED", 70), regulatory("RISK_WEIGHTED_ASSETS", 500)]
    row = prepare(bank_section(*facts))
    assert row["capital_approach"] == "ADVANCED" and row["values"]["CET1_CAPITAL"] == 70
    assert row["capital_requirement_components"] == [
        "CET1_REQUIREMENT_MINIMUM", "CET1_REQUIREMENT_CONSERVATION_BUFFER"]
    assert row["values"]["CET1_REQUIREMENT_CONSERVATION_BUFFER"] == 0.025


def test_no_anchor_is_inferred():
    late = prepare(bank_section(regulatory("CET1_CAPITAL", 60, available="2026-10-01T00:00:00Z"),
                                regulatory("RISK_WEIGHTED_ASSETS", 500)))
    assert "CET1_CAPITAL" not in late["values"] and not late["profile_supported"]
    none = prepare(bank_section())
    assert not none["profile_supported"]
    assert none["preparation_diagnostics"]["REGULATORY_ANCHOR"] == "NO_REGULATORY_FACTS_AT_CUTOFF"
    general = section()
    general["inputs"][0]["regulatory"] = standard_facts()
    assert "CET1_CAPITAL" not in from_cross_section(
        general, preprocessing_version=VERSION)[1][0]["values"]


def test_regulatory_quarter_follows_the_sec_balance_date():
    facts = [*standard_facts(), regulatory("CET1_CAPITAL", 90, period="2026-03-31"),
             regulatory("RISK_WEIGHTED_ASSETS", 600, period="2026-03-31")]
    row = prepare(bank_section(*facts))
    assert row["regulatory_period_end"] == "2026-06-30" and row["values"]["CET1_CAPITAL"] == 60


def payout_section(*extra, profile="BANK"):
    doc = bank_section(*standard_facts())
    item = doc["inputs"][0]
    item["profile"] = profile
    doc["request"]["mappingVersion"] = "sec-us-gaap-v3"
    item["facts"] += [fact("2025-07-01", "2026-06-30", 30, "COMMON_DIVIDENDS"),
                      fact("2025-07-01", "2026-06-30", 20, "COMMON_REPURCHASES"), *extra]
    return doc


def test_no_reported_issuance_is_assumed_zero_for_banks_only():
    row = prepare(payout_section())
    assert row["values"]["STOCK_ISSUANCE_TTM"] == 0
    evidence = row["provenance"]["STOCK_ISSUANCE_TTM"]
    assert evidence["derivation"] == ASSUMED_ZERO_ISSUANCE
    assert evidence["source_ids"] == ["COMMON_DIVIDENDS:2025-07-01:2026-06-30",
                                      "COMMON_REPURCHASES:2025-07-01:2026-06-30"]
    assert evidence["period_end"] == "2026-06-30"
    general = prepare(payout_section(profile="GENERAL"))
    assert "STOCK_ISSUANCE_TTM" not in general["values"]
    # Mappings without the common issuance concept (v1, v2) never imply a zero.
    older = payout_section()
    older["request"]["mappingVersion"] = "sec-us-gaap-v2"
    assert "STOCK_ISSUANCE_TTM" not in prepare(older)["values"]


def test_reported_issuance_is_never_replaced_by_zero():
    reported = prepare(payout_section(fact("2025-07-01", "2026-06-30", 5, "STOCK_ISSUANCE")))
    assert reported["values"]["STOCK_ISSUANCE_TTM"] == 5
    assert "derivation" not in reported["provenance"]["STOCK_ISSUANCE_TTM"]
    # A reported quarter that cannot form a TTM stays missing.
    partial = prepare(payout_section(fact("2026-04-01", "2026-06-30", 5, "STOCK_ISSUANCE")))
    assert "STOCK_ISSUANCE_TTM" not in partial["values"]
    # Not known at the cutoff: the later report does not count, zero is assumed.
    late = prepare(payout_section(fact("2025-07-01", "2026-06-30", 5, "STOCK_ISSUANCE",
                                       available="2026-10-01T00:00:00Z")))
    assert late["provenance"]["STOCK_ISSUANCE_TTM"]["derivation"] == ASSUMED_ZERO_ISSUANCE
    # Without both dividends and repurchases no zero is assumed.
    doc = payout_section()
    doc["inputs"][0]["facts"] = [f for f in doc["inputs"][0]["facts"]
                                 if f["metric"] != "COMMON_REPURCHASES"]
    assert "STOCK_ISSUANCE_TTM" not in prepare(doc)["values"]


def test_negative_reported_issuance_is_floored_at_zero_for_every_profile():
    for profile in ("BANK", "GENERAL"):
        row = prepare(payout_section(fact("2025-07-01", "2026-06-30", -7, "STOCK_ISSUANCE"),
                                     profile=profile))
        assert row["values"]["STOCK_ISSUANCE_TTM"] == 0
        evidence = row["provenance"]["STOCK_ISSUANCE_TTM"]
        assert evidence["derivation"] == FLOORED_NEGATIVE_ISSUANCE
        assert evidence["reported_value"] == -7
        assert evidence["source_ids"] == ["STOCK_ISSUANCE:2025-07-01:2026-06-30"]
    # Positive and zero reported values are kept as reported.
    for value in (0, 5):
        row = prepare(payout_section(fact("2025-07-01", "2026-06-30", value, "STOCK_ISSUANCE")))
        assert row["values"]["STOCK_ISSUANCE_TTM"] == value
        assert "derivation" not in row["provenance"]["STOCK_ISSUANCE_TTM"]
    # Preparation v4 (model 1.5.0) keeps the reported negative value.
    doc = payout_section(fact("2025-07-01", "2026-06-30", -7, "STOCK_ISSUANCE"), profile="GENERAL")
    older = from_cross_section(doc, preprocessing_version="canonical-preparation-v4")[1][0]
    assert older["values"]["STOCK_ISSUANCE_TTM"] == -7


def test_v16_golden_and_earlier_versions_unchanged():
    prepared = json.loads((FIXTURE / "prepared.json").read_text())
    expected = json.loads((FIXTURE / "expected.json").read_text())
    assert score(copy.deepcopy(prepared["rows"]), as_of=prepared["as_of"],
                 version="1.6.0") == expected
    assert score(list(reversed(copy.deepcopy(prepared["rows"]))), as_of=prepared["as_of"],
                 version="1.6.0") == expected
    banks = [r for r in expected["rows"] if r["profile"] == "BANK"]
    assert {r["metrics"]["cet1"]["cohort"] for r in banks if r["eligible"]
            and "cet1" in r["metrics"]} == {"PROFILE:BANK"}
    assert sum(r["reasons"] == ["CET1_REQUIREMENT_BREACH"] for r in banks) == 1
    assert any(set(r["metrics"]) == {"momentum"} and r["eligible"] for r in banks)
    missing = [r for r in banks if "LIMITATION:MISSING_TANGIBLE_COMMON_EQUITY" in r["warnings"]]
    assert len(missing) == 1 and missing[0]["eligible"]
    assert missing[0]["metrics"]["tangible_book"]["clipped_z"] is None
    assumed = [r for r in banks if "LIMITATION:ASSUMED_ZERO_STOCK_ISSUANCE" in r["warnings"]]
    assert len(assumed) == 1 and assumed[0]["metrics"]["net_payout"]["raw"] is not None
    floored = [r for r in expected["rows"]
               if "LIMITATION:NEGATIVE_STOCK_ISSUANCE_FLOORED" in r["warnings"]]
    assert [r["profile"] for r in floored] == ["BANK"] and floored[0]["eligible"]
    source = {r["instrument_id"]: r for r in prepared["rows"]}[floored[0]["instrument_id"]]
    assert source["values"]["STOCK_ISSUANCE_TTM"] == 0
    assert source["provenance"]["STOCK_ISSUANCE_TTM"]["reported_value"] < 0
    # The same rows under 1.5.0 keep banks on price momentum only.
    old = score(copy.deepcopy(prepared["rows"]), as_of=prepared["as_of"], version="1.5.0")
    assert all(set(r["metrics"]) <= {"momentum"} for r in old["rows"] if r["profile"] == "BANK")
