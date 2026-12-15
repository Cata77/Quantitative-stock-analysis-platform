"""SEC companyfacts canonicalization in Python (P4 history): a port of the collector's rules.

Historical scores need the SEC filings of every former index member. The user decided on
2026-12-11 that history is collected by a separate Python research pipeline; the production
collector and security master stay unchanged. This module reproduces, without I/O, what
market-data-producer does with one SEC bundle (submissions catalogs + companyfacts):

- ``parse``: SecCompanyFactsParser. It keeps the filings of the supported forms filed inside the
  window, with the facts of the mapped concepts. Preferred-aware mappings also keep every
  ``us-gaap:PreferredStock*`` concept.
- ``common_equity``: CommonEquityReconciliation. Common equity equals stockholders' equity when a
  filing reports zero preferred stock (value and shares) and no other nonzero preferred balance.
- ``canonical_facts``: the fact rules of FundamentalDataStore (quality state, canonical metric,
  value times multiplier, priority), read from the same table,
  ``fundamentals.source_metric_mappings``.
- ``revision_hash``: the filing revision identity Java stores; ``fact_hash``: a source fact
  identity (Java's own depends on the JVM run, see ``jackson``).

A bundle Java rejects (IllegalArgumentException) raises ``SecDataError`` here.
``quant_research.sec_history parity`` checks the port against the rows Java stored for the same
source artifacts.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .publication import canonical_json
from .publication.inputs import instant, parse_instant

FORMS = frozenset({"10-K", "10-Q", "10-K/A", "10-Q/A"})
# v4 (P4, V040) adds pre-2018 fallbacks and parses like v2; only research collections use it.
SEC_MAPPINGS = frozenset({"sec-us-gaap-v1", "sec-us-gaap-v2", "sec-us-gaap-v3", "sec-us-gaap-v4",
                          "sec-us-gaap-v5", "sec-us-gaap-v6"})
RECONCILIATION_VERSION = "common-equity-zero-preferred-v1"
RECONCILED_TAXONOMY = "quant-reconciled"
NON_NEGATIVE = frozenset({"CAPEX", "DILUTED_WEIGHTED_SHARES", "BASIC_WEIGHTED_SHARES",
                          "SHARES_OUTSTANDING"})
MAX_FACTS = 5000                     # FilingFacts fact limit
_ACCESSION = re.compile(r"[0-9]{10}-[0-9]{2}-[0-9]{6}")
_CIK = re.compile(r"[0-9]{10}")
_TAXONOMY = re.compile(r"[a-zA-Z0-9_-]{1,40}")
_CONCEPT = re.compile(r"[a-zA-Z0-9_-]{1,160}")
_INTEGER = re.compile(r"-?[0-9]+")


class SecDataError(ValueError):
    """The bundle is rejected, as the Java parser rejects it."""


def preferred_aware(mapping: str) -> bool:
    return mapping in SEC_MAPPINGS and mapping != "sec-us-gaap-v1"


def parser_version(mapping: str) -> str:
    return "sec-companyfacts-v2" if preferred_aware(mapping) else "sec-companyfacts-v1"


def normalize(value):
    """CanonicalJson.readObject(CanonicalJson.write(value)), the Java parser's ``map``.

    Decimals lose their trailing zeros; integral ones are read back as integers.
    """
    if isinstance(value, dict):
        return {key: normalize(child) for key, child in value.items()}
    if isinstance(value, list):
        return [normalize(child) for child in value]
    if isinstance(value, Decimal):
        plain = canonical_json.write(value)          # stripTrailingZeros().toPlainString()
        return int(plain) if _INTEGER.fullmatch(plain) else Decimal(plain)
    return value


def _object(value, what: str = "SEC object") -> dict:
    if not isinstance(value, dict):
        raise SecDataError(f"expected {what}")
    return value


def _date(value) -> date:
    if value is None:
        raise SecDataError("missing SEC date")
    try:
        return date.fromisoformat(str(value))
    except ValueError as error:
        raise SecDataError(f"invalid SEC date {value!r}") from error


def jackson(value) -> str:
    """Jackson's compact serialization; BigDecimal as ``toString`` (``str`` of a Decimal).

    Map entries are written in key order. Java writes a fact's context in the iteration order
    of ``Map.copyOf``, which changes with a salt chosen at every JVM start (seen in the parity
    check of 2026-12-11), so its source fact hashes are not reproducible; the sorted order is.
    """
    if value is None:
        return "null"
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, (int, Decimal)):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, date):
        return '"' + value.isoformat() + '"'
    if isinstance(value, dict):
        return "{" + ",".join(json.dumps(key, ensure_ascii=False) + ":" + jackson(value[key])
                              for key in sorted(value, key=_utf16)) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ",".join(jackson(child) for child in value) + "]"
    raise TypeError(f"Unsupported value {type(value).__name__}")


def _utf16(text: str) -> bytes:
    """Java String order: UTF-16 code units (big-endian bytes compare the same way)."""
    return text.encode("utf-16-be")


@dataclass(frozen=True, eq=False)
class Fact:
    """FilingFacts.Fact: one SEC value of a filing, with its source context."""

    taxonomy: str
    concept: str
    start: date | None
    end: date
    unit: str
    value: Decimal
    dimensions: dict
    context: dict

    def __post_init__(self):
        if (not isinstance(self.taxonomy, str) or not _TAXONOMY.fullmatch(self.taxonomy)
                or not isinstance(self.concept, str) or not _CONCEPT.fullmatch(self.concept)
                or not isinstance(self.unit, str) or not self.unit.strip()
                or len(self.unit) > 20):
            raise SecDataError("invalid fact concept/unit")
        if self.start is not None and self.start > self.end:
            raise SecDataError("invalid fact interval")

    def serialized(self) -> str:
        """Jackson record serialization, components in declaration order."""
        return ("{" + ",".join(f'"{name}":{jackson(getattr(self, name))}' for name in
                               ("taxonomy", "concept", "start", "end", "unit", "value",
                                "dimensions", "context")) + "}")

    def identity(self) -> tuple:
        """Record equality: BigDecimal equality keeps the scale, maps compare by content."""
        return (self.taxonomy, self.concept, self.start, self.end, self.unit, str(self.value),
                canonical_json.write(self.dimensions), canonical_json.write(self.context))

    def payload(self) -> dict:
        return {"taxonomy": self.taxonomy, "concept": self.concept,
                "start": None if self.start is None else self.start.isoformat(),
                "end": self.end.isoformat(), "unit": self.unit, "value": self.value,
                "dimensions": self.dimensions, "context": self.context}


def fact_hash(fact: Fact) -> str:
    """SHA-256 of the fact's serialization, with the context in key order (see ``jackson``).

    It equals Java's ``source_fact_hash`` only when Java's map order happens to be sorted.
    """
    return hashlib.sha256(fact.serialized().encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Filing:
    """FilingFacts: one periodic report with its EDGAR acceptance time and facts."""

    cik: str
    accession: str
    form: str
    filed_date: date
    accepted_at: datetime
    fiscal_period_end: date
    amends_accession: str | None
    primary_document: str
    sic: str
    mapping_version: str
    facts: tuple[Fact, ...]

    def __post_init__(self):
        if (not _CIK.fullmatch(self.cik) or not _ACCESSION.fullmatch(self.accession)
                or self.form not in FORMS or self.mapping_version not in SEC_MAPPINGS):
            raise SecDataError("unsupported filing identity, form or mapping")
        if (self.fiscal_period_end > self.filed_date or not self.primary_document.strip()
                or (self.amends_accession is not None
                    and (not _ACCESSION.fullmatch(self.amends_accession)
                         or self.amends_accession == self.accession
                         or not self.form.endswith("/A")))):
            raise SecDataError("invalid filing dates/document/amendment")
        if len(self.facts) > MAX_FACTS:
            raise SecDataError("filing fact limit exceeded")

    def payload(self) -> dict:
        return {"cik": self.cik, "accession": self.accession, "form": self.form,
                "filedDate": self.filed_date.isoformat(), "acceptedAt": instant(self.accepted_at),
                "fiscalPeriodEnd": self.fiscal_period_end.isoformat(),
                "amendsAccession": self.amends_accession,
                "primaryDocument": self.primary_document, "sic": self.sic,
                "mappingVersion": self.mapping_version,
                "facts": [fact.payload() for fact in self.facts]}


def revision_hash(filing: Filing) -> str:
    """``fundamentals.filings.revision_hash``: SHA-256 of the canonical event payload."""
    return canonical_json.sha256(canonical_json.write(filing.payload()))


def _catalog_rows(catalogs: list) -> dict[str, dict]:
    metadata: dict[str, dict] = {}
    for raw in catalogs:
        catalog = _object(raw)
        accessions = catalog.get("accessionNumber")
        if not isinstance(accessions, list):
            raise SecDataError("missing SEC array accessionNumber")
        for index, accession in enumerate(accessions):
            row = {}
            for key, values in catalog.items():
                if isinstance(values, list):
                    if len(values) != len(accessions):
                        raise SecDataError("ragged SEC submissions columns")
                    if values[index] is not None:
                        row[key] = values[index]
            previous = metadata.setdefault(str(accession), row)
            if previous is not row and previous != row:
                raise SecDataError("conflicting submissions metadata")
    return metadata


def parse(cik: str, company: dict, catalogs: list, start: date, through: date, sic: str,
          concepts: set[str], mapping: str,
          rejected: dict[str, str] | None = None) -> list[Filing]:
    """SecCompanyFactsParser.parse: the supported filings filed in [start, through].

    Like the collector, a fact whose accession is absent from submissions, or whose form or
    filing date differs from it, rejects the whole issuer. With ``rejected`` (the historical
    collection), only that filing is left out, and its accession and reason are recorded there:
    SEC data before 2022 has such filings (a 10-K fact under a 10-K/A accession, a filing date one
    business day off), and one of them would otherwise drop an issuer's whole history.
    """
    if mapping not in SEC_MAPPINGS:
        raise SecDataError("unknown mapping")
    if f"{int(str(_object(company)['cik'])):010d}" != cik:
        raise SecDataError("SEC companyfacts CIK differs from request")
    metadata = _catalog_rows([normalize(catalog) for catalog in catalogs])
    keep_preferred = preferred_aware(mapping)
    by_accession: dict[str, list[Fact]] = {}
    # Java normalizes the whole document; normalizing only the concepts read gives the same
    # values without copying the hundreds of unused concepts of a large filer.
    for taxonomy, raw_concepts in sorted(_object(company.get("facts")).items()):
        for concept, definition in sorted(_object(raw_concepts).items()):
            if f"{taxonomy}:{concept}" not in concepts and not (
                    keep_preferred and taxonomy == "us-gaap"
                    and concept.startswith("PreferredStock")):
                continue
            definition = normalize(definition)
            for unit, values in sorted(_object(_object(definition).get("units")).items()):
                if not isinstance(values, list):
                    raise SecDataError("invalid SEC unit facts")
                for raw in values:
                    fact = _object(raw)
                    accession = "" if fact.get("accn") is None else str(fact["accn"])
                    filed = _date(fact.get("filed"))
                    if filed < start or filed > through:
                        continue
                    form = "" if fact.get("form") is None else str(fact["form"])
                    if form not in FORMS:
                        continue
                    meta = metadata.get(accession)
                    if meta is None:
                        if rejected is None:
                            raise SecDataError("fact accession absent from submissions history")
                        rejected.setdefault(accession, "fact accession absent from submissions "
                                                       f"history (fact {form} filed {filed})")
                        continue
                    if filed.isoformat() != meta.get("filingDate") or form != meta.get("form"):
                        if rejected is None:
                            raise SecDataError("fact/submission identity mismatch")
                        rejected.setdefault(accession, (
                            f"fact/submission identity mismatch (fact {form} filed {filed}, "
                            f"submissions {meta.get('form')} filed {meta.get('filingDate')})"))
                        continue
                    context = {k: v for k, v in fact.items() if k not in ("val", "start", "end")}
                    if fact.get("val") is None:
                        raise SecDataError("missing SEC fact value")
                    by_accession.setdefault(accession, []).append(Fact(
                        taxonomy, concept,
                        None if fact.get("start") is None else _date(fact["start"]),
                        _date(fact.get("end")), unit, Decimal(str(fact["val"])),
                        _object(fact["dimensions"]) if "dimensions" in fact else {}, context))
    result = []
    accessions = sorted(metadata, key=_utf16)
    for accession in accessions:
        meta = metadata[accession]
        form = "" if meta.get("form") is None else str(meta["form"])
        filed = _date(meta.get("filingDate"))
        if (form not in FORMS or filed < start or filed > through
                or (rejected is not None and accession in rejected)):
            continue
        period = "" if meta.get("reportDate") is None else str(meta["reportDate"])
        if not period.strip():
            raise SecDataError("required filing fiscal period is absent")
        if meta.get("acceptanceDateTime") is None:
            raise SecDataError("missing EDGAR acceptance time")
        accepted = str(meta["acceptanceDateTime"])
        amends = None
        if form.endswith("/A"):
            earlier = [other for other in accessions
                       if metadata[other].get("form") == form[:-2]
                       and metadata[other].get("reportDate") == period
                       and str(metadata[other].get("acceptanceDateTime")) < accepted]
            if earlier:   # max keeps the first maximum, as Java's maxBy
                amends = max(earlier, key=lambda other: str(
                    metadata[other].get("acceptanceDateTime")))
        unique: dict[tuple, Fact] = {}
        for fact in by_accession.get(accession, []):
            unique.setdefault(fact.identity(), fact)
        facts = sorted(unique.values(), key=lambda fact: _utf16(fact.serialized()))
        result.append(Filing(
            cik, accession, form, filed, parse_instant(accepted), _date(period), amends,
            "" if meta.get("primaryDocument") is None else str(meta["primaryDocument"]),
            sic, mapping, tuple(facts)))
    result.sort(key=lambda filing: (filing.accepted_at, filing.accession))
    return result


def _single_value(facts: list[Fact], unit: str) -> bool:
    return (bool(facts)
            and all(f.start is None and f.unit == unit and not f.dimensions for f in facts)
            and len({f.value for f in facts}) == 1)


def common_equity(filing: Filing) -> list[Fact]:
    """CommonEquityReconciliation.derive: zero-preferred common equity, one fact per date."""
    if not preferred_aware(filing.mapping_version):
        return []
    result = []
    for day in sorted({fact.end for fact in filing.facts}):
        if day > filing.filed_date:
            continue
        facts = [f for f in filing.facts if f.end == day and f.taxonomy == "us-gaap"]
        # A direct common-equity disclosure, even invalid or conflicting, is never overridden.
        if any(f.concept == "CommonStockholdersEquity" for f in facts):
            continue
        equity = [f for f in facts if f.concept == "StockholdersEquity"]
        preferred = [f for f in facts if f.concept == "PreferredStockValue"]
        shares = [f for f in facts if f.concept in ("PreferredStockSharesIssued",
                                                     "PreferredStockSharesOutstanding")]
        if not (_single_value(equity, "USD") and _single_value(preferred, "USD")
                and _single_value(shares, "shares")):
            continue
        if any(f.value != 0 for f in preferred) or any(f.value != 0 for f in shares):
            continue
        # Any other nonzero preferred balance or share disclosure makes the rule ambiguous.
        if any(f.start is None and f.unit in ("USD", "shares")
               and f.concept.startswith("PreferredStock") and "Authorized" not in f.concept
               and f.value != 0 for f in facts):
            continue
        hashes = sorted({fact_hash(f) for f in equity + preferred + shares})
        result.append(Fact(RECONCILED_TAXONOMY, "CommonEquityZeroPreferredV1", None, day, "USD",
                           equity[0].value, {},
                           {"reconciliationVersion": RECONCILIATION_VERSION,
                            "accession": filing.accession, "sourceFactHashes": hashes}))
    return result


@dataclass(frozen=True)
class Mapping:
    """One row of ``fundamentals.source_metric_mappings`` with its metric's period type."""

    metric: str
    unit: str
    multiplier: Decimal
    priority: int
    period: str
    valid_from: date
    valid_to: date | None


@dataclass(frozen=True)
class CanonicalFact:
    """A fact as FundamentalDataStore stores it."""

    fact: Fact
    metric: str | None
    numeric_value: Decimal | None
    priority: int
    quality: str
    source_hash: str


def quality(fact: Fact, filing: Filing, mapping: Mapping | None) -> str:
    """FundamentalDataStore's quality state; malformed facts are kept, never dropped."""
    if fact.end > filing.filed_date:
        return "INVALID_PERIOD"
    if (mapping is None or fact.end < mapping.valid_from
            or (mapping.valid_to is not None and fact.end >= mapping.valid_to)):
        return "UNMAPPED"
    if mapping.unit != fact.unit:
        return "INVALID_UNIT"
    if fact.dimensions:
        return "UNSUPPORTED_DIMENSIONS"
    if (mapping.period == "INSTANT") != (fact.start is None):
        return "INVALID_PERIOD"
    if mapping.metric in NON_NEGATIVE and fact.value < 0:
        return "INVALID_SIGN"
    return "VALID"


def canonical_facts(filing: Filing, mappings: dict[str, Mapping]) -> list[CanonicalFact]:
    """The fact rows of one filing; a repeated source fact hash is stored once."""
    if any(fact.taxonomy == RECONCILED_TAXONOMY for fact in filing.facts):
        raise SecDataError("reconciliation is consumer-owned")
    result, seen = [], set()
    for fact in (*filing.facts, *common_equity(filing)):
        source_hash = fact_hash(fact)
        if source_hash in seen:
            continue
        seen.add(source_hash)
        mapping = mappings.get(f"{fact.taxonomy}:{fact.concept}")
        state = quality(fact, filing, mapping)
        result.append(CanonicalFact(
            fact, None if mapping is None else mapping.metric,
            fact.value * mapping.multiplier if state == "VALID" else None,
            999 if mapping is None else mapping.priority, state, source_hash))
    return result


def profile(sic: str, valid_facts: int) -> tuple[str, str, str]:
    """The collector's SIC profile observation of a filing: (profile, status, reason)."""
    if not sic.strip():
        result = ("UNKNOWN", "MODEL_NOT_SUPPORTED", "MISSING_BUSINESS_CLASSIFICATION")
    else:
        code = int(sic)
        if code == 6798:
            result = ("EQUITY_REIT", "MODEL_NOT_SUPPORTED",
                      "NO_VALIDATED_FFO_AFFO_RECONCILIATION")
        elif 6300 <= code <= 6399:
            result = ("INSURER", "MODEL_NOT_SUPPORTED",
                      "NO_VALIDATED_PARENT_SOLVENCY_AND_OPERATING_FACTS")
        elif 6000 <= code <= 6999:
            result = ("FINANCIAL", "MODEL_NOT_SUPPORTED",
                      "REQUIRES_VERIFIED_BUSINESS_PROFILE_AND_REGULATORY_ANCHOR")
        else:
            result = ("GENERAL", "FACTS_AVAILABLE",
                      "Factor coverage must be checked at the score cutoff")
    if valid_facts == 0:
        result = (result[0], "MODEL_NOT_SUPPORTED", "NO_MAPPED_FACTS")
    return result
