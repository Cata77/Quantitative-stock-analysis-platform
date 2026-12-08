"""P3 banks: preparation v6 (bank accounting from the FR Y-9C) and model 1.7.0."""

import copy
from datetime import UTC, date, datetime
from uuid import UUID

import pytest
from test_bank_model import bank_section, regulatory, standard_facts
from test_model_periods import fact, section

from quant_research.model.bank import (
    ASSUMED_ZERO_ISSUANCE,
    POLICY_V6,
    VERSION,
    VERSION_V6,
    Y9C_COMMON_EQUITY,
    Y9C_NET_INCOME_COMMON,
    Y9C_TTM,
)
from quant_research.model.flexible import manifest
from quant_research.model.periods import from_cross_section
from quant_research.publication.inputs import ScoringRequest

AVAILABLE = "2026-08-20T00:00:00Z"


def y9c(metric, value, period="2026-06-30"):
    return regulatory(metric, value, period=period, available=AVAILABLE)


def accounting(period="2026-06-30", income=900.0, preferred_dividends=50.0, dividends=300.0):
    return [y9c("REGULATORY_TOTAL_ASSETS", 10000, period),
            y9c("HOLDING_COMPANY_EQUITY", 1200, period),
            y9c("PERPETUAL_PREFERRED_EQUITY", 100, period),
            y9c("REGULATORY_GOODWILL", 150, period),
            y9c("REGULATORY_OTHER_INTANGIBLES", 30, period),
            y9c("NET_INCOME_HOLDING_COMPANY_YTD", income, period),
            y9c("PREFERRED_DIVIDENDS_DECLARED_YTD", preferred_dividends, period),
            y9c("COMMON_DIVIDENDS_DECLARED_YTD", dividends, period)]


def full_history():
    """Report 2026-06-30 with the 2025-12-31 year and the 2025-06-30 prior half-year."""
    return [*standard_facts(), *accounting(),
            *accounting("2025-12-31", income=1700, preferred_dividends=100, dividends=560),
            *accounting("2025-06-30", income=800, preferred_dividends=50, dividends=280)]


def v6_section(*facts, sec=()):
    doc = bank_section(*facts)
    doc["request"]["mappingVersion"] = "sec-us-gaap-v3"
    doc["inputs"][0]["facts"] += list(sec)
    return doc


def prepare(doc, version=VERSION_V6):
    return from_cross_section(doc, preprocessing_version=version)[1][0]


def repurchases(end="2026-06-30", value=200):
    """A direct annual SEC repurchase fact ending at ``end``."""
    last = date.fromisoformat(end)
    start = date.fromordinal(last.replace(year=last.year - 1).toordinal() + 1)
    return fact(start.isoformat(), end, value, "COMMON_REPURCHASES")


def test_bank_accounting_comes_from_the_fr_y9c_report():
    row = prepare(v6_section(*full_history(), sec=[repurchases()]))
    values, evidence = row["values"], row["provenance"]
    assert row["period_end"] == "2026-06-30" and row["filing_date"] == "2026-08-20"
    assert values["TOTAL_ASSETS"] == 10000 and values["TOTAL_ASSETS_PRIOR"] == 10000
    assert evidence["TOTAL_ASSETS_PRIOR"]["period_end"] == "2025-06-30"
    assert values["COMMON_EQUITY"] == 1100
    assert evidence["COMMON_EQUITY"]["derivation"] == Y9C_COMMON_EQUITY
    assert values["GOODWILL"] == 150 and values["INTANGIBLES"] == 30
    # TTM = YTD 2026-06-30 + year 2025 - YTD 2025-06-30.
    assert values["NET_INCOME_TTM"] == 900 + 1700 - 800
    assert evidence["NET_INCOME_TTM"]["derivation"] == Y9C_TTM
    assert evidence["NET_INCOME_TTM"]["source_ids"] == sorted(
        f"y9c:NET_INCOME_HOLDING_COMPANY_YTD:{p}" for p in ("2026-06-30", "2025-12-31",
                                                           "2025-06-30"))
    assert values["NET_INCOME_COMMON_TTM"] == (900 + 1700 - 800) - (50 + 100 - 50)
    assert evidence["NET_INCOME_COMMON_TTM"]["derivation"] == Y9C_NET_INCOME_COMMON
    assert values["COMMON_DIVIDENDS_TTM"] == 300 + 560 - 280
    assert all(evidence[k]["period_end"] == "2026-06-30" and evidence[k]["unit"] == "USD"
               for k in ("TOTAL_ASSETS", "COMMON_EQUITY", "NET_INCOME_TTM",
                         "COMMON_DIVIDENDS_TTM"))
    # Repurchases stay on SEC; no issuance reported, so the v3 zero rule applies.
    assert values["COMMON_REPURCHASES_TTM"] == 200
    assert values["STOCK_ISSUANCE_TTM"] == 0
    assert evidence["STOCK_ISSUANCE_TTM"]["derivation"] == ASSUMED_ZERO_ISSUANCE
    assert row["profile_supported"] and row["values"]["CET1_CAPITAL"] == 60


def test_december_report_uses_the_year_to_date_directly():
    facts = [*[regulatory(f["metric"], f["value"], f.get("unit", "USD"), period="2025-12-31",
                          available=AVAILABLE) for f in standard_facts()],
             *accounting("2025-12-31", income=1700),
             *accounting("2024-12-31", income=1500)]
    doc = v6_section(*facts)
    row = prepare(doc)
    assert row["period_end"] == "2025-12-31" and row["values"]["NET_INCOME_TTM"] == 1700
    assert row["provenance"]["TOTAL_ASSETS_PRIOR"]["period_end"] == "2024-12-31"


def test_missing_prior_reports_leave_only_the_flow_metrics_missing():
    row = prepare(v6_section(*standard_facts(), *accounting()))
    for key in ("NET_INCOME_TTM", "NET_INCOME_COMMON_TTM", "COMMON_DIVIDENDS_TTM",
                "TOTAL_ASSETS_PRIOR"):
        assert key not in row["values"]
        assert row["preparation_diagnostics"][key] == "FR_Y9C_ITEM_NOT_AVAILABLE"
    assert row["values"]["COMMON_EQUITY"] == 1100 and row["values"]["TOTAL_ASSETS"] == 10000


def test_sec_balances_are_replaced_even_at_a_newer_sec_date():
    doc = v6_section(*full_history(),
                     sec=[repurchases(), repurchases("2026-09-30", 999),
                          fact(None, "2026-09-30", 123456, "TOTAL_ASSETS")])
    row = prepare(doc)
    assert row["period_end"] == "2026-06-30"
    assert row["values"]["TOTAL_ASSETS"] == 10000
    assert row["values"]["COMMON_REPURCHASES_TTM"] == 200


def test_a_late_fr_y9c_report_is_not_used_before_it_is_available():
    late = [regulatory(f["metric"], f["value"], f.get("unit", "USD"), period="2026-09-30",
                       available="2026-10-01T00:00:00Z") for f in accounting("2026-09-30")]
    row = prepare(v6_section(*full_history(), *late))
    assert row["period_end"] == "2026-06-30"


def test_other_profiles_are_prepared_as_in_v5():
    doc = section()
    doc["request"]["mappingVersion"] = "sec-us-gaap-v3"
    assert prepare(copy.deepcopy(doc)) == prepare(copy.deepcopy(doc), VERSION)


def test_manifest_1_7_repeats_the_v6_policy():
    contract = manifest("1.7.0")
    assert contract["preparation_version"] == VERSION_V6
    assert contract["bank_policy"]["regulatory_mapping"] == POLICY_V6["regulatory_mapping"]
    for key in ("cet1_minimum", "capital_conservation_buffer", "requirement_window_days",
                "missing_stock_issuance", "issuance_mappings", "negative_stock_issuance"):
        assert contract["bank_policy"][key] == POLICY_V6[key]
    old = manifest("1.6.0")
    for key in ("profiles", "formula_contract", "preprocessing", "weights", "eligibility"):
        assert contract[key] == old[key]


def request(**extra):
    moment = datetime(2026, 12, 4, 21, tzinfo=UTC)
    return ScoringRequest(
        score_date=date(2026, 12, 4), market_cutoff=moment,
        knowledge_cutoff=datetime(2026, 12, 7, 14, tzinfo=UTC),
        sp500_snapshot=UUID(int=1), nasdaq100_snapshot=UUID(int=2), raw_dataset=UUID(int=3),
        adjusted_dataset=UUID(int=4), adjustment_basis=date(2026, 12, 7),
        classification_version=UUID(int=5), mapping_version="sec-us-gaap-v3",
        required_metrics=("TOTAL_ASSETS",), timing_policy="CURRENT_SNAPSHOT_V1", **extra)


def test_requests_name_the_regulatory_mapping_only_when_set():
    old = request()
    assert "regulatoryMapping" not in old.to_json()
    assert old.parameters()["regulatoryMapping"] == "ffiec-y9c-v1"
    new = request(regulatory_mapping="ffiec-y9c-v2")
    assert new.to_json()["regulatoryMapping"] == "ffiec-y9c-v2"
    assert ScoringRequest.from_json(new.to_json()) == new
    assert ScoringRequest.from_json(old.to_json()) == old
    with pytest.raises(ValueError):
        request(regulatory_mapping="ffiec-y9c-v9")
