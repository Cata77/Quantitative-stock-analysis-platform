"""Model 1.5.0 on sec-us-gaap-v2 vs sec-us-gaap-v3 (same cutoff): which non-bank inputs and metrics
change, per instrument. Read-only: everything is rolled back.

Usage: python -I nonbank_v2_v3.py <repo root> <output json> <knowledge cutoff ISO>
"""
import collections
import json
import sys
from datetime import datetime
from pathlib import Path
from uuid import UUID

import psycopg

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
decision = datetime.fromisoformat(sys.argv[3])
sys.path.insert(0, str(ROOT / "research-engine/src"))
from quant_research.model.flexible import score  # noqa: E402
from quant_research.publication import canonical_json  # noqa: E402
from quant_research.publication.document import prepare  # noqa: E402
from quant_research.publication.inputs import load  # noqa: E402
from quant_research.publication.requests import current_request  # noqa: E402

env = dict(line.split("=", 1) for line in (ROOT / "infrastructure/.env").read_text().splitlines()
           if "=" in line and not line.lstrip().startswith("#"))
conn = psycopg.connect(host="127.0.0.1", port=6543, dbname=env.get("TIMESCALEDB_DB", "quant_platform"),
                       user=env.get("TIMESCALEDB_USER", "postgres"), password=env["TIMESCALEDB_PASSWORD"])
runs = {}
try:
    with conn.cursor() as cur:
        cur.execute("SELECT version, profile_mapping_version_id FROM reference.profile_mapping_versions")
        versions = dict(cur.fetchall())
        cur.execute("""SELECT max(session_date) FROM reference.trading_sessions
            WHERE exchange_mic='XNYS' AND NOT holiday AND closes_at<=%s""", (decision,))
        score_date = cur.fetchone()[0]
    common = dict(raw_dataset=UUID(env["SCORING_MODEL_RAW_DATASET"]),
                  adjusted_dataset=UUID(env["SCORING_MODEL_ADJUSTED_DATASET"]),
                  classification=UUID(env["SCORING_MODEL_CLASSIFICATION_VERSION"]), now=decision)
    for sec in ("sec-us-gaap-v2", "sec-us-gaap-v3"):
        request, _ = current_request(conn, score_date, decision, profile_mapping=versions["sec-sic-profiles-v1"],
                                     mapping_version=sec, **common)
        section = load(conn, request)
        prepared = json.loads(canonical_json.write(prepare(section, {}, version="canonical-preparation-v4")))
        report = score(prepared["rows"], as_of=prepared["as_of"], version="1.5.0")
        runs[sec] = {"rows": {r["instrument_id"]: r for r in report["rows"]},
                     "prep": {r["instrument_id"]: r for r in prepared["rows"]},
                     "symbols": {i["instrumentId"]: i["symbol"] for i in section["inputs"]}}
finally:
    conn.rollback()
    conn.close()

a, b = runs["sec-us-gaap-v2"], runs["sec-us-gaap-v3"]
sym = b["symbols"]
NEW = {"STOCK_ISSUANCE", "COMMON_DIVIDENDS", "INTANGIBLES", "PREFERRED_EQUITY"}


def family(key):
    return next((f for f in NEW if key.startswith(f)), None)


movers, input_counts, metric_counts, period_changes = [], collections.Counter(), collections.Counter(), 0
for k, rb in b["rows"].items():
    ra = a["rows"].get(k)
    if ra is None or rb["profile"] == "BANK" or not (ra["eligible"] and rb["eligible"]):
        continue
    if abs(ra["composite"] - rb["composite"]) < 1e-12:
        continue
    pa, pb = a["prep"][k], b["prep"][k]
    diffs = {key: (pa["values"].get(key), pb["values"].get(key))
             for key in sorted(set(pa["values"]) | set(pb["values"]))
             if pa["values"].get(key) != pb["values"].get(key)}
    for key in diffs:
        input_counts[key] += 1
    mdiff = {}
    for m in rb["metrics"]:
        x, y = ra["metrics"].get(m, {}), rb["metrics"][m]
        if x.get("raw") != y.get("raw") or x.get("reason") != y.get("reason"):
            mdiff[m] = ((x.get("raw"), x.get("reason")), (y.get("raw"), y.get("reason")))
            metric_counts[m] += 1
    if pa["period_end"] != pb["period_end"]:
        period_changes += 1
    kind = ("NEW_CONCEPTS_ONLY" if diffs and all(family(d) for d in diffs)
            else "OTHER_INPUTS_ONLY" if diffs and not any(family(d) for d in diffs)
            else "MIXED" if diffs else "NO_INPUT_DIFF")
    movers.append({"symbol": sym[k], "profile": rb["profile"], "rank_v2": ra["rank"], "rank_v3": rb["rank"],
                   "shift": rb["rank"] - ra["rank"], "kind": kind,
                   "period_end": [pa["period_end"], pb["period_end"]],
                   "inputs": diffs, "metrics": mdiff})
movers.sort(key=lambda m: -abs(m["shift"]))
summary = {"scoreDate": str(score_date), "changed": len(movers),
           "kinds": collections.Counter(m["kind"] for m in movers),
           "period_end_changed": period_changes,
           "inputs_changed": input_counts.most_common(), "metrics_changed": metric_counts.most_common()}
OUT.write_text(json.dumps({"summary": summary, "movers": movers}, indent=1, default=str), encoding="utf-8")
print(json.dumps(summary, indent=1, default=str))
for m in movers[:25]:
    print(m["symbol"], m["profile"], m["rank_v2"], "->", m["rank_v3"], m["kind"], m["period_end"],
          {k: v for k, v in m["inputs"].items()})
