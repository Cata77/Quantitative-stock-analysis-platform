"""Import of the validated historical index membership into the database (P4, migration V035).

Reads the outputs of the three steps and writes ``research.membership_reconstructions`` and
``research.membership_periods``, one reconstruction per universe:

- ``membership_history build``: the intervals and ``validation.json``;
- ``membership_bars check``: ``bars-check.json``;
- ``membership_identity build``: the identity periods (CIK, CUSIP) and ``identity.json``.

Nothing is written unless every check passes. Reconstruction: no anomaly, no row without a date or
after the anchor, every month end within the expected count, every other company count explained,
an exact match with every dated snapshot. Bars: no unexplained interval, and every interval
checked. Identity: every period has a CIK, no unexplained or unreviewed flag, no open proposal.
The files must also agree with each other: the identity periods of an interval follow each other
without gap or overlap, from its first day to its last. The SHA-256 of every file, and of the
retained source archives given with ``--source``, are stored. ``evidence_sha256`` covers all of
them and makes a repeated import a no-op. A reconstruction is immutable: corrected evidence is
imported as a new reconstruction.

The rows are observations made when the sources were retrieved (``sources_retrieved_at``). Importing
them does not make the membership known earlier. The collector, the monthly publication and the web
backend do not read these tables.

The writes use the Python publisher role (``quant_scoring``). Connection: ``QUANT_DB_DSN``,
otherwise the local database credentials of ``infrastructure/.env``.

Usage (from the repository root, PYTHONPATH=research-engine/src):
    python -m quant_research.membership_import check  --build DIR --bars-check FILE \
        --identity DIR [--source FILE ...]
    python -m quant_research.membership_import import --build DIR --bars-check FILE \
        --identity DIR [--source FILE ...]
"""

from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from .membership_history import INDICES, REVIEWS
from .membership_identity import cusip_valid

METHOD = "WIKIPEDIA_CHANGES_SEC_IDENTITY_V1"
INFORMATIVE_FLAGS = {"SOURCES_DISAGREE"}          # reported, not a reason to doubt the CIK
CUSIP_STATUSES = {"SINGLE", "SEQUENTIAL", "CONCURRENT", "SHARED_CIK", "PROVIDER", "NONE"}
WITH_CUSIP, WITHOUT_CUSIP = {"SINGLE", "PROVIDER"}, {"SEQUENTIAL", "CONCURRENT", "NONE"}


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read_rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def read_json(path: Path) -> dict:
    opener = gzip.open if path.suffix == ".gz" else open
    with opener(path, "rt", encoding="utf-8") as handle:
        return json.load(handle)


def split(value: str) -> list[str]:
    return [v for v in value.split("|") if v]


def load(build: Path, bars_check: Path, identity: Path, sources: list[Path] = (),
         reviews: Path = REVIEWS) -> dict:
    """The reports, the rows and the SHA-256 of every file the import rests on."""
    artifacts = {"build/validation.json": build / "validation.json",
                 "bars-check.json": bars_check,
                 "identity/identity.json": identity / "identity.json",
                 "reviews/" + reviews.name: reviews}
    intervals, periods = {}, {}
    for code, (prefix, _, _) in INDICES.items():
        artifacts[f"build/{prefix}-intervals.csv"] = build / f"{prefix}-intervals.csv"
        artifacts[f"identity/{prefix}-identity.csv"] = identity / f"{prefix}-identity.csv"
        intervals[code] = read_rows(build / f"{prefix}-intervals.csv")
        periods[code] = read_rows(identity / f"{prefix}-identity.csv")
    validation = read_json(build / "validation.json")
    reports = {"validation": validation, "bars": read_json(bars_check),
               "identity": read_json(identity / "identity.json")}
    retrieved = [validation["sources"]["retrievedAt"],
                 reports["identity"]["sources"]["retrievedAt"]]
    for path in sources:
        if f"sources/{path.name}" in artifacts:
            raise ValueError(f"Two source archives named {path.name}")
        artifacts[f"sources/{path.name}"] = path
        if path.name.endswith((".json", ".json.gz")):
            document = read_json(path)
            retrieved += [document[k] for k in ("retrievedAt", "updatedAt")
                          if isinstance(document, dict) and document.get(k)]
    hashes = {name: sha256(path) for name, path in sorted(artifacts.items())}
    return {**reports, "intervals": intervals, "periods": periods, "artifacts": hashes,
            "evidenceSha256": hashlib.sha256(json.dumps(hashes, sort_keys=True, separators=(
                ",", ":")).encode()).hexdigest(),
            "retrievedAt": max(datetime.fromisoformat(t) for t in retrieved)}


def report_problems(evidence: dict) -> list[str]:
    """What the three reports say is not validated."""
    validation, bars, identity = evidence["validation"], evidence["bars"], evidence["identity"]
    found = []
    if validation.get("unknownTemplates"):
        found.append(f"unknown Wikipedia templates: {sorted(validation['unknownTemplates'])}")
    for code in INDICES:
        index = validation["indices"][code]
        for key in ("anomalies", "afterAnchor", "undated", "monthEndsOutsideExpected"):
            if index[key]:
                found.append(f"{code}: reconstruction {key}: {len(index[key])}")
        unexplained = [p for p in index["companyCountDeviations"] if p["explanation"] is None]
        if unexplained:
            found.append(f"{code}: {len(unexplained)} company counts without an explanation")
        if not index["snapshotComparisons"]:
            found.append(f"{code}: no comparison with a dated snapshot")
        for day, comparison in index["snapshotComparisons"].items():
            if comparison["onlyReconstructed"] or comparison["onlySnapshot"]:
                found.append(f"{code}: differs from the snapshot of {day}")
        if bars["end"] < index["anchor"]:
            found.append(f"{code}: bars checked to {bars['end']}, before the anchor "
                         f"{index['anchor']}")
        checked = identity["indices"][code]
        if checked["unexplained"]:
            found.append(f"{code}: {len(checked['unexplained'])} unexplained identity flags")
        if checked["proposals"]:
            found.append(f"{code}: {len(checked['proposals'])} open identity proposals")
        if checked["withCik"] != checked["identityPeriods"]:
            found.append(f"{code}: {checked['identityPeriods'] - checked['withCik']} periods "
                         "without a CIK")
        if checked["intervals"] != len(evidence["intervals"][code]) \
                or checked["identityPeriods"] != len(evidence["periods"][code]):
            found.append(f"{code}: identity report and files disagree on the counts")
    if bars["unexplainedIntervals"]:
        found.append(f"bars: {bars['unexplainedIntervals']} unexplained intervals")
    total = sum(len(rows) for rows in evidence["intervals"].values())
    if bars["intervals"] != total:
        found.append(f"bars: {bars['intervals']} intervals checked, the build has {total}")
    return found


def day(value: str) -> date | None:
    return date.fromisoformat(value) if value else None


def row_problems(code: str, intervals: list[dict], periods: list[dict], start: date,
                 anchor: date) -> list[str]:
    """Rows that break the import: overlaps, gaps and identity values the schema refuses."""
    found = []
    by_symbol = defaultdict(list)
    for row in intervals:
        if row["index"] != code:
            found.append(f"{code}: interval row of {row['index']}")
        begins, ends = day(row["from"]), day(row["to"])
        if begins < start or (ends and (ends <= begins or ends > anchor)):
            found.append(f"{code} {row['symbol']} {row['from']}: interval dates")
        by_symbol[row["symbol"]].append((begins, ends))
    for symbol, spans in by_symbol.items():
        spans.sort()
        for (_, ends), (begins, _) in zip(spans, spans[1:], strict=False):
            if ends is None or ends > begins:
                found.append(f"{code} {symbol}: overlapping intervals at {begins}")
    keys = {(r["symbol"], r["from"], r["to"]) for r in intervals}
    grouped = defaultdict(list)
    for p in periods:
        key = (p["symbol"], p["intervalFrom"], p["intervalTo"])
        if p["index"] != code or key not in keys:
            found.append(f"{code} {p['symbol']} {p['intervalFrom']}: period of no interval")
            continue
        grouped[key].append(p)
        name = f"{code} {p['symbol']} {p['from']}"
        if len(p["cik"]) != 10 or not p["cik"].isdigit():
            found.append(f"{name}: CIK {p['cik']!r}")
        flags, reviewed = set(split(p["flags"])), set(split(p["reviewed"]))
        if not reviewed <= flags or flags - reviewed - INFORMATIVE_FLAGS:
            found.append(f"{name}: unreviewed flags {sorted(flags - reviewed)}")
        status = p["cusipStatus"]
        if status not in CUSIP_STATUSES or (p["cusip"] and not cusip_valid(p["cusip"])) \
                or (status in WITH_CUSIP and not p["cusip"]) \
                or (status in WITHOUT_CUSIP and p["cusip"]):
            found.append(f"{name}: CUSIP {p['cusip']!r} with status {status}")
        if not p["secName"]:
            found.append(f"{name}: no SEC name")
    for key in keys - set(grouped):
        found.append(f"{code} {key[0]} {key[1]}: interval without identity periods")
    for (symbol, begins, ends), rows in grouped.items():
        rows.sort(key=lambda r: r["from"])
        bounds = [begins] + [b for r in rows for b in (r["from"], r["to"])] + [ends]
        if any(bounds[i] != bounds[i + 1] for i in range(0, len(bounds), 2)):
            found.append(f"{code} {symbol} {begins}: periods do not cover the interval exactly")
    return found


def problems(evidence: dict) -> list[str]:
    """Every reason not to import; empty when all validations pass."""
    found = report_problems(evidence)
    start = date.fromisoformat(evidence["validation"]["historyStart"])
    for code in INDICES:
        anchor = date.fromisoformat(evidence["validation"]["indices"][code]["anchor"])
        found += row_problems(code, evidence["intervals"][code], evidence["periods"][code],
                              start, anchor)
    return found


def reconstruction(evidence: dict, code: str) -> dict:
    """The row of research.membership_reconstructions for one universe."""
    validation, identity = evidence["validation"], evidence["identity"]
    prefix = INDICES[code][0]
    index, checked = validation["indices"][code], identity["indices"][code]
    pages = [validation["sources"]["pages"][f"{prefix}_{kind}"] for kind in ("changes", "current")]
    licenses = identity["sources"]["licenses"]
    attribution = ("Membership derived from the Wikipedia articles " + " and ".join(
        f"\"{p['title']}\" (revision {p['revid']}, {p['uri']})" for p in pages)
        + f", licensed {validation['sources']['license']}; issuer identifiers from SEC EDGAR "
        f"({licenses['sec']}) and Wikidata ({licenses['wikidata']}).")
    counts, companies = index["monthEndCounts"].values(), index["monthEndCompanies"].values()
    summary = {
        "historyStart": validation["historyStart"], "anchor": index["anchor"],
        "monthEndSecurities": [min(counts), max(counts)],
        "monthEndCompanies": [min(companies), max(companies)],
        "companyCountDeviations": len(index["companyCountDeviations"]),
        "snapshotComparisons": {d: {"reconstructed": c["reconstructed"],
                                    "snapshot": c["snapshot"]}
                                for d, c in index["snapshotComparisons"].items()},
        "bars": {"end": evidence["bars"]["end"], "flags": evidence["bars"]["byIndex"][code],
                 "unexplainedIntervals": evidence["bars"]["unexplainedIntervals"]},
        "identity": {"end": identity["end"], "bySource": checked["bySource"],
                     "flags": checked["flags"], "cusip": checked["cusip"]["byStatus"]}}
    return {"code": code, "history_from": validation["historyStart"],
            "anchor_date": index["anchor"], "sources_retrieved_at": evidence["retrievedAt"],
            "source_pages": pages,
            "license": f"Wikipedia: {validation['sources']['license']}; Wikidata: "
                       f"{licenses['wikidata']}; SEC: {licenses['sec']}",
            "attribution": attribution, "artifacts": evidence["artifacts"],
            "evidence_sha256": evidence["evidenceSha256"], "validation": summary,
            "interval_count": len(evidence["intervals"][code]),
            "period_count": len(evidence["periods"][code])}


def period_rows(evidence: dict, code: str) -> list[tuple]:
    started = {(r["symbol"], r["from"]): r["fromIsHistoryStart"] == "True"
               for r in evidence["intervals"][code]}
    return [(p["symbol"], p["intervalFrom"], p["intervalTo"] or None,
             started[(p["symbol"], p["intervalFrom"])], p["from"], p["to"] or None, p["cik"],
             p["source"], split(p["flags"]), split(p["reviewed"]), p["secName"],
             p["name"] or p["companyLink"] or None, p["cusip"] or None, p["cusipStatus"],
             p["cusipTimeline"], split(p["cusipFlags"]))
            for p in evidence["periods"][code]]


def store(connection, evidence: dict) -> dict:
    """Write both universes in one transaction, as the publisher role; a reconstruction already
    imported with the same evidence is left as it is. ``connection`` must be in autocommit
    mode, so that the block below is the transaction."""
    from psycopg.types.json import Jsonb
    if not connection.autocommit:
        raise ValueError("store() needs an autocommit connection")
    if found := problems(evidence):
        raise ValueError(f"Validation not passed: {found}")
    result = {"evidenceSha256": evidence["evidenceSha256"], "imported": {}, "unchanged": {}}
    with connection.transaction():
        connection.execute("SET LOCAL ROLE quant_scoring")
        for code in INDICES:
            row = reconstruction(evidence, code)
            existing = connection.execute("""
                SELECT r.reconstruction_id, r.period_count
                FROM research.membership_reconstructions r
                JOIN reference.universes u USING (universe_id)
                WHERE u.code = %s AND r.evidence_sha256 = %s""",
                                          (code, row["evidence_sha256"])).fetchone()
            if existing:
                result["unchanged"][code] = {"reconstructionId": str(existing[0]),
                                             "periods": existing[1]}
                continue
            created = connection.execute("""
                INSERT INTO research.membership_reconstructions (universe_id, method,
                    history_from, anchor_date, sources_retrieved_at, source_pages, license,
                    attribution, artifacts, evidence_sha256, validation, interval_count,
                    period_count)
                SELECT universe_id, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                FROM reference.universes WHERE code = %s
                RETURNING reconstruction_id""",
                                         (METHOD, row["history_from"], row["anchor_date"],
                                          row["sources_retrieved_at"], Jsonb(row["source_pages"]),
                                          row["license"], row["attribution"],
                                          Jsonb(row["artifacts"]), row["evidence_sha256"],
                                          Jsonb(row["validation"]), row["interval_count"],
                                          row["period_count"], code)).fetchone()
            if created is None:
                raise ValueError(f"Universe {code} is not in reference.universes")
            with connection.cursor() as cursor:
                cursor.executemany("""
                    INSERT INTO research.membership_periods (reconstruction_id, source_symbol,
                        interval_from, interval_to, from_history_start, period_from, period_to,
                        cik, cik_source, identity_flags, reviewed_flags, sec_name, index_name,
                        cusip, cusip_status, cusip_timeline, cusip_flags)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::text[], %s::text[], %s, %s,
                        %s, %s, %s::jsonb, %s::text[])""",
                                   [(created[0], *r) for r in period_rows(evidence, code)])
            result["imported"][code] = {"reconstructionId": str(created[0]),
                                        "intervals": row["interval_count"],
                                        "periods": row["period_count"]}
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["check", "import"])
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--bars-check", type=Path, required=True)
    parser.add_argument("--identity", type=Path, required=True)
    parser.add_argument("--source", type=Path, action="append", default=[],
                        help="a retained source archive to hash (repeatable)")
    args = parser.parse_args(argv)
    evidence = load(args.build, args.bars_check, args.identity, args.source)
    found = problems(evidence)
    summary = {"evidenceSha256": evidence["evidenceSha256"],
               "sourcesRetrievedAt": evidence["retrievedAt"].isoformat(),
               "artifacts": evidence["artifacts"],
               "intervals": {c: len(r) for c, r in evidence["intervals"].items()},
               "periods": {c: len(r) for c, r in evidence["periods"].items()},
               "problems": found}
    if args.command == "check" or found:
        print(json.dumps(summary, indent=2))
        return 1 if found else 0
    import psycopg

    from .publication import monthly
    with psycopg.connect(monthly.dsn(monthly.read_env()), autocommit=True) as connection:
        try:
            print(json.dumps(store(connection, evidence), indent=2))
        except psycopg.errors.UndefinedTable:
            sys.exit("research.membership_reconstructions is missing: apply migration V035 first")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
