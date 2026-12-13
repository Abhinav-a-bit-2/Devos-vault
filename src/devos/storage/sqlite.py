"""SQLite unit of work, snapshots, durable jobs, and rebuildable projections."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from importlib.resources import files
from pathlib import Path
from typing import Any, Iterator

from devos.core import ENTITY_TYPES, RELATIONS, DevosError, canonical, uid, utcnow

APPLICATION_ID = 0x44564F53
SCHEMA_VERSION = 9
# Each step upgrades the vault from the previous version. 001 is the base schema.
MIGRATIONS = {2: "002_provider_leases.sql", 3: "003_review_decisions.sql", 4: "004_change_inbox.sql",
              5: "005_decisions.sql", 6: "006_reports.sql",
              7: "007_bundles.sql", 8: "008_projects.sql",
              9: "009_capture.sql"}


def _migration(name: str) -> str:
    return files("devos.storage").joinpath(f"migrations/{name}").read_text("utf-8")


def _statements(script: str) -> list[str]:
    """Split a migration into statements so it can run inside one explicit transaction."""
    statements, current = [], ""
    for line in script.splitlines(keepends=True):
        if not current and line.strip().startswith("--"):
            continue
        current += line
        if sqlite3.complete_statement(current):
            statements.append(current.strip())
            current = ""
    if current.strip():
        raise DevosError("storage_unavailable", "A schema migration is incomplete.")
    return statements


class SQLiteStore:
    def __init__(self, path: str | Path, *, create: bool = False, read_only: bool = False,
                 clock: Any = time.time):
        if create and read_only:
            raise DevosError("invalid_input", "A vault cannot be created in read-only mode.")
        self.path = Path(path).expanduser().resolve()
        self.clock = clock
        self.read_only = read_only
        if not self.path.is_file() and not create:
            raise DevosError("vault_missing", "Vault does not exist; run devos init first.")
        if create:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        if read_only:
            # mode=ro makes SQLite refuse every write; query_only below also covers PRAGMA writes.
            self.db = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, isolation_level=None, timeout=5)
        else:
            self.db = sqlite3.connect(self.path, isolation_level=None, timeout=5)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            version = self.db.execute("PRAGMA user_version").fetchone()[0]
            app = self.db.execute("PRAGMA application_id").fetchone()[0]
            if version > SCHEMA_VERSION:
                raise DevosError("newer_schema", "Vault schema is newer than this Devos version.")
            tables = self.db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            if version == 0 and not tables and create:
                self._initialize()
            elif app != APPLICATION_ID or version < 1:
                raise DevosError("invalid_vault", "This file is not a supported Devos vault.")
            elif version < SCHEMA_VERSION and read_only:
                raise DevosError("upgrade_required", "Vault needs a schema upgrade; run any devos command once "
                                 "(for example devos jobs list) and try again.")
            elif version < SCHEMA_VERSION:
                self._upgrade(version)
            if read_only:
                self.db.execute("PRAGMA query_only=ON")
            else:
                self.db.execute("PRAGMA journal_mode=WAL")
                self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("SELECT rowid FROM entity_search LIMIT 0")
        except Exception:
            self.db.close()
            raise

    def _initialize(self) -> None:
        script = "\n".join([_migration("001_initial.sql"), *(_migration(MIGRATIONS[v]) for v in sorted(MIGRATIONS))])
        try:
            self.db.executescript("BEGIN IMMEDIATE;\n" + script)
            self.db.executemany("INSERT OR IGNORE INTO entity_types VALUES (?,1)", [(t,) for t in ENTITY_TYPES])
            self.db.executemany(
                "INSERT INTO relation_types VALUES (?,?)",
                [(key, canonical([sorted(left), sorted(right)])) for key, (left, right) in RELATIONS.items()],
            )
            self.db.execute(f"PRAGMA application_id={APPLICATION_ID}")
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            self.db.execute("COMMIT")
        except sqlite3.Error as exc:
            if self.db.in_transaction:
                self.db.rollback()
            raise DevosError("storage_unavailable", "Cannot initialize SQLite with JSON and FTS5 support.") from exc

    def _upgrade(self, version: int) -> None:
        backup = self.path.with_name(self.path.name + f".v{version}-{uid()[:8]}.bak")
        self.backup(backup)
        try:
            self.db.execute("BEGIN IMMEDIATE")
            current = self.db.execute("PRAGMA user_version").fetchone()[0]
            if current > SCHEMA_VERSION:
                raise DevosError("newer_schema", "Vault schema changed during migration; reopen with a compatible version.")
            # Another process may already have upgraded; the loop is then empty.
            for step in range(current + 1, SCHEMA_VERSION + 1):
                # Statements run one by one: executescript would commit the open transaction.
                for statement in _statements(_migration(MIGRATIONS[step])):
                    self.db.execute(statement)
                if step in (2, 5, 8):
                    # New relations are added and existing policies pick up new entity types.
                    self.db.executemany("INSERT INTO relation_types VALUES (?,?) ON CONFLICT(relation_key) "
                                        "DO UPDATE SET policy=excluded.policy",
                        [(key, canonical([sorted(left), sorted(right)])) for key, (left, right) in RELATIONS.items()])
            self.db.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def close(self) -> None:
        self.db.close()

    @contextmanager
    def transaction(self) -> Iterator[SQLiteStore]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield self
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def execute(self, sql: str, args: tuple[Any, ...] = ()) -> sqlite3.Cursor:
        return self.db.execute(sql, args)

    def one(self, sql: str, args: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = self.execute(sql, args).fetchone()
        return dict(row) if row is not None else None

    def all(self, sql: str, args: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.execute(sql, args).fetchall()]

    def put_snapshot(
        self, adapter: str, resource: str, url: str, body: bytes, status: int,
        headers: dict[str, str], cache_scope: str, *, observed_at: str | None = None,
    ) -> str:
        now = utcnow()
        artifact_hash = hashlib.sha256(body).hexdigest()
        with self.transaction():
            self.execute("INSERT OR IGNORE INTO sources VALUES (?,?,?,?,?)",
                         (uid(), adapter, resource, url, now))
            source = self.one("SELECT id FROM sources WHERE adapter_key=? AND resource_key=?", (adapter, resource))
            assert source
            self.execute("INSERT OR IGNORE INTO artifacts VALUES (?,?,?)", (artifact_hash, body, len(body)))
            snapshot_id = uid()
            self.execute("INSERT INTO snapshots VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                snapshot_id, source["id"], artifact_hash, observed_at or now, now, status,
                headers.get("content-type", "application/json"), headers.get("etag"),
                headers.get("last-modified"), cache_scope, "available",
            ))
        return snapshot_id

    def latest_snapshot(self, adapter: str, resource: str, cache_scope: str) -> dict[str, Any] | None:
        return self.one(
            "SELECT s.*, a.body FROM snapshots s JOIN sources r ON r.id=s.source_id "
            "JOIN artifacts a ON a.sha256=s.artifact_hash "
            "WHERE r.adapter_key=? AND r.resource_key=? AND s.cache_scope=? "
            "AND s.availability='available' ORDER BY s.observed_at DESC,s.retrieved_at DESC,s.id LIMIT 1",
            (adapter, resource, cache_scope),
        )

    def snapshot(self, snapshot_id: str) -> dict[str, Any]:
        row = self.one(
            "SELECT s.*,a.body,r.adapter_key,r.resource_key,r.source_url FROM snapshots s "
            "JOIN sources r ON r.id=s.source_id LEFT JOIN artifacts a ON a.sha256=s.artifact_hash WHERE s.id=?",
            (snapshot_id,),
        )
        if not row or row["body"] is None or row["availability"] != "available":
            raise DevosError("replay_unavailable", "The requested raw snapshot is unavailable.")
        return row

    def create_job(self, inputs: list[str], *, mode: str, config: dict[str, Any]) -> str:
        with self.transaction():
            return self.insert_job(inputs, mode=mode, config=config)

    def insert_job(self, inputs: list[str], *, mode: str, config: dict[str, Any]) -> str:
        """Write a pending job and its targets. Callers own the transaction."""
        job_id, now = uid(), utcnow()
        self.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?)", (job_id, mode, canonical(config), "pending", now, now))
        for value in dict.fromkeys(inputs):
            self.execute("INSERT INTO job_targets(id,job_id,input,state) VALUES (?,?,?,'pending')",
                         (uid(), job_id, value))
        self.event(job_id, None, "pending")
        return job_id

    def event(self, job_id: str, target_id: str | None, status: str, **payload: Any) -> None:
        self.execute(
            "INSERT INTO job_events SELECT ?,COALESCE(MAX(sequence),0)+1,?,?,?,? "
            "FROM job_events WHERE job_id=?",
            (job_id, target_id, utcnow(), status, canonical(payload), job_id),
        )

    def claim_target(self, target_id: str, *, producer: str, version: str, config: str,
                     ttl: float = 300, max_attempts: int = 3) -> dict[str, Any] | None:
        with self.transaction():
            target = self.one("SELECT * FROM job_targets WHERE id=?", (target_id,))
            if not target:
                raise DevosError("not_found", "Job target not found.")
            if target["state"] in {"committed", "failed", "canceled"}:
                return None
            now = self.clock()
            if target["state"] == "running" and target["lease_expires"] > now:
                return None
            if target["next_attempt_at"] and target["next_attempt_at"] > now:
                return None
            if target["state"] == "running":
                self.execute("UPDATE attempts SET state='interrupted',ended_at=? "
                             "WHERE job_target_id=? AND state='running'", (utcnow(), target_id))
            if target["attempt_count"] >= max_attempts:
                self.execute("UPDATE job_targets SET state='failed',lease_token=NULL,lease_expires=NULL "
                             "WHERE id=?", (target_id,))
                self.event(target["job_id"], target_id, "failed", code="attempts_exhausted")
                return None
            token, attempt_id = uid(), uid()
            number = target["attempt_count"] + 1
            self.execute(
                "UPDATE job_targets SET state='running',attempt_count=?,lease_token=?,lease_expires=?,"
                "next_attempt_at=NULL,error_json=NULL WHERE id=?", (number, token, now + ttl, target_id),
            )
            self.execute("INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,?,?)", (
                attempt_id, target_id, number, token, producer, version, config,
                utcnow(), None, "running", None,
            ))
            self.execute("UPDATE jobs SET state='running',updated_at=? WHERE id=?", (utcnow(), target["job_id"]))
            self.event(target["job_id"], target_id, "running", attempt=number)
            return {**target, "lease_token": token, "attempt_id": attempt_id, "attempt_count": number}

    def check_lease(self, target_id: str, token: str) -> dict[str, Any]:
        row = self.one("SELECT * FROM job_targets WHERE id=? AND lease_token=? AND state='running'",
                       (target_id, token))
        if not row or row["lease_expires"] <= self.clock():
            raise DevosError("lease_lost", "The job lease expired or another worker owns it; resume the job.")
        return row

    def finish_target(self, target_id: str, token: str, *, state: str, result: Any = None,
                      error: Any = None, retry_at: float | None = None, coverage: Any = None) -> None:
        target = self.check_lease(target_id, token)
        self.execute(
            "UPDATE job_targets SET state=?,result_json=?,error_json=?,next_attempt_at=?,"
            "lease_token=NULL,lease_expires=NULL WHERE id=?",
            (state, canonical(result) if result is not None else None,
             canonical(error) if error is not None else None, retry_at, target_id),
        )
        self.execute("UPDATE attempts SET state=?,ended_at=?,coverage_json=? "
                     "WHERE job_target_id=? AND lease_token=? AND state='running'",
                     (state, utcnow(), canonical(coverage) if coverage else None, target_id, token))
        self.event(target["job_id"], target_id, state, result=result, error=error, retry_at=retry_at)

    def summarize(self, job_id: str) -> dict[str, Any]:
        with self.transaction():
            job = self.one("SELECT * FROM jobs WHERE id=?", (job_id,))
            if not job:
                raise DevosError("not_found", "Job not found.")
            targets = self.all("SELECT * FROM job_targets WHERE job_id=? ORDER BY rowid", (job_id,))
            states = {t["state"] for t in targets}
            if "running" in states or "pending" in states:
                state = "running" if "running" in states else "pending"
            elif "retry_wait" in states:
                state = "retry_wait"
            elif states == {"committed"}:
                state = "complete"
            elif "committed" in states:
                state = "partial"
            elif states == {"canceled"}:
                state = "canceled"
            else:
                state = "failed"
            if job["state"] != state:
                self.event(job_id, None, state)
            self.execute("UPDATE jobs SET state=?,updated_at=? WHERE id=?", (state, utcnow(), job_id))
        for target in targets:
            for key in ("result_json", "error_json"):
                target[key.removesuffix("_json")] = json.loads(target.pop(key) or "null")
            target.pop("lease_token", None)
        return {"id": job_id, "state": state, "mode": job["mode"], "targets": targets}

    def rebuild_view(self, entity_id: str) -> None:
        claims = self.all(
            "SELECT c.* FROM claims c LEFT JOIN snapshots s ON s.id=c.snapshot_id "
            "WHERE c.entity_id=? AND c.state='active' "
            "ORDER BY (c.origin='manual') DESC,(c.origin='extracted') DESC,COALESCE(s.observed_at,c.last_seen_at) DESC,c.last_seen_at DESC,c.id",
            (entity_id,),
        )
        values: dict[str, Any] = {}
        chosen: dict[str, str] = {}
        for claim in claims:
            if claim["predicate"] not in values:
                values[claim["predicate"]] = json.loads(claim["value_json"])
                chosen[claim["predicate"]] = claim["id"]
        name = str(values.get("name", entity_id))
        description = str(values.get("description") or "")
        self.execute("INSERT OR REPLACE INTO entity_views VALUES (?,?,?,?,?,?,?,1)", (
            entity_id, name, description, values.get("canonical_url"), canonical(values.get("metadata", {})),
            canonical(values), canonical(chosen),
        ))
        self.execute("DELETE FROM entity_search WHERE entity_id=?", (entity_id,))
        self.execute("INSERT INTO entity_search VALUES (?,?,?,?,?)", (
            entity_id, name, description, str(values.get("readme") or ""), str(values.get("body") or ""),
        ))
        self.execute("UPDATE entities SET updated_at=? WHERE id=?", (utcnow(), entity_id))

    def canonical_id(self, entity_id: str) -> str:
        """Follow merge redirects to the surviving entity; unknown IDs are returned unchanged."""
        current, seen = entity_id, set[str]()
        while True:
            row = self.one("SELECT merged_into_id FROM entities WHERE id=?", (current,))
            if not row or not row["merged_into_id"]:
                return current
            if current in seen or len(seen) > 32:
                raise DevosError("invalid_vault", "Entity merge redirects form a cycle.")
            seen.add(current)
            current = row["merged_into_id"]

    def entity(self, entity_id: str, provenance: bool = False) -> dict[str, Any]:
        requested, entity_id = entity_id, self.canonical_id(entity_id)
        row = self.one("SELECT e.*,v.values_json FROM entities e JOIN entity_views v ON v.entity_id=e.id WHERE e.id=?",
                       (entity_id,))
        if not row:
            raise DevosError("not_found", "Entity not found.")
        row["values"] = json.loads(row.pop("values_json"))
        if requested != entity_id:
            row["redirected_from"] = requested
        row["identifiers"] = self.all("SELECT namespace,normalized_value,kind FROM identifiers WHERE entity_id=? "
                                      "ORDER BY namespace,normalized_value", (entity_id,))
        row["relations"] = self.all(
            "SELECT DISTINCT e.* FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
            "WHERE e.subject_id=? OR e.object_id=? ORDER BY e.relation_key,e.id LIMIT 101", (entity_id, entity_id),
        )
        row["relations_truncated"] = len(row["relations"]) > 100
        row["relations"] = row["relations"][:100]
        if provenance:
            row["claims"] = self.all(
                "SELECT c.*,s.observed_at,s.artifact_hash,r.source_url FROM claims c "
                "LEFT JOIN snapshots s ON s.id=c.snapshot_id LEFT JOIN sources r ON r.id=c.source_id "
                "WHERE c.entity_id=? OR c.edge_id IN (SELECT id FROM edges WHERE subject_id=? OR object_id=?) "
                "ORDER BY c.first_seen_at,c.id", (entity_id, entity_id, entity_id),
            )
            for claim in row["claims"]:
                claim["value"] = json.loads(claim.pop("value_json"))
                claim["observations"] = self.all(
                    "SELECT o.*,a.producer_version,a.config_fingerprint FROM claim_observations o "
                    "JOIN attempts a ON a.id=o.attempt_id WHERE claim_id=? ORDER BY o.observed_at,o.attempt_id",
                    (claim["id"],),
                )
        return row

    # Read-side evidence queries for agent access (mcp_server.py). Each returns plain dicts.

    def claims_with_provenance(self, *, entity_id: str | None = None, edge_ids: list[str] | None = None,
                               claim_id: str | None = None, state: str | None = "active") -> list[dict[str, Any]]:
        """Claims joined with their source, snapshot dates, and latest locator."""
        where, args = [], []
        if claim_id is not None:
            where.append("c.id=?")
            args.append(claim_id)
        if entity_id is not None:
            where.append("c.entity_id=?")
            args.append(entity_id)
        if edge_ids is not None:
            if not edge_ids:
                return []
            where.append(f"c.edge_id IN ({','.join('?' for _ in edge_ids)})")
            args.extend(edge_ids)
        if state is not None:
            where.append("c.state=?")
            args.append(state)
        rows = self.all(
            "SELECT c.id,c.entity_id,c.edge_id,c.predicate,c.value_json,c.origin,c.state,c.actor,c.scope,"
            "c.confidence,c.producer_key,c.producer_version,c.first_seen_at,c.last_seen_at,c.snapshot_id,"
            "r.source_url,s.observed_at,s.retrieved_at,"
            "(SELECT o.locator_json FROM claim_observations o WHERE o.claim_id=c.id "
            " ORDER BY o.observed_at DESC,o.attempt_id DESC LIMIT 1) AS locator_json "
            "FROM claims c LEFT JOIN sources r ON r.id=c.source_id LEFT JOIN snapshots s ON s.id=c.snapshot_id "
            f"WHERE {' AND '.join(where) or '1=1'} ORDER BY c.predicate,(c.origin='manual') DESC,"
            "COALESCE(s.observed_at,c.last_seen_at) DESC,c.id LIMIT 1000", tuple(args))
        for row in rows:
            row["value"] = json.loads(row.pop("value_json"))
            row["locator"] = json.loads(row.pop("locator_json") or "null")
        return rows

    def claim_observations(self, claim_id: str, *, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.all(
            "SELECT o.observed_at,o.locator_json,o.snapshot_id,s.retrieved_at,s.status,s.content_type,s.etag,"
            "s.last_modified,s.availability,s.artifact_hash,a.producer_key,a.producer_version "
            "FROM claim_observations o JOIN snapshots s ON s.id=o.snapshot_id JOIN attempts a ON a.id=o.attempt_id "
            "WHERE o.claim_id=? ORDER BY o.observed_at DESC,o.attempt_id DESC LIMIT ?", (claim_id, limit))
        for row in rows:
            row["locator"] = json.loads(row.pop("locator_json"))
        return rows

    def entity_view_claims(self, entity_id: str) -> dict[str, str]:
        """Which claim the entity view chose for each predicate."""
        row = self.one("SELECT claim_ids_json FROM entity_views WHERE entity_id=?", (entity_id,))
        return json.loads(row["claim_ids_json"]) if row else {}

    def active_edges(self, entity_id: str, *, relation: str | None = None, direction: str = "both",
                     limit: int = 100) -> list[dict[str, Any]]:
        """Edges with at least one active claim, with the other end's name and type."""
        sides = {"out": "e.subject_id=?", "in": "e.object_id=?", "both": "(e.subject_id=? OR e.object_id=?)"}
        args: tuple[Any, ...] = (entity_id, entity_id) if direction == "both" else (entity_id,)
        rows = self.all(
            "SELECT DISTINCT e.id,e.subject_id,e.relation_key,e.object_id,e.qualifiers_json,"
            "CASE WHEN e.subject_id=? THEN 'out' ELSE 'in' END AS direction,"
            "o.id AS other_id,o.type_key AS other_type,v.name AS other_name,v.canonical_url AS other_url "
            "FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
            "JOIN entities o ON o.id=CASE WHEN e.subject_id=? THEN e.object_id ELSE e.subject_id END "
            "JOIN entity_views v ON v.entity_id=o.id "
            f"WHERE {sides[direction]} AND (? IS NULL OR e.relation_key=?) ORDER BY e.relation_key,v.name,e.id LIMIT ?",
            (entity_id, entity_id, *args, relation, relation, limit))
        for row in rows:
            row["qualifiers"] = json.loads(row.pop("qualifiers_json"))
        return rows

    def merged_ids(self, entity_id: str) -> list[str]:
        """The entity plus every entity redirected into it, directly or through a chain."""
        rows = self.all("WITH RECURSIVE m(id) AS (SELECT ? UNION SELECT e.id FROM entities e JOIN m "
                        "ON e.merged_into_id=m.id) SELECT id FROM m LIMIT 100", (entity_id,))
        return [row["id"] for row in rows]

    def latest_ingest_results(self, entity_ids: list[str]) -> list[dict[str, Any]]:
        """Result of the newest committed job target per input that produced these entities."""
        if not entity_ids:
            return []
        marks = ",".join("?" for _ in entity_ids)
        rows = self.all(
            "SELECT t.input,t.result_json,j.updated_at FROM job_targets t JOIN jobs j ON j.id=t.job_id "
            f"WHERE t.state='committed' AND json_extract(t.result_json,'$.entity_id') IN ({marks}) "
            "ORDER BY j.updated_at DESC,t.rowid DESC LIMIT 50", tuple(entity_ids))
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            if row["input"] not in latest:
                latest[row["input"]] = {"input": row["input"], "at": row["updated_at"],
                                        **json.loads(row["result_json"] or "{}")}
        return list(latest.values())

    # Change inbox (changes.py, watches.py).

    def scope_claims(self, source_id: str, producer: str, scope: str, entity_id: str) -> list[dict[str, Any]]:
        """Active extracted claims one source scope holds about an entity and its outgoing links."""
        rows = self.all(
            "SELECT c.id,c.entity_id,c.edge_id,c.predicate,c.value_json,e.relation_key,e.object_id,e.qualifiers_json "
            "FROM claims c LEFT JOIN edges e ON e.id=c.edge_id WHERE c.source_id=? AND c.producer_key=? AND c.scope=? "
            "AND c.state='active' AND c.origin='extracted' AND (c.entity_id=? OR e.subject_id=?) ORDER BY c.id",
            (source_id, producer, scope, entity_id, entity_id))
        for row in rows:
            row["value"] = json.loads(row.pop("value_json"))
            row["qualifiers"] = json.loads(row.pop("qualifiers_json") or "null")
        return rows

    def record_change(self, event: dict[str, Any]) -> str:
        """Insert one change event. Callers own the transaction."""
        change_id = uid()
        self.execute("INSERT INTO change_events (id,entity_id,edge_id,predicate,kind,old_claim_id,new_claim_id,source_id,"
                     "attempt_id,detected_at,significance,state,detail_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,'unread',?)",
                     (change_id, event["entity_id"], event.get("edge_id"), event["predicate"], event["kind"],
                      event.get("old_claim_id"), event.get("new_claim_id"), event["source_id"], event["attempt_id"],
                      utcnow(), event["significance"], canonical(event.get("detail", {}))))
        return change_id

    def due_watches(self, now: float, *, limit: int = 100) -> list[dict[str, Any]]:
        """Enabled watches that are due and not already waiting on an unfinished refresh job."""
        return self.all(
            "SELECT w.* FROM watches w JOIN entities e ON e.id=w.entity_id WHERE w.enabled=1 AND w.next_due_at<=? "
            "AND e.merged_into_id IS NULL AND (w.last_job_id IS NULL OR w.last_job_id NOT IN "
            "(SELECT id FROM jobs WHERE state IN ('pending','running','retry_wait'))) "
            "ORDER BY w.next_due_at,w.entity_id LIMIT ?", (now, limit))

    def refresh_sources(self, entity_ids: list[str]) -> list[dict[str, Any]]:
        """Provider resources whose metadata scope produced these entities, newest first."""
        if not entity_ids:
            return []
        marks = ",".join("?" for _ in entity_ids)
        return self.all(
            "SELECT r.adapter_key,r.resource_key,max(c.last_seen_at) AS seen FROM claims c JOIN sources r ON r.id=c.source_id "
            f"WHERE c.entity_id IN ({marks}) AND c.origin='extracted' AND c.scope LIKE '%.metadata' "
            "GROUP BY r.adapter_key,r.resource_key ORDER BY seen DESC,r.resource_key LIMIT 10", tuple(entity_ids))

    # Graph walks and the paper navigator (traversal.py, navigator.py).

    def walk_edges(self, entity_id: str, relations: tuple[str, ...], direction: str, *,
                   limit: int = 201) -> list[dict[str, Any]]:
        """Edges with an active claim that leave (out) or enter (in) an entity, for bounded walks."""
        if direction not in {"in", "out"} or not relations:
            raise ValueError("direction must be in or out, with at least one relation")
        near, far = ("object_id", "subject_id") if direction == "in" else ("subject_id", "object_id")
        marks = ",".join("?" for _ in relations)
        return self.all(
            "SELECT DISTINCT e.id,e.subject_id,e.object_id,e.relation_key FROM edges e "
            "JOIN claims c ON c.edge_id=e.id AND c.state='active' "
            f"WHERE e.{near}=? AND e.relation_key IN ({marks}) ORDER BY e.{far},e.id LIMIT ?",
            (entity_id, *relations, limit))

    def imported_ids(self, entity_ids: list[str]) -> set[str]:
        """Entities with their own manual or extracted claims, as opposed to reference-only stubs."""
        if not entity_ids:
            return set()
        marks = ",".join("?" for _ in entity_ids)
        rows = self.all(f"SELECT DISTINCT entity_id FROM claims WHERE entity_id IN ({marks}) "
                        "AND origin IN ('manual','extracted') AND state='active'", tuple(entity_ids))
        return {row["entity_id"] for row in rows}

    def entity_briefs(self, entity_ids: list[str]) -> dict[str, dict[str, Any]]:
        """Type, name, and URL for each entity."""
        if not entity_ids:
            return {}
        marks = ",".join("?" for _ in entity_ids)
        rows = self.all(f"SELECT e.id,e.type_key,v.name,v.canonical_url FROM entities e JOIN entity_views v "
                        f"ON v.entity_id=e.id WHERE e.id IN ({marks})", tuple(entity_ids))
        return {row["id"]: row for row in rows}

    def identifier_value(self, entity_id: str, namespace: str) -> str | None:
        row = self.one("SELECT normalized_value FROM identifiers WHERE entity_id=? AND namespace=? "
                       "ORDER BY kind='authoritative' DESC,normalized_value LIMIT 1", (entity_id, namespace))
        return row["normalized_value"] if row else None

    def entities_by_identifier(self, namespace: str, values: list[str]) -> dict[str, str]:
        """Map identifier values to the (canonical) entity that holds them."""
        if not values:
            return {}
        marks = ",".join("?" for _ in values)
        rows = self.all(f"SELECT normalized_value,entity_id FROM identifiers WHERE namespace=? "
                        f"AND normalized_value IN ({marks})", (namespace, *values))
        return {row["normalized_value"]: self.canonical_id(row["entity_id"]) for row in rows}

    def backup(self, destination: Path) -> None:
        if destination.resolve() == self.path:
            raise DevosError("invalid_input", "Backup destination must differ from the vault.")
        if destination.exists():
            raise DevosError("already_exists", "Backup destination already exists.")
        with closing(sqlite3.connect(destination)) as backup_db:
            self.db.backup(backup_db)
