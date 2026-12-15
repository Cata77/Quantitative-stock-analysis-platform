"""P4: model 1.9.0 = 1.8.0 on SEC mapping v5, with omitted zero balances (preparation v8)."""

import copy
import json
from pathlib import Path

import pytest
from test_bank_v6 import full_history, repurchases, v6_section
from test_model_periods import fact, section

from quant_research.model import balances
from quant_research.model.bank import POLICY_V8, VERSION_V7, VERSION_V8
from quant_research.model.flexible import manifest, score
from quant_research.model.periods import from_cross_section
from quant_research.publication.certification import certify

FIXTURES = Path(__file__).parents[1] / "fixtures"
END = "2026-06-30"


def prepare(doc, mapping="sec-us-gaap-v5", version=VERSION_V8):
    doc = copy.deepcopy(doc)
    doc["request"]["mappingVersion"] = mapping
    return from_cross_section(doc, preprocessing_version=version)[1][0]


def balance(metric, value, end=END, **extra):
    unit = "shares" if metric.startswith("PREFERRED_SHARES") else "USD"
    return {**fact(None, end, value, metric), "unit": unit, **extra}


def company(*facts, parent=600):
    """One GENERAL company with total assets (from the helper) and parent equity."""
    doc = section()
    doc["inputs"][0]["facts"] += [balance("STOCKHOLDERS_EQUITY", parent), *facts]
    return doc


def derivation(row, key):
    return row["provenance"].get(key, {}).get("derivation")


def test_the_manifest_changes_the_mapping_the_preparation_and_the_balance_policy():
    new, old = manifest("1.9.0"), manifest("1.8.0")
    assert {k for k in new if new[k] != old.get(k)} == {
        "version", "preparation_version", "bank_policy", "input_contract", "periods",
        "balance_policy"}
    assert new["preparation_version"] == VERSION_V8
    assert new["bank_policy"]["sec_mapping"] == "sec-us-gaap-v5"
    for key in ("cet1_minimum", "capital_conservation_buffer", "requirement_window_days",
                "missing_stock_issuance", "issuance_mappings", "negative_stock_issuance",
                "regulatory_mapping"):
        assert new["bank_policy"][key] == POLICY_V8[key]
    text = json.dumps(new["balance_policy"])
    for name in (balances.PREFERRED_ZERO_SHARES, balances.PREFERRED_NEVER_REPORTED,
                 balances.MINORITY_PARENT_IS_TOTAL, balances.MINORITY_BALANCE_CLOSES,
                 balances.MINORITY_NEVER_REPORTED, balances.COMMON_IS_PARENT,
                 *balances.ASSUMED.values()):
        assert name in text


def test_v7_leaves_the_balances_missing_and_v8_assumes_zero_when_nothing_shows_one():
    doc = company()
    old = prepare(doc, "sec-us-gaap-v4", VERSION_V7)
    assert not {"PREFERRED_EQUITY", "MINORITY_INTEREST", "COMMON_EQUITY"} & old["values"].keys()
    new = prepare(doc)
    assert new["values"]["PREFERRED_EQUITY"] == new["values"]["MINORITY_INTEREST"] == 0
    assert new["values"]["COMMON_EQUITY"] == 600
    assert derivation(new, "PREFERRED_EQUITY") == balances.PREFERRED_NEVER_REPORTED
    assert derivation(new, "MINORITY_INTEREST") == balances.MINORITY_NEVER_REPORTED
    assert derivation(new, "COMMON_EQUITY") == balances.COMMON_IS_PARENT
    for key in ("PREFERRED_EQUITY", "MINORITY_INTEREST", "COMMON_EQUITY"):
        assert new["provenance"][key]["unit"] == "USD"
        assert new["provenance"][key]["period_end"] == END
        assert new["provenance"][key]["source_ids"]
        assert key not in new["preparation_diagnostics"]


@pytest.mark.parametrize("facts,expected", [
    ([balance("PREFERRED_SHARES_ISSUED", 0)], balances.PREFERRED_ZERO_SHARES),
    ([balance("PREFERRED_SHARES_ISSUED", 0), balance("PREFERRED_SHARES_OUTSTANDING", 5)], None),
    ([balance("PREFERRED_EQUITY", 9, "2025-06-30")], None),
    ([balance("PREFERRED_SHARES_OUTSTANDING", 5, "2025-06-30")], None),
    ([fact("2025-07-01", END, 3, "PREFERRED_DIVIDENDS")], None),
    ([fact("2025-07-01", END, 0, "PREFERRED_DIVIDENDS")], balances.PREFERRED_NEVER_REPORTED),
    # 300 + 600 leave 100 unexplained: it may be preferred stock outside equity.
    ([balance("TOTAL_LIABILITIES", 300), balance("LIABILITIES_AND_EQUITY", 1000)], None),
])
def test_preferred_equity_is_zero_only_without_contrary_evidence(facts, expected):
    row = prepare(company(*facts))
    assert derivation(row, "PREFERRED_EQUITY") == expected
    assert ("PREFERRED_EQUITY" in row["values"]) == (expected is not None)
    assert ("COMMON_EQUITY" in row["values"]) == (expected is not None)


@pytest.mark.parametrize("facts,expected", [
    ([balance("TOTAL_EQUITY", 600)], balances.MINORITY_PARENT_IS_TOTAL),
    ([balance("TOTAL_EQUITY", 610)], None),
    ([balance("TOTAL_LIABILITIES", 400), balance("LIABILITIES_AND_EQUITY", 1000)],
     balances.MINORITY_BALANCE_CLOSES),
    ([balance("TOTAL_LIABILITIES", 390), balance("LIABILITIES_AND_EQUITY", 1000)], None),
    # An older minority interest does not matter once the current balance sheet closes.
    ([balance("MINORITY_INTEREST", 7, "2025-06-30"), balance("TOTAL_EQUITY", 600)],
     balances.MINORITY_PARENT_IS_TOTAL),
    ([balance("MINORITY_INTEREST", 7, "2025-06-30")], None),
    ([balance("TOTAL_EQUITY", 600), balance("REDEEMABLE_MINORITY_INTEREST", 4)], None),
    ([fact("2025-07-01", END, -2, "MINORITY_INCOME")], None),
    ([balance("STOCKHOLDERS_EQUITY", 500, "2025-06-30"),
      balance("TOTAL_EQUITY", 520, "2025-06-30")], None),
])
def test_minority_interest_is_zero_only_when_proven_or_never_reported(facts, expected):
    row = prepare(company(*facts))
    assert derivation(row, "MINORITY_INTEREST") == expected
    assert ("MINORITY_INTEREST" in row["values"]) == (expected is not None)


def test_reported_and_future_facts():
    reported = prepare(company(balance("PREFERRED_EQUITY", 50, filingId="a"),
                               balance("MINORITY_INTEREST", 20)))
    assert reported["values"]["PREFERRED_EQUITY"] == 50
    assert reported["values"]["MINORITY_INTEREST"] == 20
    assert "derivation" not in reported["provenance"]["MINORITY_INTEREST"]
    # Evidence published after the cutoff neither proves nor contradicts anything.
    late = "2026-11-01T00:00:00Z"
    row = prepare(company(balance("PREFERRED_SHARES_ISSUED", 5, availableAt=late),
                          balance("TOTAL_EQUITY", 900, observedAt=late)))
    assert derivation(row, "PREFERRED_EQUITY") == balances.PREFERRED_NEVER_REPORTED
    assert derivation(row, "MINORITY_INTEREST") == balances.MINORITY_NEVER_REPORTED


def test_without_parent_equity_nothing_is_set():
    row = prepare(section())
    assert not {"PREFERRED_EQUITY", "MINORITY_INTEREST", "COMMON_EQUITY"} & row["values"].keys()


def test_bank_rows_differ_from_v7_only_by_the_manifest_their_rules_name():
    doc = v6_section(*full_history(), sec=[repurchases()])
    old, new = prepare(doc, "sec-us-gaap-v4", VERSION_V7), prepare(doc)
    assert new == json.loads(json.dumps(old).replace("manifest:1.8.0:", "manifest:1.9.0:")) != old


def test_the_fixture_scores_as_1_8_and_certifies():
    old, new = (json.loads((FIXTURES / f"model-v{v}/expected.json").read_text(encoding="utf-8"))
                for v in ("1.8", "1.9"))
    assert new["model_version"] == "1.9.0"
    assert new["rows"] == old["rows"]
    assert certify("1.9.0").implementation_version == "python-flexible-1.9.0"


def test_an_assumed_zero_carries_a_limitation_and_a_proven_one_does_not():
    prepared = json.loads((FIXTURES / "model-v1.9/prepared.json").read_text(encoding="utf-8"))
    row = next(r for r in prepared["rows"] if r["profile"] == "GENERAL"
               and {"PREFERRED_EQUITY", "MINORITY_INTEREST"} <= r["provenance"].keys())
    row["provenance"]["PREFERRED_EQUITY"]["derivation"] = balances.PREFERRED_NEVER_REPORTED
    row["provenance"]["MINORITY_INTEREST"]["derivation"] = balances.MINORITY_BALANCE_CLOSES
    for version, expected in (("1.9.0", True), ("1.8.0", False)):
        report = score(copy.deepcopy(prepared["rows"]), as_of=prepared["as_of"], version=version)
        (result,) = [r for r in report["rows"] if r["instrument_id"] == row["instrument_id"]]
        assert ("LIMITATION:ASSUMED_ZERO_PREFERRED_EQUITY" in result["warnings"]) == expected
        assert "LIMITATION:ASSUMED_ZERO_MINORITY_INTEREST" not in result["warnings"]
