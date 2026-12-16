"""P4 pilot step 5: the monthly historical cross-section, prepared and scored like production.

For every month-end, ``build`` assembles the members' input rows from the research collections
(V035 membership, V036 SEC facts, V037 prices, V038 filing headers, V039 sectors) with
``sql/historical-inputs.sql``. The rows have the contract of ``scoring-inputs.sql``. Then it
prepares them with the model's preparation (``canonical-preparation-v6``) and scores them with
model 1.7.0 (or the model given by ``--model``), through the same functions as a publication.

Timing is the production month-end rule (``NEXT_OPEN_MINUS_30M_V1``):
- the score date is the last session of the month;
- the market cutoff is its close;
- the knowledge cutoff is 30 minutes before the next opening;
- prices are adjusted as of the next session.

What is known at the knowledge cutoff follows the availability policy (2026-12-11):
- a SEC value from its filing's acceptance;
- a bar from its close + 16 minutes;
- corporate actions from the ex-date;
- membership from the effective date;
- the sector from the list revision of the month-end.

The members of a date are the securities (price lines) of the membership periods in force. An
issuer with several securities needs its primary class in
``infrastructure/reference-data/historical-primary-classes.json``. The documents hold prices,
so they stay under ``local-backups``; the summary keeps dates, counts and reasons.

``compare`` rebuilds one production publication's cross-section from the research collections,
with its timing, and compares the inputs, the prepared values and the scores row by row.

``rescore`` scores the stored inputs of a build with another model that reads the same SEC mapping
and preparation (P5: 1.11.0 on the inputs of 1.10.0), without the database.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID

from .model.engine import serialize
from .model.flexible import manifest
from .model.flexible import score as flexible_score
from .publication import canonical_json
from .publication.document import prepare
from .publication.inputs import (
    NEW_YORK,
    PRE_OPEN,
    instant,
    named_to_psycopg,
    project_input,
    validate_timing,
)

ROOT = Path(__file__).resolve().parents[3]
QUERY = Path(__file__).resolve().parent / "sql/historical-inputs.sql"
PRIMARY_CLASSES = ROOT / "infrastructure/reference-data/historical-primary-classes.json"
MODEL_VERSION = "1.7.0"
REQUIRED_METRICS = ("TOTAL_ASSETS",)
FACT_YEARS = 5                      # filings filed in the last 5 years (production: from 2022)
PILOT = (date(2017, 1, 31), date(2021, 12, 31))
COVERAGE = {"policy": "RESEARCH_COLLECTIONS_V1"}
PRODUCTION_FILED_FROM = date(2022, 1, 1)   # the production SEC collection starts here
TOLERANCE = 1e-9


@dataclass(frozen=True)
class Collections:
    sectors: str
    sp500: str
    nasdaq100: str
    prices: str
    sec: str
    headers: str
    mapping: str
    parser: str
    profile_mapping: str

    def to_json(self) -> dict:
        return {"sectorCollection": self.sectors, "sp500Reconstruction": self.sp500,
                "nasdaq100Reconstruction": self.nasdaq100, "priceCollection": self.prices,
                "secCollection": self.sec, "headerCollection": self.headers,
                "profileMapping": self.profile_mapping}


@dataclass(frozen=True)
class Timing:
    score_date: date
    market_cutoff: datetime
    knowledge_cutoff: datetime
    basis: date
    policy: str


@dataclass
class Membership:
    periods: list[tuple]                         # (code, symbol, start, end, cik, line periods)
    lines: dict[int, date | None]                # line_id -> last session
    actions: dict[int, list[tuple[date, float]]]  # APPLIED price factors by line


def source_sha256(path: Path = Path(__file__)) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def collections(cursor, model_version: str = MODEL_VERSION,
                sec_mapping: str | None = None) -> Collections:
    """The latest research collections, linked to each other, and the model's mappings.

    ``sec_mapping`` replaces the model's SEC mapping for an experiment (P4: v4 on model 1.7.0).
    """
    policy = dict(manifest(model_version)["bank_policy"])
    policy["sec_mapping"] = sec_mapping or policy["sec_mapping"]
    cursor.execute("""
        SELECT collection_id::text, sp500_reconstruction_id::text,
            nasdaq100_reconstruction_id::text FROM research.sector_collections
        ORDER BY imported_at DESC LIMIT 1""")
    sectors, sp500, nasdaq100 = cursor.fetchone()
    cursor.execute("""
        SELECT collection_id::text FROM research.price_collections
        WHERE reconstruction_ids @> ARRAY[%s, %s]::uuid[] ORDER BY imported_at DESC LIMIT 1""",
                   (sp500, nasdaq100))
    (prices,) = cursor.fetchone()
    cursor.execute("""
        SELECT s.collection_id::text, s.parser_version, h.collection_id::text
        FROM research.sec_collections s JOIN research.sec_header_collections h
            ON h.sec_collection_id = s.collection_id
        WHERE s.mapping_version = %s ORDER BY h.imported_at DESC LIMIT 1""",
                   (policy["sec_mapping"],))
    sec, parser, headers = cursor.fetchone()
    cursor.execute("SELECT profile_mapping_version_id::text FROM "
                   "reference.profile_mapping_versions WHERE version = %s",
                   (policy["profile_mapping"],))
    (profile_mapping,) = cursor.fetchone()
    return Collections(sectors, sp500, nasdaq100, prices, sec, headers, policy["sec_mapping"],
                       parser, profile_mapping)


def load_membership(cursor, found: Collections) -> Membership:
    cursor.execute("""
        SELECT u.code, p.source_symbol, p.period_from, p.period_to, p.cik,
            coalesce(jsonb_agg(jsonb_build_array(l.serves_from, l.serves_to, l.line_id)
                ORDER BY l.serves_from) FILTER (WHERE l.line_id IS NOT NULL), '[]')
        FROM research.membership_periods p
        JOIN research.membership_reconstructions r USING (reconstruction_id)
        JOIN reference.universes u USING (universe_id)
        LEFT JOIN research.price_line_periods l ON l.collection_id = %(prices)s
            AND l.reconstruction_id = p.reconstruction_id
            AND l.source_symbol = p.source_symbol AND l.period_from = p.period_from
        WHERE p.reconstruction_id IN (%(sp)s, %(nq)s)
        GROUP BY u.code, p.source_symbol, p.period_from, p.period_to, p.cik
        ORDER BY 1, 2, 3""", {"prices": found.prices, "sp": found.sp500, "nq": found.nasdaq100})
    periods = []
    for code, symbol, start, end, cik, served in cursor.fetchall():
        lines = [(date.fromisoformat(a), date.fromisoformat(b) if b else None, line)
                 for a, b, line in served]
        periods.append((code, symbol, start, end, cik, lines))
    cursor.execute("SELECT line_id, last_session FROM research.price_lines "
                   "WHERE collection_id = %s", (found.prices,))
    lines = dict(cursor.fetchall())
    cursor.execute("""
        SELECT line_id, action_date, price_factor FROM research.price_actions
        WHERE collection_id = %s AND treatment = 'APPLIED'
        ORDER BY line_id, action_date DESC, action_id""", (found.prices,))
    actions: dict[int, list[tuple[date, float]]] = defaultdict(list)
    for line, day, factor in cursor.fetchall():
        actions[line].append((day, float(factor)))
    return Membership(periods, lines, dict(actions))


def load_primaries(path: Path = PRIMARY_CLASSES) -> tuple[str, dict[str, list[str]]]:
    raw = path.read_bytes()
    document = json.loads(raw)
    primaries = {}
    for entry in document["issuers"]:
        if entry["cik"] in primaries or not entry["primary"]:
            raise ValueError(f"Invalid primary class entry for {entry['cik']}")
        primaries[entry["cik"]] = list(entry["primary"])
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest(), primaries


def basis_factor(actions: list[tuple[date, float]], basis: date) -> float:
    """The factor of the actions after the basis date, multiplied as the stored bar factors."""
    factor = 1.0
    for day, value in actions:          # ex-date descending, as cumulative_factors
        if day > basis:
            factor *= value
    return factor


def uuid_of(text: str) -> str:
    return str(UUID(hashlib.md5(text.encode()).hexdigest()))


def members(membership: Membership, day: date, basis: date, prices: str,
            primaries: dict[str, list[str]]) -> tuple[list[dict], list[dict]]:
    """One row per security in either index at the date, and the problems found."""
    securities: dict[object, dict] = {}
    for code, symbol, start, end, cik, lines in membership.periods:
        if not (start <= day and (end is None or day < end)):
            continue
        line = next((n for a, b, n in lines if a <= day and (b is None or day < b)), None)
        key = line if line is not None else (cik, symbol)
        security = securities.setdefault(key, {"line": line, "ciks": set(), "symbols": set(),
                                               "codes": set()})
        security["ciks"].add(cik)
        security["symbols"].add(symbol)
        security["codes"].add(code)
    problems, rows = [], []
    by_issuer: dict[str, list[dict]] = defaultdict(list)
    for security in securities.values():
        if len(security["ciks"]) != 1:
            problems.append({"problem": "SECURITY_WITH_SEVERAL_CIKS", "date": day.isoformat(),
                             "ciks": sorted(security["ciks"]),
                             "symbols": sorted(security["symbols"])})
            continue
        by_issuer[next(iter(security["ciks"]))].append(security)
    for cik, held in sorted(by_issuer.items()):
        primary = None
        if len(held) > 1:
            preferred = primaries.get(cik, [])
            primary = next((s for symbol in preferred for s in held
                            if symbol in s["symbols"]), None)
            if primary is None:
                problems.append({"problem": "PRIMARY_CLASS_REVIEW_REQUIRED", "cik": cik,
                                 "date": day.isoformat(),
                                 "symbols": sorted(x for s in held for x in s["symbols"])})
        for security in held:
            line = security["line"]
            rows.append({
                "instrument_id": uuid_of(f"research-line:{prices}:{line}") if line is not None
                else uuid_of(f"research-security:{cik}:{min(security['symbols'])}"),
                "issuer_id": uuid_of(f"research-cik:{cik}"), "cik": cik, "line_id": line,
                "symbol": min(security["symbols"]),
                "in_sp500": "SP500" in security["codes"],
                "in_nasdaq": "NASDAQ100" in security["codes"],
                "primary_class": len(held) == 1 or security is primary,
                "basis_factor": basis_factor(membership.actions.get(line, []), basis)
                if line is not None else 1.0,
                "last_session": (membership.lines.get(line).isoformat()
                                 if line is not None and membership.lines.get(line) else None)})
    rows.sort(key=lambda r: r["instrument_id"])
    return rows, problems


def month_ends(start: date, through: date) -> list[date]:
    found, current = [], start
    while current <= through:
        following = (current.replace(day=1) + timedelta(days=32)).replace(day=1)
        found.append(following - timedelta(days=1))
        current = following
    return [d for d in found if d <= through]


def month_end_timing(cursor, prices: str, month: date) -> Timing:
    """The production month-end rule on the sessions of the price collection."""
    cursor.execute("""
        SELECT session_date, closes_at FROM research.price_sessions
        WHERE collection_id = %s AND session_date <= %s
            AND date_trunc('month', session_date) = date_trunc('month', CAST(%s AS date))
        ORDER BY session_date DESC LIMIT 1""", (prices, month, month))
    score_date, close = cursor.fetchone()
    cursor.execute("""
        SELECT session_date, opens_at FROM research.price_sessions
        WHERE collection_id = %s AND session_date > %s ORDER BY session_date LIMIT 1""",
                   (prices, score_date))
    following, opens = cursor.fetchone()
    knowledge = opens - timedelta(minutes=30)
    timing = Timing(score_date, close.astimezone(UTC), knowledge.astimezone(UTC),
                    knowledge.astimezone(NEW_YORK).date(), PRE_OPEN)
    validate_timing(timing.market_cutoff, timing.knowledge_cutoff, timing.policy)
    if timing.basis != following:
        raise ValueError(f"Adjustment basis {timing.basis} is not the next session {following}")
    return timing


def years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:                      # 29 February
        return day.replace(year=day.year - years, day=28)


def sector_month(cursor, sectors: str, day: date, knowledge: datetime) -> date:
    """The latest month-end of the sector collection known at the knowledge cutoff.

    A sector of a month-end is known at the end of that day in New York, so the month-end that
    follows a last session on a Friday (the 30th) counts for a pre-open cutoff on Monday.
    """
    following = (day.replace(day=1) + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    known = datetime.combine(following + timedelta(days=1), datetime.min.time(), NEW_YORK)
    candidate = following if known <= knowledge else day
    cursor.execute("SELECT max(month_end) FROM research.member_sectors "
                   "WHERE collection_id = %s AND month_end <= %s", (sectors, candidate))
    return cursor.fetchone()[0]


def request_json(found: Collections, timing: Timing, sectors_at: date, filed_from: date,
                 primaries_sha: str) -> dict:
    return {
        "scoreDate": timing.score_date.isoformat(),
        "marketCutoff": instant(timing.market_cutoff),
        "knowledgeCutoff": instant(timing.knowledge_cutoff),
        "timingPolicy": timing.policy, "adjustmentBasis": timing.basis.isoformat(),
        "mappingVersion": found.mapping, "requiredMetrics": list(REQUIRED_METRICS),
        "research": {**found.to_json(), "sectorMonth": sectors_at.isoformat(),
                     "filedFrom": filed_from.isoformat(),
                     "primaryClassesSha256": primaries_sha,
                     "querySha256": source_sha256(QUERY), "sourceSha256": source_sha256()}}


def section(connection, found: Collections, timing: Timing, rows: list[dict],
            sectors_at: date, filed_from: date, primaries_sha: str) -> dict:
    """The canonical section, re-read as production stored it."""
    parameters = {
        "scoreDate": timing.score_date, "marketCutoff": timing.market_cutoff,
        "knowledgeCutoff": timing.knowledge_cutoff, "filedFrom": filed_from,
        "members": json.dumps(rows), "prices": found.prices, "sec": found.sec,
        "headers": found.headers, "sectors": found.sectors, "sectorMonth": sectors_at,
        "profileMapping": found.profile_mapping, "mapping": found.mapping,
        "parser": found.parser, "requiredMetrics": "{" + ",".join(REQUIRED_METRICS) + "}"}
    sql = named_to_psycopg(QUERY.read_text(encoding="utf-8"))
    with connection.cursor() as cursor:
        cursor.execute("SET LOCAL statement_timeout = 600000")
        cursor.execute(sql, parameters)
        (payload,) = cursor.fetchone()
    result = canonical_json.read(payload)
    if result["errors"]:
        raise ValueError(", ".join(result["errors"]))
    built = {"request": request_json(found, timing, sectors_at, filed_from, primaries_sha),
             "inputs": [project_input(i) for i in result["inputs"]]}
    return canonical_json.read(canonical_json.write(built))


def score(canonical: dict, model_version: str = MODEL_VERSION) -> tuple[str, dict, dict]:
    """The input document, its re-read prepared rows (doubles) and the model's report."""
    version = manifest(model_version).get("preparation_version")
    document = canonical_json.write({"canonical": canonical,
                                     "prepared": prepare(canonical, {}, version),
                                     "collectionCoverage": COVERAGE})
    prepared = json.loads(document)["prepared"]
    report = flexible_score(prepared["rows"], as_of=prepared["as_of"], candidate="primary",
                            version=model_version)
    return document, prepared, report


def summarize(timing: Timing, canonical: dict, prepared: dict, report: dict,
              document: str, problems: list[dict]) -> dict:
    """Counts and reasons of one month; no price or value from which one follows."""
    by_id = {r["instrument_id"]: r for r in prepared["rows"]}
    inputs = canonical["inputs"]
    reasons, profiles, sectors = Counter(), defaultdict(Counter), defaultdict(Counter)
    for row in report["rows"]:
        source = by_id[row["instrument_id"]]
        state = "scored" if row["eligible"] else "excluded"
        profiles[source["profile"]][state] += 1
        sectors[source["peer_group"] or "NONE"][state] += 1
        if not row["eligible"]:
            reasons.update(sorted({r.split(":")[0] for r in row["reasons"]}) or ["NONE"])
    return {
        "scoreDate": timing.score_date.isoformat(),
        "knowledgeCutoff": instant(timing.knowledge_cutoff),
        "securities": len(inputs), "issuers": len({i["issuerId"] for i in inputs}),
        "inSp500": sum(i["inSp500"] for i in inputs),
        "inNasdaq100": sum(i["inNasdaq100"] for i in inputs),
        "facts": sum(len(i["facts"]) for i in inputs),
        "status": report["status"], "eligible": report["eligible_count"],
        "excluded": report["excluded_count"],
        "exclusionReasons": dict(sorted(reasons.items())),
        "byProfile": {k: dict(sorted(v.items())) for k, v in sorted(profiles.items())},
        "byPeerGroup": {k: dict(sorted(v.items())) for k, v in sorted(sectors.items())},
        "inputSha256": canonical_json.sha256(document), "problems": problems}


def _write_gz(path: Path, text: str) -> str:
    """Write a reproducible gzip file (no name, no time); returns the file's SHA-256."""
    with open(path, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw,
                                                compresslevel=6, mtime=0) as handle:
        handle.write(text.encode("utf-8"))
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(connection, months: list[date], output: Path, primaries_path: Path = PRIMARY_CLASSES,
          progress=lambda text: None, sec_mapping: str | None = None,
          model_version: str = MODEL_VERSION) -> dict:
    """Build, prepare and score every month; resumes the months already written."""
    (output / "inputs").mkdir(parents=True, exist_ok=True)
    (output / "scores").mkdir(exist_ok=True)
    (output / "months").mkdir(exist_ok=True)
    primaries_sha, primaries = load_primaries(primaries_path)
    with connection.cursor() as cursor:
        found = collections(cursor, model_version, sec_mapping)
        membership = load_membership(cursor, found)
    summaries = {}
    for month in months:
        summary_path = output / "months" / f"{month.isoformat()}.json"
        if summary_path.exists():
            summaries[month.isoformat()] = json.loads(summary_path.read_text(encoding="utf-8"))
            continue
        started = datetime.now(UTC)
        with connection.cursor() as cursor:
            timing = month_end_timing(cursor, found.prices, month)
            sectors_at = sector_month(cursor, found.sectors, timing.score_date,
                                      timing.knowledge_cutoff)
        rows, problems = members(membership, timing.score_date, timing.basis, found.prices,
                                 primaries)
        filed_from = years_before(timing.score_date, FACT_YEARS)
        with connection.transaction():
            canonical = section(connection, found, timing, rows, sectors_at, filed_from,
                                primaries_sha)
        document, prepared, report = score(canonical, model_version)
        summary = summarize(timing, canonical, prepared, report, document, problems)
        name = timing.score_date.isoformat()
        summary["inputFileSha256"] = _write_gz(output / "inputs" / f"{name}.json.gz", document)
        summary["scoresSha256"] = _write_gz(output / "scores" / f"{name}.json.gz",
                                            canonical_json.write(serialize(report)))
        summary["seconds"] = round((datetime.now(UTC) - started).total_seconds(), 1)
        summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        summaries[month.isoformat()] = summary
        progress(f"{name}: {summary['securities']} securities, {summary['eligible']} scored, "
                 f"{summary['seconds']} s")
    result = {"model": model_version, "preparation": manifest(model_version)
              ["preparation_version"], "collections": found.to_json(),
              "secMapping": found.mapping, "primaryClassesSha256": primaries_sha,
              "querySha256": source_sha256(QUERY), "sourceSha256": source_sha256(),
              "factYears": FACT_YEARS, "months": summaries,
              "problems": [p for s in summaries.values() for p in s["problems"]]}
    (output / "manifest.json").write_text(json.dumps(result, indent=2, sort_keys=True),
                                          encoding="utf-8")
    return result


def rescore(source: Path, output: Path, model_version: str,
            progress=lambda text: None) -> dict:
    """Score the stored, unchanged inputs of ``source`` with another model of the same inputs."""
    built = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    contract = manifest(model_version)
    if (contract["preparation_version"], contract["bank_policy"]["sec_mapping"]) != (
            built["preparation"], built["secMapping"]):
        raise ValueError(f"{model_version} needs other inputs than {built['model']}")
    for folder in ("inputs", "scores", "months"):
        (output / folder).mkdir(parents=True, exist_ok=True)
    summaries = {}
    for month, before in sorted(built["months"].items()):
        name = before["scoreDate"]
        stored = (source / "inputs" / f"{name}.json.gz").read_bytes()
        if hashlib.sha256(stored).hexdigest() != before["inputFileSha256"]:
            raise ValueError(f"The inputs of {name} differ from their summary")
        document = gzip.decompress(stored).decode("utf-8")
        content = json.loads(document)
        canonical, prepared = content["canonical"], content["prepared"]
        request = canonical["request"]
        timing = Timing(date.fromisoformat(request["scoreDate"]),
                        datetime.fromisoformat(request["marketCutoff"].replace("Z", "+00:00")),
                        datetime.fromisoformat(request["knowledgeCutoff"].replace("Z", "+00:00")),
                        date.fromisoformat(request["adjustmentBasis"]), request["timingPolicy"])
        report = flexible_score(prepared["rows"], as_of=prepared["as_of"], candidate="primary",
                                version=model_version)
        summary = summarize(timing, canonical, prepared, report, document, before["problems"])
        (output / "inputs" / f"{name}.json.gz").write_bytes(stored)
        summary["inputFileSha256"] = before["inputFileSha256"]
        summary["scoresSha256"] = _write_gz(output / "scores" / f"{name}.json.gz",
                                            canonical_json.write(serialize(report)))
        (output / "months" / f"{month}.json").write_text(
            json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
        summaries[month] = summary
        progress(f"{name}: {summary['securities']} securities, {summary['eligible']} scored")
    result = {**built, "model": model_version, "months": summaries,
              "rescoredFrom": {"model": built["model"], "manifestSha256": hashlib.sha256(
                  (source / "manifest.json").read_bytes()).hexdigest()}}
    (output / "manifest.json").write_text(json.dumps(result, indent=2, sort_keys=True),
                                          encoding="utf-8")
    return result


# --- Comparison with a production publication -------------------------------------------------

def _close(a, b) -> bool:
    if a is None or b is None:
        return a is b
    a, b = float(a), float(b)
    return math.isclose(a, b, rel_tol=TOLERANCE, abs_tol=TOLERANCE)


PRICE_FIELDS = ("rawClose", "adjustedClose", "momentumRecent", "momentumOld",
                "medianDollarVolume")
FIELDS = ("profile", "sector", "peerGroup", "inSp500", "inNasdaq100", "primaryClass",
          "historyCount", "liquidityCount")


def _facts(item: dict) -> set:
    return {(f["metric"], f["start"], f["end"], float(f["value"])) for f in item["facts"]}


def compare(connection, run_id: str, primaries_path: Path = PRIMARY_CLASSES,
            filed_from: date = PRODUCTION_FILED_FROM) -> dict:
    """The research cross-section of a production run's timing against the run itself."""
    with connection.cursor() as cursor:
        cursor.execute("SELECT request->'inputs', input_document FROM research.scoring_runs "
                       "WHERE score_run_id = %s AND state = 'PUBLISHED'", (run_id,))
        stored, raw = cursor.fetchone()
        found = collections(cursor)
        membership = load_membership(cursor, found)
        timing = Timing(date.fromisoformat(stored["scoreDate"]),
                        datetime.fromisoformat(stored["marketCutoff"].replace("Z", "+00:00")),
                        datetime.fromisoformat(stored["knowledgeCutoff"].replace("Z", "+00:00")),
                        date.fromisoformat(stored["adjustmentBasis"]),
                        stored.get("timingPolicy", PRE_OPEN))
        sectors_at = sector_month(cursor, found.sectors, timing.score_date,
                                  timing.knowledge_cutoff)
    primaries_sha, primaries = load_primaries(primaries_path)
    rows, problems = members(membership, timing.score_date, timing.basis, found.prices,
                             primaries)
    with connection.transaction():
        canonical = section(connection, found, timing, rows, sectors_at, filed_from,
                            primaries_sha)
    _, prepared, report = score(canonical)
    production = json.loads(raw)
    production_report = flexible_score(production["prepared"]["rows"],
                                       as_of=production["prepared"]["as_of"],
                                       candidate="primary", version=MODEL_VERSION)

    def index(section_, prepared_, report_):
        rows_ = {r["instrument_id"]: r for r in prepared_["rows"]}
        scored = {r["instrument_id"]: r for r in report_["rows"]}
        return {i["symbol"]: (i, rows_[i["instrumentId"]], scored[i["instrumentId"]])
                for i in section_["inputs"]}

    ours = index(canonical, prepared, report)
    theirs = index(production["canonical"], production["prepared"], production_report)
    common = sorted(set(ours) & set(theirs))
    differences: dict[str, list] = defaultdict(list)
    counts = Counter()
    for symbol in common:
        (mine, mine_row, mine_score), (prod, prod_row, prod_score) = ours[symbol], theirs[symbol]
        for field in FIELDS:
            if mine[field] != prod[field]:
                differences[field].append({"symbol": symbol, "research": mine[field],
                                           "production": prod[field]})
        for field in PRICE_FIELDS:
            counts[f"{field}:{'same' if _close(mine[field], prod[field]) else 'different'}"] += 1
            if not _close(mine[field], prod[field]):
                differences[field].append({"symbol": symbol})
        shares = _close(mine["sharesOutstanding"], prod["sharesOutstanding"])
        counts[f"sharesOutstanding:{'same' if shares else 'different'}"] += 1
        if not shares:
            differences["sharesOutstanding"].append({"symbol": symbol})
        mine_reasons = sorted({r["code"] for r in mine["reasons"]})
        prod_reasons = sorted({r["code"] for r in prod["reasons"]})
        if mine_reasons != prod_reasons:
            differences["reasons"].append({"symbol": symbol, "research": mine_reasons,
                                           "production": prod_reasons})
        a, b = _facts(mine), _facts(prod)
        counts["facts:same" if a == b else "facts:different"] += 1
        if a != b:
            differences["facts"].append({"symbol": symbol, "onlyResearch": len(a - b),
                                         "onlyProduction": len(b - a)})
        keys = set(mine_row["values"]) | set(prod_row["values"])
        changed = sorted(k for k in keys if not _close(mine_row["values"].get(k),
                                                         prod_row["values"].get(k)))
        counts["preparedValues:same" if not changed else "preparedValues:different"] += 1
        if changed:
            differences["preparedValues"].append({"symbol": symbol, "keys": changed})
        if mine_score["eligible"] != prod_score["eligible"]:
            differences["eligible"].append({"symbol": symbol,
                                            "research": mine_score["eligible"],
                                            "production": prod_score["eligible"]})
        elif mine_score["eligible"]:
            same = _close(mine_score["composite"], prod_score["composite"])
            counts["composite:same" if same else "composite:different"] += 1
            if not same:
                differences["composite"].append({
                    "symbol": symbol, "researchRank": mine_score["rank"],
                    "productionRank": prod_score["rank"]})
    both = [s for s in common if ours[s][2]["eligible"] and theirs[s][2]["eligible"]]
    return {
        "runId": run_id, "scoreDate": timing.score_date.isoformat(),
        "knowledgeCutoff": instant(timing.knowledge_cutoff), "timingPolicy": timing.policy,
        "sectorMonth": sectors_at.isoformat(), "filedFrom": filed_from.isoformat(),
        "collections": found.to_json(), "problems": problems,
        "research": {"securities": len(ours), "eligible": report["eligible_count"]},
        "production": {"securities": len(theirs),
                       "eligible": production_report["eligible_count"]},
        "onlyResearch": sorted(set(ours) - set(theirs)),
        "onlyProduction": sorted(set(theirs) - set(ours)),
        "common": len(common), "bothEligible": len(both),
        "rankCorrelation": spearman([ours[s][2]["composite"] for s in both],
                                    [theirs[s][2]["composite"] for s in both]),
        "counts": dict(sorted(counts.items())),
        "differences": {k: v for k, v in sorted(differences.items())}}


def spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 3:
        return None

    def ranks(values):
        order = sorted(range(len(values)), key=lambda i: values[i])
        result = [0.0] * len(values)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
                j += 1
            for k in range(i, j + 1):
                result[order[k]] = (i + j) / 2 + 1
            i = j + 1
        return result

    ra, rb = ranks(a), ranks(b)
    mean = (len(a) + 1) / 2
    covariance = sum((x - mean) * (y - mean) for x, y in zip(ra, rb, strict=True))
    spread = math.sqrt(sum((x - mean) ** 2 for x in ra) * sum((y - mean) ** 2 for y in rb))
    return round(covariance / spread, 6) if spread else None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    making = commands.add_parser("build", help="build, prepare and score the month-ends")
    making.add_argument("--output", type=Path, required=True)
    making.add_argument("--from", dest="start", type=date.fromisoformat, default=PILOT[0])
    making.add_argument("--through", type=date.fromisoformat, default=PILOT[1])
    making.add_argument("--model", default=MODEL_VERSION,
                        choices=("1.7.0", "1.8.0", "1.9.0", "1.10.0", "1.11.0"))
    making.add_argument("--sec-mapping", help="replace the model's SEC mapping (experiment)")
    again = commands.add_parser("rescore", help="score a build's inputs with another model")
    again.add_argument("--scores", type=Path, required=True, help="the build's directory")
    again.add_argument("--output", type=Path, required=True)
    again.add_argument("--model", required=True)
    checking = commands.add_parser("compare", help="compare with a production publication")
    checking.add_argument("--run-id", required=True)
    checking.add_argument("--report", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.command == "rescore":
        result = rescore(args.scores, args.output, args.model,
                         progress=lambda text: print(text, file=sys.stderr, flush=True))
        print(json.dumps({"months": len(result["months"])}, indent=2))
        return 0
    import psycopg

    from .publication.monthly import dsn, read_env
    with psycopg.connect(dsn(read_env())) as connection:
        connection.read_only = True
        if args.command == "build":
            result = build(connection, month_ends(args.start, args.through), args.output,
                           progress=lambda text: print(text, file=sys.stderr, flush=True),
                           sec_mapping=args.sec_mapping, model_version=args.model)
            print(json.dumps({"months": len(result["months"]),
                              "problems": result["problems"]}, indent=2))
        else:
            result = compare(connection, args.run_id)
            args.report.write_text(json.dumps(result, indent=2, sort_keys=True),
                                   encoding="utf-8")
            print(json.dumps({k: result[k] for k in (
                "research", "production", "common", "bothEligible", "rankCorrelation",
                "onlyResearch", "onlyProduction", "counts")}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
