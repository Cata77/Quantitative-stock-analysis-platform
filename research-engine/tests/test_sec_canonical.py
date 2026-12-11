"""SEC companyfacts port (P4 history): the Java parser, reconciliation and fact rules."""

import copy
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from quant_research import sec_canonical as sec
from quant_research.publication import canonical_json

CIK, ACCESSION = "0000320193", "0000320193-23-000106"
START, THROUGH = date(2023, 1, 1), date(2023, 12, 31)


def catalog(**changes):
    rows = {"accessionNumber": [ACCESSION], "filingDate": ["2023-11-03"],
            "reportDate": ["2023-09-30"], "acceptanceDateTime": ["2023-11-03T12:00:00.000Z"],
            "form": ["10-K"], "primaryDocument": ["aapl-20230930.htm"], "size": [1234]}
    rows.update(changes)
    return rows


def value(concept="Revenues", val=383285000000, unit="USD", start="2022-09-25",
          end="2023-09-30", **extra):
    row = {"accn": ACCESSION, "filed": "2023-11-03", "form": "10-K", "end": end, "val": val,
           "fy": 2023, "fp": "FY", **extra}
    if start is not None:
        row["start"] = start
    return concept, unit, row


def company(*values, taxonomy="us-gaap"):
    facts: dict = {}
    for concept, unit, row in values:
        facts.setdefault(taxonomy, {}).setdefault(concept, {"units": {}})["units"].setdefault(
            unit, []).append(row)
    return {"cik": 320193, "facts": facts}


def parse(raw, catalogs=None, concepts=("us-gaap:Revenues",), mapping="sec-us-gaap-v3"):
    return sec.parse(CIK, raw, catalogs or [catalog()], START, THROUGH, "3571", set(concepts),
                     mapping)


def test_parses_the_known_annual_value_with_edgar_acceptance_time():
    (filing,) = parse(company(value()))
    assert filing.accession == ACCESSION and filing.form == "10-K"
    assert filing.accepted_at == datetime(2023, 11, 3, 12, tzinfo=UTC)
    assert filing.fiscal_period_end == date(2023, 9, 30)
    (fact,) = filing.facts
    assert fact.value == Decimal("383285000000") and fact.start == date(2022, 9, 25)
    assert fact.context == {"accn": ACCESSION, "filed": "2023-11-03", "form": "10-K",
                            "fy": 2023, "fp": "FY"}


def test_unmapped_concepts_other_forms_and_values_outside_the_window_are_skipped():
    raw = company(value(), value("Other"), value(form="8-K"), value(filed="2022-12-30"))
    (filing,) = parse(raw)
    assert [f.concept for f in filing.facts] == ["Revenues"]
    assert parse(company(value(form="8-K")), catalogs=[catalog(form=["8-K"])]) == []
    assert sec.parse(CIK, company(value()), [catalog()], date(2024, 1, 1), date(2024, 12, 31),
                     "3571", {"us-gaap:Revenues"}, "sec-us-gaap-v3") == []


def test_ragged_columns_orphan_facts_and_other_issuers_fail_like_java():
    with pytest.raises(sec.SecDataError, match="ragged"):
        parse(company(value()), catalogs=[catalog(form=[])])
    with pytest.raises(sec.SecDataError, match="absent"):
        parse(company(value()), catalogs=[{"accessionNumber": []}])
    with pytest.raises(sec.SecDataError, match="identity mismatch"):
        parse(company(value(form="10-Q")), catalogs=[catalog(form=["10-Q"],
                                                             filingDate=["2023-11-04"])])
    with pytest.raises(sec.SecDataError, match="differs"):
        sec.parse("0000000001", company(value()), [catalog()], START, THROUGH, "", set(),
                  "sec-us-gaap-v3")
    with pytest.raises(sec.SecDataError, match="unknown mapping"):
        parse(company(value()), mapping="sec-us-gaap-v4")
    with pytest.raises(sec.SecDataError, match="conflicting"):
        parse(company(value()), catalogs=[catalog(), catalog(size=[1])])


def test_the_historical_collection_leaves_out_only_the_inconsistent_filing():
    other = "0000320193-23-000077"
    two = catalog(accessionNumber=[ACCESSION, other], filingDate=["2023-11-03", "2023-08-04"],
                  reportDate=["2023-09-30", "2023-07-01"],
                  acceptanceDateTime=["2023-11-03T12:00:00.000Z", "2023-08-04T12:00:00.000Z"],
                  form=["10-K", "10-Q/A"], primaryDocument=["a.htm", "q.htm"], size=[1, 2])
    orphan = "0000320193-23-000001"
    raw = company(value(), value(accn=other, form="10-Q", filed="2023-08-04", start="2023-04-02",
                                 end="2023-07-01"),
                  value(accn=orphan, filed="2023-02-03", end="2022-12-31"))
    with pytest.raises(sec.SecDataError):
        parse(raw, catalogs=[two])
    rejected: dict[str, str] = {}
    filings = sec.parse(CIK, raw, [two], START, THROUGH, "3571", {"us-gaap:Revenues"},
                        "sec-us-gaap-v3", rejected)
    assert [f.accession for f in filings] == [ACCESSION]
    assert rejected == {
        other: "fact/submission identity mismatch (fact 10-Q filed 2023-08-04, submissions "
               "10-Q/A filed 2023-08-04)",
        orphan: "fact accession absent from submissions history (fact 10-K filed 2023-02-03)"}


def test_amendment_points_to_the_latest_earlier_original_and_keeps_its_own_facts():
    amendment = catalog(accessionNumber=["0000320193-23-000107"], form=["10-K/A"],
                        filingDate=["2023-11-04"],
                        acceptanceDateTime=["2023-11-04T12:00:00.000Z"])
    filings = parse(company(value()), catalogs=[catalog(), amendment])
    assert [f.accession for f in filings] == [ACCESSION, "0000320193-23-000107"]
    assert filings[1].amends_accession == ACCESSION and filings[1].facts == ()


def test_preferred_aware_mappings_keep_every_preferred_stock_concept():
    raw = company(value("PreferredStockSharesOutstanding", 0, "shares", start=None))
    assert parse(raw, concepts=(), mapping="sec-us-gaap-v1")[0].facts == ()
    (v2,) = parse(raw, concepts=(), mapping="sec-us-gaap-v2")
    (v3,) = parse(raw, concepts=(), mapping="sec-us-gaap-v3")
    assert [f.identity() for f in v2.facts] == [f.identity() for f in v3.facts]
    assert v3.facts[0].value == 0 and sec.parser_version("sec-us-gaap-v3") == "sec-companyfacts-v2"
    assert sec.parser_version("sec-us-gaap-v1") == "sec-companyfacts-v1"


def test_decimals_are_normalized_like_the_java_map_round_trip():
    raw = company(value(val=Decimal("1000.0")), value(val=Decimal("0.50"), end="2023-06-30"))
    (filing,) = parse(raw)
    assert [str(f.value) for f in filing.facts] == ["0.5", "1000"]
    assert sec.normalize({"a": [Decimal("2.500"), Decimal("7E+1"), "x"]}) == {"a": [
        Decimal("2.5"), 70, "x"]}


def test_facts_are_deduplicated_and_ordered_by_their_jackson_serialization():
    raw = company(value(), value(), value(end="2023-06-30", start="2022-12-25"))
    (filing,) = parse(raw)
    assert len(filing.facts) == 2
    assert filing.facts[0].serialized() < filing.facts[1].serialized()
    assert filing.facts[0].serialized().startswith(
        '{"taxonomy":"us-gaap","concept":"Revenues","start":"2022-09-25"')


def test_revision_hash_is_the_canonical_payload_and_fact_hash_sorts_the_context():
    (filing,) = parse(company(value()))
    payload = filing.payload()
    assert payload["acceptedAt"] == "2023-11-03T12:00:00Z"
    assert sec.revision_hash(filing) == canonical_json.sha256(canonical_json.write(payload))
    fact = filing.facts[0]
    shuffled = sec.Fact(fact.taxonomy, fact.concept, fact.start, fact.end, fact.unit,
                        fact.value, {}, dict(reversed(list(fact.context.items()))))
    assert sec.fact_hash(shuffled) == sec.fact_hash(fact)


def test_filing_and_fact_records_validate_like_java():
    (filing,) = parse(company(value()))
    with pytest.raises(sec.SecDataError, match="dates"):
        sec.Filing(**{**filing.__dict__, "fiscal_period_end": date(2023, 11, 4)})
    with pytest.raises(sec.SecDataError, match="identity"):
        sec.Filing(**{**filing.__dict__, "accession": "bad"})
    with pytest.raises(sec.SecDataError, match="concept"):
        sec.Fact("us gaap", "X", None, date(2023, 1, 1), "USD", Decimal(1), {}, {})
    with pytest.raises(sec.SecDataError, match="interval"):
        sec.Fact("us-gaap", "X", date(2023, 2, 1), date(2023, 1, 1), "USD", Decimal(1), {}, {})


# --- common equity --------------------------------------------------------------------------

def equity_filing(*facts, mapping="sec-us-gaap-v2"):
    (filing,) = parse(company(value("StockholdersEquity", 100, start=None),
                              value("PreferredStockValue", 0, start=None),
                              value("PreferredStockSharesOutstanding", 0, "shares", start=None),
                              *facts),
                      concepts=("us-gaap:StockholdersEquity", "us-gaap:CommonStockholdersEquity"),
                      mapping=mapping)
    return filing


def test_common_equity_is_derived_only_for_preferred_aware_mappings():
    assert sec.common_equity(equity_filing(mapping="sec-us-gaap-v1")) == []
    (derived,) = sec.common_equity(equity_filing())
    assert derived.taxonomy == "quant-reconciled" and derived.value == 100
    assert derived.context["reconciliationVersion"] == sec.RECONCILIATION_VERSION
    assert len(derived.context["sourceFactHashes"]) == 3
    (v3,) = sec.common_equity(equity_filing(mapping="sec-us-gaap-v3"))
    assert v3.identity() == derived.identity()


@pytest.mark.parametrize("extra", [
    value("PreferredStockSharesIssued", 1, "shares", start=None),
    value("PreferredStockValue", 1, start=None),
    value("StockholdersEquity", 101, start=None),
    value("CommonStockholdersEquity", 90, start=None),
    value("PreferredStockSharesOutstanding", 0, "USD", start=None),
    value("PreferredStockRedemptionAmount", 5, start=None),
])
def test_nonzero_conflicting_or_direct_evidence_is_never_substituted(extra):
    assert sec.common_equity(equity_filing(extra)) == []


def test_missing_evidence_or_dimensions_block_the_derivation():
    filing = equity_filing()
    for index in range(3):
        facts = list(filing.facts)
        del facts[index]
        assert sec.common_equity(sec.Filing(**{**filing.__dict__, "facts": tuple(facts)})) == []
    dimensioned = [copy.copy(f) for f in filing.facts]
    shares = dimensioned[1]
    dimensioned[1] = sec.Fact(shares.taxonomy, shares.concept, None, shares.end, shares.unit,
                              shares.value, {"class": "A"}, shares.context)
    assert sec.common_equity(sec.Filing(**{**filing.__dict__,
                                           "facts": tuple(dimensioned)})) == []


# --- fact rules -----------------------------------------------------------------------------

MAPPINGS = {
    "us-gaap:Revenues": sec.Mapping("REVENUE", "USD", Decimal(1), 2, "DURATION",
                                    date(2009, 1, 1), None),
    "us-gaap:Assets": sec.Mapping("TOTAL_ASSETS", "USD", Decimal(1), 1, "INSTANT",
                                  date(2009, 1, 1), date(2023, 1, 1)),
    "dei:EntityCommonStockSharesOutstanding": sec.Mapping(
        "SHARES_OUTSTANDING", "shares", Decimal(1), 1, "INSTANT", date(2009, 1, 1), None),
    "quant-reconciled:CommonEquityZeroPreferredV1": sec.Mapping(
        "COMMON_EQUITY", "USD", Decimal(1), 10, "INSTANT", date(2009, 1, 1), None),
}


def test_quality_states_follow_the_store_rules():
    (filing,) = parse(company(value(), value("Revenues", unit="EUR"),
                              value("Revenues", start=None, end="2023-06-30"),
                              value("Revenues", end="2023-12-01", start="2023-01-01"),
                              value("Assets", start=None), value("Unknown"),
                              value("Revenues", end="2023-03-31", start="2023-01-01",
                                    dimensions={"axis": "member"})),
                      concepts=("us-gaap:Revenues", "us-gaap:Assets", "us-gaap:Unknown"))
    states = {(f.fact.concept, f.fact.unit, str(f.fact.end)): f.quality
              for f in sec.canonical_facts(filing, MAPPINGS)}
    assert states == {
        ("Revenues", "USD", "2023-09-30"): "VALID",
        ("Revenues", "EUR", "2023-09-30"): "INVALID_UNIT",
        ("Revenues", "USD", "2023-06-30"): "INVALID_PERIOD",
        ("Revenues", "USD", "2023-12-01"): "INVALID_PERIOD",
        ("Assets", "USD", "2023-09-30"): "UNMAPPED",
        ("Unknown", "USD", "2023-09-30"): "UNMAPPED",
        ("Revenues", "USD", "2023-03-31"): "UNSUPPORTED_DIMENSIONS",
    }


def test_valid_values_are_multiplied_and_negative_share_counts_rejected():
    raw = company(value("EntityCommonStockSharesOutstanding", -5, "shares", start=None),
                  taxonomy="dei")
    (filing,) = parse(raw, concepts=("dei:EntityCommonStockSharesOutstanding",))
    (row,) = sec.canonical_facts(filing, MAPPINGS)
    assert row.quality == "INVALID_SIGN" and row.numeric_value is None
    scaled = {**MAPPINGS, "us-gaap:Revenues": sec.Mapping("REVENUE", "USD", Decimal(1000), 2,
                                                          "DURATION", date(2009, 1, 1), None)}
    (revenue,) = sec.canonical_facts(parse(company(value(val=7)))[0], scaled)
    assert revenue.numeric_value == 7000 and revenue.priority == 2 and revenue.metric == "REVENUE"
    (unmapped,) = sec.canonical_facts(parse(company(value()))[0], {})
    assert unmapped.priority == 999 and unmapped.metric is None


def test_reconciled_fact_is_added_and_a_provider_reconciliation_rejected():
    rows = sec.canonical_facts(equity_filing(), MAPPINGS)
    reconciled = [r for r in rows if r.fact.taxonomy == "quant-reconciled"]
    assert len(reconciled) == 1 and reconciled[0].metric == "COMMON_EQUITY"
    hashes = {r.source_hash for r in rows}
    assert set(reconciled[0].fact.context["sourceFactHashes"]) <= hashes
    filing = equity_filing()
    forged = sec.Filing(**{**filing.__dict__, "facts": (*filing.facts, reconciled[0].fact)})
    with pytest.raises(sec.SecDataError, match="consumer-owned"):
        sec.canonical_facts(forged, MAPPINGS)


@pytest.mark.parametrize(("sic", "facts", "expected"), [
    ("", 3, ("UNKNOWN", "MODEL_NOT_SUPPORTED", "MISSING_BUSINESS_CLASSIFICATION")),
    ("6798", 3, ("EQUITY_REIT", "MODEL_NOT_SUPPORTED", "NO_VALIDATED_FFO_AFFO_RECONCILIATION")),
    ("6311", 3, ("INSURER", "MODEL_NOT_SUPPORTED",
                 "NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS")),
    ("6021", 3, ("FINANCIAL", "MODEL_NOT_SUPPORTED",
                 "REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR")),
    ("3571", 3, ("GENERAL", "FACTS_AVAILABLE",
                 "Factor coverage must be checked at the score cutoff")),
    ("3571", 0, ("GENERAL", "MODEL_NOT_SUPPORTED", "NO_MAPPED_FACTS")),
])
def test_profile_rule_matches_the_collector(sic, facts, expected):
    assert sec.profile(sic, facts) == expected
