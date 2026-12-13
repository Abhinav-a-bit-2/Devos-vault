"""Reading queue: a personal to-read, reading, done status on saved items.

A status is a manual claim with predicate ``status`` and a JSON value
``{"state": ..., "priority": ..., "set_at": ...}``. Setting a new status supersedes the active
one, and removing an item from the queue retracts it, so every change stays in the claim
history. ``set_at`` makes each change its own claim, so going back to an earlier state is
recorded as a new step rather than reviving an old row.
"""

from __future__ import annotations

import json
from collections.abc import Set as AbstractSet
from typing import Any

from devos import __version__
from devos.core import DevosError, canonical, digest, uid, utcnow
from devos.ports import Storage

STATUS = "status"
STATES = ("to_read", "reading", "done")
PRIORITIES = ("high", "normal", "low")
QUEUEABLE = ("repository", "paper", "hf_model", "hf_dataset", "package", "tool", "web_page")
ACTOR = "local-user"

_STATE_ORDER = {state: index for index, state in enumerate(("reading", "to_read", "done"))}
_PRIORITY_ORDER = {priority: index for index, priority in enumerate(PRIORITIES)}


def check_intent(state: str, priority: str | None) -> None:
    if state not in STATES:
        raise DevosError("invalid_input", "Status must be to_read, reading, or done.")
    if priority is not None and priority not in PRIORITIES:
        raise DevosError("invalid_input", "Priority must be high, normal, or low.")


class ReadingQueue:
    def __init__(self, store: Storage):
        self.store = store

    def set(self, entity_id: str, state: str, *, priority: str | None = None) -> dict[str, Any]:
        """Set an item's status. Without a priority, the current one is kept (default normal)."""
        check_intent(state, priority)
        with self.store.transaction():
            entity_id = self._queueable(entity_id)
            self.record(entity_id, state, priority)
        return self.item(entity_id)

    def remove(self, entity_id: str) -> dict[str, Any]:
        """Take an item off the queue. Its earlier statuses remain as retracted history."""
        with self.store.transaction():
            entity_id = self._queueable(entity_id)
            if not self._active(entity_id):
                raise DevosError("not_found", "This item is not in the reading queue.")
            self.store.execute("UPDATE claims SET state='retracted' WHERE entity_id=? AND predicate=? "
                               "AND origin='manual' AND state='active'", (entity_id, STATUS))
            self.store.rebuild_view(entity_id)
        return self.item(entity_id)

    def ensure(self, entity_id: str, state: str, priority: str | None) -> bool:
        """Queue an item unless it already has a status. Callers own the transaction."""
        entity = self.store.entity(entity_id)
        if entity["type_key"] not in QUEUEABLE or self._active(entity["id"]):
            return False
        self.record(entity["id"], state, priority)
        return True

    def record(self, entity_id: str, state: str, priority: str | None) -> str:
        """Write a status claim for a live, queueable entity. Callers own the transaction."""
        current = self._active(entity_id)
        if priority is None:
            priority = current["priority"] if current else "normal"
        now = utcnow()
        self.store.execute("UPDATE claims SET state='superseded' WHERE entity_id=? AND predicate=? "
                           "AND origin='manual' AND state='active'", (entity_id, STATUS))
        value = {"state": state, "priority": priority, "set_at": now}
        claim_id = uid()
        key = digest([entity_id, None, STATUS, value, "manual", None, "manual", "manual"])
        self.store.execute(
            "INSERT INTO claims VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (claim_id, key, entity_id, None, STATUS, canonical(value), "manual", None, None, None,
             ACTOR, "manual", __version__, "default", "manual", None, "active", now, now))
        self.store.rebuild_view(entity_id)
        return claim_id

    def item(self, entity_id: str) -> dict[str, Any]:
        entity = self.store.entity(entity_id)
        current = self._active(entity["id"])
        return {"id": entity["id"], "type_key": entity["type_key"],
                "name": str(entity["values"].get("name", entity["id"])),
                "canonical_url": entity["values"].get("canonical_url"),
                "status": current}

    def history(self, entity_id: str) -> dict[str, Any]:
        entity_id = self.store.entity(entity_id)["id"]
        rows = self.store.all(
            "SELECT id,value_json,state,first_seen_at FROM claims WHERE entity_id=? AND predicate=? "
            "AND origin='manual' ORDER BY first_seen_at,id", (entity_id, STATUS))
        steps = [{**json.loads(row["value_json"]), "claim_id": row["id"], "claim_state": row["state"]}
                 for row in rows]
        return {**self.item(entity_id), "history": steps}

    def list(self, *, states: tuple[str, ...] = ("reading", "to_read"), entity_type: str | None = None,
             limit: int = 50, entity_ids: AbstractSet[str] | None = None) -> dict[str, Any]:
        """The queue, optionally limited to ``entity_ids`` (a project's visibility mode)."""
        if not states or any(state not in STATES for state in states):
            raise DevosError("invalid_input", "Status must be to_read, reading, or done.")
        if not 1 <= limit <= 200:
            raise DevosError("invalid_input", "Queue limit must be from 1 to 200.")
        if entity_type is not None and entity_type not in QUEUEABLE:
            raise DevosError("invalid_input", "Only repositories, papers, models, datasets, packages, "
                                              "and tools can be queued.")
        rows = self.store.all(
            "SELECT c.id AS claim_id,c.entity_id,c.value_json,e.type_key,v.name,v.description,v.canonical_url "
            "FROM claims c JOIN entities e ON e.id=c.entity_id JOIN entity_views v ON v.entity_id=e.id "
            "WHERE c.predicate=? AND c.origin='manual' AND c.state='active' AND e.merged_into_id IS NULL",
            (STATUS,))
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            status = self._value(row["value_json"])
            if status is None or (entity_ids is not None and row["entity_id"] not in entity_ids):
                continue
            # After a merge the survivor can hold two active statuses until the next change; the newest wins.
            if row["entity_id"] not in latest or status["set_at"] > latest[row["entity_id"]]["status"]["set_at"]:
                latest[row["entity_id"]] = {"id": row["entity_id"], "type_key": row["type_key"], "name": row["name"],
                                            "description": row["description"], "canonical_url": row["canonical_url"],
                                            "status": {**status, "claim_id": row["claim_id"]}}
        counts = {state: 0 for state in STATES}
        for entry in latest.values():
            counts[entry["status"]["state"]] += 1
        items = [entry for entry in latest.values() if entry["status"]["state"] in states
                 and (entity_type is None or entry["type_key"] == entity_type)]
        # Reading first, then the to-read list by priority and oldest first, then most recently done.
        items.sort(key=lambda entry: entry["status"]["set_at"])
        items.sort(key=lambda entry: entry["status"]["set_at"] if entry["status"]["state"] == "done" else "",
                   reverse=True)
        items.sort(key=lambda entry: (_STATE_ORDER[entry["status"]["state"]],
                                      _PRIORITY_ORDER[entry["status"]["priority"]]
                                      if entry["status"]["state"] == "to_read" else 0))
        return {"items": items[:limit], "total": len(items), "truncated": len(items) > limit,
                "counts": counts, "states": list(states)}

    def _queueable(self, entity_id: str) -> str:
        entity = self.store.entity(entity_id)
        if entity["type_key"] not in QUEUEABLE:
            raise DevosError("invalid_input", "Only repositories, papers, models, datasets, packages, "
                                              "and tools can be queued.")
        return str(entity["id"])

    def _active(self, entity_id: str) -> dict[str, Any] | None:
        rows = self.store.all("SELECT id,value_json FROM claims WHERE entity_id=? AND predicate=? "
                              "AND origin='manual' AND state='active'", (entity_id, STATUS))
        statuses = [{**value, "claim_id": row["id"]} for row in rows
                    if (value := self._value(row["value_json"])) is not None]
        return max(statuses, key=lambda status: status["set_at"]) if statuses else None

    @staticmethod
    def _value(raw: str) -> dict[str, Any] | None:
        value = json.loads(raw)
        if (not isinstance(value, dict) or value.get("state") not in STATES
                or value.get("priority") not in PRIORITIES or not isinstance(value.get("set_at"), str)):
            return None
        return value
