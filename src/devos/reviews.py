"""Identity review resolution: merge two entities or record that they are distinct."""

from __future__ import annotations

import json
from typing import Any

from devos.core import DevosError, canonical, digest, uid, utcnow
from devos.decisions import follow_merge
from devos.projects import follow_merge as follow_project_merge
from devos.ports import Storage

DECISIONS = ("merge", "keep_separate")
ACTOR = "local-user"


class ReviewService:
    def __init__(self, store: Storage):
        self.store = store

    def list_reviews(self, *, state: str = "open") -> list[dict[str, Any]]:
        if state not in {"open", "resolved", "all"}:
            raise DevosError("invalid_input", "Review state must be open, resolved, or all.")
        rows = self.store.all("SELECT * FROM review_items WHERE (?='all' OR state=?) ORDER BY created_at,id LIMIT 200",
                              (state, state))
        return [self._present(row) for row in rows]

    def show(self, review_id: str) -> dict[str, Any]:
        review = self._present(self._get(review_id))
        review["entities"] = [self._summary(entity_id) for entity_id in self._candidates(review)]
        return review

    def resolve(self, review_id: str, decision: str, *, survivor: str | None = None,
                reason: str | None = None) -> dict[str, Any]:
        if decision not in DECISIONS:
            raise DevosError("invalid_input", "Decision must be merge or keep_separate.")
        if reason is not None and len(reason) > 2000:
            raise DevosError("invalid_input", "Reason must be at most 2000 characters.")
        with self.store.transaction():
            review = self._present(self._get(review_id))
            if review["state"] != "open":
                raise DevosError("already_resolved", "This review has already been resolved.")
            result_id = None
            if decision == "merge":
                candidates = self._candidates(review)
                if len(candidates) != 2:
                    raise DevosError("invalid_input", "This review does not name two entities to merge.")
                if survivor is None:
                    raise DevosError("invalid_input", "Choose which entity survives the merge.")
                survivor = self.store.canonical_id(survivor)
                if survivor not in candidates:
                    raise DevosError("invalid_input", "The surviving entity must be one of the review's entities.")
                redirected = next(entity_id for entity_id in candidates if entity_id != survivor)
                self.merge(survivor, redirected, reason=reason or f"review {review_id}")
                result_id = survivor
            self.store.execute(
                "UPDATE review_items SET state='resolved',decision=?,decided_by=?,decided_at=?,result_entity_id=? WHERE id=?",
                (decision, ACTOR, utcnow(), result_id, review_id))
        return self.show(review_id)

    def merge(self, survivor: str, redirected: str, *, reason: str) -> dict[str, Any]:
        """Redirect one entity into another; callers own the transaction."""
        if survivor == redirected:
            raise DevosError("invalid_input", "An entity cannot be merged into itself.")
        keep, gone = self._live(survivor), self._live(redirected)
        if keep["type_key"] != gone["type_key"]:
            raise DevosError("invalid_relation", "Only entities of the same type can be merged.")
        self._check_authoritative(survivor, redirected)
        mapping: dict[str, Any] = {"identifiers": [], "claims": {}, "edges_moved": [], "edges_folded": {},
                                   "claims_superseded": []}
        for row in self.store.all("SELECT id FROM identifiers WHERE entity_id=? ORDER BY id", (redirected,)):
            mapping["identifiers"].append(row["id"])
        self.store.execute("UPDATE identifiers SET entity_id=? WHERE entity_id=?", (survivor, redirected))
        for claim in self.store.all("SELECT * FROM claims WHERE entity_id=? ORDER BY id", (redirected,)):
            self._move_claim(claim, entity_id=survivor, edge_id=None, mapping=mapping)
        self._move_edges(survivor, redirected, mapping)
        # The inbox and schedule follow the item: events move, and the survivor keeps its own watch if any.
        self.store.execute("UPDATE change_events SET entity_id=? WHERE entity_id=?", (survivor, redirected))
        if self.store.one("SELECT entity_id FROM watches WHERE entity_id=? AND enabled=1", (survivor,)):
            self.store.execute("DELETE FROM watches WHERE entity_id=?", (redirected,))
        else:
            self.store.execute("DELETE FROM watches WHERE entity_id=? AND EXISTS "
                               "(SELECT 1 FROM watches WHERE entity_id=? AND enabled=1)", (survivor, redirected))
            self.store.execute("UPDATE watches SET entity_id=? WHERE entity_id=?", (survivor, redirected))
        follow_merge(self.store, survivor, redirected, mapping["claims"])
        follow_project_merge(self.store, survivor, redirected)
        self.store.execute("UPDATE report_exports SET collection_id=? WHERE collection_id=?", (survivor, redirected))
        now = utcnow()
        self.store.execute("UPDATE entities SET merged_into_id=?,updated_at=? WHERE id=?", (survivor, now, redirected))
        self.store.execute("DELETE FROM entity_search WHERE entity_id=?", (redirected,))
        self.store.execute("INSERT INTO merge_events VALUES (?,?,?,?,?,?,?)",
                           (uid(), survivor, redirected, ACTOR, reason, now, canonical(mapping)))
        # Edges of third parties now point at the survivor; their views only cache values, not edges.
        self.store.rebuild_view(survivor)
        return mapping

    def _move_edges(self, survivor: str, redirected: str, mapping: dict[str, Any]) -> None:
        edges = self.store.all("SELECT * FROM edges WHERE subject_id=? OR object_id=? ORDER BY id", (redirected, redirected))
        for edge in edges:
            subject = survivor if edge["subject_id"] == redirected else edge["subject_id"]
            obj = survivor if edge["object_id"] == redirected else edge["object_id"]
            if edge["relation_key"] == "similar_to":
                subject, obj = sorted([subject, obj])
            claims = self.store.all("SELECT * FROM claims WHERE edge_id=? ORDER BY id", (edge["id"],))
            if subject == obj:
                # A link between the two merged entities would become a self-link; keep it only as history.
                for claim in claims:
                    if claim["state"] == "active":
                        self.store.execute("UPDATE claims SET state='superseded' WHERE id=?", (claim["id"],))
                        mapping["claims_superseded"].append(claim["id"])
                continue
            existing = self.store.one(
                "SELECT id FROM edges WHERE subject_id=? AND relation_key=? AND object_id=? AND qualifier_hash=? AND id<>?",
                (subject, edge["relation_key"], obj, edge["qualifier_hash"], edge["id"]))
            if existing:
                for claim in claims:
                    self._move_claim(claim, entity_id=None, edge_id=existing["id"], mapping=mapping)
                self.store.execute("UPDATE change_events SET edge_id=? WHERE edge_id=?", (existing["id"], edge["id"]))
                self.store.execute("DELETE FROM edges WHERE id=?", (edge["id"],))
                mapping["edges_folded"][edge["id"]] = existing["id"]
            else:
                self.store.execute("UPDATE edges SET subject_id=?,object_id=? WHERE id=?", (subject, obj, edge["id"]))
                mapping["edges_moved"].append(edge["id"])

    def _move_claim(self, claim: dict[str, Any], *, entity_id: str | None, edge_id: str | None,
                    mapping: dict[str, Any]) -> None:
        """Re-point a claim, keeping claim keys consistent with how new claims are keyed."""
        value = json.loads(claim["value_json"])
        key = digest([entity_id, edge_id, claim["predicate"], value, claim["origin"], claim["source_id"],
                      claim["producer_key"], claim["scope"]])
        duplicate = self.store.one("SELECT id,state FROM claims WHERE claim_key=? AND id<>?", (key, claim["id"]))
        if duplicate:
            # The survivor already holds this exact claim: keep its row and carry over the evidence.
            self.store.execute("INSERT OR IGNORE INTO claim_observations SELECT ?,attempt_id,snapshot_id,locator_json,observed_at "
                               "FROM claim_observations WHERE claim_id=?", (duplicate["id"], claim["id"]))
            if claim["state"] == "active" and duplicate["state"] != "active":
                self.store.execute("UPDATE claims SET state='active' WHERE id=?", (duplicate["id"],))
            self.store.execute("UPDATE claims SET state='superseded',entity_id=?,edge_id=? WHERE id=?",
                               (entity_id, edge_id, claim["id"]))
            mapping["claims_superseded"].append(claim["id"])
        else:
            self.store.execute("UPDATE claims SET entity_id=?,edge_id=?,claim_key=? WHERE id=?",
                               (entity_id, edge_id, key, claim["id"]))
        mapping["claims"][claim["id"]] = duplicate["id"] if duplicate else claim["id"]

    def _check_authoritative(self, survivor: str, redirected: str) -> None:
        rows = self.store.all("SELECT entity_id,namespace,normalized_value FROM identifiers "
                              "WHERE entity_id IN (?,?) AND kind='authoritative'", (survivor, redirected))
        seen: dict[str, tuple[str, str]] = {}
        for row in rows:
            other = seen.get(row["namespace"])
            if other and other[0] != row["entity_id"] and other[1] != row["normalized_value"]:
                raise DevosError("identity_conflict", "These entities have different provider IDs "
                                 f"({row['namespace']}), so they are different items. Keep them separate.")
            seen[row["namespace"]] = (row["entity_id"], row["normalized_value"])

    def _get(self, review_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM review_items WHERE id=?", (review_id,))
        if not row:
            raise DevosError("not_found", "Review not found.")
        return row

    def _live(self, entity_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM entities WHERE id=?", (entity_id,))
        if not row:
            raise DevosError("not_found", "Entity not found.")
        if row["merged_into_id"]:
            raise DevosError("invalid_input", "This entity was already merged into another.")
        return row

    def _candidates(self, review: dict[str, Any]) -> list[str]:
        evidence = review["evidence"] if isinstance(review["evidence"], dict) else {}
        ids = [evidence.get("existing_entity"), evidence.get("incoming_entity")]
        resolved = [self.store.canonical_id(entity_id) for entity_id in ids if isinstance(entity_id, str)]
        return list(dict.fromkeys(resolved))

    def _summary(self, entity_id: str) -> dict[str, Any]:
        entity = self.store.entity(entity_id)
        return {"id": entity["id"], "type_key": entity["type_key"], "name": entity["values"].get("name", entity["id"]),
                "canonical_url": entity["values"].get("canonical_url"), "identifiers": entity["identifiers"],
                "relations": len(entity["relations"])}

    @staticmethod
    def _present(row: dict[str, Any]) -> dict[str, Any]:
        review = dict(row)
        review["evidence"] = json.loads(review.pop("evidence_json"))
        return review
