"""JSON export (format 2) and restore of a whole vault into an empty one (P0b)."""

from __future__ import annotations

import base64
import binascii
import hashlib
from typing import Any, Iterable

from devos.core import DevosError, canonical, uid, utcnow
from devos.ports import Storage
from devos.storage.sqlite import SCHEMA_VERSION

FORMAT = "devos-vault"
FORMAT_VERSION = 2
READABLE_VERSIONS = (1, 2)

# Evidence and user tables, in foreign-key order. Jobs and attempts are handled separately.
TABLES = ("entity_types", "relation_types", "entities", "identifiers", "edges", "claims", "claim_observations",
          "sources", "snapshots", "review_items", "merge_events", "scope_heads", "watches", "change_events",
          "decision_evidence", "decision_state", "decision_flags", "report_exports", "bundle_exports", "bundle_imports",
          "project_state", "project_members", "project_events")
REQUIRED = ("entities", "identifiers", "edges", "claims", "claim_observations", "sources", "snapshots", "extractions")
EXTRACTION_COLUMNS = ("id", "producer_key", "producer_version", "config_fingerprint", "started_at", "ended_at",
                      "state", "coverage_json")
# Attempts that any exported row points at: provenance, not operational jobs.
ATTEMPT_REFERENCES = ("SELECT attempt_id FROM claim_observations UNION SELECT attempt_id FROM claims "
                      "WHERE attempt_id IS NOT NULL UNION SELECT attempt_id FROM scope_heads "
                      "UNION SELECT attempt_id FROM change_events")
TERMINAL_TARGET = {"committed", "failed", "canceled"}
TERMINAL_JOB = {"complete", "partial", "failed", "canceled"}


def export_vault(store: Storage, *, include_raw: bool = False) -> dict[str, Any]:
    """A versioned, self-describing copy of the vault. Raw bodies are opt-in."""
    # A consistent read snapshot; no write lock or half-exported target commits.
    store.execute("BEGIN")
    try:
        data: dict[str, Any] = {table: store.all(f"SELECT * FROM {table} ORDER BY rowid") for table in TABLES}
        attempts = store.all(
            f"SELECT a.id,a.job_target_id,a.number,{','.join('a.' + c for c in EXTRACTION_COLUMNS[1:])} "
            f"FROM attempts a WHERE a.id IN ({ATTEMPT_REFERENCES}) ORDER BY a.rowid")
        data["extractions"] = attempts
        target_ids = sorted({a["job_target_id"] for a in attempts})
        data["job_targets"] = _rows_in(store, "SELECT id,job_id,input,state,attempt_count,result_json,error_json "
                                       "FROM job_targets WHERE id IN ({}) ORDER BY rowid", target_ids)
        job_ids = sorted({t["job_id"] for t in data["job_targets"]} | {b["job_id"] for b in data["bundle_imports"]})
        data["jobs"] = _rows_in(store, "SELECT * FROM jobs WHERE id IN ({}) ORDER BY rowid", job_ids)
        data["attempt_snapshots"] = _rows_in(store, "SELECT * FROM attempt_snapshots WHERE attempt_id IN ({}) "
                                             "ORDER BY rowid", [a["id"] for a in attempts])
        for watch in data["watches"]:
            if watch["last_job_id"] not in job_ids:
                watch["last_job_id"] = None
        if include_raw:
            data["artifacts"] = [
                {"sha256": row["sha256"], "byte_length": row["byte_length"],
                 "body_base64": base64.b64encode(row["body"]).decode("ascii")}
                for row in store.all("SELECT * FROM artifacts ORDER BY sha256")
            ]
    finally:
        store.execute("ROLLBACK")
    schema = store.one("PRAGMA user_version")["user_version"]
    return {"format": FORMAT, "format_version": FORMAT_VERSION, "schema_version": schema,
            "projection_version": 1, "exported_at": utcnow(), "raw_included": include_raw, "data": data}


def _rows_in(store: Storage, sql: str, ids: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for start in range(0, len(ids), 500):
        chunk = ids[start:start + 500]
        rows.extend(store.all(sql.format(",".join("?" * len(chunk))), tuple(chunk)))
    return rows


def validate_document(document: Any) -> dict[str, Any]:
    """Check the envelope of an export before anything is written."""
    if not isinstance(document, dict) or document.get("format") != FORMAT:
        raise DevosError("invalid_input", "This file is not a Devos vault export.")
    if document.get("format_version") not in READABLE_VERSIONS:
        raise DevosError("newer_format", "This export uses a format this Devos version cannot read.")
    schema = document.get("schema_version")
    if not isinstance(schema, int) or schema < 1:
        raise DevosError("invalid_input", "The export has no valid schema version.")
    if schema > SCHEMA_VERSION:
        raise DevosError("newer_schema", "The export was made by a newer Devos; upgrade Devos to import it.")
    data = document.get("data")
    if not isinstance(data, dict):
        raise DevosError("invalid_input", "The export has no data section.")
    missing = [table for table in REQUIRED if not isinstance(data.get(table), list)]
    if missing:
        raise DevosError("invalid_input", f"The export is missing required tables: {', '.join(missing)}.")
    for key, rows in data.items():
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise DevosError("invalid_input", f"The export table {key} is not a list of rows.")
    return data


def decode_artifacts(rows: Iterable[dict[str, Any]]) -> dict[str, bytes]:
    """Raw snapshot bodies, each checked against its SHA-256 and byte length."""
    bodies: dict[str, bytes] = {}
    for row in rows:
        try:
            body = base64.b64decode(str(row["body_base64"]), validate=True)
        except (KeyError, binascii.Error) as exc:
            raise DevosError("invalid_input", "A raw snapshot in the export is not valid base64.") from exc
        digest = hashlib.sha256(body).hexdigest()
        if digest != row.get("sha256") or len(body) != row.get("byte_length"):
            raise DevosError("checksum_mismatch", "A raw snapshot does not match its SHA-256; the export was changed.")
        bodies[digest] = body
    return bodies


class Restorer:
    """Write rows from an export into the open transaction of a store, by column name."""

    def __init__(self, store: Storage):
        self.store = store
        self._columns: dict[str, list[str]] = {}

    def columns(self, table: str) -> list[str]:
        if table not in self._columns:
            self._columns[table] = [row["name"] for row in self.store.all(f"PRAGMA table_info({table})")]
        return self._columns[table]

    def insert(self, table: str, row: dict[str, Any], *, ignore: bool = False) -> None:
        known = self.columns(table)
        unknown = sorted(set(row) - set(known))
        if unknown:
            raise DevosError("invalid_input", f"The export has columns this Devos version does not know "
                                              f"({table}: {', '.join(unknown)}).")
        names = [name for name in known if name in row]
        verb = "INSERT OR IGNORE" if ignore else "INSERT"
        self.store.execute(f"{verb} INTO {table} ({','.join(names)}) VALUES ({','.join('?' * len(names))})",
                           tuple(row[name] for name in names))


def restore_vault(store: Storage, document: Any, *, origin: str = "") -> dict[str, Any]:
    """Restore an export into an empty vault, keeping every ID. Format 1 and 2 are accepted."""
    data = validate_document(document)
    artifacts = decode_artifacts(data.get("artifacts", []))
    if store.one("SELECT 1 FROM entities LIMIT 1") or store.one("SELECT 1 FROM jobs LIMIT 1"):
        raise DevosError("vault_not_empty", "Import restores into an empty vault only. Choose a new path with "
                                            "--vault NEW_PATH before the command.")
    version = document["format_version"]
    writer = Restorer(store)
    counts: dict[str, int] = {}
    pruned = 0
    with store.transaction():
        # Rows may point forward (merge redirects, decisions); check every key once, before commit.
        store.execute("PRAGMA defer_foreign_keys=ON")
        for row in data.get("entity_types", []):
            writer.insert("entity_types", row, ignore=True)
        for row in data.get("relation_types", []):
            writer.insert("relation_types", row, ignore=True)
        for table in ("entities", "identifiers", "sources"):
            for row in data[table]:
                writer.insert(table, row)
        for digest, body in artifacts.items():
            store.execute("INSERT INTO artifacts VALUES (?,?,?)", (digest, body, len(body)))
        for row in data["snapshots"]:
            snapshot = {k: v for k, v in row.items() if k != "raw_included"}
            snapshot.setdefault("cache_scope", "imported")
            if snapshot.get("artifact_hash") not in artifacts:
                pruned += snapshot.get("artifact_hash") is not None
                snapshot["artifact_hash"], snapshot["availability"] = None, "pruned"
            writer.insert("snapshots", snapshot)
        if version >= 2 and "jobs" in data:
            _restore_jobs(writer, data)
        else:
            _synthetic_job(store, writer, data["extractions"], document, origin)
        for table in ("edges", "claims", "claim_observations", "scope_heads", "review_items", "merge_events",
                      "watches", "change_events", "decision_evidence", "decision_state", "decision_flags",
                      "report_exports", "bundle_exports", "bundle_imports", "project_state", "project_members",
                      "project_events"):
            for row in data.get(table, []):
                writer.insert(table, row)
            counts[table] = len(data.get(table, []))
        counts["entities"] = len(data["entities"])
        counts["artifacts"] = len(artifacts)
        rebuild_views(store, [row["id"] for row in data["entities"]],
                      updated={row["id"]: row["updated_at"] for row in data["entities"]})
        check_integrity(store)
    return {"format_version": version, "schema_version": document["schema_version"],
            "exported_at": document.get("exported_at"), "counts": counts, "pruned_snapshots": pruned,
            "raw_included": bool(artifacts)}


def _restore_jobs(writer: Restorer, data: dict[str, Any]) -> None:
    for job in data["jobs"]:
        state = job.get("state") if job.get("state") in TERMINAL_JOB else "canceled"
        writer.insert("jobs", {**job, "state": state})
    for target in data.get("job_targets", []):
        state = target.get("state") if target.get("state") in TERMINAL_TARGET else "canceled"
        writer.insert("job_targets", {**target, "state": state})
    for attempt in data["extractions"]:
        state = "interrupted" if attempt.get("state") == "running" else attempt.get("state")
        writer.insert("attempts", {**attempt, "state": state, "lease_token": "imported"})
    for row in data.get("attempt_snapshots", []):
        writer.insert("attempt_snapshots", row)


def _synthetic_job(store: Storage, writer: Restorer, extractions: list[dict[str, Any]],
                   document: dict[str, Any], origin: str) -> None:
    """Format 1 has no jobs: hang every attempt off one replay job, one target per attempt."""
    job_id, now = uid(), utcnow()
    config = {"imported_from": origin or "export", "exported_at": document.get("exported_at"),
              "format_version": document["format_version"]}
    store.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?)", (job_id, "replay", canonical(config), "complete", now, now))
    for attempt in extractions:
        target_id = uid()
        store.execute("INSERT INTO job_targets(id,job_id,input,state,attempt_count) VALUES (?,?,?,?,1)",
                      (target_id, job_id, f"imported:{attempt.get('id')}", "committed"))
        state = "interrupted" if attempt.get("state") == "running" else attempt.get("state")
        writer.insert("attempts", {**attempt, "state": state, "job_target_id": target_id, "number": 1,
                                   "lease_token": "imported"})


def rebuild_views(store: Storage, entity_ids: list[str], *, updated: dict[str, str] | None = None) -> None:
    """Rebuild projections and search; keep each entity's own updated_at when it is known."""
    for entity_id in entity_ids:
        store.rebuild_view(entity_id)
        row = store.one("SELECT merged_into_id FROM entities WHERE id=?", (entity_id,))
        if row and row["merged_into_id"]:
            store.execute("DELETE FROM entity_search WHERE entity_id=?", (entity_id,))
        if updated and entity_id in updated:
            store.execute("UPDATE entities SET updated_at=? WHERE id=?", (updated[entity_id], entity_id))


def check_integrity(store: Storage) -> None:
    broken = store.all("PRAGMA foreign_key_check")
    if broken:
        tables = sorted({row["table"] for row in broken})
        raise DevosError("invalid_input", f"The export has rows that point at missing records ({', '.join(tables)}); "
                                          "nothing was imported.")
    result = store.one("PRAGMA integrity_check")
    if not result or next(iter(result.values())) != "ok":
        raise DevosError("storage_unavailable", "SQLite integrity check failed; nothing was imported.")
