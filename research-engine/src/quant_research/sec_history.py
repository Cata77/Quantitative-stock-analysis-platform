"""SEC filings for the historical research pipeline (P4).

``fetch`` downloads, for every CIK of the reconstructed index membership (``research.membership_
periods``), the SEC submissions history (with the older pages that overlap the window) and the
XBRL companyfacts, as the collector's SecDataClient does. Each CIK becomes one gzip file holding
the response bodies with their SHA-256 and retrieval time; existing files are kept, so an
interrupted download resumes. ``manifest.json`` lists every file with its SHA-256.

``parity`` checks ``quant_research.sec_canonical`` against the collector. It re-reads the SEC
bundles that a production collection stored (``operations.source_artifacts``), parses them in
Python with the same window and mapping, and compares the result with the filings and facts Java
wrote for those artifacts. The comparison covers filing fields and revision hashes, plus every
fact's metric, values, quality, priority and context. Java's source fact hashes depend on the
JVM run (see ``_resolved``): they are counted, not required. Nothing is written to the
database. The connection is read-only (``QUANT_DB_DSN``, else the local credentials of
``infrastructure/.env``).

``check`` parses every downloaded CIK with the mapping's rules and reports what an import would
write. Integrity and completeness stop it: every member CIK has a bundle, every file matches the
manifest, no download failed. So does a disagreement with the production collection of the same
mapping. In its window, the same CIK must have the same accessions with the same revision hashes,
which cover every fact. CIKs without companyfacts, without supported filings, or rejected by the
parser are recorded as issues, not repaired. ``import`` repeats the check and writes one
immutable collection (``research.sec_collections``, ``sec_filings``, ``sec_facts``, migration
V036) in one transaction; the same evidence imported twice is a no-op. Writes use the Python
publisher's connection, as ``membership_import`` does.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.sec_history fetch --output DIR [--start 2010-01-01]
    python -m quant_research.sec_history check --bundles DIR [--report FILE]
    python -m quant_research.sec_history import --bundles DIR [--report FILE]
    python -m quant_research.sec_history parity --mapping sec-us-gaap-v3 --output FILE [--limit N]
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from pathlib import Path

import psycopg

from . import sec_canonical as sec
from .membership_identity import Client
from .publication import canonical_json
from .publication.monthly import dsn, read_env

EXAMPLES = 25                        # mismatches kept per kind in a report
SEC_DATA = "https://data.sec.gov"
HISTORY_START = date(2010, 1, 1)     # filings kept from here (ROADMAP P4: collection from 2010)
REQUEST_PAUSE = 0.12                 # seconds after each SEC request (SEC allows 10 per second)
MAX_SUBMISSION_PAGES = 40            # SEC_MAX_SUBMISSION_PAGES default of the collector


# --- retrieval ------------------------------------------------------------------------------

def membership_ciks(cursor) -> list[str]:
    """CIKs of the latest reconstruction of each index."""
    cursor.execute("""
        SELECT DISTINCT p.cik FROM research.membership_periods p
        WHERE p.reconstruction_id IN (
            SELECT DISTINCT ON (universe_id) reconstruction_id
            FROM research.membership_reconstructions
            ORDER BY universe_id, sources_retrieved_at DESC, imported_at DESC)
        ORDER BY p.cik""")
    return [row[0] for row in cursor.fetchall()]


def bundle_path(directory: Path, cik: str) -> Path:
    return directory / f"CIK{cik}.json.gz"


class Spacing:
    """Request starts at least ``seconds`` apart, across worker threads."""

    def __init__(self, seconds: float = REQUEST_PAUSE, sleep=time.sleep):
        self.seconds, self.sleep = seconds, sleep
        self.lock, self.last = threading.Lock(), float("-inf")

    def wait(self) -> None:
        with self.lock:
            delay = self.last + self.seconds - time.monotonic()
            if delay > 0:
                self.sleep(delay)
            self.last = time.monotonic()


def _get(client: Client, url: str, documents: list[dict], spacing: Spacing) -> dict | None:
    spacing.wait()
    retrieved = datetime.now(UTC).isoformat()
    raw = client.raw(url, 0)
    if raw is None:
        documents.append({"url": url, "status": 404, "retrievedAt": retrieved})
        return None
    documents.append({"url": url, "status": 200, "retrievedAt": retrieved,
                      "sha256": hashlib.sha256(raw).hexdigest(), "body": raw.decode("utf-8")})
    return json.loads(raw)


def fetch_cik(client: Client, cik: str, start: date, through: date,
              spacing: Spacing | None = None, max_pages: int = MAX_SUBMISSION_PAGES) -> dict:
    """The SEC responses of one CIK, as SecDataClient.fetch reads them.

    ``max_pages`` only refuses an issuer with more submissions pages in the window; it never
    truncates one. Since 2010 the banks that issue structured notes need more than the
    collector's default (JPMorgan 68 pages, Morgan Stanley 43, read on 2026-12-11).
    """
    spacing = spacing or Spacing()
    documents: list[dict] = []
    root = _get(client, f"{SEC_DATA}/submissions/CIK{cik}.json", documents, spacing)
    if root is not None:
        if f"{int(str(root['cik'])):010d}" != cik:
            raise sec.SecDataError("submissions CIK differs from request")
        names: set[str] = set()
        for page in root.get("filings", {}).get("files", []):
            if (date.fromisoformat(page["filingTo"]) < start
                    or date.fromisoformat(page["filingFrom"]) > through):
                continue
            name = page["name"]
            if (not re.fullmatch(rf"CIK{cik}-submissions-[0-9]+\.json", name) or name in names
                    or len(names) >= max_pages):
                raise sec.SecDataError("invalid/repeated/excessive submissions page")
            names.add(name)
            _get(client, f"{SEC_DATA}/submissions/{name}", documents, spacing)
        _get(client, f"{SEC_DATA}/api/xbrl/companyfacts/CIK{cik}.json", documents, spacing)
    return {"cik": cik, "start": start.isoformat(), "through": through.isoformat(),
            "documents": documents}


def write_bundle(path: Path, bundle: dict) -> None:
    temporary = path.with_suffix(".tmp")
    with gzip.open(temporary, "wt", encoding="utf-8") as handle:
        json.dump(bundle, handle, ensure_ascii=False)
    os.replace(temporary, path)


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def fetch(client: Client, ciks: list[str], directory: Path, start: date, through: date,
          progress=lambda text: None, workers: int = 1,
          max_pages: int = MAX_SUBMISSION_PAGES) -> dict:
    """Download the CIKs without a bundle; several workers share one request spacing."""
    directory.mkdir(parents=True, exist_ok=True)
    spacing = Spacing(sleep=client.sleep)
    todo = [cik for cik in ciks if not bundle_path(directory, cik).exists()]

    def download(cik: str) -> str | None:
        try:
            write_bundle(bundle_path(directory, cik), fetch_cik(client, cik, start, through,
                                                                spacing, max_pages))
        except (sec.SecDataError, KeyError, ValueError, OSError) as error:
            return f"{type(error).__name__}: {error}"
        return None

    failures = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for count, (cik, failure) in enumerate(zip(todo, pool.map(download, todo),
                                                   strict=True), start=1):
            if failure:
                failures[cik] = failure
            if count % 25 == 0:
                progress(f"{count}/{len(todo)} CIKs downloaded")
    return write_manifest(directory, ciks, start, through, failures, max_pages)


def write_manifest(directory: Path, ciks: list[str], start: date, through: date,
                   failures: dict[str, str], max_pages: int = MAX_SUBMISSION_PAGES) -> dict:
    files = {bundle_path(directory, cik).name: file_sha256(bundle_path(directory, cik))
             for cik in ciks if bundle_path(directory, cik).exists()}
    manifest = {"source": SEC_DATA, "start": start.isoformat(), "through": through.isoformat(),
                "maxSubmissionPages": max_pages, "ciks": len(ciks), "files": files,
                "failures": failures}
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n",
                                             encoding="utf-8")
    return manifest


def read_bundle_file(path: Path) -> dict:
    """A fetched CIK as the parser needs it: companyfacts, catalogs, SIC, retrieval times."""
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        stored_bundle = json.load(handle)
    cik = stored_bundle["cik"]
    documents = {document["url"]: document for document in stored_bundle.pop("documents")}
    root = documents.get(f"{SEC_DATA}/submissions/CIK{cik}.json")
    result = {"cik": cik, "company": None, "catalogs": [], "sic": "",
              "retrievedAt": max(d["retrievedAt"] for d in documents.values()),
              "submissions": root is not None and root["status"] == 200}
    for document in documents.values():
        if document["status"] == 200 and hashlib.sha256(
                document["body"].encode("utf-8")).hexdigest() != document["sha256"]:
            raise sec.SecDataError(f"checksum mismatch in {path.name}: {document['url']}")

    def body(document: dict):
        """Parse a response and drop its text: a large filer's bundle is read one at a time."""
        text, document["body"] = document["body"], None
        return canonical_json.read(text)

    if not result["submissions"]:
        return result
    submissions = body(root)
    result["sic"] = "" if submissions.get("sic") is None else str(submissions["sic"])
    result["catalogs"].append(submissions["filings"]["recent"])
    for page in submissions["filings"].get("files", []):
        document = documents.get(f"{SEC_DATA}/submissions/{page['name']}")
        if document is not None and document["status"] == 200:
            result["catalogs"].append(body(document))
    facts = documents.get(f"{SEC_DATA}/api/xbrl/companyfacts/CIK{cik}.json")
    if facts is not None and facts["status"] == 200:
        result["company"] = body(facts)
        result["factsSha256"], result["factsRetrievedAt"] = facts["sha256"], facts["retrievedAt"]
    return result


def load_mappings(cursor, version: str) -> tuple[dict[str, sec.Mapping], set[str]]:
    """The mapping rows Java reads: the collector's concept set and the store's rules."""
    cursor.execute("""
        SELECT m.taxonomy, m.source_concept, m.metric_code, m.source_unit, m.multiplier,
               m.priority, d.period_type, m.valid_from, m.valid_to
        FROM fundamentals.source_metric_mappings m
        JOIN fundamentals.metric_definitions d USING (metric_code)
        WHERE m.mapping_version = %s""", (version,))
    mappings = {f"{row[0]}:{row[1]}": sec.Mapping(row[2], row[3], row[4], row[5], row[6],
                                                    row[7], row[8])
                for row in cursor.fetchall()}
    if not mappings:
        raise ValueError(f"unknown fundamental mapping version {version}")
    return mappings, set(mappings)


def collection_runs(cursor, version: str) -> list[dict]:
    """SEC collection runs of a mapping version, with the window their parser used."""
    cursor.execute("""
        SELECT r.ingestion_run_id, (j.configuration->>'startDate')::date, r.window_end
        FROM operations.ingestion_runs r JOIN operations.job_definitions j USING (job_definition_id)
        WHERE j.configuration->>'eventType' = 'FILING_FACTS'
          AND j.configuration->>'mappingVersion' = %s
        ORDER BY r.created_at, r.ingestion_run_id""", (version,))
    return [{"run": str(row[0]), "start": row[1], "through": row[2]}
            for row in cursor.fetchall()]


def run_artifacts(cursor, run: str, parser: str) -> list[tuple[str, str]]:
    cursor.execute("""
        SELECT source_artifact_id, split_part(request_key, ':', 2)
        FROM operations.source_artifacts
        WHERE request_key LIKE 'sec:%%:' || %s AND parser_version = %s
        ORDER BY request_key, retrieved_at, source_artifact_id""", (run, parser))
    return [(str(row[0]), row[1]) for row in cursor.fetchall()]


def read_bundle(cursor, artifact: str) -> tuple[dict, list, str]:
    # Read as text so numbers stay decimals, as Jackson reads them.
    cursor.execute("""
        SELECT (inline_content->'companyFacts')::text, (inline_content->'catalogs')::text,
               inline_content->>'sic'
        FROM operations.source_artifacts WHERE source_artifact_id = %s""", (artifact,))
    facts, catalogs, sic = cursor.fetchone()
    return canonical_json.read(facts), canonical_json.read(catalogs), sic or ""


def stored(cursor, artifacts: list[str], version: str) -> tuple[dict[str, dict],
                                                                dict[str, list]]:
    """The filings and facts Java wrote from the artifacts of one CIK in one run.

    A multi-class issuer (Alphabet, Fox, News Corp) can have one artifact per class: a filing is
    stored once, linked to whichever artifact its first class wrote.
    """
    cursor.execute("""
        SELECT filing_id, accession, revision_hash, form, fiscal_period_end, filed_date,
               accepted_at, amends_accession, primary_document, parser_version
        FROM fundamentals.filings WHERE source_artifact_id = ANY(%s::uuid[])
          AND mapping_version = %s""", (artifacts, version))
    filings, by_id = {}, {}
    for row in cursor.fetchall():
        record = {"revisionHash": row[2], "form": row[3], "fiscalPeriodEnd": row[4],
                  "filedDate": row[5], "acceptedAt": row[6].astimezone(UTC),
                  "amendsAccession": row[7], "primaryDocument": row[8], "parserVersion": row[9]}
        filings[row[1]] = record
        by_id[row[0]] = row[1]
    cursor.execute("""
        SELECT filing_id, taxonomy, source_concept, period_start, period_end, unit,
               source_value::text, numeric_value::text, metric_code, priority, quality_state,
               dimensions::text, source_context::text, source_fact_hash
        FROM fundamentals.fundamental_facts WHERE source_artifact_id = ANY(%s::uuid[])
          AND mapping_version = %s""", (artifacts, version))
    facts: dict[str, list] = {}
    for row in cursor.fetchall():
        facts.setdefault(by_id[row[0]], []).append({
            "content": _content(row[1], row[2], row[3], row[4], row[5],
                                canonical_json.read(row[6]),
                                None if row[7] is None else canonical_json.read(row[7]),
                                row[8], row[9], row[10], canonical_json.read(row[11]),
                                canonical_json.read(row[12])),
            "hash": row[13]})
    return filings, facts


def _number(value) -> str | None:
    return None if value is None else canonical_json.write(value)


def _content(taxonomy, concept, start, end, unit, source, numeric, metric, priority, state,
             dimensions, context) -> tuple:
    return (taxonomy, concept, None if start is None else str(start), str(end), unit,
            _number(source), _number(numeric), metric, priority, state,
            canonical_json.write(dimensions), canonical_json.write(context))


def python_rows(filing: sec.Filing, mappings: dict[str, sec.Mapping]) -> list[dict]:
    rows = []
    for row in sec.canonical_facts(filing, mappings):
        fact = row.fact
        rows.append({"content": _content(fact.taxonomy, fact.concept, fact.start, fact.end,
                                         fact.unit, fact.value, row.numeric_value, row.metric,
                                         row.priority, row.quality, fact.dimensions,
                                         fact.context),
                     "hash": row.source_hash})
    return rows


class Report:
    def __init__(self, version: str):
        self.version = version
        self.counts: Counter = Counter()
        self.examples: dict[str, list] = {}

    def example(self, kind: str, detail: dict) -> None:
        self.counts[kind] += 1
        bucket = self.examples.setdefault(kind, [])
        if len(bucket) < EXAMPLES:
            bucket.append(detail)

    def compare(self, cik: str, filings: list[sec.Filing], database: dict[str, dict],
                database_facts: dict[str, list], mappings: dict[str, sec.Mapping]) -> None:
        self.counts["issuers"] += 1
        names = {filing.accession: filing for filing in filings}
        self.counts["pythonFilings"] += len(names)
        self.counts["databaseFilings"] += len(database)
        for accession in sorted(names.keys() - database.keys()):
            self.example("filingOnlyPython", {"cik": cik, "accession": accession})
        for accession in sorted(database.keys() - names.keys()):
            self.example("filingOnlyDatabase", {"cik": cik, "accession": accession})
        for accession in sorted(names.keys() & database.keys()):
            filing, row = names[accession], database[accession]
            mine = {"revisionHash": sec.revision_hash(filing), "form": filing.form,
                    "fiscalPeriodEnd": filing.fiscal_period_end, "filedDate": filing.filed_date,
                    "acceptedAt": filing.accepted_at, "amendsAccession": filing.amends_accession,
                    "primaryDocument": filing.primary_document,
                    "parserVersion": sec.parser_version(filing.mapping_version)}
            differing = sorted(key for key in mine if mine[key] != row[key])
            self.counts["filingsCompared"] += 1
            if differing == ["revisionHash"]:
                self.example("revisionHashOnly", {"cik": cik, "accession": accession})
            elif differing:
                self.example("filingFields", {"cik": cik, "accession": accession,
                                              "fields": differing})
            else:
                self.counts["filingsIdentical"] += 1
            self._facts(cik, accession, python_rows(filing, mappings),
                        database_facts.get(accession, []))

    def _facts(self, cik: str, accession: str, mine: list[dict], theirs: list[dict]) -> None:
        self.counts["pythonFacts"] += len(mine)
        self.counts["databaseFacts"] += len(theirs)
        python_content = Counter(_resolved(mine))
        database_content = Counter(_resolved(theirs))
        only_python = python_content - database_content
        only_database = database_content - python_content
        self.counts["factContentEqual"] += sum((python_content & database_content).values())
        for content in list(only_python)[:3]:
            self.example("factOnlyPython", {"cik": cik, "accession": accession,
                                            "fact": _describe(content)})
        for content in list(only_database)[:3]:
            self.example("factOnlyDatabase", {"cik": cik, "accession": accession,
                                              "fact": _describe(content)})
        self.counts["factOnlyPythonTotal"] += sum(only_python.values())
        self.counts["factOnlyDatabaseTotal"] += sum(only_database.values())
        python_hashes = Counter(row["hash"] for row in mine)
        database_hashes = Counter(row["hash"] for row in theirs)
        self.counts["factHashEqual"] += sum((python_hashes & database_hashes).values())

    def document(self, runs: list[dict]) -> dict:
        identical = (self.counts["filingOnlyPython"] == self.counts["filingOnlyDatabase"]
                     == self.counts["filingFields"] == self.counts["revisionHashOnly"]
                     == self.counts["factOnlyPythonTotal"]
                     == self.counts["factOnlyDatabaseTotal"] == self.counts["pythonErrors"]
                     == self.counts["artifactsDisagree"] == 0)
        return {"mapping": self.version, "checkedAt": datetime.now(UTC).isoformat(),
                "runs": [{**run, "start": str(run["start"]), "through": str(run["through"])}
                         for run in runs],
                "identical": identical, "counts": dict(sorted(self.counts.items())),
                "examples": self.examples}


def _resolved(rows: list[dict]) -> list[tuple]:
    """Fact contents with the source hashes of a reconciled fact replaced by the facts they name.

    Java writes a fact's context in the iteration order of ``Map.copyOf``, which depends on a
    salt chosen at every JVM start; its source fact hashes are therefore not reproducible across
    runs. Python hashes the sorted context. The references are compared through the facts they
    point to, inside each system.
    """
    by_hash = {row["hash"]: row["content"] for row in rows}
    result = []
    for row in rows:
        content = row["content"]
        if content[0] == sec.RECONCILED_TAXONOMY:
            context = canonical_json.read(content[11])
            context["sourceFactHashes"] = sorted(
                json.dumps(by_hash.get(value, ("MISSING_SOURCE_FACT", value)))
                for value in context.get("sourceFactHashes", []))
            content = (*content[:11], canonical_json.write(context))
        result.append(content)
    return result


def _describe(content: tuple) -> dict:
    names = ("taxonomy", "concept", "start", "end", "unit", "source", "numeric", "metric",
             "priority", "quality", "dimensions", "context")
    return dict(zip(names, content, strict=True))


# --- collection check and import -----------------------------------------------------------

def parser_source_sha256() -> str:
    """SHA-256 of the parser module, line endings normalized (core.autocrlf changes them)."""
    text = Path(sec.__file__).read_bytes().replace(b"\r\n", b"\n")
    return hashlib.sha256(text).hexdigest()


def mapping_rows_sha256(mappings: dict[str, sec.Mapping]) -> str:
    rows = [[key, m.metric, m.unit, canonical_json.write(m.multiplier), m.priority, m.period,
             m.valid_from.isoformat(), None if m.valid_to is None else m.valid_to.isoformat()]
            for key, m in sorted(mappings.items())]
    return canonical_json.sha256(canonical_json.write(rows))


def production_revisions(cursor, version: str) -> tuple[dict[str, dict[str, str]],
                                                         dict | None]:
    """Revision hashes of the production collection of a mapping, per CIK, and its window.

    Without a production collection of the mapping there is nothing to compare (``None``).
    """
    runs = collection_runs(cursor, version)
    if not runs:
        return {}, None
    if len(runs) > 1:
        raise ValueError(f"expected one production SEC run for {version}, found {len(runs)}")
    cursor.execute("""
        SELECT i.cik, f.accession, f.revision_hash FROM fundamentals.filings f
        JOIN reference.issuers i USING (issuer_id) WHERE f.mapping_version = %s""", (version,))
    result: dict[str, dict[str, str]] = {}
    for cik, accession, revision in cursor.fetchall():
        result.setdefault(cik, {})[accession] = revision
    return result, runs[0]


def collection_rows(directory: Path, manifest: dict, mappings: dict[str, sec.Mapping],
                    concepts: set[str], version: str):
    """Per CIK: the bundle, its filings and fact rows, or the reason it has none."""
    start = date.fromisoformat(manifest["start"])
    through = date.fromisoformat(manifest["through"])
    for name in sorted(manifest["files"]):
        bundle = read_bundle_file(directory / name)
        cik = bundle["cik"]
        if not bundle["submissions"]:
            yield cik, bundle, [], "NO_SUBMISSIONS"
            continue
        if bundle["company"] is None:
            yield cik, bundle, [], "NO_COMPANYFACTS"
            continue
        rejected: dict[str, str] = {}
        try:
            filings = sec.parse(cik, bundle["company"], bundle["catalogs"], start, through,
                                bundle["sic"], concepts, version, rejected)
            rows = [(filing, sec.canonical_facts(filing, mappings)) for filing in filings]
        except ValueError as error:
            yield cik, bundle, [], f"PARSER_REJECTED: {error}"
            continue
        issue = ["FILINGS_REJECTED: " + "; ".join(
            f"{accession} {reason}" for accession, reason in sorted(rejected.items()))] \
            if rejected else []
        if not rows:
            issue.append("NO_SUPPORTED_FILINGS")
        yield cik, bundle, rows, " | ".join(issue) or None


def frame_free(filing: sec.Filing) -> list[str]:
    """The filing's content without SEC's ``frame`` marks, as sorted canonical facts.

    SEC moves a ``frame`` (the fact that stands for a calendar period) to the newest filing that
    reports the period, so the facts of an old filing change between two downloads although the
    filing does not. ``revision_hash`` covers the marks; this comparison leaves them out.
    """
    payload = filing.payload()
    facts = payload.pop("facts")
    return [canonical_json.write(payload)] + sorted(
        canonical_json.write({**fact, "context": {k: v for k, v in fact["context"].items()
                                                  if k != "frame"}}) for fact in facts)


def production_filings(cursor, run: str, version: str, cik: str) -> tuple[dict, str | None]:
    """The production run's filings of one CIK, parsed from its stored SEC artifacts, and when
    the last of those artifacts was retrieved."""
    filings: dict[str, sec.Filing] = {}
    cursor.execute("""
        SELECT source_artifact_id, retrieved_at FROM operations.source_artifacts
        WHERE request_key = 'sec:' || %s || ':' || %s AND parser_version = %s
        ORDER BY retrieved_at, source_artifact_id""", (cik, run, sec.parser_version(version)))
    artifacts = cursor.fetchall()
    window = next(r for r in collection_runs(cursor, version) if r["run"] == run)
    mappings, concepts = load_mappings(cursor, version)
    for artifact, _ in artifacts:
        company, catalogs, sic = read_bundle(cursor, str(artifact))
        for filing in sec.parse(cik, company, catalogs, window["start"], window["through"], sic,
                                concepts, version):
            filings.setdefault(filing.accession, filing)
    return filings, (max(r[1] for r in artifacts) if artifacts else None)


def overlap_state(accession: str, mine: dict[str, sec.Filing], known: dict[str, str],
                  production: dict[str, sec.Filing], retrieved_at) -> str:
    """How one accession of the production window compares with the production collection.

    ``equal``: same revision. ``frameOnly``: production's stored revision, read again from its
    own artifact, differs only in SEC ``frame`` marks. ``acceptedAfterProduction``: accepted by
    EDGAR after production downloaded the CIK. Any other state is a disagreement.
    """
    if accession not in known:
        filing = mine[accession]
        return ("acceptedAfterProduction" if retrieved_at is not None
                and filing.accepted_at > retrieved_at else "onlyHistory")
    if accession not in mine:
        return "onlyProduction"
    if sec.revision_hash(mine[accession]) == known[accession]:
        return "equal"
    stored = production.get(accession)
    if (stored is not None and sec.revision_hash(stored) == known[accession]
            and frame_free(stored) == frame_free(mine[accession])):
        return "frameOnly"
    return "revisionDiffers"


def check(connection, directory: Path, version: str, progress=lambda text: None) -> dict:
    """Everything an import needs, and the problems that stop it. Nothing is written."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    problems: list[str] = []
    with connection.cursor() as cursor:
        expected = set(membership_ciks(cursor))
        mappings, concepts = load_mappings(cursor, version)
        production, window = production_revisions(cursor, version)
    present = {name[3:13] for name in manifest["files"]}
    if missing := sorted(expected - present):
        problems.append(f"MISSING_BUNDLES: {len(missing)} member CIKs, e.g. {missing[:5]}")
    if extra := sorted(present - expected):
        problems.append(f"UNEXPECTED_BUNDLES: {extra[:5]}")
    if manifest["failures"]:
        problems.append(f"FETCH_FAILURES: {sorted(manifest['failures'])[:5]}")
    for name, digest in sorted(manifest["files"].items()):
        if not (directory / name).exists() or file_sha256(directory / name) != digest:
            problems.append(f"CHECKSUM_MISMATCH: {name}")
    if problems:   # nothing is parsed from an incomplete or altered download
        return {"evidenceSha256": None, "counts": {}, "issueKinds": {},
                "productionOverlap": None, "problems": problems}
    counts: Counter = Counter()
    issues: dict[str, str] = {}
    overlap: Counter = Counter()
    overlap_examples: list[dict] = []
    retrieved: list[str] = []
    for count, (cik, bundle, rows, issue) in enumerate(
            collection_rows(directory, manifest, mappings, concepts, version), start=1):
        if count % 50 == 0:
            progress(f"{count}/{len(manifest['files'])} bundles")
        retrieved.append(bundle["retrievedAt"])
        counts["issuers"] += 1
        if issue:
            issues[cik] = issue
        counts["filings"] += len(rows)
        counts["facts"] += sum(len(facts) for _, facts in rows)
        counts["validFacts"] += sum(f.quality == "VALID" for _, facts in rows for f in facts)
        # The production collection of the same mapping: for a CIK it collected, the same
        # accessions in its window with the same revisions (the hash covers every fact).
        if cik not in production:
            continue
        overlap["issuers"] += 1
        known = production[cik]
        mine = {f.accession: f for f, _ in rows
                if window["start"] <= f.filed_date <= window["through"]}
        stored, retrieved_at = {}, None
        if any(mine.get(a) is None or sec.revision_hash(mine[a]) != known[a] for a in known) \
                or mine.keys() - known.keys():
            with connection.cursor() as cursor:
                stored, retrieved_at = production_filings(cursor, window["run"], version, cik)
        for accession in sorted(mine.keys() | known.keys()):
            state = overlap_state(accession, mine, known, stored, retrieved_at)
            overlap[state] += 1
            if state not in ("equal", "frameOnly") and len(overlap_examples) < EXAMPLES:
                overlap_examples.append({"cik": cik, "accession": accession, "state": state})
    if overlap["onlyProduction"] or overlap["revisionDiffers"] or overlap["onlyHistory"]:
        problems.append(f"PRODUCTION_OVERLAP_DIFFERS: {dict(overlap)}")
    evidence = {"manifestFiles": manifest["files"], "start": manifest["start"],
                "through": manifest["through"], "mappingVersion": version,
                "mappingRowsSha256": mapping_rows_sha256(mappings),
                "parserVersion": sec.parser_version(version),
                "parserSourceSha256": parser_source_sha256()}
    return {"evidenceSha256": canonical_json.sha256(canonical_json.write(evidence)),
            "evidence": evidence, "source": manifest["source"],
            "retrievedFrom": min(retrieved), "retrievedTo": max(retrieved),
            "counts": dict(counts), "issues": dict(sorted(issues.items())),
            "issueKinds": dict(Counter(i.split(":")[0] for i in issues.values())),
            "productionOverlap": {"window": None if window is None else {
                "run": window["run"], "start": str(window["start"]),
                "through": str(window["through"])},
                                  "counts": dict(overlap), "examples": overlap_examples},
            "problems": problems}


def store(connection, directory: Path, version: str, result: dict,
          progress=lambda text: None) -> dict:
    """Write one collection in one transaction; the same evidence imported again is a no-op."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    with connection.transaction(), connection.cursor() as cursor:
        # Every fact checks its filing (foreign key) and the plan of that check is made once,
        # while the transaction's filings are still few. Once autovacuum has seen the tables
        # empty (after an aborted import), it is a sequential scan, and each fact then reads
        # every filing written before it: on 2026-12-11 the import became ten times slower.
        cursor.execute("SET LOCAL enable_seqscan = off")
        cursor.execute("""
            SELECT collection_id FROM research.sec_collections
            WHERE mapping_version = %s AND evidence_sha256 = %s""",
                       (version, result["evidenceSha256"]))
        if (existing := cursor.fetchone()) is not None:
            return {"collectionId": str(existing[0]), "imported": False}
        mappings, concepts = load_mappings(cursor, version)
        counts = result["counts"]
        cursor.execute("""
            INSERT INTO research.sec_collections (mapping_version, parser_version, filed_from,
                filed_through, retrieved_from, retrieved_to, manifest, evidence_sha256,
                issuer_count, filing_count, fact_count, issues)
            VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb, %s, %s, %s, %s, %s::jsonb)
            RETURNING collection_id""",
                       (version, sec.parser_version(version), manifest["start"],
                        manifest["through"], result["retrievedFrom"], result["retrievedTo"],
                        json.dumps({**result["evidence"], "source": result["source"],
                                    "maxSubmissionPages": manifest.get("maxSubmissionPages"),
                                    "productionOverlap": result["productionOverlap"]}),
                        result["evidenceSha256"], counts["issuers"], counts["filings"],
                        counts["facts"], json.dumps(result["issues"])))
        collection = cursor.fetchone()[0]
        for count, (cik, bundle, rows, _) in enumerate(
                collection_rows(directory, manifest, mappings, concepts, version), start=1):
            if not rows:
                continue
            with cursor.copy("""
                COPY research.sec_filings (collection_id, cik, accession, revision_hash, form,
                    fiscal_period_end, filed_date, accepted_at, amends_accession,
                    primary_document, sic, source_sha256, retrieved_at) FROM STDIN""") as copy:
                for filing, _ in rows:
                    copy.write_row((collection, cik, filing.accession, sec.revision_hash(filing),
                                    filing.form, filing.fiscal_period_end, filing.filed_date,
                                    filing.accepted_at, filing.amends_accession,
                                    filing.primary_document, filing.sic,
                                    bundle["factsSha256"], bundle["factsRetrievedAt"]))
            with cursor.copy("""
                COPY research.sec_facts (collection_id, cik, accession, source_fact_hash,
                    metric_code, taxonomy, source_concept, period_start, period_end,
                    source_value, numeric_value, unit, dimensions, source_context, priority,
                    quality_state) FROM STDIN""") as copy:
                for filing, facts in rows:
                    for row in facts:
                        fact = row.fact
                        copy.write_row((collection, cik, filing.accession, row.source_hash,
                                        row.metric, fact.taxonomy, fact.concept, fact.start,
                                        fact.end, fact.value, row.numeric_value, fact.unit,
                                        canonical_json.write(fact.dimensions),
                                        canonical_json.write(fact.context), row.priority,
                                        row.quality))
            if count % 50 == 0:
                progress(f"{count} bundles written")
    return {"collectionId": str(collection), "imported": True, **counts}


def parity(connection, version: str, limit: int | None = None,
           progress=lambda text: None) -> dict:
    report = Report(version)
    with connection.cursor() as cursor:
        mappings, concepts = load_mappings(cursor, version)
        runs = collection_runs(cursor, version)
        if not runs:
            raise ValueError(f"no SEC collection run for {version}")
        for run in runs:
            by_cik: dict[str, list[str]] = {}
            for artifact, cik in run_artifacts(cursor, run["run"], sec.parser_version(version)):
                by_cik.setdefault(cik, []).append(artifact)
            ciks = sorted(by_cik)[:limit]
            for count, cik in enumerate(ciks, start=1):
                parsed = []
                try:
                    for artifact in by_cik[cik]:
                        company, catalogs, sic = read_bundle(cursor, artifact)
                        parsed.append(sec.parse(cik, company, catalogs, run["start"],
                                                run["through"], sic, concepts, version))
                except ValueError as error:
                    report.example("pythonErrors", {"cik": cik, "error": str(error)})
                    continue
                revisions = [sorted(sec.revision_hash(f) for f in filings) for filings in parsed]
                report.counts["duplicateArtifacts"] += len(parsed) - 1
                if any(other != revisions[0] for other in revisions[1:]):
                    report.example("artifactsDisagree", {"cik": cik})
                database, database_facts = stored(cursor, by_cik[cik], version)
                report.compare(cik, parsed[0], database, database_facts, mappings)
                if count % 25 == 0:
                    progress(f"{count}/{len(ciks)} CIKs")
    return report.document(runs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    retrieve = commands.add_parser("fetch", help="download the SEC history of member CIKs")
    retrieve.add_argument("--output", type=Path, required=True)
    retrieve.add_argument("--start", type=date.fromisoformat, default=HISTORY_START)
    retrieve.add_argument("--limit", type=int, help="first N CIKs (a quick sample)")
    retrieve.add_argument("--workers", type=int, default=4,
                          help="parallel downloads; request starts stay 0.12 s apart")
    retrieve.add_argument("--max-pages", type=int, default=MAX_SUBMISSION_PAGES,
                          help="refuse an issuer with more submissions pages in the window")
    compare = commands.add_parser("parity", help="compare the Python port with stored Java facts")
    compare.add_argument("--mapping", default="sec-us-gaap-v3", choices=sorted(sec.SEC_MAPPINGS))
    compare.add_argument("--output", type=Path, required=True)
    compare.add_argument("--limit", type=int, help="first N CIKs per run (a quick sample)")
    for name in ("check", "import"):
        command = commands.add_parser(name, help=f"{name} a downloaded collection")
        command.add_argument("--bundles", type=Path, required=True)
        command.add_argument("--mapping", default="sec-us-gaap-v3",
                             choices=sorted(sec.SEC_MAPPINGS))
        command.add_argument("--report", type=Path, help="write the full check report here")
    args = parser.parse_args(argv)
    progress = lambda text: print(text, file=sys.stderr, flush=True)  # noqa: E731
    if args.command in ("check", "import"):
        with psycopg.connect(dsn(read_env())) as connection:
            connection.read_only = args.command == "check"
            result = check(connection, args.bundles, args.mapping, progress)
            if args.report:
                args.report.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
            summary = {key: result[key] for key in ("evidenceSha256", "counts", "issueKinds",
                                                    "productionOverlap", "problems")}
            if args.command == "check" or result["problems"]:
                print(json.dumps(summary, indent=2, default=str))
                return 1 if result["problems"] else 0
            connection.commit()
            try:
                print(json.dumps(store(connection, args.bundles, args.mapping, result,
                                       progress), indent=2))
            except psycopg.errors.UndefinedTable as error:
                raise SystemExit("research.sec_collections is missing: apply V036 first") \
                    from error
        return 0
    if args.command == "fetch":
        env = read_env()
        agent = env.get("SEC_USER_AGENT", "").strip()
        if not agent:
            raise SystemExit("SEC_USER_AGENT is required by SEC for data.sec.gov requests")
        with psycopg.connect(dsn(env)) as connection:
            connection.read_only = True
            with connection.cursor() as cursor:
                ciks = membership_ciks(cursor)[:args.limit]
        through = datetime.now(UTC).date()
        if (args.output / "manifest.json").exists():   # a resumed download keeps its window
            earlier = json.loads((args.output / "manifest.json").read_text(encoding="utf-8"))
            if earlier["start"] != args.start.isoformat():
                raise SystemExit(f"{args.output} was downloaded from {earlier['start']}")
            through = date.fromisoformat(earlier["through"])
        manifest = fetch(Client(agent), ciks, args.output, args.start, through, progress,
                         args.workers, args.max_pages)
        print(json.dumps({"ciks": manifest["ciks"], "files": len(manifest["files"]),
                          "failures": manifest["failures"]}, indent=2))
        return 0 if not manifest["failures"] else 1
    if args.output.exists():
        raise SystemExit(f"{args.output} exists")
    with psycopg.connect(dsn(read_env())) as connection:
        connection.read_only = True
        result = parity(connection, args.mapping, args.limit, progress)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
    print(json.dumps({"identical": result["identical"], "counts": result["counts"]}, indent=2))
    return 0 if result["identical"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
