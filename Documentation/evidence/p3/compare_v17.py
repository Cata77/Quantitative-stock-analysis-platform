"""Read-only comparison of model 1.6.0 (preparation v5, FR Y-9C v1) and candidate 1.7.0
(preparation v6, bank accounting from FR Y-9C v2) on the same current request over the local
database. Both use SEC mapping sec-us-gaap-v3 and profile mapping sec-sic-profiles-v2; nothing is
written (the transaction is read-only and rolled back).

Usage: python -I compare_v17.py <repo root> <output json> <knowledge cutoff ISO>
"""
import json
import sys
from collections import Counter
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
from quant_research.publication.document import coverage, prepare  # noqa: E402
from quant_research.publication.inputs import load  # noqa: E402
from quant_research.publication.publish import preparation, regulatory_mapping  # noqa: E402
from quant_research.publication.requests import current_request  # noqa: E402

env = dict(line.split("=", 1) for line in (ROOT / "infrastructure/.env").read_text().splitlines()
           if "=" in line and not line.lstrip().startswith("#"))
conn = psycopg.connect(host="127.0.0.1", port=6543,
                       dbname=env.get("TIMESCALEDB_DB", "quant_platform"),
                       user=env.get("TIMESCALEDB_USER", "postgres"),
                       password=env["TIMESCALEDB_PASSWORD"])
conn.read_only = True
MODELS = ("1.6.0", "1.7.0")
result = {"knowledgeCutoff": decision.isoformat()}
try:
    with conn.cursor() as cur:
        cur.execute("SELECT profile_mapping_version_id FROM reference.profile_mapping_versions "
                    "WHERE version='sec-sic-profiles-v2'")
        profiles = cur.fetchone()[0]
        cur.execute("""SELECT max(session_date) FROM reference.trading_sessions
            WHERE exchange_mic='XNYS' AND NOT holiday AND closes_at<=%s""", (decision,))
        score_date = cur.fetchone()[0]
    common = dict(raw_dataset=UUID(env["SCORING_MODEL_RAW_DATASET"]),
                  adjusted_dataset=UUID(env["SCORING_MODEL_ADJUSTED_DATASET"]),
                  classification=UUID(env["SCORING_MODEL_CLASSIFICATION_VERSION"]),
                  now=decision, profile_mapping=profiles, mapping_version="sec-us-gaap-v3")
    runs = {}
    for model in MODELS:
        built = current_request(conn, score_date, decision,
                                regulatory_mapping=regulatory_mapping(model), **common)
        if built is None:
            raise SystemExit("INPUTS_NOT_READY for " + model)
        request, _ = built
        section = load(conn, request)
        # Re-read as JSON like publish.py does, so prices become doubles (not Decimal).
        prepared = json.loads(canonical_json.write(
            prepare(section, {}, version=preparation(model))))
        report = score(prepared["rows"], as_of=prepared["as_of"], version=model)
        runs[model] = {"request": request.to_json(),
                       "coverage": coverage(conn, request).get("policy"), "report": report,
                       "symbols": {i["instrumentId"]: i["symbol"] for i in section["inputs"]},
                       "prepared": {r["instrument_id"]: r for r in prepared["rows"]}}
finally:
    conn.rollback()
    conn.close()

old, new = (runs[m]["report"] for m in MODELS)
symbols = runs["1.7.0"]["symbols"]
o = {r["instrument_id"]: r for r in old["rows"]}
n = {r["instrument_id"]: r for r in new["rows"]}
BANK_METRICS = ("earnings_yield", "tangible_book", "net_payout", "roa", "cet1", "credit_quality")
INPUTS = ("NET_INCOME_TTM", "NET_INCOME_COMMON_TTM", "TOTAL_ASSETS", "TOTAL_ASSETS_PRIOR",
          "COMMON_EQUITY", "GOODWILL", "INTANGIBLES", "COMMON_DIVIDENDS_TTM",
          "COMMON_REPURCHASES_TTM", "STOCK_ISSUANCE_TTM")


def raw(row, metric):
    value = row["metrics"].get(metric, {}).get("raw")
    return None if value is None else round(value, 6)


banks = []
for key, row in n.items():
    if row["profile"] != "BANK":
        continue
    before, p5, p6 = o[key], runs["1.6.0"]["prepared"][key], runs["1.7.0"]["prepared"][key]
    banks.append({
        "symbol": symbols[key], "eligible": [before["eligible"], row["eligible"]],
        "status": [before["score_status"], row["score_status"]],
        "rank": [before["rank"], row["rank"]],
        "composite": [before["composite"], row["composite"]],
        "period_end": [p5["period_end"], p6["period_end"]],
        "reasons_1_7": row["reasons"],
        "limitations_1_7": [w for w in row["warnings"] if w.startswith("LIMITATION:")],
        "metrics": {m: [raw(before, m), raw(row, m),
                        row["metrics"].get(m, {}).get("reason")] for m in BANK_METRICS},
        "inputs_1_6": {k: p5["values"].get(k) for k in INPUTS},
        "inputs_1_7": {k: p6["values"].get(k) for k in INPUTS},
        "diagnostics_1_7": p6.get("preparation_diagnostics")})
others = [k for k in n if n[k]["profile"] != "BANK" and n[k]["eligible"] and o[k]["eligible"]]
shifts = [n[k]["rank"] - o[k]["rank"] for k in others]
result.update({
    "scoreDate": str(score_date),
    "coverage": {k: v["coverage"] for k, v in runs.items()},
    "requests": {k: v["request"] for k, v in runs.items()},
    "counts": {k: {"eligible": v["report"]["eligible_count"],
                   "excluded": v["report"]["excluded_count"]} for k, v in runs.items()},
    "bank_metrics_available": {
        m: [sum(raw(o[k], m) is not None for k in n if n[k]["profile"] == "BANK"),
            sum(raw(n[k], m) is not None for k in n if n[k]["profile"] == "BANK")]
        for m in BANK_METRICS},
    "bank_status": {k: dict(sorted(Counter(
        r["score_status"] for r in v["report"]["rows"] if r["profile"] == "BANK").items()))
        for k, v in runs.items()},
    "non_bank": {"eligible_in_both": len(others),
                 "same_composite": sum(abs(n[k]["composite"] - o[k]["composite"]) < 1e-12
                                       for k in others),
                 "max_abs_rank_shift": max(map(abs, shifts)) if shifts else None},
    "banks": sorted(banks, key=lambda b: (b["rank"][1] is None, b["rank"][1] or 0)),
})
OUT.write_text(json.dumps(result, indent=2, default=str) + "\n", encoding="utf-8")
print(json.dumps({k: result[k] for k in ("scoreDate", "counts", "bank_metrics_available",
                                         "bank_status", "non_bank")}, indent=2, default=str))
for b in result["banks"]:
    print(b["symbol"], b["status"], b["rank"], b["period_end"],
          {m: v[1] for m, v in b["metrics"].items()})
