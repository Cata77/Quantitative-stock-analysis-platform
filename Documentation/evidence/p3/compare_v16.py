"""Rolled-back comparison of model 1.5.0 (profile mapping v1, preparation v4) and 1.6.0 (profile
mapping v2, preparation v5) on the same current request over the local database. Nothing is
persisted: if V029 is not applied yet, it is applied inside the transaction, and everything is
rolled back at the end.

The SEC mapping of 1.5.0 is SCORING_MODEL_MAPPING_VERSION from .env. 1.6.0 uses the optional
fourth argument (default: the same value); pass sec-us-gaap-v3 once V030 is applied and an SEC
collection with that mapping has finished. The optional fifth argument overrides the 1.5.0 SEC mapping
(for example sec-us-gaap-v3, to separate the mapping effect from the profile/preparation change).

Usage: python -I compare_v16.py <repo root> <output json> [<knowledge cutoff ISO> [<1.6 SEC mapping> [<1.5 SEC mapping>]]]
"""
import json
import statistics
import sys
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import psycopg

ROOT = Path(sys.argv[1])
OUT = Path(sys.argv[2])
sys.path.insert(0, str(ROOT / "research-engine/src"))
from quant_research.model.bank import VERSION as V5  # noqa: E402
from quant_research.model.flexible import score  # noqa: E402
from quant_research.publication import canonical_json  # noqa: E402
from quant_research.publication.document import coverage, prepare  # noqa: E402
from quant_research.publication.inputs import load  # noqa: E402
from quant_research.publication.requests import current_request  # noqa: E402

env = dict(line.split("=", 1) for line in (ROOT / "infrastructure/.env").read_text().splitlines()
           if "=" in line and not line.lstrip().startswith("#"))
decision = (datetime.fromisoformat(sys.argv[3]) if len(sys.argv) > 3
            else datetime.now(UTC).replace(microsecond=0))
SEC_V15 = sys.argv[5] if len(sys.argv) > 5 else env["SCORING_MODEL_MAPPING_VERSION"]
SEC_V16 = sys.argv[4] if len(sys.argv) > 4 else SEC_V15
conn = psycopg.connect(host="127.0.0.1", port=6543, dbname=env.get("TIMESCALEDB_DB", "quant_platform"),
                       user=env.get("TIMESCALEDB_USER", "postgres"), password=env["TIMESCALEDB_PASSWORD"])
result = {"knowledgeCutoff": decision.isoformat(), "secMapping": {"1.5.0": SEC_V15, "1.6.0": SEC_V16}}
try:
    with conn.cursor() as cur:
        cur.execute("SELECT version, profile_mapping_version_id FROM reference.profile_mapping_versions")
        versions = dict(cur.fetchall())
        if "sec-sic-profiles-v2" not in versions:  # V029 not applied yet: apply it in-transaction.
            cur.execute((ROOT / "database-migrations/src/main/resources/db/migration/"
                         "V029__profile_mapping_v2_bank.sql").read_text(encoding="utf-8"))
            cur.execute("SELECT version, profile_mapping_version_id FROM reference.profile_mapping_versions")
            versions = dict(cur.fetchall())
        cur.execute("""SELECT max(session_date) FROM reference.trading_sessions
            WHERE exchange_mic='XNYS' AND NOT holiday AND closes_at<=%s""", (decision,))
        score_date = cur.fetchone()[0]
    common = dict(raw_dataset=UUID(env["SCORING_MODEL_RAW_DATASET"]),
                  adjusted_dataset=UUID(env["SCORING_MODEL_ADJUSTED_DATASET"]),
                  classification=UUID(env["SCORING_MODEL_CLASSIFICATION_VERSION"]),
                  now=decision)
    runs = {}
    for label, mapping, sec, preparation, model in (
            ("1.5.0", "sec-sic-profiles-v1", SEC_V15, "canonical-preparation-v4", "1.5.0"),
            ("1.6.0", "sec-sic-profiles-v2", SEC_V16, V5, "1.6.0")):
        built = current_request(conn, score_date, decision, profile_mapping=versions[mapping],
                                mapping_version=sec, **common)
        if built is None:
            raise SystemExit("INPUTS_NOT_READY for " + label)
        request, _ = built
        evidence = coverage(conn, request)
        section = load(conn, request)
        # Re-read as JSON like publish.py does, so prices become doubles (not Decimal).
        prepared = json.loads(canonical_json.write(prepare(section, {}, version=preparation)))
        report = score(prepared["rows"], as_of=prepared["as_of"], version=model)
        symbols = {i["instrumentId"]: i["symbol"] for i in section["inputs"]}
        runs[label] = {"request": request.to_json(), "coverage": evidence.get("policy"),
                       "report": report, "symbols": symbols, "prepared": prepared["rows"]}
finally:
    conn.rollback()
    conn.close()

old, new = runs["1.5.0"]["report"], runs["1.6.0"]["report"]
symbols = runs["1.6.0"]["symbols"]
o = {r["instrument_id"]: r for r in old["rows"]}
n = {r["instrument_id"]: r for r in new["rows"]}
prep = {r["instrument_id"]: r for r in runs["1.6.0"]["prepared"]}


def metric_view(row):
    return {k: (None if m.get("clipped_z") is None else round(m["clipped_z"], 3), m.get("reason"),
                m.get("cohort"), None if m.get("raw") is None else round(m["raw"], 6))
            for k, m in row["metrics"].items()}


BANK_VALUE_INPUTS = ("NET_INCOME_COMMON_TTM", "COMMON_EQUITY", "GOODWILL", "INTANGIBLES",
                     "COMMON_DIVIDENDS_TTM", "COMMON_REPURCHASES_TTM", "STOCK_ISSUANCE_TTM",
                     "SHARES_OUTSTANDING")
banks = []
for key, row in n.items():
    if row["profile"] != "BANK":
        continue
    p = prep[key]
    banks.append({
        "symbol": symbols[key], "eligible": row["eligible"], "status": row["score_status"],
        "rank_1_5": o[key]["rank"], "rank_1_6": row["rank"],
        "composite_1_5": o[key]["composite"], "composite_1_6": row["composite"],
        "reasons": row["reasons"],
        "limitations": [w for w in row["warnings"] if w.startswith("LIMITATION:")],
        "sec_period_end": p["period_end"], "regulatory_period_end": p.get("regulatory_period_end"),
        "capital_approach": p.get("capital_approach"),
        "requirement_components": p.get("capital_requirement_components"),
        "value_inputs_missing": [k for k in BANK_VALUE_INPUTS if p["values"].get(k) is None],
        "preparation_diagnostics": p.get("preparation_diagnostics"),
        "metrics": metric_view(row)})
common_ids = [k for k in n if n[k]["eligible"] and o[k]["eligible"] and n[k]["profile"] != "BANK"]


def spearman(ids):
    a = sorted(ids, key=lambda k: o[k]["rank"])
    b = sorted(ids, key=lambda k: n[k]["rank"])
    ra = {k: i for i, k in enumerate(a)}
    rb = {k: i for i, k in enumerate(b)}
    d = sum((ra[k] - rb[k]) ** 2 for k in ids)
    m = len(ids)
    return 1 - 6 * d / (m * (m * m - 1)) if m > 2 else None


shifts = [n[k]["rank"] - o[k]["rank"] for k in common_ids]
result.update({
    "scoreDate": str(score_date),
    "coverage": {k: v["coverage"] for k, v in runs.items()},
    "requests": {k: v["request"] for k, v in runs.items()},
    "counts": {k: {"eligible": v["report"]["eligible_count"],
                   "excluded": v["report"]["excluded_count"],
                   "profiles": dict(sorted(
                       {p: sum(r["profile"] == p for r in v["report"]["rows"])
                        for p in {r["profile"] for r in v["report"]["rows"]}}.items()))}
               for k, v in runs.items()},
    "non_bank": {"common_eligible": len(common_ids),
                 "same_composite": sum(abs(n[k]["composite"] - o[k]["composite"]) < 1e-12
                                       for k in common_ids),
                 "spearman_rank": spearman(common_ids),
                 "median_abs_rank_shift": statistics.median(map(abs, shifts)) if shifts else None,
                 "max_abs_rank_shift": max(map(abs, shifts)) if shifts else None},
    "changed_profiles": sorted(
        {(symbols[k], o[k]["profile"], n[k]["profile"]) for k in n if o[k]["profile"] != n[k]["profile"]}),
    "banks": sorted(banks, key=lambda b: (b["rank_1_6"] is None, b["rank_1_6"] or 0)),
    "top20_1_6": [(symbols[r["instrument_id"]], r["profile"], round(r["composite"], 4))
                  for r in sorted((r for r in new["rows"] if r["eligible"]), key=lambda r: r["rank"])[:20]],
})
OUT.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
print(json.dumps({k: result[k] for k in ("scoreDate", "coverage", "counts", "non_bank")}, indent=2,
                 default=str))
for b in result["banks"]:
    print(b["symbol"], b["eligible"], b["status"], b["rank_1_5"], "->", b["rank_1_6"],
          b["reasons"], b["sec_period_end"], b["regulatory_period_end"], b["limitations"][:2])
