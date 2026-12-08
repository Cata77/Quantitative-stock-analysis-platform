"""Read-only: candidate FR Y-9C items in the stored BHCF 2026-09-30 artifact, per mapped holding."""

import sys
from pathlib import Path

import psycopg

ROOT = Path(sys.argv[1])
items = sys.argv[2].split(",")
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
cur.execute(
    "SELECT inline_content->>'rawTsv' FROM operations.source_artifacts "
    "WHERE source_artifact_id='a476b7d2-ce44-4367-ac66-40321dded571'"
)
lines = cur.fetchone()[0].splitlines()
head = lines[0].split("^")
rows = [dict(zip(head, line.split("^"), strict=True)) for line in lines[1:] if line.strip()]
print("rows", len(rows), "cols", len(head))
cur.execute("""SELECT DISTINCT ON (e.rssd_id) e.rssd_id, x.symbol
 FROM fundamentals.regulated_entities e
 JOIN fundamentals.issuer_regulated_entity_links k USING(regulated_entity_id)
 JOIN reference.instruments i ON i.issuer_id=k.issuer_id
 JOIN reference.instrument_symbols x USING(instrument_id)""")
sym = dict(cur.fetchall())
print("symbol".ljust(6), *[i.rjust(14) for i in items])
for r in rows:
    s = sym.get(r.get("RSSD9001"))
    if s:
        print(s.ljust(6), *[(r.get(i) or "-").rjust(14) for i in items])
missing = [i for i in items if i not in head]
print("not in file:", missing)
