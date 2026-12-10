"""Monthly publication: one command for the results of a calendar month.

The monthly result is a current snapshot (``CURRENT_SNAPSHOT_V1``) on the month's last XNYS
session, published after collection and before the next session closes. The strict month-end
policy (``NEXT_OPEN_MINUS_30M_V1``) needs complete daily coverage and would stay blocked by
provider-confirmed missing sessions, so it is not used.

``plan`` is read-only: the month-end session, the publication window, the deadline and the state
of the data. ``run`` executes the steps in order, each resumable:

1. ``universe`` the S&P 500 and Nasdaq-100 membership retrieved now from the public sources
                (``infrastructure/reference-data/prepare-current-snapshots.py``), imported as
                snapshots effective on the month end and observed at the retrieval time; skipped
                when this month's snapshots are already imported;
2. ``identity`` reviewed identity continuity of the members imported as new instruments
                (``quant_research.publication.identity``): stops with proposals and evidence while
                a new member has no accepted review, then extends their validity;
3. ``sec``      SEC companyfacts refresh (sync-and-exit, mapping of the model's BANK policy);
4. ``raw``      raw daily prices for the sessions before the month end (month-end membership);
5. ``adjusted`` adjusted history with today's vintage (about 3 hours for 260 sessions);
6. ``publish``  the run, with a cutoff fixed once and reused on retry;
7. ``verify``   ``reproduce`` and ``compare`` of the published run.

Collector steps fail on any failed item other than ``MISSING_SESSION`` (an absence the provider
confirmed) and on unfinished items. The adjusted vintage is the New York date of its collection,
and the request's adjustment basis is the New York date of the cutoff, so ``publish`` refuses
when they differ. State, logs and the summary are kept in ``local-backups/monthly/<YYYY-MM>/``.

Usage (from the repository root):
    python -m quant_research.publication.monthly plan --month 2026-12
    python -m quant_research.publication.monthly run --month 2026-12 [--steps sec,raw,...]
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from uuid import UUID

import psycopg

from ..model.flexible import manifest
from . import identity
from .compare import compare
from .inputs import NEW_YORK
from .publish import SUPPORTED, publish, regulatory_mapping
from .reproduce import reproduce_document
from .requests import current_request

ROOT = Path(__file__).resolve().parents[4]
STEPS = ("universe", "identity", "sec", "raw", "adjusted", "publish", "verify")
PUBLICATION_DELAY = timedelta(minutes=16)   # DAILY_PRICE_PUBLICATION_DELAY of the collector
ADJUSTED_SESSIONS = 260                     # momentum needs 253 adjusted observations
RAW_SESSIONS = 25                           # score-date price and 20-session liquidity window
ALLOWED_FAILURE = "MISSING_SESSION"
COMPOSE = ("docker", "compose", "-f", "infrastructure/docker-compose.yml",
           "-f", "infrastructure/docker-compose.local.yml", "--profile", "application",
           "run", "--rm", "--no-deps")
DATASETS = {"sec": "companyfacts", "raw": "daily-prices-sip-raw",
            "adjusted": "daily-prices-sip-split_dividend"}
SNAPSHOT_SCRIPT = Path("infrastructure/reference-data/prepare-current-snapshots.py")
# (universe code, file prefix, manifest source key)
UNIVERSES = (("SP500", "sp500", "sp500_membership"),
             ("NASDAQ100", "nasdaq100", "nasdaq100_membership"))
CLASSIFICATION_SOURCE = "PUBLIC_SECTOR_LOCAL_REVIEW"


def default_model() -> str:
    return max(SUPPORTED, key=lambda v: tuple(int(p) for p in v.split(".")))


def read_env(root: Path = ROOT) -> dict[str, str]:
    lines = (root / "infrastructure/.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines
                if "=" in line and not line.lstrip().startswith("#"))


def dsn(env: dict[str, str]) -> str:
    """QUANT_DB_DSN when set, else the local database credentials of infrastructure/.env."""
    return os.environ.get("QUANT_DB_DSN") or (
        "host=127.0.0.1 port=6543 "            # fixed host port in docker-compose.yml
        f"dbname={env.get('TIMESCALEDB_DB', 'quant_platform')} "
        f"user={env.get('TIMESCALEDB_USER', 'postgres')} password={env['TIMESCALEDB_PASSWORD']}")


@dataclass(frozen=True)
class Window:
    month_end: date
    opens_after: datetime      # month-end close + provider publication delay
    deadline: datetime         # close of the next session: the cutoff must come before it
    next_session: date

    def status(self, now: datetime) -> str:
        if now < self.opens_after:
            return "TOO_EARLY"
        return "OPEN" if now < self.deadline else "MISSED"


def month_bounds(month: str) -> tuple[date, date]:
    first = date.fromisoformat(month + "-01")
    following = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return first, following - timedelta(days=1)


def window(connection, month: str) -> Window:
    first, last = month_bounds(month)
    row = connection.execute("""
        SELECT s.session_date, s.closes_at, n.session_date, n.closes_at
        FROM reference.trading_sessions s
        JOIN LATERAL (SELECT session_date, closes_at FROM reference.trading_sessions
                      WHERE exchange_mic='XNYS' AND NOT holiday AND session_date>s.session_date
                      ORDER BY session_date LIMIT 1) n ON true
        WHERE s.exchange_mic='XNYS' AND NOT s.holiday AND s.session_date BETWEEN %s AND %s
        ORDER BY s.session_date DESC LIMIT 1""", (first, last)).fetchone()
    if row is None:
        raise SystemExit(f"No XNYS calendar (with a following session) for {month}")
    month_end, close, next_session, next_close = row
    return Window(month_end, close + PUBLICATION_DELAY, next_close, next_session)


def session_before(connection, month_end: date, count: int) -> date:
    """The session ``count - 1`` sessions before the month end (window start)."""
    return connection.execute("""
        SELECT min(session_date) FROM (SELECT session_date FROM reference.trading_sessions
            WHERE exchange_mic='XNYS' AND NOT holiday AND session_date<=%s
            ORDER BY session_date DESC LIMIT %s) s""", (month_end, count)).fetchone()[0]


def data_state(connection, month_end: date) -> dict:
    """Read-only status of the inputs of a month-end publication."""
    def one(sql, *params):
        return connection.execute(sql, params).fetchone()[0]
    published = connection.execute("""
        SELECT r.score_run_id, m.semantic_version, r.knowledge_cutoff FROM research.scoring_runs r
        JOIN research.model_versions m USING(model_version_id)
        WHERE r.as_of_date=%s AND r.state='PUBLISHED' ORDER BY r.knowledge_cutoff DESC""",
                                    (month_end,)).fetchall()
    return {
        "lastSecCollection": one("""
            SELECT max(r.completed_at) FROM operations.ingestion_runs r
            JOIN operations.datasets d USING(dataset_id)
            WHERE d.code='companyfacts' AND r.status='COMPLETE'"""),
        "lastRawSession": one("""
            SELECT max(r.window_end) FROM operations.ingestion_runs r
            JOIN operations.datasets d USING(dataset_id)
            WHERE d.code='daily-prices-sip-raw' AND r.accepted_count>0"""),
        "lastAdjustedVintage": one("""
            SELECT max(j.configuration->>'adjustmentAsOf') FROM operations.ingestion_runs r
            JOIN operations.job_definitions j USING(job_definition_id)
            JOIN operations.datasets d ON d.dataset_id=r.dataset_id
            WHERE d.code='daily-prices-sip-split_dividend' AND r.accepted_count>0"""),
        "lastFrY9cQuarter": one("""
            SELECT max(f.period_end) FROM fundamentals.regulatory_facts f"""),
        "publishedForMonthEnd": [{"runId": str(r[0]), "model": r[1], "cutoff": r[2].isoformat()}
                                 for r in published],
    }


def collector_env(step: str, *, start: date | None = None, end: date | None = None,
                  universe: date | None = None, sec_mapping: str = "") -> dict[str, str]:
    """Collector overrides of one step; infrastructure/.env stays unchanged (no secrets here)."""
    if step not in DATASETS:
        raise ValueError(step)
    env = {"JAVA_TOOL_OPTIONS": "-Xms128m -Xmx1g", "FFIEC_BULK_FILE": "",
           "FFIEC_IDENTITY_MANIFEST": "", "DAILY_PRICE_CORPORATE_ACTIONS_ENABLED": "false",
           "SEC_MAPPING_VERSION": sec_mapping, "INGESTION_PRICE_HISTORY_UNIVERSE_DATE": "",
           "INGESTION_START_DATE": "", "INGESTION_END_DATE": ""}
    if step == "sec":
        env.update({"INGESTION_MODE": "sync-and-exit", "INGESTION_SYNC_TIMEOUT": "2h",
                    "SEC_FUNDAMENTALS_ENABLED": "true",
                    "MARKET_DATA_LATEST_BARS_ENABLED": "false",
                    "MARKET_DATA_BACKFILL_ENABLED": "false"})
        return env
    env.update({"INGESTION_MODE": "backfill", "SEC_FUNDAMENTALS_ENABLED": "false",
                "MARKET_DATA_LATEST_BARS_ENABLED": "true",
                "INGESTION_START_DATE": start.isoformat(), "INGESTION_END_DATE": end.isoformat()})
    if step == "raw":
        # The month-end membership for every session, like the adjusted history: a member that
        # joined at the month end still needs its 20-session liquidity window.
        env.update({"DAILY_PRICE_RAW_ENABLED": "true", "DAILY_PRICE_ADJUSTED_ENABLED": "false",
                    "INGESTION_PRICE_HISTORY_UNIVERSE_DATE": universe.isoformat(),
                    "INGESTION_SYNC_TIMEOUT": "2h"})
    elif step == "adjusted":
        env.update({"DAILY_PRICE_RAW_ENABLED": "false", "DAILY_PRICE_ADJUSTED_ENABLED": "true",
                    "INGESTION_PRICE_HISTORY_UNIVERSE_DATE": universe.isoformat(),
                    "INGESTION_SYNC_TIMEOUT": "6h"})
    else:
        raise ValueError(step)
    return env


def import_env(code: str, file_name: str, effective: date, observed: str, source: str,
               uri: str, count: int, classification_version: str) -> dict[str, str]:
    """Collector overrides that only import one dated snapshot (no collection, no secrets)."""
    return {"JAVA_TOOL_OPTIONS": "-Xms128m -Xmx512m", "MARKET_DATA_ENABLED": "false",
            "SEC_FUNDAMENTALS_ENABLED": "false", "FFIEC_BULK_FILE": "",
            "FFIEC_IDENTITY_MANIFEST": "", "INGESTION_MODE": "sync-and-exit",
            "INGESTION_START_DATE": "", "INGESTION_END_DATE": "",
            "INGESTION_PRICE_HISTORY_UNIVERSE_DATE": "",
            "REFERENCE_DATA_IMPORT_ENABLED": "true",
            "REFERENCE_DATA_IMPORT_FILE": f"/reference-data/{file_name}",
            "REFERENCE_DATA_IMPORT_UNIVERSE": code,
            "REFERENCE_DATA_IMPORT_EFFECTIVE_DATE": effective.isoformat(),
            "REFERENCE_DATA_IMPORT_AVAILABLE_AT": observed,
            "REFERENCE_DATA_IMPORT_OBSERVED_AT": observed,
            "REFERENCE_DATA_IMPORT_SOURCE": source, "REFERENCE_DATA_IMPORT_SOURCE_URI": uri,
            "REFERENCE_DATA_IMPORT_MODE": "CURRENT_SNAPSHOT_FORWARD",
            "REFERENCE_DATA_IMPORT_COMPLETENESS": "COMPLETE",
            "REFERENCE_DATA_IMPORT_EXPECTED_MEMBER_COUNT": str(count),
            "REFERENCE_DATA_CLASSIFICATION_SOURCE": CLASSIFICATION_SOURCE,
            "REFERENCE_DATA_CLASSIFICATION_VERSION": classification_version}


def month_snapshots(connection, month_end: date) -> dict[str, dict]:
    """Complete snapshots effective on the month end, latest observation per universe."""
    rows = connection.execute("""
        SELECT DISTINCT ON (u.code) u.code, s.universe_snapshot_id, s.observed_at,
               s.imported_member_count, s.source
        FROM reference.universe_snapshots s JOIN reference.universes u USING(universe_id)
        WHERE s.effective_date=%s AND s.completeness_status='COMPLETE'
        ORDER BY u.code, s.observed_at DESC""", (month_end,)).fetchall()
    return {r[0]: {"snapshotId": str(r[1]), "observedAt": r[2].isoformat(), "members": r[3],
                   "source": r[4]} for r in rows}


def unconfirmed_imports(imported: dict[str, dict], retrieved: dict) -> list[str]:
    """Universes whose month-end snapshot is not the retrieved one (time and member count)."""
    observed = datetime.fromisoformat(retrieved["generated_at"])
    return [code for code, prefix, _ in UNIVERSES
            if code not in imported
            or datetime.fromisoformat(imported[code]["observedAt"]) != observed
            or imported[code]["members"] != retrieved["outputs"][prefix]["members"]]


def compose_command(env: dict[str, str]) -> list[str]:
    command = list(COMPOSE)
    for key, value in env.items():
        command += ["-e", f"{key}={value}"]
    return command + ["market-data-producer"]


def outcome(connection, step: str, start: date, end: date, job: dict[str, str | None]) -> dict:
    """Items of the step's runs (dataset, session window, job configuration), so a rerun over
    complete runs is judged on the same runs. Failures other than MISSING_SESSION fail."""
    conditions = " ".join(
        f"AND j.configuration->>'{key}' IS NULL" if value is None
        else f"AND j.configuration->>'{key}'=%({key})s" for key, value in job.items())
    rows = connection.execute(f"""
        SELECT i.status, coalesce(i.failure->>'code',''), count(*)
        FROM operations.ingestion_run_items i
        JOIN operations.ingestion_runs r USING(ingestion_run_id)
        JOIN operations.job_definitions j ON j.job_definition_id=r.job_definition_id
        JOIN operations.datasets d ON d.dataset_id=r.dataset_id
        WHERE d.code=%(dataset)s AND r.window_start BETWEEN %(start)s AND %(end)s {conditions}
        GROUP BY 1,2""", {"dataset": DATASETS[step], "start": start, "end": end,
                          **{k: v for k, v in job.items() if v is not None}}).fetchall()
    return classify(rows)


def step_job(step: str, today: date, universe: date, sec_mapping: str) -> dict[str, str | None]:
    """Job configuration keys that identify the runs of a step (see IngestionCoordinator)."""
    if step == "sec":
        return {"retrievalDate": today.isoformat(), "mappingVersion": sec_mapping}
    if step == "raw":
        return {"adjustment": "RAW", "symbolAsOf": universe.isoformat()}
    return {"adjustment": "SPLIT_DIVIDEND", "adjustmentAsOf": today.isoformat(),
            "symbolAsOf": universe.isoformat()}


def classify(rows: list[tuple[str, str, int]]) -> dict:
    counts: dict[str, int] = {}
    problems = []
    for status, code, n in rows:
        counts[f"{status}:{code}" if code else status] = n
        if status == "COMPLETE" or (status == "FAILED" and code == ALLOWED_FAILURE):
            continue
        problems.append(f"{n} item(s) {status}{' ' + code if code else ''}")
    return {"items": counts, "ok": not problems and bool(rows), "problems": problems
            or ([] if rows else ["no runs were touched"])}


class Monthly:
    def __init__(self, month: str, model_version: str, root: Path = ROOT):
        if model_version not in SUPPORTED:
            raise SystemExit(f"Unsupported model {model_version}")
        self.month, self.model, self.root = month, model_version, root
        self.env = read_env(root)
        self.dir = root / "local-backups" / "monthly" / month
        self.state_file = self.dir / "state.json"
        policy = manifest(model_version).get("bank_policy", {})
        self.sec_mapping = policy.get("sec_mapping") or self.env["SCORING_MODEL_MAPPING_VERSION"]
        self.profile_mapping = policy.get("profile_mapping")

    def connect(self, autocommit: bool = False):
        return psycopg.connect(dsn(self.env), autocommit=autocommit)

    def state(self) -> dict:
        if self.state_file.exists():
            return json.loads(self.state_file.read_text(encoding="utf-8"))
        return {"month": self.month, "steps": {}}

    def save(self, state: dict) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text(json.dumps(state, indent=2, default=str) + "\n",
                                   encoding="utf-8")

    def plan(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(UTC)
        with self.connect() as connection:
            connection.read_only = True
            w = window(connection, self.month)
            data = data_state(connection, w.month_end)
            data["identity"] = self.identity_status(connection, w.month_end)
            connection.rollback()
        return {"month": self.month, "monthEnd": w.month_end, "status": w.status(now),
                "windowOpens": w.opens_after, "deadline": w.deadline,
                "nextSession": w.next_session, "model": self.model,
                "secMapping": self.sec_mapping, "profileMapping": self.profile_mapping,
                "regulatoryMapping": regulatory_mapping(self.model), "data": data,
                "state": self.state()}

    def identity_status(self, connection, month_end: date) -> dict:
        reviews = identity.load_reviews()
        return {"newMembers": [m.symbol for m in identity.new_members(connection, month_end)],
                "pending": [m.symbol for m in identity.pending(connection, month_end, reviews)]}

    def identity_step(self, w: Window) -> dict:
        """Apply the accepted identity reviews of the new members, or stop with proposals."""
        reviews = identity.load_reviews()
        with self.connect(autocommit=True) as connection:
            try:
                doubts = identity.recheck(lambda: identity.Sources(self.env),
                                          identity.new_members(connection, w.month_end),
                                          reviews, w.month_end)
            except OSError as failure:          # network: nothing was written
                raise SystemExit(f"[identity] could not recheck the corporate actions after the "
                                 f"review evidence ({failure}); rerun the step") from None
            if doubts:
                raise SystemExit(f"[identity] identity actions after the review evidence: "
                                 f"{doubts}; review these members again before applying")
            try:
                result = identity.apply(connection, w.month_end, reviews)
            except identity.IdentityReviewRequired as missing:
                path = self.propose_identities(connection, w.month_end, reviews)
                raise SystemExit(
                    f"[identity] IDENTITY_REVIEW_REQUIRED: {missing}. Proposals: {path}. Read "
                    "the evidence, accept with `python -m quant_research.publication.identity "
                    f"accept --proposals {path} --symbols ...` (flagged entries need --note), "
                    "then rerun the step") from None
        print(f"[identity] {json.dumps(result)}", flush=True)
        return result

    def propose_identities(self, connection, month_end: date, reviews: dict) -> Path | str:
        members = [m for m in identity.new_members(connection, month_end)
                   if m.key not in reviews]
        sessions = identity.sessions_between(connection, identity.IDENTITY_FLOOR, month_end)
        try:
            document = identity.proposal_document(identity.Sources(self.env), members,
                                                  sessions, month_end)
        except Exception as failure:          # evidence is advisory; the stop is not
            return f"not written ({type(failure).__name__}: {failure})"
        self.dir.mkdir(parents=True, exist_ok=True)
        path = self.dir / "identity-proposals.json"
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
        return path

    def universe(self, w: Window, connection) -> dict:
        """Retrieve this month's membership once and import it; a retry imports the same files.

        The retrieval manifest is kept in the month's directory, so a failed import never
        triggers a second retrieval with a different observation time.
        """
        existing = month_snapshots(connection, w.month_end)
        if all(code in existing for code, _, _ in UNIVERSES):
            print("[universe] snapshots for the month end already imported", flush=True)
            return {"snapshots": existing, "reused": True}
        version = connection.execute(
            "SELECT version FROM reference.classification_versions "
            "WHERE classification_version_id=%s",
            (UUID(self.env["SCORING_MODEL_CLASSIFICATION_VERSION"]),)).fetchone()[0]
        connection.rollback()
        started = datetime.now(UTC)
        self.dir.mkdir(parents=True, exist_ok=True)
        log = self.dir / f"universe-{started:%Y%m%dT%H%M%SZ}.log"
        retrieved = self.dir / "universe-manifest.json"
        if retrieved.exists():
            manifest_ = json.loads(retrieved.read_text(encoding="utf-8"))
            print(f"[universe] importing the membership retrieved at "
                  f"{manifest_['generated_at']}, log {log}", flush=True)
        else:
            print(f"[universe] retrieving membership, log {log}", flush=True)
            manifest_ = self.prepare_snapshots(w.month_end, log)
            retrieved.write_text(json.dumps(manifest_, indent=2) + "\n", encoding="utf-8")
        observed = manifest_["generated_at"]
        source = f"PUBLIC_DATED_SNAPSHOT_{datetime.fromisoformat(observed):%Y%m%d}"
        for code, prefix, key in UNIVERSES:
            if code in existing:
                continue
            output = manifest_["outputs"][prefix]
            env = import_env(code, output["file"], w.month_end, observed, source,
                             manifest_["sources"][key]["uri"], output["members"], version)
            # Exit code 2 is normal: the importer runs and the collector is disabled.
            with log.open("a", encoding="utf-8") as handle:
                subprocess.run(compose_command(env), cwd=self.root, stdout=handle,
                               stderr=subprocess.STDOUT, check=False)
        connection.rollback()
        imported = month_snapshots(connection, w.month_end)
        problems = unconfirmed_imports(imported, manifest_)
        if problems:
            raise SystemExit(f"[universe] import not confirmed for {problems} (see {log}); "
                             "rerun the step to import the same files")
        print(f"[universe] changes: {json.dumps(manifest_['changes'])}", flush=True)
        return {"snapshots": imported, "reused": False, "observedAt": observed,
                "changes": manifest_["changes"],
                "sectorReviews": manifest_["classification"]["reviews_applied"], "log": str(log)}

    def prepare_snapshots(self, month_end: date, log: Path) -> dict:
        environment = {**os.environ, "SEC_USER_AGENT": self.env.get("SEC_USER_AGENT", "")}
        with log.open("w", encoding="utf-8") as handle:
            prepared = subprocess.run(
                [sys.executable, "-I", str(SNAPSHOT_SCRIPT), "--snapshot-date",
                 month_end.isoformat()], cwd=self.root, env=environment,
                stdout=subprocess.PIPE, stderr=handle, text=True, check=False)
            handle.write(prepared.stdout)
        if prepared.returncode != 0:
            raise SystemExit(f"[universe] snapshot preparation failed (see {log}); a "
                             "SECTOR_REVIEW_REQUIRED message lists the companies to review in "
                             "infrastructure/reference-data/local-sector-reviews.json")
        return json.loads(prepared.stdout)

    def collect(self, step: str, w: Window, connection) -> dict:
        waiting = identity.pending(connection, w.month_end, identity.load_reviews())
        if waiting:
            raise SystemExit(f"[{step}] new members without an applied identity review: "
                             f"{[m.symbol for m in waiting]}; run the 'identity' step first")
        started = datetime.now(UTC)
        today = started.astimezone(NEW_YORK).date()   # the collector's New York date
        if step == "sec":
            start = end = today
            env = collector_env("sec", sec_mapping=self.sec_mapping)
        else:
            sessions = RAW_SESSIONS if step == "raw" else ADJUSTED_SESSIONS
            start, end = session_before(connection, w.month_end, sessions), w.month_end
            env = collector_env(step, start=start, end=end, universe=w.month_end,
                                sec_mapping=self.sec_mapping)
        connection.rollback()                          # no transaction held for hours
        log = self.dir / f"{step}-{started:%Y%m%dT%H%M%SZ}.log"
        self.dir.mkdir(parents=True, exist_ok=True)
        print(f"[{step}] collector started {started:%H:%M:%SZ}, log {log}", flush=True)
        with log.open("w", encoding="utf-8") as handle:
            code = subprocess.run(compose_command(env), cwd=self.root, stdout=handle,
                                  stderr=subprocess.STDOUT, check=False).returncode
        if datetime.now(UTC).astimezone(NEW_YORK).date() != today:
            raise SystemExit(f"[{step}] crossed midnight in New York; rerun the step")
        connection.rollback()                          # fresh snapshot after the collector
        result = outcome(connection, step, start, end,
                         step_job(step, today, w.month_end, self.sec_mapping))
        result.update({"exitCode": code, "started": started, "finished": datetime.now(UTC),
                       "window": [start, end], "log": str(log)})
        if step == "adjusted":
            result["vintage"] = today
        if not result["ok"]:
            raise SystemExit(f"[{step}] incomplete: {result['problems']} (see {log}); rerun "
                             f"the step to resume")
        return result

    def dry_run(self, steps: list[str]) -> dict:
        """The collector commands and windows of each step, without running anything."""
        today = datetime.now(UTC).astimezone(NEW_YORK).date()
        with self.connect() as connection:
            connection.read_only = True
            w = window(connection, self.month)
            plan = {}
            for step in steps:
                if step == "universe":
                    existing = month_snapshots(connection, w.month_end)
                    plan[step] = {"alreadyImported": existing, "prepare": [
                        "python", "-I", str(SNAPSHOT_SCRIPT), "--snapshot-date",
                        w.month_end.isoformat()], "import": [
                        compose_command(import_env(code, f"{prefix}-{w.month_end}.csv",
                                                   w.month_end, "<retrieval time>",
                                                   "PUBLIC_DATED_SNAPSHOT_<yyyymmdd>",
                                                   "<source uri>", 0, "<classification>"))
                        for code, prefix, _ in UNIVERSES]}
                elif step == "identity":
                    plan[step] = self.identity_status(connection, w.month_end)
                elif step == "sec":
                    env = collector_env("sec", sec_mapping=self.sec_mapping)
                    plan[step] = {"window": [today, today], "command": compose_command(env)}
                elif step in ("raw", "adjusted"):
                    sessions = RAW_SESSIONS if step == "raw" else ADJUSTED_SESSIONS
                    start = session_before(connection, w.month_end, sessions)
                    env = collector_env(step, start=start, end=w.month_end, universe=w.month_end,
                                        sec_mapping=self.sec_mapping)
                    plan[step] = {"window": [start, w.month_end], "command": compose_command(env)}
                else:
                    plan[step] = "database only"
            connection.rollback()
        return {"monthEnd": w.month_end, "status": w.status(datetime.now(UTC)),
                "deadline": w.deadline, "steps": plan}

    def run(self, steps: list[str], now: datetime | None = None) -> dict:
        state = self.state()
        with self.connect() as connection:
            w = window(connection, self.month)
            connection.commit()
            status = w.status(now or datetime.now(UTC))
            if status == "TOO_EARLY" or (status != "OPEN" and "publish" in steps):
                raise SystemExit(f"Publication window is {status}: opens {w.opens_after}, "
                                 f"deadline {w.deadline}")
            state.update({"monthEnd": w.month_end, "deadline": w.deadline, "model": self.model})
            for step in steps:
                if step == "universe":
                    state["steps"]["universe"] = self.universe(w, connection)
                    connection.commit()
                elif step == "identity":
                    state["steps"]["identity"] = self.identity_step(w)
                elif step in ("sec", "raw", "adjusted"):
                    state["steps"][step] = self.collect(step, w, connection)
                    connection.commit()
                elif step == "publish":
                    state["steps"]["publish"] = self.publish(w, state)
                else:
                    state["steps"]["verify"] = self.verify(state)
                self.save(state)
                print(f"[{step}] done", flush=True)
        return state

    def publish(self, w: Window, state: dict) -> dict:
        previous = state["steps"].get("publish", {})
        adjusted = state["steps"].get("adjusted")
        if previous.get("cutoff"):
            cutoff = datetime.fromisoformat(previous["cutoff"])   # retry: same request
        else:
            cutoff = datetime.now(UTC).replace(microsecond=0)
        vintage = adjusted and str(adjusted.get("vintage"))
        if vintage != str(cutoff.astimezone(NEW_YORK).date()):
            raise SystemExit(f"Adjusted vintage {vintage} differs from the New York date of the "
                             f"cutoff {cutoff}: run the 'adjusted' step again first")
        if cutoff >= w.deadline:
            raise SystemExit(f"Cutoff {cutoff} is past the deadline {w.deadline}")
        state["steps"]["publish"] = {"cutoff": cutoff.isoformat()}
        self.save(state)                       # the cutoff is fixed before any write
        with self.connect(autocommit=True) as connection:
            profile = None
            if self.profile_mapping:
                profile = connection.execute(
                    "SELECT profile_mapping_version_id FROM reference.profile_mapping_versions "
                    "WHERE version=%s", (self.profile_mapping,)).fetchone()[0]
            built = current_request(
                connection, w.month_end, cutoff,
                raw_dataset=UUID(self.env["SCORING_MODEL_RAW_DATASET"]),
                adjusted_dataset=UUID(self.env["SCORING_MODEL_ADJUSTED_DATASET"]),
                classification=UUID(self.env["SCORING_MODEL_CLASSIFICATION_VERSION"]),
                mapping_version=self.sec_mapping, profile_mapping=profile,
                regulatory_mapping=regulatory_mapping(self.model))
            if built is None:
                raise SystemExit("INPUTS_NOT_READY: calendar or universe snapshot missing")
            request, effective = built
            run_id = publish(connection, request, effective_from=effective,
                             model_version=self.model)
            counts = connection.execute(
                "SELECT scored_count, excluded_count, expected_count FROM research.scoring_runs "
                "WHERE score_run_id=%s", (run_id,)).fetchone()
        return {"cutoff": cutoff.isoformat(), "runId": str(run_id), "scored": counts[0],
                "excluded": counts[1], "expected": counts[2]}

    def verify(self, state: dict) -> dict:
        run_id = UUID(state["steps"]["publish"]["runId"])
        with self.connect() as connection:
            connection.read_only = True
            reproduced = reproduce_document(connection, run_id)
            compared = compare(connection, run_id)
            connection.rollback()
        result = {"runId": str(run_id), "reproduced": reproduced["identical"],
                  "inputSha256": reproduced["storedSha256"], "compared": compared["identical"]}
        if not (result["reproduced"] and result["compared"]):
            raise SystemExit(f"Verification failed: {result}")
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run"):
        command = commands.add_parser(name)
        command.add_argument("--month", required=True, help="YYYY-MM")
        command.add_argument("--model-version", default=default_model())
        if name == "run":
            command.add_argument("--steps", default=",".join(STEPS),
                                 help="comma-separated subset of " + ",".join(STEPS))
            command.add_argument("--dry-run", action="store_true",
                                 help="print the collector commands and windows only")
    args = parser.parse_args()
    monthly = Monthly(args.month, args.model_version)
    if args.command == "plan":
        print(json.dumps(monthly.plan(), indent=2, default=str))
        return
    steps = [s.strip() for s in args.steps.split(",") if s.strip()]
    unknown = [s for s in steps if s not in STEPS]
    if unknown:
        sys.exit(f"Unknown steps {unknown}; choose from {STEPS}")
    steps = [s for s in STEPS if s in steps]   # always in dependency order
    result = monthly.dry_run(steps) if args.dry_run else monthly.run(steps)
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
