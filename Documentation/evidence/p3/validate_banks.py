"""Read-only validation of the BANK rows of a published model 1.6.0 run on real data.

For every bank of the run:
1. formula: each published raw metric is recomputed from the prepared inputs stored in
   score_lineage, with the formulas of the 1.6.0 manifest;
2. SEC source: every fact behind an accounting input is looked up in the raw SEC companyfacts
   artifact it came from (concept, period, value, accession), and TTM values are rebuilt with
   independent arithmetic (direct annual, four quarters, or annual + YTD - prior YTD);
3. FR Y-9C source: every regulatory input equals its fact in fundamentals.regulatory_facts;
4. missing metrics: the missing inputs, the preparation diagnostics and the us-gaap concepts
   the bank does report for them at the balance date (from the same raw artifact).

Usage: python -I validate_banks.py <repo root> <output json> <run id>
Connection settings come from infrastructure/.env (local database); nothing is written.
"""
import json
import re
import sys
from datetime import date
from pathlib import Path

import psycopg

ROOT, OUT, RUN = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
env = dict(line.split("=", 1) for line in (ROOT / "infrastructure/.env").read_text().splitlines()
           if "=" in line and not line.lstrip().startswith("#"))
TOLERANCE = 5e-7  # stored raw values have six decimals
# Inputs of each bank metric (manifest 1.6.0 formula_contract BANK and FINANCIAL_VALUE).
INPUTS = {
    "cet1": ["CET1_CAPITAL", "RISK_WEIGHTED_ASSETS"],
    "credit_quality": ["NONACCRUAL_LOANS", "PAST_DUE_90_LOANS", "GROSS_LOANS"],
    "roa": ["NET_INCOME_TTM", "TOTAL_ASSETS", "TOTAL_ASSETS_PRIOR"],
    "earnings_yield": ["NET_INCOME_COMMON_TTM", "RAW_CLOSE", "SHARES_OUTSTANDING"],
    "tangible_book": ["COMMON_EQUITY", "GOODWILL", "INTANGIBLES", "RAW_CLOSE", "SHARES_OUTSTANDING"],
    "net_payout": ["COMMON_DIVIDENDS_TTM", "COMMON_REPURCHASES_TTM", "STOCK_ISSUANCE_TTM",
                   "RAW_CLOSE", "SHARES_OUTSTANDING"],
}
# Concept families reported for a missing input (diagnosis only).
CANDIDATES = {
    "INTANGIBLES": r"(IntangibleAssets|FiniteLivedIntangibleAssetsNet|IndefiniteLived)",
    "GOODWILL": r"^Goodwill$",
    "COMMON_DIVIDENDS_TTM": r"(Dividend)",
    "COMMON_REPURCHASES_TTM": r"(Repurchase|TreasuryStock)",
    "STOCK_ISSUANCE_TTM": r"(IssuanceOfCommonStock|StockIssued|ProceedsFromStock)",
    "NET_INCOME_TTM": r"^(NetIncomeLoss|ProfitLoss)$",
    "TOTAL_ASSETS_PRIOR": r"^Assets$",
}


def formula(metric, v):
    cap = v["RAW_CLOSE"] * v["SHARES_OUTSTANDING"]
    if metric == "cet1":
        return v["CET1_CAPITAL"] / v["RISK_WEIGHTED_ASSETS"]
    if metric == "credit_quality":
        return -(v["NONACCRUAL_LOANS"] + v["PAST_DUE_90_LOANS"]) / v["GROSS_LOANS"]
    if metric == "roa":
        return v["NET_INCOME_TTM"] / ((v["TOTAL_ASSETS"] + v["TOTAL_ASSETS_PRIOR"]) / 2)
    if metric == "earnings_yield":
        return v["NET_INCOME_COMMON_TTM"] / cap
    if metric == "tangible_book":
        return (v["COMMON_EQUITY"] - v["GOODWILL"] - v["INTANGIBLES"]) / cap
    if metric == "net_payout":
        return (v["COMMON_DIVIDENDS_TTM"] + v["COMMON_REPURCHASES_TTM"]
                - v["STOCK_ISSUANCE_TTM"]) / cap
    raise ValueError(metric)


def days(fact):
    return (date.fromisoformat(fact["end"]) - date.fromisoformat(fact["start"])).days + 1


def ttm(facts, period_end):
    """Independent TTM from raw facts: direct annual, 4 quarters, or annual + YTD - prior YTD."""
    durations = [f for f in facts if f.get("start")]
    annual = [f for f in durations if 350 <= days(f) <= 380]
    if len(durations) == 1 and annual and annual[0]["end"] == period_end:
        return float(annual[0]["val"])
    if len(durations) == 4 and all(70 <= days(f) <= 110 for f in durations):
        return sum(float(f["val"]) for f in durations)
    if len(durations) == 3 and len(annual) == 1:
        rest = [f for f in durations if f is not annual[0]]
        current = next((f for f in rest if f["end"] == period_end), None)
        prior = next((f for f in rest if f is not current), None)
        if current and prior and days(current) - 7 <= days(prior) <= days(current) + 7:
            return float(annual[0]["val"]) + float(current["val"]) - float(prior["val"])
    return None


conn = psycopg.connect(host="127.0.0.1", port=6543, dbname=env.get("TIMESCALEDB_DB", "quant_platform"),
                       user=env.get("TIMESCALEDB_USER", "postgres"), password=env["TIMESCALEDB_PASSWORD"])
conn.read_only = True
artifacts = {}


def artifact(cur, artifact_id):
    if artifact_id not in artifacts:
        cur.execute("SELECT inline_content->'companyFacts'->'facts'->'us-gaap' "
                    "FROM operations.source_artifacts WHERE source_artifact_id=%s", (artifact_id,))
        artifacts[artifact_id] = cur.fetchone()[0] or {}
    return artifacts[artifact_id]


def raw_fact(gaap, concept, start, end, accession, unit="USD"):
    for entry in gaap.get(concept, {}).get("units", {}).get(unit, []):
        if (entry.get("end") == end and entry.get("start") == start
                and entry.get("accn") == accession):
            return entry
    return None


banks = []
with conn.cursor() as cur:
    cur.execute("""
        SELECT l.symbol, l.issuer_id, l.prepared_input, s.eligible, s.output->>'score_status',
               s.ordinal_rank
        FROM research.stock_scores s JOIN research.score_lineage l USING(score_run_id,instrument_id)
        WHERE s.score_run_id=%s AND s.scoring_profile='BANK' ORDER BY s.ordinal_rank NULLS LAST
    """, (RUN,))
    rows = cur.fetchall()
    for symbol, issuer, prepared, eligible, status, rank in rows:
        values, provenance = prepared["values"], prepared["provenance"]
        cur.execute("SELECT metric, raw_value, reason FROM research.factor_observations "
                    "WHERE score_run_id=%s AND instrument_id=%s", (RUN, prepared["instrument_id"]))
        published = {m: (None if r is None else float(r), reason) for m, r, reason in cur.fetchall()}
        report = {"symbol": symbol, "rank": rank, "status": status, "eligible": eligible,
                  "period_end": prepared.get("period_end"), "formula": {}, "sec": {},
                  "regulatory": {}, "missing": {}}
        for metric, keys in INPUTS.items():
            raw, reason = published.get(metric, (None, "NOT_IN_RUN"))
            if raw is None:
                lacking = [k for k in keys if values.get(k) is None]
                report["missing"][metric] = {"reason": reason, "inputs": lacking}
                continue
            mine = formula(metric, values)
            report["formula"][metric] = {"published": raw, "recomputed": round(mine, 6),
                                         "ok": abs(mine - raw) <= TOLERANCE}
        used = sorted({k for m, ks in INPUTS.items() if m in report["formula"] for k in ks}
                      - {"RAW_CLOSE", "SHARES_OUTSTANDING"})
        for key in used:
            evidence = provenance.get(key, {})
            ids = evidence.get("source_ids", [])
            if evidence.get("availability_basis") == "FR_Y9C_REGULATORY_FACT":
                cur.execute("SELECT numeric_value, source_concept, period_end FROM "
                            "fundamentals.regulatory_facts WHERE regulatory_fact_id=%s", (ids[0],))
                value, concept, period = cur.fetchone()
                report["regulatory"][key] = {"concept": concept, "period_end": str(period),
                                             "ok": float(value) == values[key]}
                continue
            if evidence.get("availability_basis") == "MODEL_MANIFEST_RULE":
                continue
            cur.execute("""
                SELECT f.source_concept, f.period_start, f.period_end, f.numeric_value,
                       f.source_artifact_id, fl.accession
                FROM fundamentals.fundamental_facts f JOIN fundamentals.filings fl USING(filing_id)
                WHERE f.fact_id = ANY(%s::uuid[])""", (ids,))
            facts, found = [], True
            for concept, start, end, value, artifact_id, accession in cur.fetchall():
                entry = raw_fact(artifact(cur, artifact_id), concept,
                                 None if start is None else str(start), str(end), accession)
                found &= entry is not None and float(entry["val"]) == float(value)
                facts.append({"concept": concept, "start": None if start is None else str(start),
                              "end": str(end), "val": float(value)})
            derivation = evidence.get("derivation")
            if derivation == "ASSUMED_ZERO_NO_COMMON_ISSUANCE_REPORTED_V1":
                # Zero only if no issuance concept of mapping v3 is in the raw SEC data for the
                # trailing year of this balance date.
                gaap = artifact(cur, cur.execute(
                    "SELECT source_artifact_id FROM fundamentals.fundamental_facts "
                    "WHERE fact_id=%s", (ids[0],)).fetchone()[0])
                start = str(date.fromisoformat(evidence["period_end"]).replace(
                    year=date.fromisoformat(evidence["period_end"]).year - 1))
                reported = [e for c in ("ProceedsFromIssuanceOfCommonStock",
                                        "ProceedsFromStockIssuance")
                            for e in gaap.get(c, {}).get("units", {}).get("USD", [])
                            if start < e["end"] <= evidence["period_end"]]
                rebuilt = 0.0 if not reported else None
            elif derivation == "NEGATIVE_REPORTED_ISSUANCE_FLOORED_AT_ZERO_V1":
                rebuilt = 0.0 if evidence.get("reported_value", 0) < 0 else None
            elif key.endswith("_TTM"):
                rebuilt = ttm(facts, evidence["period_end"])
            elif derivation == "PARENT_EQUITY_MINUS_PREFERRED_SAME_FILING_PERIOD_V1":
                rebuilt = sum(f["val"] if "Preferred" not in f["concept"] else -f["val"]
                              for f in facts)
            else:
                rebuilt = facts[0]["val"] if len(facts) == 1 else None
            report["sec"][key] = {
                "concepts": sorted({f["concept"] for f in facts}),
                "derivation": evidence.get("derivation"),
                "in_raw_artifact": found and bool(facts) or bool(evidence.get("derivation")),
                "rebuilt_ok": rebuilt is not None and abs(rebuilt - values[key]) < 0.5}
        if report["missing"]:
            cur.execute("""SELECT DISTINCT source_artifact_id FROM fundamentals.fundamental_facts
                           WHERE issuer_id=%s AND mapping_version='sec-us-gaap-v3'""", (issuer,))
            ids = [r[0] for r in cur.fetchall()]
            cur.execute("SELECT source_artifact_id FROM operations.source_artifacts WHERE "
                        "source_artifact_id = ANY(%s) ORDER BY retrieved_at DESC LIMIT 1", (ids,))
            latest = cur.fetchone()
            gaap = artifact(cur, latest[0]) if latest else {}
            for metric, item in report["missing"].items():
                reported = {}
                for key in item["inputs"]:
                    pattern = CANDIDATES.get(key)
                    if not pattern:
                        continue
                    for concept, body in gaap.items():
                        if not re.search(pattern, concept):
                            continue
                        ends = [e["end"] for u in body.get("units", {}).values() for e in u
                                if e.get("form") in ("10-Q", "10-K")]
                        if ends and max(ends) >= "2025-09-30":
                            reported[concept] = max(ends)
                item["reported_concepts_last_end"] = dict(sorted(reported.items()))
                item["diagnostics"] = {k: v for k, v in (prepared.get("preparation_diagnostics")
                                                          or {}).items() if k in item["inputs"]}
        banks.append(report)
conn.rollback()
conn.close()

summary = {
    "run": RUN, "banks": len(banks),
    "formula_checks": sum(len(b["formula"]) for b in banks),
    "formula_ok": sum(c["ok"] for b in banks for c in b["formula"].values()),
    "sec_inputs": sum(len(b["sec"]) for b in banks),
    "sec_in_raw_artifact": sum(c["in_raw_artifact"] for b in banks for c in b["sec"].values()),
    "sec_rebuilt_ok": sum(c["rebuilt_ok"] for b in banks for c in b["sec"].values()),
    "regulatory_inputs": sum(len(b["regulatory"]) for b in banks),
    "regulatory_ok": sum(c["ok"] for b in banks for c in b["regulatory"].values()),
    "missing": {m: sorted(b["symbol"] for b in banks if m in b["missing"]) for m in INPUTS},
}
OUT.write_text(json.dumps({"summary": summary, "banks": banks}, indent=1) + "\n", encoding="utf-8")
print(json.dumps(summary, indent=1))
