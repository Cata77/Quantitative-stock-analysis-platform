"""P4: model 1.10.0 = 1.9.0 on SEC mapping v6, with the long-term debt parts (preparation v9)."""

import copy
import json
from pathlib import Path

import pytest
from test_bank_v6 import full_history, repurchases, v6_section
from test_model_periods import fact, section

from quant_research.model import balances, debt
from quant_research.model.bank import POLICY_V9, VERSION_V8, VERSION_V9
from quant_research.model.flexible import manifest, score
from quant_research.model.periods import from_cross_section
from quant_research.publication.certification import certify

FIXTURES = Path(__file__).parents[1] / "fixtures"
END, PRIOR = "2026-06-30", "2025-06-30"
LEASES_C, LEASES_N = debt.COMBINED[debt.CURRENT], debt.COMBINED[debt.NONCURRENT]


def prepare(doc, mapping="sec-us-gaap-v6", version=VERSION_V9):
    doc = copy.deepcopy(doc)
    doc["request"]["mappingVersion"] = mapping
    return from_cross_section(doc, preprocessing_version=version)[1][0]


def balance(metric, value, end=END, **extra):
    return {**fact(None, end, value, metric), "filingId": "a", **extra}


def company(*facts):
    doc = section()
    doc["inputs"][0]["facts"] += facts
    return doc


def parts(row, suffix=""):
    return {key: (row["values"][key + suffix],
                  row["provenance"][key + suffix].get("derivation"))
            for key in (debt.CURRENT, debt.NONCURRENT) if key + suffix in row["values"]}


def test_the_manifest_changes_the_mapping_the_preparation_and_the_debt_policy():
    new, old = manifest("1.10.0"), manifest("1.9.0")
    assert {k for k in new if new[k] != old.get(k)} == {
        "version", "preparation_version", "bank_policy", "input_contract",
        "debt_policy"}
    assert new["preparation_version"] == VERSION_V9
    assert new["bank_policy"]["sec_mapping"] == "sec-us-gaap-v6"
    for key in ("cet1_minimum", "capital_conservation_buffer", "requirement_window_days",
                "missing_stock_issuance", "issuance_mappings", "negative_stock_issuance",
                "regulatory_mapping"):
        assert new["bank_policy"][key] == POLICY_V9[key]
    text = json.dumps(new["debt_policy"])
    for name in (debt.FROM_TOTAL, debt.WITH_LEASES, debt.TOTAL, *debt.LIMITED.values()):
        assert name in text


@pytest.mark.parametrize("facts,expected", [
    # The missing part from the total.
    ([balance("DEBT_NONCURRENT", 900), balance(debt.TOTAL, 1000)],
     {"DEBT_CURRENT": (100, debt.FROM_TOTAL), "DEBT_NONCURRENT": (900, None)}),
    ([balance("DEBT_CURRENT", 100), balance(debt.TOTAL, 1000)],
     {"DEBT_CURRENT": (100, None), "DEBT_NONCURRENT": (900, debt.FROM_TOTAL)}),
    # A total equal to the part, below it, from another or an unknown filing proves nothing.
    ([balance("DEBT_NONCURRENT", 900), balance(debt.TOTAL, 900)], {"DEBT_NONCURRENT": (900, None)}),
    ([balance("DEBT_NONCURRENT", 900), balance(debt.TOTAL, 800)], {"DEBT_NONCURRENT": (900, None)}),
    ([balance("DEBT_NONCURRENT", 900), balance(debt.TOTAL, 1000, filingId="b")],
     {"DEBT_NONCURRENT": (900, None)}),
    ([balance("DEBT_NONCURRENT", 900, filingId=None), balance(debt.TOTAL, 1000, filingId=None)],
     {"DEBT_NONCURRENT": (900, None)}),
    ([balance(debt.TOTAL, 1000)], {}),
    # The lines combined with finance leases, each for its own part only.
    ([balance(LEASES_C, 110), balance(LEASES_N, 910)],
     {"DEBT_CURRENT": (110, debt.WITH_LEASES), "DEBT_NONCURRENT": (910, debt.WITH_LEASES)}),
    ([balance("DEBT_CURRENT", 100), balance(LEASES_C, 110), balance(LEASES_N, 910)],
     {"DEBT_CURRENT": (100, None), "DEBT_NONCURRENT": (910, debt.WITH_LEASES)}),
    ([balance(LEASES_N, 910)], {"DEBT_NONCURRENT": (910, debt.WITH_LEASES)}),
    ([balance(LEASES_C, 0), balance(LEASES_N, 910)],
     {"DEBT_CURRENT": (0, debt.WITH_LEASES), "DEBT_NONCURRENT": (910, debt.WITH_LEASES)}),
    ([balance(LEASES_C, -5)], {}),
    # The total goes first, because it keeps the definition.
    ([balance("DEBT_NONCURRENT", 900), balance(debt.TOTAL, 1000), balance(LEASES_C, 130)],
     {"DEBT_CURRENT": (100, debt.FROM_TOTAL), "DEBT_NONCURRENT": (900, None)}),
    # The combined noncurrent line is the whole debt: adding the current part counts it twice.
    ([balance(LEASES_C, 110), balance(LEASES_N, 1000), balance(debt.TOTAL, 1000)],
     {"DEBT_CURRENT": (110, debt.WITH_LEASES)}),
    ([balance(LEASES_C, 0), balance(LEASES_N, 1000), balance(debt.TOTAL, 1000)],
     {"DEBT_CURRENT": (0, debt.WITH_LEASES), "DEBT_NONCURRENT": (1000, debt.WITH_LEASES)}),
])
def test_the_missing_parts(facts, expected):
    assert parts(prepare(company(*facts))) == expected


def test_v8_ignores_the_new_metrics_and_both_dates_are_filled_by_v9():
    doc = company(balance(LEASES_C, 110), balance(LEASES_N, 910),
                  balance("DEBT_NONCURRENT", 700, PRIOR), balance(debt.TOTAL, 800, PRIOR))
    old = prepare(doc, "sec-us-gaap-v5", VERSION_V8)
    assert parts(old) == {} and parts(old, "_PRIOR") == {"DEBT_NONCURRENT": (700, None)}
    new = prepare(doc)
    assert parts(new, "_PRIOR") == {"DEBT_CURRENT": (100, debt.FROM_TOTAL),
                                    "DEBT_NONCURRENT": (700, None)}
    evidence = new["provenance"]["DEBT_CURRENT_PRIOR"]
    assert evidence["period_end"] == PRIOR and len(evidence["source_ids"]) == 2
    assert "DEBT_CURRENT_PRIOR" not in new["preparation_diagnostics"]
    # Every other value is the one of v8.
    assert {k: v for k, v in new["values"].items() if k in old["values"]} == old["values"]


def test_facts_after_the_cutoff_and_other_dates_are_not_read():
    late = "2026-11-01T00:00:00Z"
    doc = company(balance(LEASES_C, 110, availableAt=late), balance(LEASES_N, 910, observedAt=late),
                  balance(LEASES_N, 500, "2025-12-31"))
    assert parts(prepare(doc)) == {}


def test_only_general_rows_change():
    doc = company(balance(LEASES_C, 110), balance(LEASES_N, 910))
    doc["inputs"][0]["profile"] = "EQUITY_REIT"
    assert parts(prepare(doc)) == {}
    bank = v6_section(*full_history(), sec=[repurchases()])
    old, new = prepare(bank, "sec-us-gaap-v5", VERSION_V8), prepare(bank)
    assert new == json.loads(json.dumps(old).replace("manifest:1.9.0:", "manifest:1.10.0:")) != old


def test_the_fixture_scores_as_1_9_and_certifies():
    old, new = (json.loads((FIXTURES / f"model-v{v}/expected.json").read_text(encoding="utf-8"))
                for v in ("1.9", "1.10"))
    assert new["model_version"] == "1.10.0"
    assert new["rows"] == old["rows"]
    assert certify("1.10.0").implementation_version == "python-flexible-1.10.0"


def test_a_line_with_leases_carries_a_limitation_and_a_part_from_the_total_does_not():
    prepared = json.loads((FIXTURES / "model-v1.10/prepared.json").read_text(encoding="utf-8"))
    row = next(r for r in prepared["rows"] if r["profile"] == "GENERAL"
               and {"DEBT_CURRENT", "DEBT_NONCURRENT", "MINORITY_INTEREST"}
               <= r["provenance"].keys())
    row["provenance"]["DEBT_CURRENT"]["derivation"] = debt.FROM_TOTAL
    row["provenance"]["MINORITY_INTEREST"]["derivation"] = balances.MINORITY_NEVER_REPORTED

    def warnings(version):
        report = score(copy.deepcopy(prepared["rows"]), as_of=prepared["as_of"], version=version)
        return next(r for r in report["rows"]
                    if r["instrument_id"] == row["instrument_id"])["warnings"]

    limitation = "LIMITATION:DEBT_MAY_INCLUDE_FINANCE_LEASES"
    assert limitation not in warnings("1.10.0")
    assert "LIMITATION:ASSUMED_ZERO_MINORITY_INTEREST" in warnings("1.10.0")
    row["provenance"]["DEBT_NONCURRENT"]["derivation"] = debt.WITH_LEASES
    assert warnings("1.10.0").count(limitation) == 1
    assert limitation not in warnings("1.9.0")
