"""Decision records: why an option was chosen, the claims it rests on, and when that evidence moves.

A decision is an entity of type ``decision``. Its title, context, and outcome are manual claims
(``name``, ``description``, ``body``), so edits keep history like notes do. Chosen and rejected
options are ``decided_for`` and ``decided_against`` links. Evidence pins claim IDs: when a source
value changes, the old claim is superseded but kept, so a decision always shows what it was based on.

Flag rule (docs/roadmap.md, F3). When the change inbox records an event, in the same transaction:

- an event whose ``old_claim_id`` is pinned evidence flags the decision, whatever its significance;
- an event on an entity the decision chose or rejected flags it when its significance is in
  ``ENTITY_FLAG_SIGNIFICANCE`` (every recorded change, major or minor, by the owner's choice).
  Volatile counters such as stars never produce events, so they never flag.

Retired decisions are never flagged. Re-affirming pins the newest version of each changed claim,
clears the flags, and returns the decision to ``active``.
"""

from __future__ import annotations

from typing import Any

from devos.core import MANUAL_ADD_TYPES, DevosError, canonical, digest, uid, utcnow
from devos.ports import Storage
from devos.projects import add_member, log_for_member

ROLES = ("supports", "against")
STATUSES = ("active", "needs_review", "retired")
OPTION_RELATIONS = {"chosen": "decided_for", "rejected": "decided_against"}
ENTITY_FLAG_SIGNIFICANCE = frozenset({"major", "minor"})  # Abhinav chose: every change flags
LOCAL_EVIDENCE = "local_evidence"
MAX_TEXT = 100000
MAX_NOTE = 2000
MAX_ITEMS = 100


def _text(value: str | None, name: str, *, limit: int = MAX_TEXT, required: bool = False) -> str | None:
    if value is None:
        if required:
            raise DevosError("invalid_input", f"{name} is required.")
        return None
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise DevosError("invalid_input", f"{name} must be {'nonempty ' if required else ''}text of at most {limit} characters.")
    return value.strip()


def _role(role: str) -> str:
    if role not in ROLES:
        raise DevosError("invalid_input", "Evidence role must be supports or against.")
    return role


def flag(store: Storage, change_id: str, event: dict[str, Any]) -> list[str]:
    """Flag decisions affected by one change event. Callers own the transaction."""
    hits: dict[tuple[str, str], str | None] = {}
    if event.get("old_claim_id"):
        for row in store.all("SELECT decision_id FROM decision_evidence WHERE claim_id=?", (event["old_claim_id"],)):
            hits[(row["decision_id"], "evidence")] = event["old_claim_id"]
    if event.get("entity_id") and event.get("significance") in ENTITY_FLAG_SIGNIFICANCE:
        entity_id = store.canonical_id(event["entity_id"])
        for row in store.all("SELECT DISTINCT e.subject_id,e.relation_key FROM edges e JOIN claims c ON c.edge_id=e.id "
                             "AND c.state='active' WHERE e.object_id=? AND e.relation_key IN ('decided_for','decided_against')",
                             (entity_id,)):
            hits[(row["subject_id"], "chosen" if row["relation_key"] == "decided_for" else "rejected")] = None
    flagged: list[str] = []
    now = utcnow()
    for (decision_id, reason), claim_id in hits.items():
        decision_id = store.canonical_id(decision_id)
        state = store.one("SELECT status FROM decision_state WHERE decision_id=?", (decision_id,))
        if state and state["status"] == "retired":
            continue
        if not state or state["status"] != "needs_review":
            log_for_member(store, decision_id, "decision_state_changed",
                           {"status": "needs_review", "from": state["status"] if state else "active"})
        store.execute("INSERT OR IGNORE INTO decision_flags VALUES (?,?,?,?,?,NULL)",
                      (decision_id, change_id, reason, claim_id, now))
        store.execute("INSERT INTO decision_state (decision_id,status,flagged_by_change_id) VALUES (?,'needs_review',?) "
                      "ON CONFLICT(decision_id) DO UPDATE SET status='needs_review',flagged_by_change_id="
                      "CASE WHEN decision_state.status='needs_review' THEN "
                      "COALESCE(decision_state.flagged_by_change_id,excluded.flagged_by_change_id) "
                      "ELSE excluded.flagged_by_change_id END", (decision_id, change_id))
        flagged.append(decision_id)
    return sorted(set(flagged))


def follow_merge(store: Storage, survivor: str, redirected: str, claim_map: dict[str, str]) -> None:
    """Keep decision records consistent when entities merge. Callers own the transaction."""
    for old, new in claim_map.items():
        if old != new:
            store.execute("UPDATE OR IGNORE decision_evidence SET claim_id=? WHERE claim_id=?", (new, old))
            store.execute("DELETE FROM decision_evidence WHERE claim_id=?", (old,))
    # Two decision records merged: the survivor keeps its own evidence and gains the other's.
    store.execute("UPDATE OR IGNORE decision_evidence SET decision_id=? WHERE decision_id=?", (survivor, redirected))
    store.execute("DELETE FROM decision_evidence WHERE decision_id=?", (redirected,))
    store.execute("UPDATE OR IGNORE decision_flags SET decision_id=? WHERE decision_id=?", (survivor, redirected))
    store.execute("DELETE FROM decision_flags WHERE decision_id=?", (redirected,))
    gone = store.one("SELECT * FROM decision_state WHERE decision_id=?", (redirected,))
    if gone:
        if gone["status"] == "needs_review":
            store.execute("UPDATE decision_state SET status='needs_review',flagged_by_change_id="
                          "COALESCE(flagged_by_change_id,?) WHERE decision_id=? AND status<>'retired'",
                          (gone["flagged_by_change_id"], survivor))
        store.execute("DELETE FROM decision_state WHERE decision_id=?", (redirected,))


class DecisionService:
    def __init__(self, store: Storage):
        from devos.services import VaultService  # services imports change detection, which imports this module

        self.store = store
        self.vault = VaultService(store)

    # Writes

    def create(self, title: str, *, context: str | None = None, outcome: str | None = None,
               chosen: list[str] | None = None, rejected: list[str] | None = None,
               evidence: list[dict[str, Any]] | None = None,
               local_evidence: list[dict[str, Any]] | None = None, project: str | None = None) -> dict[str, Any]:
        """Record a decision. ``project`` (an ID) adds it to that project in the same transaction."""
        title = _text(title, "Title", limit=500, required=True) or ""
        context, outcome = _text(context, "Context"), _text(outcome, "Outcome")
        chosen, rejected, evidence, local_evidence = chosen or [], rejected or [], evidence or [], local_evidence or []
        if max(len(chosen), len(rejected), len(evidence), len(local_evidence)) > MAX_ITEMS:
            raise DevosError("invalid_input", f"A decision can hold at most {MAX_ITEMS} items of each kind.")
        with self.store.transaction():
            decision_id = self.vault._new_entity("decision")
            for predicate, value in (("name", title), ("description", context), ("body", outcome)):
                if value:
                    self.vault._claim(entity_id=decision_id, predicate=predicate, value=value)
            self.store.execute("INSERT INTO decision_state (decision_id,status) VALUES (?,'active')", (decision_id,))
            for kind, ids in (("chosen", chosen), ("rejected", rejected)):
                for entity_id in ids:
                    self._set_option(decision_id, entity_id, kind)
            for item in evidence:
                self._pin(decision_id, item.get("claim_id", ""), _role(item.get("role", "supports")), item.get("note"))
            for item in local_evidence:
                self._local(decision_id, item.get("text", ""), _role(item.get("role", "supports")), item.get("note"))
            self.store.rebuild_view(decision_id)
            if project:
                from devos.projects import ProjectService

                projects = ProjectService(self.store)
                project_id = projects.resolve(project)
                projects._writable(project_id)
                add_member(self.store, project_id, decision_id)
        return self.show(decision_id)

    def edit(self, decision_id: str, *, title: str | None = None, context: str | None = None,
             outcome: str | None = None) -> dict[str, Any]:
        values: dict[str, Any] = {}
        if title is not None:
            values["name"] = _text(title, "Title", limit=500, required=True)
        if context is not None:
            values["description"] = _text(context, "Context")
        if outcome is not None:
            values["body"] = _text(outcome, "Outcome")
        decision_id = self._decision(decision_id)["id"]
        if values:
            self.vault.edit(decision_id, values)
        return self.show(decision_id)

    def set_option(self, decision_id: str, entity_id: str, kind: str) -> dict[str, Any]:
        with self.store.transaction():
            decision_id = self._decision(decision_id)["id"]
            self._set_option(decision_id, entity_id, kind)
            self._touch(decision_id)
        return self.show(decision_id)

    def remove_option(self, decision_id: str, entity_id: str) -> dict[str, Any]:
        with self.store.transaction():
            decision_id = self._decision(decision_id)["id"]
            entity_id = self.store.canonical_id(entity_id)
            cursor = self.store.execute(
                "UPDATE claims SET state='retracted' WHERE state='active' AND edge_id IN (SELECT id FROM edges "
                "WHERE subject_id=? AND object_id=? AND relation_key IN ('decided_for','decided_against'))",
                (decision_id, entity_id))
            if not cursor.rowcount:
                raise DevosError("not_found", "That item is not an option of this decision.")
            self._touch(decision_id)
        return self.show(decision_id)

    def add_evidence(self, decision_id: str, claim_id: str, *, role: str = "supports",
                     note: str | None = None) -> dict[str, Any]:
        with self.store.transaction():
            decision_id = self._decision(decision_id)["id"]
            self._pin(decision_id, claim_id, _role(role), note)
            self._touch(decision_id)
        return self.show(decision_id)

    def add_local_evidence(self, decision_id: str, text: str, *, role: str = "supports",
                           note: str | None = None) -> dict[str, Any]:
        with self.store.transaction():
            decision_id = self._decision(decision_id)["id"]
            self._local(decision_id, text, _role(role), note)
            self.store.rebuild_view(decision_id)
        return self.show(decision_id)

    def remove_evidence(self, decision_id: str, claim_id: str) -> dict[str, Any]:
        with self.store.transaction():
            decision_id = self._decision(decision_id)["id"]
            if not self.store.execute("DELETE FROM decision_evidence WHERE decision_id=? AND claim_id=?",
                                      (decision_id, claim_id)).rowcount:
                raise DevosError("not_found", "That claim is not evidence for this decision.")
            # Local evidence lives on the decision itself; retract it with the pin.
            self.store.execute("UPDATE claims SET state='retracted' WHERE id=? AND entity_id=? AND predicate=?",
                               (claim_id, decision_id, LOCAL_EVIDENCE))
            self.store.rebuild_view(decision_id)
        return self.show(decision_id)

    def reaffirm(self, decision_id: str) -> dict[str, Any]:
        """Pin the current version of changed evidence, clear flags, and mark the decision active."""
        now = utcnow()
        with self.store.transaction():
            decision_id = self._decision(decision_id)["id"]
            self._log_state(decision_id, "active")
            for row in self.store.all("SELECT * FROM decision_evidence WHERE decision_id=? ORDER BY added_at,claim_id",
                                      (decision_id,)):
                latest, _ = self._latest(row["claim_id"])
                if latest and latest != row["claim_id"] and not self.store.one(
                        "SELECT 1 FROM decision_evidence WHERE decision_id=? AND claim_id=?", (decision_id, latest)):
                    self.store.execute("UPDATE decision_evidence SET claim_id=?,replaced_claim_id=?,added_at=? "
                                       "WHERE decision_id=? AND claim_id=?",
                                       (latest, row["claim_id"], now, decision_id, row["claim_id"]))
            self.store.execute("UPDATE decision_flags SET cleared_at=? WHERE decision_id=? AND cleared_at IS NULL",
                               (now, decision_id))
            self.store.execute("INSERT INTO decision_state (decision_id,status,reviewed_at) VALUES (?,'active',?) "
                               "ON CONFLICT(decision_id) DO UPDATE SET status='active',flagged_by_change_id=NULL,"
                               "reviewed_at=excluded.reviewed_at", (decision_id, now))
            self._touch(decision_id)
        return self.show(decision_id)

    def retire(self, decision_id: str) -> dict[str, Any]:
        """Keep the record but stop watching it; reaffirm makes it active again."""
        now = utcnow()
        with self.store.transaction():
            decision_id = self._decision(decision_id)["id"]
            self._log_state(decision_id, "retired")
            self.store.execute("UPDATE decision_flags SET cleared_at=? WHERE decision_id=? AND cleared_at IS NULL",
                               (now, decision_id))
            self.store.execute("INSERT INTO decision_state (decision_id,status,reviewed_at) VALUES (?,'retired',?) "
                               "ON CONFLICT(decision_id) DO UPDATE SET status='retired',flagged_by_change_id=NULL,"
                               "reviewed_at=excluded.reviewed_at", (decision_id, now))
            self._touch(decision_id)
        return self.show(decision_id)

    # Reads

    def list_decisions(self, *, statuses: tuple[str, ...] = ("needs_review", "active"), entity_id: str | None = None,
                       limit: int = 50, offset: int = 0) -> dict[str, Any]:
        if not statuses or set(statuses) - set(STATUSES):
            raise DevosError("invalid_input", "Decision status must be active, needs_review, or retired.")
        if not 1 <= limit <= 200 or offset < 0:
            raise DevosError("invalid_input", "Limit must be from 1 to 200 and offset nonnegative.")
        where = [f"COALESCE(s.status,'active') IN ({','.join('?' for _ in statuses)})", "e.merged_into_id IS NULL",
                 "e.type_key='decision'"]
        args: list[Any] = list(statuses)
        if entity_id is not None:
            ids = sorted(self._related(entity_id))
            where.append(f"e.id IN ({','.join('?' for _ in ids)})" if ids else "0")
            args.extend(ids)
        clause = " AND ".join(where)
        base = "FROM entities e JOIN entity_views v ON v.entity_id=e.id LEFT JOIN decision_state s ON s.decision_id=e.id"
        total = self.store.one(f"SELECT count(*) AS n {base} WHERE {clause}", tuple(args))["n"]
        rows = self.store.all(
            f"SELECT e.id {base} WHERE {clause} ORDER BY COALESCE(s.status,'active')='needs_review' DESC,"
            "e.updated_at DESC,e.id LIMIT ? OFFSET ?", (*args, limit, offset))
        return {"items": [self._summary(row["id"]) for row in rows], "total": total, "limit": limit,
                "offset": offset, "counts": self.counts()}

    def counts(self) -> dict[str, int]:
        rows = self.store.all("SELECT COALESCE(s.status,'active') AS status,count(*) AS n FROM entities e "
                              "LEFT JOIN decision_state s ON s.decision_id=e.id WHERE e.type_key='decision' "
                              "AND e.merged_into_id IS NULL GROUP BY 1")
        found = {row["status"]: row["n"] for row in rows}
        return {status: found.get(status, 0) for status in STATUSES}

    def decisions_for(self, entity_id: str) -> list[dict[str, Any]]:
        """Decisions that chose, rejected, or cite evidence about an entity, with how they involve it."""
        canonical_id = self.store.entity(entity_id)["id"]
        ids = self.store.merged_ids(canonical_id)
        marks = ",".join("?" for _ in ids)
        roles: dict[str, set[str]] = {}
        for row in self.store.all(
                f"SELECT DISTINCT e.subject_id,e.relation_key FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
                f"WHERE e.object_id IN ({marks}) AND e.relation_key IN ('decided_for','decided_against')", tuple(ids)):
            roles.setdefault(self.store.canonical_id(row["subject_id"]), set()).add("chosen" if row["relation_key"] == "decided_for" else "rejected")
        for row in self.store.all(
                "SELECT DISTINCT d.decision_id FROM decision_evidence d JOIN claims c ON c.id=d.claim_id "
                f"LEFT JOIN edges e ON e.id=c.edge_id WHERE c.entity_id IN ({marks}) OR e.subject_id IN ({marks}) "
                f"OR e.object_id IN ({marks})", tuple(ids * 3)):
            if row["decision_id"] not in ids:
                roles.setdefault(self.store.canonical_id(row["decision_id"]), set()).add("evidence")
        items = []
        for decision_id in list(roles):
            summary = self._summary(decision_id)
            summary["involvement"] = sorted(roles[decision_id])
            items.append(summary)
        items.sort(key=lambda item: (item["status"] != "needs_review", item["status"] == "retired", item["title"].lower()))
        return items

    def show(self, decision_id: str) -> dict[str, Any]:
        entity = self._decision(decision_id)
        decision_id = entity["id"]
        result = self._summary(decision_id)
        result.pop("involvement", None)
        result["context"] = entity["values"].get("description") or ""
        result["outcome"] = entity["values"].get("body") or ""
        if "redirected_from" in entity:
            result["redirected_from"] = entity["redirected_from"]
        options = self.store.all(
            "SELECT DISTINCT e.relation_key,e.object_id FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
            "WHERE e.subject_id=? AND e.relation_key IN ('decided_for','decided_against') ORDER BY e.created_at,e.id",
            (decision_id,))
        briefs = self.store.entity_briefs([row["object_id"] for row in options])
        result["chosen"] = [self._brief(briefs, row["object_id"]) for row in options if row["relation_key"] == "decided_for"]
        result["rejected"] = [self._brief(briefs, row["object_id"]) for row in options
                              if row["relation_key"] == "decided_against"]
        result["evidence"] = [self._evidence(row) for row in self.store.all(
            "SELECT * FROM decision_evidence WHERE decision_id=? ORDER BY role='against',added_at,claim_id", (decision_id,))]
        result["flags"] = self._flags(decision_id)
        return result

    def evidence_options(self, entity_id: str) -> dict[str, Any]:
        """Claims an entity holds (values and links) that a decision can pin, with source and date."""
        entity = self.store.entity(entity_id)
        canonical_id = entity["id"]
        selected = set(self.store.entity_view_claims(canonical_id).values())
        items = []
        for claim in self.store.claims_with_provenance(entity_id=canonical_id):
            if claim["predicate"] == LOCAL_EVIDENCE:
                continue
            items.append({**self._claim_view(claim), "selected": claim["id"] in selected})
        edges = self.store.active_edges(canonical_id, limit=100)
        by_edge = {edge["id"]: edge for edge in edges if edge["relation_key"] not in OPTION_RELATIONS.values()}
        for claim in self.store.claims_with_provenance(edge_ids=list(by_edge)):
            items.append({**self._claim_view(claim, by_edge[claim["edge_id"]]), "selected": True})
        return {"entity": {"id": canonical_id, "type_key": entity["type_key"], "name": entity["values"].get("name", canonical_id)},
                "items": items}

    # Helpers

    def _decision(self, decision_id: str) -> dict[str, Any]:
        entity = self.store.entity(decision_id)
        if entity["type_key"] != "decision":
            raise DevosError("invalid_input", "That item is not a decision.")
        return entity

    def _log_state(self, decision_id: str, status: str) -> None:
        """Record a lifecycle step in every project that holds the decision. Reviewing an active one counts."""
        row = self.store.one("SELECT status FROM decision_state WHERE decision_id=?", (decision_id,))
        before = row["status"] if row else "active"
        if before != status or status == "active":
            log_for_member(self.store, decision_id, "decision_state_changed", {"status": status, "from": before})

    def _touch(self, decision_id: str) -> None:
        self.store.execute("UPDATE entities SET updated_at=? WHERE id=?", (utcnow(), decision_id))

    def _set_option(self, decision_id: str, entity_id: str, kind: str) -> None:
        if kind not in OPTION_RELATIONS:
            raise DevosError("invalid_input", "An option is chosen or rejected.")
        target = self.store.entity(entity_id)
        if target["type_key"] not in MANUAL_ADD_TYPES:
            raise DevosError("invalid_relation", "A decision chooses between items, not other decisions.")
        target_id = target["id"]
        # An item is either chosen or rejected: switching sides retracts the other link.
        other = OPTION_RELATIONS["rejected" if kind == "chosen" else "chosen"]
        self.store.execute("UPDATE claims SET state='retracted' WHERE state='active' AND edge_id IN "
                           "(SELECT id FROM edges WHERE subject_id=? AND object_id=? AND relation_key=?)",
                           (decision_id, target_id, other))
        relation, qualifiers = OPTION_RELATIONS[kind], dict[str, Any]()
        self.store.execute("INSERT OR IGNORE INTO edges VALUES (?,?,?,?,?,?,?)",
                           (uid(), decision_id, relation, target_id, canonical(qualifiers), digest(qualifiers), utcnow()))
        edge = self.store.one("SELECT id FROM edges WHERE subject_id=? AND relation_key=? AND object_id=? AND qualifier_hash=?",
                              (decision_id, relation, target_id, digest(qualifiers)))
        assert edge
        self.vault._claim(edge_id=edge["id"], predicate="exists", value=True)

    def _pin(self, decision_id: str, claim_id: str, role: str, note: str | None) -> None:
        note = _text(note, "Evidence note", limit=MAX_NOTE) or ""
        claim = self.store.one("SELECT c.id,c.state,c.entity_id,c.predicate,e.relation_key FROM claims c "
                               "LEFT JOIN edges e ON e.id=c.edge_id WHERE c.id=?", (claim_id,))
        if not claim:
            raise DevosError("not_found", "Claim not found; pick evidence from an item's provenance.")
        if claim["state"] != "active":
            raise DevosError("invalid_input", "Pin the current value; this claim has been superseded.")
        if claim["entity_id"] == decision_id and claim["predicate"] != LOCAL_EVIDENCE:
            raise DevosError("invalid_input", "A decision cannot cite its own title, context, or outcome.")
        if claim["relation_key"] in OPTION_RELATIONS.values():
            raise DevosError("invalid_input", "Choices are recorded as options, not evidence.")
        if self.store.one("SELECT 1 FROM decision_evidence WHERE decision_id=? AND claim_id=?", (decision_id, claim_id)):
            self.store.execute("UPDATE decision_evidence SET role=?,note=? WHERE decision_id=? AND claim_id=?",
                               (role, note, decision_id, claim_id))
            return
        self.store.execute("INSERT INTO decision_evidence (decision_id,claim_id,role,note,added_at) VALUES (?,?,?,?,?)",
                           (decision_id, claim_id, role, note, utcnow()))

    def _local(self, decision_id: str, text: str, role: str, note: str | None) -> None:
        text = _text(text, "Evidence text", limit=MAX_NOTE * 5, required=True) or ""
        claim_id = self.vault._claim(entity_id=decision_id, predicate=LOCAL_EVIDENCE, value=text)
        self._pin(decision_id, claim_id, role, note)

    def _latest(self, claim_id: str) -> tuple[str | None, str | None]:
        """Follow recorded changes from a claim to its current version. Returns (claim_id, change_id)."""
        current, change, seen = claim_id, None, set[str]()
        while current not in seen and len(seen) < 50:
            seen.add(current)
            row = self.store.one("SELECT state FROM claims WHERE id=?", (current,))
            if row and row["state"] == "active":
                return current, change
            step = self.store.one("SELECT id,new_claim_id FROM change_events WHERE old_claim_id=? "
                                  "ORDER BY detected_at DESC,rowid DESC LIMIT 1", (current,))
            if not step or not step["new_claim_id"]:
                return None, step["id"] if step else change
            current, change = step["new_claim_id"], step["id"]
        return None, change

    def _related(self, entity_id: str) -> set[str]:
        return {item["id"] for item in self.decisions_for(entity_id)}

    def _summary(self, decision_id: str) -> dict[str, Any]:
        row = self.store.one(
            "SELECT e.id,e.created_at,e.updated_at,v.name,COALESCE(s.status,'active') AS status,s.flagged_by_change_id,"
            "s.reviewed_at FROM entities e JOIN entity_views v ON v.entity_id=e.id "
            "LEFT JOIN decision_state s ON s.decision_id=e.id WHERE e.id=?", (decision_id,))
        assert row
        counts = self.store.one(
            "SELECT (SELECT count(*) FROM decision_evidence WHERE decision_id=?) AS evidence_count,"
            "(SELECT count(DISTINCT e.object_id) FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
            " WHERE e.subject_id=? AND e.relation_key='decided_for') AS chosen_count,"
            "(SELECT count(DISTINCT e.object_id) FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
            " WHERE e.subject_id=? AND e.relation_key='decided_against') AS rejected_count,"
            "(SELECT count(*) FROM decision_flags WHERE decision_id=? AND cleared_at IS NULL) AS open_flags",
            (decision_id,) * 4)
        chosen = self.store.all(
            "SELECT DISTINCT v.name FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
            "JOIN entity_views v ON v.entity_id=e.object_id WHERE e.subject_id=? AND e.relation_key='decided_for' "
            "ORDER BY v.name LIMIT 3", (decision_id,))
        return {"id": row["id"], "title": row["name"], "status": row["status"],
                "flagged_by_change_id": row["flagged_by_change_id"], "reviewed_at": row["reviewed_at"],
                "created_at": row["created_at"], "updated_at": row["updated_at"],
                "chosen_names": [item["name"] for item in chosen], **counts}

    @staticmethod
    def _brief(briefs: dict[str, dict[str, Any]], entity_id: str) -> dict[str, Any]:
        return briefs.get(entity_id) or {"id": entity_id, "type_key": "note", "name": entity_id, "canonical_url": None}

    def _claim_view(self, claim: dict[str, Any], edge: dict[str, Any] | None = None) -> dict[str, Any]:
        view = {"claim_id": claim["id"], "predicate": claim["predicate"], "value": claim["value"],
                "origin": claim["origin"], "state": claim["state"], "source_url": claim["source_url"],
                "observed_at": claim["observed_at"] or claim["last_seen_at"], "entity_id": claim["entity_id"],
                "relation": None}
        if claim["edge_id"]:
            edge = edge or self._edge(claim["edge_id"])
            if edge:
                view["relation"] = {"key": edge["relation_key"], "direction": edge.get("direction", "out"),
                                    "other_id": edge["other_id"], "other_name": edge["other_name"],
                                    "other_type": edge["other_type"]}
                view["entity_id"] = edge["subject_id"]
        return view

    def _edge(self, edge_id: str) -> dict[str, Any] | None:
        edge = self.store.one("SELECT e.*,v.name AS other_name,o.type_key AS other_type,o.id AS other_id FROM edges e "
                              "JOIN entities o ON o.id=e.object_id JOIN entity_views v ON v.entity_id=o.id WHERE e.id=?",
                              (edge_id,))
        if edge:
            edge["direction"] = "out"
        return edge

    def _evidence(self, row: dict[str, Any]) -> dict[str, Any]:
        rows = self.store.claims_with_provenance(claim_id=row["claim_id"], state=None)
        claim = self._claim_view(rows[0]) if rows else None
        item: dict[str, Any] = {"claim_id": row["claim_id"], "role": row["role"], "note": row["note"],
                                "added_at": row["added_at"], "replaced_claim_id": row["replaced_claim_id"],
                                "claim": claim, "local": bool(claim and claim["predicate"] == LOCAL_EVIDENCE),
                                "entity": None, "current": None, "change_id": None}
        if claim and claim["entity_id"]:
            item["entity"] = self.store.entity_briefs([self.store.canonical_id(claim["entity_id"])]).get(
                self.store.canonical_id(claim["entity_id"]))
        if claim and claim["state"] != "active":
            latest, change_id = self._latest(row["claim_id"])
            item["change_id"] = change_id
            if latest:
                current = self.store.claims_with_provenance(claim_id=latest, state=None)
                item["current"] = self._claim_view(current[0]) if current else None
        item["changed"] = bool(claim and claim["state"] != "active")
        return item

    def _flags(self, decision_id: str) -> list[dict[str, Any]]:
        from devos.changes import ChangeService  # changes imports this module at load time

        rows = self.store.all("SELECT * FROM decision_flags WHERE decision_id=? AND cleared_at IS NULL "
                              "ORDER BY flagged_at,change_id", (decision_id,))
        changes = ChangeService(self.store)
        flags = []
        for row in rows:
            event = changes.present_id(row["change_id"])
            flags.append({"change_id": row["change_id"], "reason": row["reason"], "claim_id": row["claim_id"],
                          "flagged_at": row["flagged_at"], "summary": event["summary"] if event else "",
                          "significance": event["significance"] if event else None,
                          "entity": event["entity"] if event else None,
                          "detected_at": event["detected_at"] if event else row["flagged_at"]})
        return flags


def decision_links(store: Storage, change_id: str) -> list[dict[str, Any]]:
    """Decisions a change event flagged, for the inbox."""
    rows = store.all("SELECT DISTINCT f.decision_id,v.name,COALESCE(s.status,'active') AS status FROM decision_flags f "
                     "JOIN entity_views v ON v.entity_id=f.decision_id LEFT JOIN decision_state s ON s.decision_id=f.decision_id "
                     "WHERE f.change_id=? ORDER BY v.name", (change_id,))
    return [{"id": row["decision_id"], "title": row["name"], "status": row["status"]} for row in rows]

