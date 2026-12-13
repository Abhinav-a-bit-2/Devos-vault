"""Change inbox: meaningful differences between what a source said before and after a refresh.

Detection runs inside ``IngestService._persist``, in the same transaction that supersedes and
writes a scope's claims, so an event exists exactly when the claims changed. Only scopes that
reconcile (fresh, revalidated, or replayed, and not older than the current head) are compared, and
only when the scope had a head before, so a first import or a cached read never reports a change.

Rules for v1 (docs/roadmap.md, P1):

- Volatile metadata keys (stars, forks, downloads, likes, lastModified, the HF revision sha) and new
  revisions (commit SHAs) are ignored; pinned reports show revision drift instead.
- ``major``: name, description, license, archived, base model, datasets, pipeline tag, arXiv
  version, any added or removed link, and README or card edits above a size threshold.
- ``minor``: every other change.

Text diffs are computed when an event is shown, not stored; the claims hold both versions.
"""

from __future__ import annotations

import difflib
import json
from typing import Any

from devos.core import DevosError
from devos.decisions import decision_links, flag as flag_decisions
from devos.ports import Storage

# "sha" is the Hugging Face revision: like a new commit, it shows in pinned reports, not the inbox.
VOLATILE_KEYS = frozenset({"stargazers_count", "forks_count", "downloads", "likes", "lastModified", "sha"})
MAJOR_KEYS = frozenset({"license", "archived", "pipeline_tag", "version", "card_data.base_model",
                        "card_data.datasets", "card_data.license", "card_data.base_model_relation"})
MAJOR_PREDICATES = frozenset({"name", "description"})
TEXT_PREDICATES = frozenset({"readme", "body"})
# A new commit or revision is not news by itself (Abhinav chose: reports only). Pinned reports show
# "newer revision observed"; README and metadata edits still produce events.
IGNORED_PREDICATES = frozenset({"revision"})
# A README edit is major when it touches at least this many lines, or this share of the file.
README_MAJOR_LINES = 20
README_MAJOR_SHARE = 0.10
STATES = ("unread", "seen", "dismissed")
SIGNIFICANCE = ("major", "minor")
MAX_DIFF_LINES = 400


def _flatten(metadata: Any) -> dict[str, Any]:
    if not isinstance(metadata, dict):
        return {}
    flat: dict[str, Any] = {}
    for key, value in metadata.items():
        if key == "card_data" and isinstance(value, dict):
            flat.update({f"card_data.{inner}": item for inner, item in value.items()})
        else:
            flat[key] = value
    return flat


def metadata_changes(old: Any, new: Any) -> list[dict[str, Any]]:
    """Changed metadata keys, without volatile counters. Values are kept as they are."""
    before, after = _flatten(old), _flatten(new)
    changes = []
    for key in sorted(set(before) | set(after)):
        if key.split(".")[-1] in VOLATILE_KEYS or before.get(key) == after.get(key):
            continue
        changes.append({"key": key, "old": before.get(key), "new": after.get(key)})
    return changes


def text_stats(old: str, new: str) -> dict[str, int]:
    old_lines, new_lines = old.splitlines(), new.splitlines()
    added = removed = 0
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes():
        if tag != "equal":
            removed += i2 - i1
            added += j2 - j1
    return {"lines_added": added, "lines_removed": removed, "old_lines": len(old_lines), "new_lines": len(new_lines),
            "old_chars": len(old), "new_chars": len(new)}


def _text_major(stats: dict[str, int]) -> bool:
    touched = max(stats["lines_added"], stats["lines_removed"])
    return touched >= README_MAJOR_LINES or touched >= README_MAJOR_SHARE * max(stats["old_lines"], 1)


def detect(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Compare a scope's active claims before and after a refresh. Returns event drafts.

    Each draft has entity_id or edge context, predicate, kind, old/new claim IDs, significance, and
    detail. Unchanged values keep their claim ID (claim keys include the value), so equal IDs mean
    no change.
    """
    events: list[dict[str, Any]] = []
    old_values = {row["predicate"]: row for row in before if row["entity_id"]}
    new_values = {row["predicate"]: row for row in after if row["entity_id"]}
    for predicate in sorted(set(old_values) | set(new_values)):
        if predicate in IGNORED_PREDICATES:
            continue
        old, new = old_values.get(predicate), new_values.get(predicate)
        if old and new and old["id"] == new["id"]:
            continue
        kind = "changed" if old and new else "added" if new else "removed"
        detail: dict[str, Any] = {}
        significance = "major" if predicate in MAJOR_PREDICATES else "minor"
        if predicate == "metadata":
            keys = metadata_changes(old["value"] if old else {}, new["value"] if new else {})
            if not keys:
                continue  # Only volatile counters moved.
            detail["keys"] = keys
            if any(change["key"] in MAJOR_KEYS for change in keys):
                significance = "major"
        elif predicate in TEXT_PREDICATES:
            stats = text_stats(str(old["value"]) if old else "", str(new["value"]) if new else "")
            detail.update(stats)
            if kind != "changed" or _text_major(stats):
                significance = "major"
        entity_id = (new or old or {})["entity_id"]
        events.append({"entity_id": entity_id, "predicate": predicate, "kind": kind, "significance": significance,
                       "old_claim_id": old["id"] if old else None, "new_claim_id": new["id"] if new else None,
                       "detail": detail})
    old_edges = {row["edge_id"]: row for row in before if row["edge_id"]}
    new_edges = {row["edge_id"]: row for row in after if row["edge_id"]}
    removed = [old_edges[key] for key in sorted(set(old_edges) - set(new_edges))]
    added = {key: new_edges[key] for key in sorted(set(new_edges) - set(old_edges))}
    for old in removed:
        # Same link with different qualifiers (for example a new version specifier) is one change.
        twin = next((key for key, row in added.items()
                     if row["relation_key"] == old["relation_key"] and row["object_id"] == old["object_id"]), None)
        new = added.pop(twin) if twin else None
        events.append(_edge_event(old, new))
    for new in added.values():
        events.append(_edge_event(None, new))
    return events


def _edge_event(old: dict[str, Any] | None, new: dict[str, Any] | None) -> dict[str, Any]:
    row = new or old
    assert row
    detail = {"relation": row["relation_key"], "object_id": row["object_id"],
              "qualifiers": row["qualifiers"] or {}}
    if old and new:
        detail["old_qualifiers"] = old["qualifiers"] or {}
    return {"entity_id": None, "edge_id": row["edge_id"], "predicate": row["relation_key"],
            "kind": "changed" if old and new else "added" if new else "removed",
            "significance": "minor" if old and new else "major",
            "old_claim_id": old["id"] if old else None, "new_claim_id": new["id"] if new else None,
            "detail": detail}


def _short(value: Any, limit: int = 60) -> str:
    if isinstance(value, str):
        text = value
    elif isinstance(value, list) and all(isinstance(item, str) for item in value):
        text = ", ".join(value) or "none"
    elif isinstance(value, dict) and isinstance(value.get("spdx_id") or value.get("name"), str):
        text = value.get("spdx_id") or value["name"]  # GitHub license objects
    else:
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def summarize(event: dict[str, Any], other_name: str | None = None) -> str:
    """One readable line for an event, such as 'license changed: MIT → Apache-2.0'."""
    predicate, kind, detail = event["predicate"], event["kind"], event["detail"]
    if event.get("edge_id"):
        label = predicate.replace("_", " ")
        target = other_name or detail.get("object_id", "an item")
        if kind == "added":
            return f"New link: {label} {target}"
        if kind == "removed":
            return f"Link removed: {label} {target}"
        return f"Link details changed: {label} {target}"
    if predicate == "metadata":
        keys = detail.get("keys", [])
        if len(keys) == 1:
            change = keys[0]
            name = change["key"].removeprefix("card_data.").replace("_", " ")
            if change["old"] is None:
                return f"{name} added: {_short(change['new'])}"
            if change["new"] is None:
                return f"{name} removed (was {_short(change['old'])})"
            return f"{name} changed: {_short(change['old'])} → {_short(change['new'])}"
        names = [change["key"].removeprefix("card_data.").replace("_", " ") for change in keys]
        return "Metadata changed: " + ", ".join(names[:4]) + (f" and {len(names) - 4} more" if len(names) > 4 else "")
    if predicate in TEXT_PREDICATES:
        noun = "README" if predicate == "readme" else "Body"
        if kind != "changed":
            return f"{noun} {kind}"
        return f"{noun} changed (+{detail.get('lines_added', 0)} −{detail.get('lines_removed', 0)} lines)"
    noun = predicate.replace("_", " ")
    return f"{noun.capitalize()} {kind}"


class ChangeService:
    """List, show, and triage change events. Writes only the event's state."""

    def __init__(self, store: Storage):
        self.store = store

    def list_changes(self, *, states: tuple[str, ...] = ("unread", "seen"), significance: str | None = None,
             entity_id: str | None = None, limit: int = 50, offset: int = 0,
             within: tuple[str, tuple[Any, ...]] | None = None) -> dict[str, Any]:
        """Changes, newest first. ``within`` is a project scope clause on ``c.entity_id`` (projects.scope_clause)."""
        if not states or set(states) - set(STATES):
            raise DevosError("invalid_input", "Change state must be unread, seen, or dismissed.")
        if significance is not None and significance not in SIGNIFICANCE:
            raise DevosError("invalid_input", "Significance must be major or minor.")
        if not 1 <= limit <= 200 or offset < 0:
            raise DevosError("invalid_input", "Limit must be from 1 to 200 and offset nonnegative.")
        ids: list[str] | None = None
        if entity_id is not None:
            ids = self.store.merged_ids(self.store.entity(entity_id)["id"])
        where = [f"c.state IN ({','.join('?' for _ in states)})"]
        args: list[Any] = list(states)
        if significance:
            where.append("c.significance=?")
            args.append(significance)
        if ids is not None:
            where.append(f"c.entity_id IN ({','.join('?' for _ in ids)})")
            args.extend(ids)
        clause = " AND ".join(where)
        if within and within[0]:
            clause += within[0]
            args.extend(within[1])
        total = self.store.one(f"SELECT count(*) AS n FROM change_events c WHERE {clause}", tuple(args))["n"]
        rows = self.store.all(f"SELECT c.* FROM change_events c WHERE {clause} "
                              "ORDER BY c.detected_at DESC,c.rowid DESC LIMIT ? OFFSET ?", (*args, limit, offset))
        return {"items": [self._present(row) for row in rows], "total": total, "limit": limit, "offset": offset,
                "counts": self.counts()}

    def counts(self) -> dict[str, int]:
        row = self.store.one("SELECT count(*) AS unread, coalesce(sum(significance='major'),0) AS major "
                             "FROM change_events WHERE state='unread'")
        return {"unread": row["unread"], "unread_major": row["major"]}

    def show(self, change_id: str, *, mark_seen: bool = False) -> dict[str, Any]:
        """An event with old and new evidence, a text diff where useful, and affected items."""
        if mark_seen:
            with self.store.transaction():
                self.store.execute("UPDATE change_events SET state='seen' WHERE id=? AND state='unread'", (change_id,))
        row = self._get(change_id)
        event = self._present(row)
        old = self._claim(row["old_claim_id"])
        new = self._claim(row["new_claim_id"])
        event["old"], event["new"] = old, new
        if row["predicate"] in TEXT_PREDICATES or row["predicate"] == "description":
            old_text = str(old["value"]) if old else ""
            new_text = str(new["value"]) if new else ""
            lines = list(difflib.unified_diff(old_text.splitlines(), new_text.splitlines(), "before", "after",
                                              lineterm="", n=2))
            event["diff"] = lines[:MAX_DIFF_LINES]
            event["diff_truncated"] = len(lines) > MAX_DIFF_LINES
        from devos.services import VaultService  # services imports this module

        impact = VaultService(self.store).impact(event["entity"]["id"], depth=3, limit=50)
        event["affected"] = [node for node in impact["nodes"] if node["depth"] > 0]
        event["affected_truncated"] = impact["truncated"]
        return event

    def set_state(self, change_ids: list[str], state: str) -> dict[str, Any]:
        if state not in STATES:
            raise DevosError("invalid_input", "Change state must be unread, seen, or dismissed.")
        if not change_ids:
            raise DevosError("invalid_input", "Name at least one change.")
        with self.store.transaction():
            for change_id in dict.fromkeys(change_ids):
                self._get(change_id)
                self.store.execute("UPDATE change_events SET state=? WHERE id=?", (state, change_id))
        return {"updated": len(set(change_ids)), "state": state, "counts": self.counts()}

    def mark_all_seen(self, *, entity_id: str | None = None) -> dict[str, Any]:
        with self.store.transaction():
            if entity_id is None:
                cursor = self.store.execute("UPDATE change_events SET state='seen' WHERE state='unread'")
            else:
                ids = self.store.merged_ids(self.store.entity(entity_id)["id"])
                cursor = self.store.execute(
                    f"UPDATE change_events SET state='seen' WHERE state='unread' AND entity_id IN ({','.join('?' for _ in ids)})",
                    tuple(ids))
        return {"updated": cursor.rowcount, "state": "seen", "counts": self.counts()}

    def present_id(self, change_id: str) -> dict[str, Any] | None:
        row = self.store.one("SELECT * FROM change_events WHERE id=?", (change_id,))
        return self._present(row) if row else None

    def _get(self, change_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT * FROM change_events WHERE id=?", (change_id,))
        if not row:
            raise DevosError("not_found", "Change not found.")
        return row

    def _claim(self, claim_id: str | None) -> dict[str, Any] | None:
        if not claim_id:
            return None
        rows = self.store.claims_with_provenance(claim_id=claim_id, state=None)
        return rows[0] if rows else None

    def _brief(self, entity_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT e.id,e.type_key,v.name,v.canonical_url FROM entities e "
                             "JOIN entity_views v ON v.entity_id=e.id WHERE e.id=?", (self.store.canonical_id(entity_id),))
        return row or {"id": entity_id, "type_key": "note", "name": entity_id, "canonical_url": None}

    def _present(self, row: dict[str, Any]) -> dict[str, Any]:
        detail = json.loads(row["detail_json"])
        other = None
        if row["edge_id"] and isinstance(detail.get("object_id"), str):
            other = self._brief(detail["object_id"])
        event = {"id": row["id"], "entity": self._brief(row["entity_id"]), "edge_id": row["edge_id"],
                 "predicate": row["predicate"], "kind": row["kind"], "significance": row["significance"],
                 "state": row["state"], "detected_at": row["detected_at"], "old_claim_id": row["old_claim_id"],
                 "new_claim_id": row["new_claim_id"], "attempt_id": row["attempt_id"], "detail": detail,
                 "other": other}
        event["summary"] = summarize(event, other["name"] if other else None)
        event["decisions"] = decision_links(self.store, row["id"])
        return event


def record(store: Storage, before: list[dict[str, Any]], after: list[dict[str, Any]], *, entity_id: str,
           source_id: str, attempt_id: str) -> int:
    """Detect and store events for one scope, flagging decisions they affect. Callers own the transaction."""
    drafts = detect(before, after)
    for draft in drafts:
        event = {**draft, "entity_id": draft["entity_id"] or entity_id, "source_id": source_id, "attempt_id": attempt_id}
        flag_decisions(store, store.record_change(event), event)
    return len(drafts)

