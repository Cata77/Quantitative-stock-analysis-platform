"""P3 banks: preparation v5 (FR Y-9C inputs) and model 1.6.0."""

import copy
import json
from pathlib import Path

from test_model_periods import section

from quant_research.model.bank import POLICY, VERSION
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
    for key in ("cet1_minimum", "capital_conservation_buffer", "requirement_window_days"):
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
    # The same rows under 1.5.0 keep banks on price momentum only.
    old = score(copy.deepcopy(prepared["rows"]), as_of=prepared["as_of"], version="1.5.0")
    assert all(set(r["metrics"]) <= {"momentum"} for r in old["rows"] if r["profile"] == "BANK")
