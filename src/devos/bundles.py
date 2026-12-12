"""Importable bundles: a report's items, evidence, notes, and decisions in one zip (F2, second half).

A bundle is a zip with four files:

- ``manifest.json``: ``format: devos-bundle``, the report, every item with identifiers, role,
  pinned revision and fetch hint, the missing versions, the environment, and the SHA-256 and size
  of each other file.
- ``vault.json``: a ``devos-vault`` format 2 export restricted to the report, its members, the
  options and evidence of its decisions, and the packages its repositories depend on.
- ``report.md`` and ``report.json``: the pinned report, readable without Devos.

Import into a vault that already has some of the items matches them by identifier and keeps the
receiving vault's facts current: a bundle fact that would replace an active fact is stored as
history instead (Abhinav's choice, 2026-12-12). Identifiers that point at two different items open
an identity review. Bundle snapshots get their own cache scope, so they never answer a later fetch.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import zipfile
from pathlib import Path
from typing import Any

from devos import __version__
from devos.core import DevosError, canonical, digest, uid, utcnow
from devos.ports import Storage
from devos.reports import ReportService
from devos.transfer import (EXTRACTION_COLUMNS, FORMAT, FORMAT_VERSION, Restorer, check_integrity,
                            decode_artifacts, rebuild_views, validate_document)

BUNDLE_FORMAT = "devos-bundle"
BUNDLE_VERSION = 1
FILES = ("vault.json", "report.md", "report.json")
MAX_FILE = 256 * 1024 * 1024
MAX_MANIFEST = 16 * 1024 * 1024
CONTEXT_RELATIONS = ("decided_for", "decided_against")


class _DryRun(Exception):
    pass


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _marks(values: Any) -> str:
    return ",".join("?" for _ in values)


class BundleService:
    def __init__(self, store: Storage):
        self.store = store
        self.reports = ReportService(store)

    # Creating

    def check(self, report_id: str) -> dict[str, Any]:
        """What a bundle of this report would hold, and the versions it would be missing."""
        report = self.reports.check(report_id)
        entity_ids, edge_ids = self._selection(report["id"])
        claims = self.store.one(
            f"SELECT count(*) AS n FROM claims WHERE entity_id IN ({_marks(entity_ids)}) "
            f"OR edge_id IN ({_marks(edge_ids) or 'NULL'})", (*entity_ids, *edge_ids))
        return {**report, "bundle": {"entities": len(entity_ids), "links": len(edge_ids),
                                     "claims": claims["n"] if claims else 0}}

    def create(self, report_id: str, *, include_raw: bool = False) -> dict[str, Any]:
        """Build the zip in memory and record it. Returns the bytes and the manifest."""
        document = self.reports.document(report_id)
        report_id = document["report"]["id"]
        markdown = ReportService.markdown(document).encode("utf-8")
        report_json = (json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        vault = self.subset(report_id, include_raw=include_raw)
        vault_json = (json.dumps(vault, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        contents = {"vault.json": vault_json, "report.md": markdown, "report.json": report_json}
        bundle_id, created = uid(), utcnow()
        manifest = {
            "format": BUNDLE_FORMAT, "format_version": BUNDLE_VERSION, "bundle_id": bundle_id,
            "created_at": created, "devos_version": __version__, "schema_version": vault["schema_version"],
            "raw_included": include_raw, "report": document["report"], "counts": document["counts"],
            "items": [{key: item[key] for key in ("id", "type", "role", "name", "url", "identifiers", "status",
                                                    "revision", "latest_observed", "fetch", "pinned_at")}
                      for item in document["items"]],
            "missing": document["missing"], "environment": document["environment"],
            "files": {name: {"sha256": _sha(data), "bytes": len(data)} for name, data in contents.items()},
        }
        manifest_bytes = (json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode("utf-8")
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            for name, data in (("manifest.json", manifest_bytes), *contents.items()):
                info = zipfile.ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(info, data)
        record = {"id": bundle_id, "collection_id": report_id, "created_at": created,
                  "manifest_sha256": _sha(manifest_bytes), "item_count": len(document["items"]),
                  "missing_count": len(document["missing"]), "raw_included": int(include_raw)}
        with self.store.transaction():
            self.store.execute("INSERT INTO bundle_exports VALUES (?,?,?,?,?,?,?)", tuple(record.values()))
        record["raw_included"] = include_raw
        return {"bundle": record, "manifest": manifest, "data": buffer.getvalue(),
                "filename": f"devos-bundle-{bundle_id[:8]}.zip"}

    def _selection(self, report_id: str) -> tuple[list[str], list[str]]:
        """Entities and links a bundle carries: the report, members, decision context, dependencies."""
        members = list(self.reports._members(report_id))
        chosen: dict[str, None] = dict.fromkeys([report_id, *members])
        types = {row["id"]: row["type_key"] for row in self.store.all(
            f"SELECT id,type_key FROM entities WHERE id IN ({_marks(members)})", tuple(members))} if members else {}
        for member in members:
            relations: tuple[str, ...] = ()
            if types.get(member) == "decision":
                relations = CONTEXT_RELATIONS
            elif types.get(member) == "repository":
                relations = ("depends_on",)
            if relations:
                for row in self.store.active_edges(member, direction="out", limit=300):
                    if row["relation_key"] in relations:
                        chosen.setdefault(self.store.canonical_id(row["object_id"]), None)
            if types.get(member) == "decision":
                # Evidence can sit on an item that is not a member; carry it so the decision still reads.
                for row in self.store.all(
                        "SELECT c.entity_id,e.subject_id,e.object_id FROM decision_evidence d JOIN claims c "
                        "ON c.id=d.claim_id LEFT JOIN edges e ON e.id=c.edge_id WHERE d.decision_id=?", (member,)):
                    for value in (row["entity_id"], row["subject_id"], row["object_id"]):
                        if value:
                            chosen.setdefault(self.store.canonical_id(value), None)
        entity_ids = list(chosen)
        edges = self.store.all(
            f"SELECT id,subject_id,object_id FROM edges WHERE subject_id IN ({_marks(entity_ids)}) "
            f"AND object_id IN ({_marks(entity_ids)}) ORDER BY rowid", (*entity_ids, *entity_ids))
        return entity_ids, [row["id"] for row in edges]

    def subset(self, report_id: str, *, include_raw: bool = False) -> dict[str, Any]:
        """A format 2 vault export holding only what the bundle carries."""
        entity_ids, edge_ids = self._selection(report_id)
        rows = self._rows
        entities = rows("SELECT * FROM entities WHERE id IN ({}) ORDER BY rowid", entity_ids)
        for entity in entities:
            entity["merged_into_id"] = None
        edges = rows("SELECT * FROM edges WHERE id IN ({}) ORDER BY rowid", edge_ids)
        claims = rows("SELECT * FROM claims WHERE entity_id IN ({}) ORDER BY rowid", entity_ids) + \
            rows("SELECT * FROM claims WHERE edge_id IN ({}) ORDER BY rowid", edge_ids)
        claim_ids = [claim["id"] for claim in claims]
        observations = rows("SELECT * FROM claim_observations WHERE claim_id IN ({}) ORDER BY rowid", claim_ids)
        attempt_ids = sorted({c["attempt_id"] for c in claims if c["attempt_id"]} |
                             {o["attempt_id"] for o in observations})
        snapshot_ids = sorted({c["snapshot_id"] for c in claims if c["snapshot_id"]} |
                              {o["snapshot_id"] for o in observations})
        snapshots = rows("SELECT * FROM snapshots WHERE id IN ({}) ORDER BY rowid", snapshot_ids)
        source_ids = sorted({c["source_id"] for c in claims if c["source_id"]} | {s["source_id"] for s in snapshots})
        decisions = [e["id"] for e in entities if e["type_key"] == "decision"]
        included = set(claim_ids)
        evidence = [row for row in rows("SELECT * FROM decision_evidence WHERE decision_id IN ({}) ORDER BY rowid",
                                        decisions) if row["claim_id"] in included]
        for row in evidence:
            if row["replaced_claim_id"] not in included:
                row["replaced_claim_id"] = None
        states = rows("SELECT * FROM decision_state WHERE decision_id IN ({}) ORDER BY rowid", decisions)
        for row in states:
            row["flagged_by_change_id"] = None  # The receiver's inbox has its own changes.
        used_types = sorted({e["type_key"] for e in entities})
        used_relations = sorted({e["relation_key"] for e in edges})
        data: dict[str, Any] = {
            "entity_types": rows("SELECT * FROM entity_types WHERE type_key IN ({})", used_types),
            "relation_types": rows("SELECT * FROM relation_types WHERE relation_key IN ({})", used_relations),
            "entities": entities,
            "identifiers": rows("SELECT * FROM identifiers WHERE entity_id IN ({}) ORDER BY rowid", entity_ids),
            "edges": edges, "claims": claims, "claim_observations": observations,
            "sources": rows("SELECT * FROM sources WHERE id IN ({}) ORDER BY rowid", source_ids),
            "snapshots": snapshots,
            "extractions": rows(f"SELECT {','.join(EXTRACTION_COLUMNS)} FROM attempts WHERE id IN ({{}}) "
                                "ORDER BY rowid", attempt_ids),
            "decision_evidence": evidence, "decision_state": states,
        }
        if include_raw:
            hashes = sorted({s["artifact_hash"] for s in snapshots if s["artifact_hash"]})
            data["artifacts"] = [
                {"sha256": row["sha256"], "byte_length": row["byte_length"],
                 "body_base64": base64.b64encode(row["body"]).decode("ascii")}
                for row in rows("SELECT * FROM artifacts WHERE sha256 IN ({}) ORDER BY sha256", hashes)]
        schema = self.store.one("PRAGMA user_version")["user_version"]
        return {"format": FORMAT, "format_version": FORMAT_VERSION, "schema_version": schema,
                "projection_version": 1, "exported_at": utcnow(), "raw_included": include_raw,
                "subset": {"kind": "bundle", "report_id": report_id}, "data": data}

    def _rows(self, sql: str, ids: list[str]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for start in range(0, len(ids), 500):
            chunk = ids[start:start + 500]
            result.extend(self.store.all(sql.format(_marks(chunk)), tuple(chunk)))
        return result

    # Reading

    @staticmethod
    def read(data: bytes) -> dict[str, Any]:
        """Open and verify a bundle: only the expected files, each matching its SHA-256 in the manifest."""
        try:
            archive = zipfile.ZipFile(io.BytesIO(data))
        except zipfile.BadZipFile as exc:
            raise DevosError("invalid_input", "This file is not a Devos bundle (not a zip file).") from exc
        with archive:
            infos = {info.filename: info for info in archive.infolist()}
            expected = {"manifest.json", *FILES}
            if set(infos) != expected:
                extra = sorted(set(infos) - expected)
                missing = sorted(expected - set(infos))
                detail = (f"unexpected {', '.join(extra)}" if extra else "") + \
                         ("; " if extra and missing else "") + (f"missing {', '.join(missing)}" if missing else "")
                raise DevosError("invalid_input", f"This file is not a Devos bundle ({detail}).")
            if infos["manifest.json"].file_size > MAX_MANIFEST or any(
                    infos[name].file_size > MAX_FILE for name in FILES):
                raise DevosError("invalid_input", "A file in the bundle is too large to import.")
            manifest_bytes = archive.read("manifest.json")
            try:
                manifest = json.loads(manifest_bytes)
            except ValueError as exc:
                raise DevosError("invalid_input", "The bundle manifest is not valid JSON.") from exc
            if not isinstance(manifest, dict) or manifest.get("format") != BUNDLE_FORMAT:
                raise DevosError("invalid_input", "This file is not a Devos bundle.")
            if manifest.get("format_version") != BUNDLE_VERSION:
                raise DevosError("newer_format", "This bundle uses a format this Devos version cannot read.")
            files = manifest.get("files")
            if not isinstance(files, dict) or set(files) != set(FILES):
                raise DevosError("invalid_input", "The bundle manifest does not list its files.")
            contents: dict[str, bytes] = {}
            for name in FILES:
                body = archive.read(name)
                entry = files[name]
                if not isinstance(entry, dict) or entry.get("sha256") != _sha(body) or entry.get("bytes") != len(body):
                    raise DevosError("checksum_mismatch", f"{name} does not match its SHA-256 in the manifest; "
                                                          "the bundle was changed after it was made.")
                contents[name] = body
        try:
            vault = json.loads(contents["vault.json"])
        except ValueError as exc:
            raise DevosError("invalid_input", "vault.json in the bundle is not valid JSON.") from exc
        validate_document(vault)
        report = manifest.get("report")
        if not isinstance(report, dict) or not isinstance(report.get("id"), str):
            raise DevosError("invalid_input", "The bundle manifest names no report.")
        if not any(e.get("id") == report["id"] and e.get("type_key") == "collection" for e in vault["data"]["entities"]):
            raise DevosError("invalid_input", "The bundle does not contain the report it names.")
        return {"manifest": manifest, "manifest_sha256": _sha(manifest_bytes), "vault": vault,
                "markdown": contents["report.md"].decode("utf-8", "replace")}

    def verify(self, data: bytes) -> dict[str, Any]:
        bundle = self.read(data)
        manifest = bundle["manifest"]
        return {"bundle_id": manifest.get("bundle_id"), "report": manifest["report"],
                "created_at": manifest.get("created_at"), "devos_version": manifest.get("devos_version"),
                "counts": manifest.get("counts"), "missing": manifest.get("missing", []),
                "raw_included": bool(manifest.get("raw_included")), "manifest_sha256": bundle["manifest_sha256"],
                "entities": len(bundle["vault"]["data"]["entities"]), "verified": True}

    # Importing

    def import_bundle(self, data: bytes, *, dry_run: bool = False, origin: str = "") -> dict[str, Any]:
        bundle = self.read(data)
        summary: dict[str, Any] = {}
        try:
            with self.store.transaction():
                summary = _Importer(self.store, bundle, origin).run()
                if dry_run:
                    raise _DryRun
        except _DryRun:
            summary["dry_run"] = True
            return summary
        summary["dry_run"] = False
        return summary


class _Importer:
    """Merge a bundle's vault subset into a vault that may already hold some of its items."""

    def __init__(self, store: Storage, bundle: dict[str, Any], origin: str):
        self.store, self.bundle, self.origin = store, bundle, origin
        self.manifest, self.data = bundle["manifest"], bundle["vault"]["data"]
        self.bundle_id = str(self.manifest.get("bundle_id") or bundle["manifest_sha256"][:32])
        self.writer = Restorer(store)
        self.entities: dict[str, str] = {}
        self.sources: dict[str, str] = {}
        self.snapshots: dict[str, str] = {}
        self.attempts: dict[str, str] = {}
        self.edges: dict[str, str] = {}
        self.claims: dict[str, str] = {}
        self.inserted_claims: set[str] = set()
        self.counts = {"entities_new": 0, "entities_matched": 0, "claims_added": 0, "claims_as_history": 0,
                       "claims_already_present": 0, "links_added": 0, "reviews_opened": 0, "snapshots_added": 0}
        self.matched: list[dict[str, str]] = []
        self.reviews: list[str] = []

    def run(self) -> dict[str, Any]:
        self.store.execute("PRAGMA defer_foreign_keys=ON")
        for row in self.data.get("entity_types", []):
            self.writer.insert("entity_types", row, ignore=True)
        for row in self.data.get("relation_types", []):
            self.writer.insert("relation_types", row, ignore=True)
        identifiers: dict[str, list[dict[str, Any]]] = {}
        for row in self.data["identifiers"]:
            identifiers.setdefault(row["entity_id"], []).append(row)
        for entity in self.data["entities"]:
            self._entity(entity, identifiers.get(entity["id"], []))
        artifacts = decode_artifacts(self.data.get("artifacts", []))
        for sha, body in artifacts.items():
            self.store.execute("INSERT OR IGNORE INTO artifacts VALUES (?,?,?)", (sha, body, len(body)))
        for source in self.data["sources"]:
            self._source(source)
        for snapshot in self.data["snapshots"]:
            self._snapshot(snapshot, artifacts)
        job_id = self._job()
        for edge in self.data["edges"]:
            self._edge(edge)
        for claim in self.data["claims"]:
            self._claim(claim)
        for row in self.data["claim_observations"]:
            claim_id, attempt_id = self.claims.get(row["claim_id"]), self.attempts.get(row["attempt_id"])
            snapshot_id = self.snapshots.get(row["snapshot_id"])
            if claim_id and attempt_id and snapshot_id:
                self.store.execute("INSERT OR IGNORE INTO claim_observations VALUES (?,?,?,?,?)",
                                   (claim_id, attempt_id, snapshot_id, row["locator_json"], row["observed_at"]))
        for row in self.data.get("decision_evidence", []):
            decision, claim = self.entities.get(row["decision_id"]), self.claims.get(row["claim_id"])
            if decision and claim:
                self.store.execute("INSERT OR IGNORE INTO decision_evidence VALUES (?,?,?,?,?,?)",
                                   (decision, claim, row["role"], row["note"], row["added_at"],
                                    self.claims.get(row["replaced_claim_id"] or "")))
        for row in self.data.get("decision_state", []):
            decision = self.entities.get(row["decision_id"])
            if decision:
                self.store.execute("INSERT OR IGNORE INTO decision_state (decision_id,status,reviewed_at) "
                                   "VALUES (?,?,?)", (decision, row["status"], row["reviewed_at"]))
        touched = sorted(set(self.entities.values()))
        rebuild_views(self.store, touched)
        report_id = self.entities[self.manifest["report"]["id"]]
        summary = {"bundle_id": self.bundle_id, "report_id": report_id, "title": self.manifest["report"].get("title"),
                   "counts": self.counts, "matched": self.matched, "review_ids": self.reviews, "job_id": job_id,
                   "missing": self.manifest.get("missing", [])}
        self.store.execute("INSERT INTO bundle_imports VALUES (?,?,?,?,?,?,?)",
                           (uid(), self.bundle_id, report_id, job_id, utcnow(), self.bundle["manifest_sha256"],
                            canonical({"counts": self.counts, "reviews": self.reviews, "origin": self.origin})))
        check_integrity(self.store)
        return summary

    def _free(self, table: str, key: str, value: str) -> str:
        return value if not self.store.one(f"SELECT 1 FROM {table} WHERE {key}=?", (value,)) else uid()

    def _entity(self, entity: dict[str, Any], identifiers: list[dict[str, Any]]) -> None:
        bundle_id, type_key = entity["id"], entity["type_key"]
        target = None
        existing = self.store.one("SELECT id,type_key FROM entities WHERE id=?", (bundle_id,))
        if existing and existing["type_key"] == type_key:
            target = self.store.canonical_id(bundle_id)
        if target is None:
            strong = {(row["namespace"], row["normalized_value"]) for row in identifiers
                      if row["kind"] == "authoritative"}
            ordered = sorted(identifiers, key=lambda row: row["kind"] != "authoritative")
            for row in ordered:
                match = self.store.one("SELECT i.entity_id,e.type_key FROM identifiers i JOIN entities e ON "
                                       "e.id=i.entity_id WHERE i.namespace=? AND i.normalized_value=?",
                                       (row["namespace"], row["normalized_value"]))
                if not match or match["type_key"] != type_key:
                    continue
                candidate = self.store.canonical_id(match["entity_id"])
                if row["kind"] == "authoritative" or self._compatible(candidate, strong):
                    target = candidate
                    break
        if target is None:
            target = bundle_id if not existing else uid()
            self.store.execute("INSERT INTO entities VALUES (?,?,?,?,NULL)",
                               (target, type_key, entity["created_at"], entity["updated_at"]))
            self.counts["entities_new"] += 1
        else:
            self.counts["entities_matched"] += 1
            self.matched.append({"bundle_entity": bundle_id, "entity": target})
        self.entities[bundle_id] = target
        for row in identifiers:
            owner = self.store.one("SELECT entity_id FROM identifiers WHERE namespace=? AND normalized_value=?",
                                   (row["namespace"], row["normalized_value"]))
            if owner is None:
                self.store.execute("INSERT INTO identifiers VALUES (?,?,?,?,?,?)",
                                   (self._free("identifiers", "id", row["id"]), target, row["namespace"],
                                    row["normalized_value"], row["kind"], row["created_at"]))
            elif self.store.canonical_id(owner["entity_id"]) != target:
                self._review({"namespace": row["namespace"], "value": row["normalized_value"],
                              "existing_entity": owner["entity_id"], "incoming_entity": target,
                              "bundle_id": self.bundle_id})

    def _compatible(self, entity_id: str, strong: set[tuple[str, str]]) -> bool:
        """An alias match is the same item only if no authoritative identifier disagrees (as in ingest)."""
        namespaces = {namespace for namespace, _ in strong}
        existing = self.store.all("SELECT namespace,normalized_value FROM identifiers WHERE entity_id IN "
                                  f"({_marks(self.store.merged_ids(entity_id))}) AND kind='authoritative'",
                                  tuple(self.store.merged_ids(entity_id)))
        return not any(row["namespace"] in namespaces and (row["namespace"], row["normalized_value"]) not in strong
                       for row in existing)

    def _review(self, evidence: dict[str, Any]) -> None:
        key = digest(["identifier_conflict", evidence])
        if self.store.one("SELECT 1 FROM review_items WHERE candidate_key=?", (key,)):
            return
        review_id = uid()
        self.store.execute("INSERT INTO review_items (id,candidate_key,reason,evidence_json,state,created_at) "
                           "VALUES (?,?,?,?,?,?)", (review_id, key, "identifier_conflict", canonical(evidence),
                                                    "open", utcnow()))
        self.reviews.append(review_id)
        self.counts["reviews_opened"] += 1

    def _source(self, source: dict[str, Any]) -> None:
        existing = self.store.one("SELECT id FROM sources WHERE adapter_key=? AND resource_key=?",
                                  (source["adapter_key"], source["resource_key"]))
        if existing:
            self.sources[source["id"]] = existing["id"]
            return
        new_id = self._free("sources", "id", source["id"])
        self.writer.insert("sources", {**source, "id": new_id})
        self.sources[source["id"]] = new_id

    def _snapshot(self, snapshot: dict[str, Any], artifacts: dict[str, bytes]) -> None:
        if self.store.one("SELECT 1 FROM snapshots WHERE id=?", (snapshot["id"],)):
            self.snapshots[snapshot["id"]] = snapshot["id"]  # The same capture, already here.
            return
        row = {k: v for k, v in snapshot.items() if k != "raw_included"}
        row["source_id"] = self.sources[row["source_id"]]
        # Bundle captures never answer this vault's conditional requests or offline fetches.
        row["cache_scope"] = f"bundle:{self.bundle_id}"
        if row.get("artifact_hash") not in artifacts and not (
                row.get("artifact_hash") and self.store.one("SELECT 1 FROM artifacts WHERE sha256=?",
                                                            (row["artifact_hash"],))):
            row["artifact_hash"], row["availability"] = None, "pruned"
        self.writer.insert("snapshots", row)
        self.snapshots[snapshot["id"]] = row["id"]
        self.counts["snapshots_added"] += 1

    def _job(self) -> str:
        job_id, now = uid(), utcnow()
        config = {"imported_from": "bundle", "bundle_id": self.bundle_id,
                  "manifest_sha256": self.bundle["manifest_sha256"], "file": self.origin}
        self.store.execute("INSERT INTO jobs VALUES (?,?,?,?,?,?)", (job_id, "replay", canonical(config), "complete",
                                                                     now, now))
        for attempt in self.data["extractions"]:
            if self.store.one("SELECT 1 FROM attempts WHERE id=?", (attempt["id"],)):
                self.attempts[attempt["id"]] = attempt["id"]
                continue
            target_id = uid()
            self.store.execute("INSERT INTO job_targets(id,job_id,input,state,attempt_count) VALUES (?,?,?,?,1)",
                               (target_id, job_id, f"bundle:{attempt['id']}", "committed"))
            state = "interrupted" if attempt.get("state") == "running" else attempt.get("state")
            self.writer.insert("attempts", {key: attempt.get(key) for key in EXTRACTION_COLUMNS} |
                               {"state": state, "job_target_id": target_id, "number": 1, "lease_token": "imported"})
            self.attempts[attempt["id"]] = attempt["id"]
        return job_id

    def _edge(self, edge: dict[str, Any]) -> None:
        subject, obj = self.entities.get(edge["subject_id"]), self.entities.get(edge["object_id"])
        if not subject or not obj or subject == obj:
            return
        existing = self.store.one("SELECT id FROM edges WHERE subject_id=? AND relation_key=? AND object_id=? "
                                  "AND qualifier_hash=?", (subject, edge["relation_key"], obj, edge["qualifier_hash"]))
        if existing:
            self.edges[edge["id"]] = existing["id"]
            return
        new_id = self._free("edges", "id", edge["id"])
        self.writer.insert("edges", {**edge, "id": new_id, "subject_id": subject, "object_id": obj})
        self.edges[edge["id"]] = new_id
        self.counts["links_added"] += 1

    def _claim(self, claim: dict[str, Any]) -> None:
        entity_id = self.entities.get(claim["entity_id"]) if claim["entity_id"] else None
        edge_id = self.edges.get(claim["edge_id"]) if claim["edge_id"] else None
        if not entity_id and not edge_id:
            return
        source_id = self.sources.get(claim["source_id"]) if claim["source_id"] else None
        if claim["source_id"] and not source_id:
            return
        key = digest([entity_id, edge_id, claim["predicate"], json.loads(claim["value_json"]), claim["origin"],
                      source_id, claim["producer_key"], claim["scope"]])
        existing = self.store.one("SELECT id FROM claims WHERE claim_key=?", (key,))
        if existing:
            self.claims[claim["id"]] = existing["id"]
            self.counts["claims_already_present"] += 1
            return
        state = claim["state"]
        if state == "active":
            column, value = ("entity_id", entity_id) if entity_id else ("edge_id", edge_id)
            current = self.store.all(f"SELECT id FROM claims WHERE {column}=? AND predicate=? AND state='active'",
                                     (value, claim["predicate"]))
            if any(row["id"] not in self.inserted_claims for row in current):
                state = "historical"  # The receiving vault's fact stays current.
                self.counts["claims_as_history"] += 1
        new_id = self._free("claims", "id", claim["id"])
        self.writer.insert("claims", {**claim, "id": new_id, "claim_key": key, "entity_id": entity_id,
                                      "edge_id": edge_id, "source_id": source_id,
                                      "snapshot_id": self.snapshots.get(claim["snapshot_id"] or ""),
                                      "attempt_id": self.attempts.get(claim["attempt_id"] or ""), "state": state})
        self.claims[claim["id"]] = new_id
        self.inserted_claims.add(new_id)
        self.counts["claims_added"] += 1


def read_file(path: Path) -> bytes:
    if path.stat().st_size > MAX_FILE * 2:
        raise DevosError("invalid_input", "The bundle is too large to import.")
    return path.read_bytes()
