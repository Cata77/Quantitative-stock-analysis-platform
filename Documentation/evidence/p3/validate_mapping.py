"""Rolled-back validation of the P3 profile mapping on the local database.

Inside ONE transaction: apply V027, rebuild bead056b's input document with the new query (no
mapping) and compare it byte for byte, then load the same request with the mapping and diff the
profiles. The transaction is always rolled back; nothing is persisted.
"""
import json
import sys
from collections import Counter
from pathlib import Path
from uuid import UUID

import psycopg

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
sys.path.insert(0, str(ROOT / "research-engine/src"))
from quant_research.publication import canonical_json  # noqa: E402
from quant_research.publication.document import build  # noqa: E402
from quant_research.publication.inputs import ScoringRequest, load  # noqa: E402

RUN = UUID("bead056b-eb58-4e18-aa5b-6e7815d6f8e9")
env = dict(line.split("=", 1) for line in (ROOT / "infrastructure/.env").read_text().splitlines()
           if "=" in line and not line.lstrip().startswith("#"))
conn = psycopg.connect(host="127.0.0.1", port=6543, dbname=env.get("TIMESCALEDB_DB", "quant_platform"),
                       user=env.get("TIMESCALEDB_USER", "postgres"), password=env["TIMESCALEDB_PASSWORD"])
result = {}
try:
    with conn.cursor() as cur:
        cur.execute((ROOT / "database-migrations/src/main/resources/db/migration/V027__profile_mapping.sql")
                    .read_text(encoding="utf-8"))
        cur.execute("SELECT request::text, input_document, input_sha256 FROM research.scoring_runs "
                    "WHERE score_run_id=%s", (RUN,))
        request_json, stored, digest = cur.fetchone()
        cur.execute("SELECT profile_mapping_version_id, rules_checksum FROM reference.profile_mapping_versions "
                    "WHERE version='sec-sic-profiles-v1'")
        version, rules_checksum = cur.fetchone()
    stored_request = json.loads(request_json)
    request = ScoringRequest.from_json(stored_request["inputs"])
    rebuilt, _ = build(conn, request, stored_request.get("jurisdictions", {}), "Europe/Bucharest")
    result["reproduction"] = {"identical": rebuilt == stored, "storedSha256": digest,
                              "rebuiltSha256": canonical_json.sha256(rebuilt)}
    # Same request, explicit mapping: the canonical section only (no publication).
    from dataclasses import replace
    mapped = load(conn, replace(request, profile_mapping=version))["inputs"]
    former = load(conn, request)["inputs"]
    by_id = {r["instrumentId"]: r for r in former}
    changes = []
    for row in mapped:
        old = by_id[row["instrumentId"]]
        def nsup(r):
            return next((x["detail"] for x in r["reasons"] if x["code"] == "MODEL_NOT_SUPPORTED"), None)
        if (row["profile"], nsup(row), row["peerGroup"]) != (old["profile"], nsup(old), old["peerGroup"]):
            changes.append({"symbol": row["symbol"], "before": [old["profile"], nsup(old), old["peerGroup"]],
                            "after": [row["profile"], nsup(row), row["peerGroup"]]})
    result["mappingVersion"] = str(version)
    result["rulesChecksum"] = rules_checksum
    result["profilesBefore"] = dict(Counter(r["profile"] for r in former))
    result["profilesAfter"] = dict(Counter(r["profile"] for r in mapped))
    result["changes"] = sorted(changes, key=lambda c: c["symbol"] or "")
finally:
    conn.rollback()
    conn.close()
OUT.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(json.dumps({k: v for k, v in result.items() if k != "changes"}, indent=2))
print("changes:", len(result.get("changes", [])))
