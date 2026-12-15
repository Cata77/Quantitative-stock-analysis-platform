"""P4: model 1.8.0 = 1.7.0 on SEC mapping sec-us-gaap-v4 (preparation v7)."""

import copy
import json
from pathlib import Path

import pytest
from test_bank_v6 import full_history, repurchases, v6_section
from test_model_periods import section

from quant_research.model.bank import ASSUMED_ZERO_ISSUANCE, POLICY_V7, VERSION_V6, VERSION_V7
from quant_research.model.flexible import manifest
from quant_research.model.periods import from_cross_section
from quant_research.publication.certification import certify

FIXTURES = Path(__file__).parents[1] / "fixtures"


def prepare(doc, mapping, version):
    doc = copy.deepcopy(doc)
    doc["request"]["mappingVersion"] = mapping
    return from_cross_section(doc, preprocessing_version=version)[1][0]


def test_the_manifest_changes_only_the_mapping_and_the_preparation():
    new, old = manifest("1.8.0"), manifest("1.7.0")
    assert {k for k in new if new[k] != old[k]} == {
        "version", "preparation_version", "bank_policy", "input_contract"}
    assert {k for k in new["bank_policy"] if new["bank_policy"][k] != old["bank_policy"][k]} == {
        "sec_mapping", "issuance_mappings", "floored_negative_issuance"}
    assert {k for k in new["input_contract"]
            if new["input_contract"][k] != old["input_contract"][k]} == {"profile_support"}
    assert new["preparation_version"] == VERSION_V7
    assert new["bank_policy"]["sec_mapping"] == "sec-us-gaap-v4"
    for key in ("cet1_minimum", "capital_conservation_buffer", "requirement_window_days",
                "missing_stock_issuance", "issuance_mappings", "negative_stock_issuance",
                "regulatory_mapping"):
        assert new["bank_policy"][key] == POLICY_V7[key]


def test_general_rows_are_prepared_as_in_v6():
    doc = section()
    assert prepare(doc, "sec-us-gaap-v4", VERSION_V7) == prepare(doc, "sec-us-gaap-v4", VERSION_V6)


def test_a_bank_row_differs_from_v6_only_by_the_manifest_its_rules_name():
    doc = v6_section(*full_history(), sec=[repurchases()])
    old = prepare(doc, "sec-us-gaap-v3", VERSION_V6)
    new = prepare(doc, "sec-us-gaap-v4", VERSION_V7)
    assert new["values"] == old["values"]
    assert old["provenance"]["STOCK_ISSUANCE_TTM"]["derivation"] == ASSUMED_ZERO_ISSUANCE
    renamed = json.loads(json.dumps(old).replace("manifest:1.7.0:", "manifest:1.8.0:"))
    assert new == renamed != old


@pytest.mark.parametrize("mapping,version", [("sec-us-gaap-v4", VERSION_V6),
                                             ("sec-us-gaap-v3", VERSION_V7)])
def test_zero_issuance_is_assumed_only_on_the_mapping_of_the_preparation(mapping, version):
    row = prepare(v6_section(*full_history(), sec=[repurchases()]), mapping, version)
    assert "STOCK_ISSUANCE_TTM" not in row["values"]


def test_the_fixture_scores_as_1_7_and_certifies():
    old, new = (json.loads((FIXTURES / f"model-v{v}/expected.json").read_text(encoding="utf-8"))
                for v in ("1.7", "1.8"))
    assert new["model_version"] == "1.8.0"
    assert new["rows"] == old["rows"]
    assert certify("1.8.0").implementation_version == "python-flexible-1.8.0"
