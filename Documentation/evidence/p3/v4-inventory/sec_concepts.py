"""Read-only: recent raw SEC facts of selected concepts for bank issuers (v4 inventory)."""

import re
import sys
from pathlib import Path

import psycopg

ROOT = Path(sys.argv[1])
pat = re.compile(sys.argv[3])
syms = sys.argv[2].split(",")
env = dict(
    line.split("=", 1)
    for line in (ROOT / "infrastructure/.env").read_text().splitlines()
    if "=" in line and not line.lstrip().startswith("#")
)
c = psycopg.connect(
    host="127.0.0.1",
    port=6543,
    dbname=env.get("TIMESCALEDB_DB", "quant_platform"),
    user=env.get("TIMESCALEDB_USER", "postgres"),
    password=env["TIMESCALEDB_PASSWORD"],
)
cur = c.cursor()
for s in syms:
    cur.execute(
        """SELECT sa.source_uri, sa.inline_content->'companyFacts'->'facts'->'us-gaap'
      FROM reference.instrument_symbols x JOIN reference.instruments i USING(instrument_id)
      JOIN reference.issuers r ON r.issuer_id=i.issuer_id
      JOIN operations.source_artifacts sa ON sa.source_uri='sec://company/'||r.cik
      WHERE x.symbol=%s ORDER BY sa.retrieved_at DESC LIMIT 1""",
        (s,),
    )
    uri, g = cur.fetchone()
    print("==", s, uri)
    for k in sorted(g):
        if not pat.search(k):
            continue
        rows = [
            e
            for u in g[k]["units"].values()
            for e in u
            if e.get("end", "") >= "2025-09-01" and e.get("form") in ("10-Q", "10-K")
        ]
        if not rows:
            continue
        seen = set()
        for e in sorted(rows, key=lambda e: (e["end"], e.get("start", ""))):
            key = (e.get("start"), e["end"], e["val"])
            if key in seen:
                continue
            seen.add(key)
            start = e.get("start", " " * 10)
            where = f"{e['form']} {e.get('fp')} {e['accn']}"
            print(f"  {k:60s} {start} {e['end']} {e['val']:>18} {where}")
c.close()
