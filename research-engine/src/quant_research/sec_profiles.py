"""Historical SIC and model profiles of the reconstructed index members (P4, step 4).

The SEC history (V036) keeps on every filing the SIC that the submissions API gives at download
time, as the collector does for a current publication. For an earlier date that is information
from the future: Equinix, Iron Mountain and SBA became REITs (SIC 6798) after 2015, and Bread
Financial became a lender after 2021. EDGAR keeps with every filing the header it disseminated at
acceptance, and the header's ``ASSIGNED-SIC`` is the filer's SIC on that day.

``fetch`` downloads the header of every filing of an SEC collection. ``check`` verifies that each
header belongs to its filing (accession, form, acceptance time in New York, the filer among the
header's filers) and reads the filer's SIC. ``import`` writes one immutable collection (migration
V038) in one transaction; the same evidence imported twice is a no-op.

A member's profile at a date follows the production rule (``scoring-inputs.sql``): the SIC of its
latest filing accepted by then, mapped by ``sec-sic-profiles-v2``. A BANK needs the FR Y-9C anchor.
The pilot has no historical FR Y-9C (user decision, 2026-12-11), so a bank stays unscored with
``MISSING_REGULATORY_ANCHOR``, as a production bank without regulatory facts. The check reports
the member profiles at every month-end and the member-months that today's SIC would map otherwise.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.sec_profiles fetch --output DIR [--collection UUID]
    python -m quant_research.sec_profiles check --bundles DIR [--report FILE]
    python -m quant_research.sec_profiles import --bundles DIR [--report FILE]
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import re
import sys
import urllib.error
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg

from .membership_identity import Client
from .publication import canonical_json
from .publication.monthly import dsn, read_env
from .sec_history import Spacing, bundle_path, file_sha256, write_bundle

ARCHIVES = "https://www.sec.gov/Archives/edgar/data"
EDGAR_TIME = ZoneInfo("America/New_York")     # EDGAR states acceptance in Eastern time
PROFILE_MAPPING = "sec-sic-profiles-v2"
MONTHS_FROM = date(2016, 1, 31)               # first month-end of the price history
PILOT = (date(2017, 1, 31), date(2021, 12, 31))
EXAMPLES = 20
ATTEMPTS = 5                                  # per header, for a dropped connection or a timeout


@dataclass(frozen=True)
class Filing:
    accession: str
    form: str
    accepted_at: datetime
    submissions_sic: str


@dataclass(frozen=True)
class Header:
    accession: str
    sic: str | None
    name: str
    sha256: str
    retrieved_at: str


@dataclass(frozen=True)
class Rule:
    cik: str | None
    sic_from: int | None
    sic_to: int | None
    profile: str
    reason: str | None


# --- retrieval ------------------------------------------------------------------------------

def sec_collection(cursor, wanted: str | None = None) -> str:
    """The SEC collection named, else the latest imported."""
    cursor.execute("""
        SELECT collection_id::text FROM research.sec_collections
        WHERE %(wanted)s::uuid IS NULL OR collection_id = %(wanted)s::uuid
        ORDER BY imported_at DESC LIMIT 1""", {"wanted": wanted})
    if (row := cursor.fetchone()) is None:
        raise SystemExit(f"no SEC collection {wanted or '(none imported)'}: import V036 first")
    return row[0]


def collection_filings(cursor, collection: str) -> dict[str, list[Filing]]:
    cursor.execute("""
        SELECT cik, accession, form, accepted_at, sic FROM research.sec_filings
        WHERE collection_id = %s ORDER BY cik, accepted_at, accession""", (collection,))
    found: dict[str, list[Filing]] = defaultdict(list)
    for cik, accession, form, accepted_at, sic in cursor.fetchall():
        found[cik].append(Filing(accession, form, accepted_at, sic))
    return dict(found)


def header_url(cik: str, accession: str) -> str:
    return f"{ARCHIVES}/{int(cik)}/{accession.replace('-', '')}/{accession}.hdr.sgml"


def _raw(client: Client, url: str, spacing: Spacing) -> bytes | None:
    """Client.raw retries the HTTP statuses worth retrying; this also retries the network."""
    for attempt in range(ATTEMPTS):
        spacing.wait()
        try:
            return client.raw(url, 0)
        except urllib.error.HTTPError:
            raise
        except OSError:     # URLError, a timeout or a reset connection
            if attempt == ATTEMPTS - 1:
                raise
            client.sleep(min(60, 3 * 2 ** attempt))
    raise AssertionError("unreachable")


def fetch_cik(client: Client, cik: str, accessions: list[str], spacing: Spacing) -> list[dict]:
    documents = []
    for accession in accessions:
        retrieved = datetime.now(UTC).isoformat()
        raw = _raw(client, header_url(cik, accession), spacing)
        if raw is None:
            documents.append({"accession": accession, "status": 404, "retrievedAt": retrieved})
            continue
        documents.append({"accession": accession, "status": 200, "retrievedAt": retrieved,
                          "sha256": hashlib.sha256(raw).hexdigest(),
                          "body": raw.decode("latin-1")})     # lossless, byte for byte
    return documents


def fetch(client: Client, filings: dict[str, list[Filing]], collection: str, directory: Path,
          progress=lambda text: None, workers: int = 1) -> dict:
    """Download the headers of the CIKs without a bundle; workers share one request spacing."""
    directory.mkdir(parents=True, exist_ok=True)
    spacing = Spacing(sleep=client.sleep)
    todo = [cik for cik in sorted(filings) if not bundle_path(directory, cik).exists()]

    def download(cik: str) -> str | None:
        try:
            documents = fetch_cik(client, cik, [f.accession for f in filings[cik]], spacing)
            write_bundle(bundle_path(directory, cik), {"cik": cik, "secCollectionId": collection,
                                                       "documents": documents})
        except (OSError, ValueError) as error:
            return f"{type(error).__name__}: {error}"
        return None

    failures = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for count, (cik, failure) in enumerate(zip(todo, pool.map(download, todo),
                                                   strict=True), start=1):
            if failure:
                failures[cik] = failure
                progress(f"{cik} failed: {failure}")
            if count % 25 == 0:
                progress(f"{count}/{len(todo)} CIKs downloaded")
    files = {bundle_path(directory, cik).name: file_sha256(bundle_path(directory, cik))
             for cik in sorted(filings) if bundle_path(directory, cik).exists()}
    manifest = {"source": ARCHIVES, "secCollectionId": collection, "ciks": len(filings),
                "filings": sum(len(found) for found in filings.values()), "files": files,
                "failures": failures}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                             encoding="utf-8")
    return manifest


# --- headers and profiles -------------------------------------------------------------------

def _field(name: str, text: str) -> str | None:
    match = re.search(rf"^<{name}>(.*)$", text, re.M)
    return None if match is None else match.group(1).strip()


def parse_header(text: str) -> dict:
    """Accession, form, acceptance and filers (CIK -> (assigned SIC, name)) of an EDGAR header."""
    filers = {}
    for block in re.findall(r"<FILER>(.*?)</FILER>", text, re.S):
        if (cik := _field("CIK", block)) is not None:
            filers[cik] = (_field("ASSIGNED-SIC", block) or None, _field("CONFORMED-NAME", block)
                           or "")
    acceptance = _field("ACCEPTANCE-DATETIME", text)
    return {"accession": _field("ACCESSION-NUMBER", text), "form": _field("TYPE", text),
            "acceptedAt": None if acceptance is None or not re.fullmatch(r"\d{14}", acceptance)
            else datetime.strptime(acceptance, "%Y%m%d%H%M%S").replace(tzinfo=EDGAR_TIME),
            "filers": filers}


def read_headers(path: Path) -> dict:
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def bundle_headers(cik: str, bundle: dict, filings: list[Filing], findings: Counter,
                   examples: dict[str, list]) -> list[Header]:
    """The headers of one CIK's filings; a header that is not the filing's own is a finding."""
    def finding(kind: str, accession: str, detail=None) -> None:
        findings[kind] += 1
        if len(examples[kind]) < EXAMPLES:
            examples[kind].append({"cik": cik, "accession": accession,
                                   **({"detail": detail} if detail is not None else {})})

    documents = {document["accession"]: document for document in bundle["documents"]}
    for accession in sorted(documents.keys() - {f.accession for f in filings}):
        finding("UNEXPECTED_HEADER", accession)
    headers = []
    for filing in filings:
        document = documents.get(filing.accession)
        if document is None or document["status"] != 200:
            finding("HEADER_MISSING", filing.accession)
            continue
        body = document["body"]
        if hashlib.sha256(body.encode("latin-1")).hexdigest() != document["sha256"]:
            finding("HEADER_CHECKSUM", filing.accession)
            continue
        parsed = parse_header(body)
        if parsed["accession"] != filing.accession:
            finding("HEADER_ACCESSION_DIFFERS", filing.accession, parsed["accession"])
            continue
        if parsed["form"] != filing.form:
            finding("HEADER_FORM_DIFFERS", filing.accession, parsed["form"])
        if parsed["acceptedAt"] != filing.accepted_at:
            finding("ACCEPTANCE_DIFFERS", filing.accession, str(parsed["acceptedAt"]))
        if cik not in parsed["filers"]:
            finding("FILER_MISSING", filing.accession, sorted(parsed["filers"]))
            continue
        sic, name = parsed["filers"][cik]
        if sic is not None and not re.fullmatch(r"\d{4}", sic):
            finding("INVALID_SIC", filing.accession, sic)
            continue
        if sic is None:
            finding("NO_ASSIGNED_SIC", filing.accession)
        if len(parsed["filers"]) > 1:
            finding("SEVERAL_FILERS", filing.accession, len(parsed["filers"]))
        headers.append(Header(filing.accession, sic, name, document["sha256"],
                              document["retrievedAt"]))
    return headers


# Findings that leave a filing without its own header block the import; the others are reported.
BLOCKING = {"UNEXPECTED_HEADER", "HEADER_MISSING", "HEADER_CHECKSUM", "HEADER_ACCESSION_DIFFERS",
            "HEADER_FORM_DIFFERS", "ACCEPTANCE_DIFFERS", "FILER_MISSING", "INVALID_SIC"}


def load_rules(cursor, version: str = PROFILE_MAPPING) -> tuple[str, list[Rule]]:
    cursor.execute("""
        SELECT v.rules_checksum, r.cik, r.sic_from, r.sic_to, r.model_profile,
               r.unsupported_reason
        FROM reference.profile_mapping_versions v
        JOIN reference.profile_mapping_rules r USING (profile_mapping_version_id)
        WHERE v.version = %s""", (version,))
    rows = cursor.fetchall()
    if not rows:
        raise SystemExit(f"profile mapping {version} is missing")
    return rows[0][0], [Rule(*row[1:]) for row in rows]


def profile(rules: list[Rule], cik: str, sic: str | None) -> Rule | None:
    """The rule scoring-inputs.sql picks: the CIK's own, else the narrowest SIC range."""
    numeric = int(sic) if sic is not None and re.fullmatch(r"\d{4}", sic) else None
    candidates = [rule for rule in rules if rule.cik == cik or (
        rule.cik is None and numeric is not None and rule.sic_from <= numeric <= rule.sic_to)]
    if not candidates:
        return None
    return min(candidates, key=lambda rule: (
        rule.cik is None, math.inf if rule.cik is not None else rule.sic_to - rule.sic_from,
        math.inf if rule.sic_from is None else rule.sic_from))


def month_ends(start: date, through: date) -> list[date]:
    found, current = [], start
    while current <= through:
        found.append(current)
        following = (current.replace(day=1) + timedelta(days=32)).replace(day=1)
        current = (following + timedelta(days=32)).replace(day=1) - timedelta(days=1)
    return found


def member_months(cursor, months: list[date]) -> dict[date, set[str]]:
    """The CIKs of the latest reconstructions in the index at each month-end."""
    cursor.execute("""
        SELECT p.cik, p.period_from, p.period_to FROM research.membership_periods p
        WHERE p.reconstruction_id IN (
            SELECT DISTINCT ON (universe_id) reconstruction_id
            FROM research.membership_reconstructions
            ORDER BY universe_id, sources_retrieved_at DESC, imported_at DESC)""")
    periods = cursor.fetchall()
    return {month: {cik for cik, start, end in periods
                    if start <= month and (end is None or month < end)} for month in months}


def known_by(month: date) -> datetime:
    """The end of the month-end day in New York: filings accepted by then are known."""
    return datetime.combine(month + timedelta(days=1), time(), EDGAR_TIME)


def profile_history(filings: dict[str, list[Filing]], headers: dict[str, dict[str, Header]],
                    rules: list[Rule], members: dict[date, set[str]]) -> dict:
    """Member profiles at every month-end, from the SIC of the latest filing accepted by then."""
    by_year: dict[int, Counter] = defaultdict(Counter)
    pilot: Counter = Counter()
    differs: Counter = Counter()
    examples: dict[tuple, dict] = {}
    for month, ciks in members.items():
        cutoff = known_by(month)
        for cik in ciks:
            known = [f for f in filings.get(cik, []) if f.accepted_at < cutoff]
            if not known:
                kind, today = "NO_FILING", None
            else:
                latest = known[-1]
                header = headers[cik][latest.accession]
                rule = profile(rules, cik, header.sic)
                kind = "UNMAPPED" if rule is None else rule.profile
                current = profile(rules, cik, latest.submissions_sic)
                today = "UNMAPPED" if current is None else current.profile
                if today != kind:
                    differs[f"{kind}->{today}"] += 1
                    key = (cik, kind, today)
                    entry = examples.setdefault(key, {
                        "cik": cik, "historical": kind, "withTodaysSic": today,
                        "sic": header.sic, "todaysSic": latest.submissions_sic,
                        "from": month.isoformat(), "months": 0})
                    entry["months"] += 1
                    entry["through"] = month.isoformat()
            by_year[month.year][kind] += 1
            if PILOT[0] <= month <= PILOT[1]:
                pilot[kind] += 1
    return {"knownBy": "end of the month-end day, New York time",
            "pilot": {"from": PILOT[0].isoformat(), "through": PILOT[1].isoformat(),
                      "memberMonths": dict(sorted(pilot.items()))},
            "byYear": {str(year): dict(sorted(counts.items()))
                       for year, counts in sorted(by_year.items())},
            "todaysSicWouldDiffer": {"memberMonths": dict(sorted(differs.items())),
                                     "members": sorted(examples.values(),
                                                       key=lambda e: (e["cik"], e["from"]))}}


def sic_changes(filings: dict[str, list[Filing]], headers: dict[str, dict[str, Header]],
                rules: list[Rule]) -> list[dict]:
    """Every change of a CIK's header SIC between consecutive filings, with the profiles."""
    changes = []
    for cik, found in sorted(filings.items()):
        previous = None
        for filing in found:
            header = headers.get(cik, {}).get(filing.accession)
            if header is None:
                continue
            if previous is not None and header.sic != previous.sic:
                before, after = profile(rules, cik, previous.sic), profile(rules, cik, header.sic)
                changes.append({"cik": cik, "accession": filing.accession,
                                "acceptedAt": filing.accepted_at.isoformat(),
                                "from": previous.sic, "to": header.sic,
                                "profileFrom": None if before is None else before.profile,
                                "profileTo": None if after is None else after.profile})
            previous = header
    return changes


def source_sha256() -> str:
    return hashlib.sha256(Path(__file__).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def check(connection, directory: Path, progress=lambda text: None) -> dict:
    """Everything an import needs, and the problems that stop it. Nothing is written."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    problems: list[str] = []
    collection = manifest["secCollectionId"]
    with connection.cursor() as cursor:
        sec_collection(cursor, collection)
        filings = collection_filings(cursor, collection)
        checksum, rules = load_rules(cursor)
        through = date.today().replace(day=1) - timedelta(days=1)
        members = member_months(cursor, month_ends(MONTHS_FROM, through))
    expected = {bundle_path(directory, cik).name for cik in filings}
    if missing := sorted(expected - manifest["files"].keys()):
        problems.append(f"MISSING_BUNDLES: {len(missing)}, e.g. {missing[:5]}")
    if extra := sorted(manifest["files"].keys() - expected):
        problems.append(f"UNEXPECTED_BUNDLES: {extra[:5]}")
    if manifest["failures"]:
        problems.append(f"FETCH_FAILURES: {sorted(manifest['failures'])[:5]}")
    for name, digest in sorted(manifest["files"].items()):
        if not (directory / name).exists() or file_sha256(directory / name) != digest:
            problems.append(f"CHECKSUM_MISMATCH: {name}")
    if problems:   # nothing is read from an incomplete or altered download
        return {"evidenceSha256": None, "counts": {}, "findings": {}, "problems": problems}
    findings: Counter = Counter()
    examples: dict[str, list] = defaultdict(list)
    headers: dict[str, dict[str, Header]] = {}
    retrieved: list[str] = []
    for count, cik in enumerate(sorted(filings), start=1):
        bundle = read_headers(bundle_path(directory, cik))
        if bundle["cik"] != cik or bundle["secCollectionId"] != collection:
            problems.append(f"BUNDLE_IDENTITY: {cik}")
            continue
        found = bundle_headers(cik, bundle, filings[cik], findings, examples)
        headers[cik] = {header.accession: header for header in found}
        retrieved += [header.retrieved_at for header in found]
        if count % 100 == 0:
            progress(f"{count}/{len(filings)} CIKs")
    for kind in sorted(findings.keys() & BLOCKING):
        problems.append(f"{kind}: {findings[kind]}, e.g. {examples[kind][:3]}")
    filing_count = sum(len(found) for found in filings.values())
    counts = {"ciks": len(filings), "filings": filing_count,
              "headers": sum(len(found) for found in headers.values()),
              "ciksWithSicChange": 0, "sicDiffersFromSubmissions": sum(
                  header.sic != filing.submissions_sic for cik, found in filings.items()
                  for filing in found
                  if (header := headers.get(cik, {}).get(filing.accession)) is not None)}
    result = {"secCollectionId": collection, "counts": counts,
              "findings": dict(sorted(findings.items())),
              "findingExamples": {kind: examples[kind] for kind in sorted(examples)},
              "problems": problems}
    if problems:
        return {"evidenceSha256": None, **result}
    changes = sic_changes(filings, headers, rules)
    counts["sicChanges"] = len(changes)
    counts["ciksWithSicChange"] = len({change["cik"] for change in changes})
    evidence = {"manifestFiles": manifest["files"], "secCollectionId": collection,
                "profileMapping": {"version": PROFILE_MAPPING, "rulesChecksum": checksum},
                "sourceSha256": source_sha256()}
    return {"evidenceSha256": canonical_json.sha256(canonical_json.write(evidence)),
            "evidence": evidence, "source": manifest["source"],
            "retrievedFrom": min(retrieved), "retrievedTo": max(retrieved), **result,
            "sicChanges": changes,
            "profiles": profile_history(filings, headers, rules, members),
            "headers": headers}


def store(connection, result: dict) -> dict:
    """Write one collection in one transaction; the same evidence imported again is a no-op."""
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("""
            SELECT collection_id FROM research.sec_header_collections
            WHERE evidence_sha256 = %s""", (result["evidenceSha256"],))
        if (existing := cursor.fetchone()) is not None:
            return {"collectionId": str(existing[0]), "imported": False}
        validation = {key: result[key] for key in ("counts", "findings", "sicChanges",
                                                   "profiles")}
        cursor.execute("""
            INSERT INTO research.sec_header_collections (sec_collection_id, profile_mapping,
                retrieved_from, retrieved_to, manifest, evidence_sha256, filing_count,
                validation)
            VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s::jsonb)
            RETURNING collection_id""",
                       (result["secCollectionId"], PROFILE_MAPPING, result["retrievedFrom"],
                        result["retrievedTo"],
                        json.dumps({**result["evidence"], "source": result["source"]}),
                        result["evidenceSha256"], result["counts"]["filings"],
                        json.dumps(validation, default=str)))
        collection = cursor.fetchone()[0]
        with cursor.copy("""
            COPY research.sec_filing_headers (collection_id, sec_collection_id, cik, accession,
                assigned_sic, conformed_name, header_sha256, retrieved_at) FROM STDIN""") as copy:
            for cik, found in sorted(result["headers"].items()):
                for header in found.values():
                    copy.write_row((collection, result["secCollectionId"], cik,
                                    header.accession, header.sic, header.name, header.sha256,
                                    header.retrieved_at))
    return {"collectionId": str(collection), "imported": True, "filings":
            result["counts"]["filings"]}


def summary(result: dict) -> dict:
    keys = ("evidenceSha256", "secCollectionId", "counts", "findings", "problems")
    found = {key: result[key] for key in keys if key in result}
    if "profiles" in result:
        found["pilotMemberMonths"] = result["profiles"]["pilot"]["memberMonths"]
        found["todaysSicWouldDiffer"] = result["profiles"]["todaysSicWouldDiffer"]["memberMonths"]
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    retrieve = commands.add_parser("fetch", help="download the EDGAR header of every filing")
    retrieve.add_argument("--output", type=Path, required=True)
    retrieve.add_argument("--collection", help="SEC collection (default: the latest imported)")
    retrieve.add_argument("--limit", type=int, help="first N CIKs (a quick sample)")
    retrieve.add_argument("--workers", type=int, default=4,
                          help="parallel downloads; request starts stay 0.12 s apart")
    for name in ("check", "import"):
        command = commands.add_parser(name, help=f"{name} the downloaded headers")
        command.add_argument("--bundles", type=Path, required=True)
        command.add_argument("--report", type=Path, help="write the full check report here")
    args = parser.parse_args(argv)
    progress = lambda text: print(text, file=sys.stderr, flush=True)  # noqa: E731
    env = read_env()
    with psycopg.connect(dsn(env)) as connection:
        connection.read_only = args.command != "import"
        if args.command == "fetch":
            agent = env.get("SEC_USER_AGENT", "").strip()
            if not agent:
                raise SystemExit("SEC_USER_AGENT is required by SEC")
            with connection.cursor() as cursor:
                collection = sec_collection(cursor, args.collection)
                filings = collection_filings(cursor, collection)
            if (args.output / "manifest.json").exists():   # a resumed download keeps its collection
                earlier = json.loads((args.output / "manifest.json").read_text(encoding="utf-8"))
                if earlier["secCollectionId"] != collection:
                    raise SystemExit(f"{args.output} holds collection {earlier['secCollectionId']}")
            if args.limit:
                filings = {cik: filings[cik] for cik in sorted(filings)[:args.limit]}
            manifest = fetch(Client(agent), filings, collection, args.output, progress,
                             args.workers)
            print(json.dumps({key: manifest[key] for key in ("secCollectionId", "ciks", "filings",
                                                             "failures")}, indent=2))
            return 0 if not manifest["failures"] else 1
        result = check(connection, args.bundles, progress)
        if args.report:
            report = {key: value for key, value in result.items() if key != "headers"}
            args.report.write_text(json.dumps(report, indent=2, default=str) + "\n",
                                   encoding="utf-8")
        if args.command == "check" or result["problems"]:
            print(json.dumps(summary(result), indent=2, default=str))
            return 1 if result["problems"] else 0
        connection.commit()
        try:
            print(json.dumps(store(connection, result), indent=2))
        except psycopg.errors.UndefinedTable as error:
            raise SystemExit("research.sec_header_collections is missing: apply V038 first") \
                from error
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
