"""Projects: a lightweight scope over the vault, not a separate vault.

A project is an entity of type ``project``. Its name and goal are manual claims (``name`` and
``description``), so they get history, search, export, and merge like any other item. Status,
colour, and sort order live in ``project_state``.

What an item *is* stays on the item (entities, claims, snapshots, shared by every project). What an
item *means to this project* lives on the membership:

- ``project_events`` is the append-only history: every membership change, rename, archive,
  decision state change, and experiment log, with an actor and a time. Rows are never updated or
  deleted (SQLite triggers refuse it).
- ``project_members`` is the current state, a projection of those events written in the same
  transaction. ``rebuild_members`` recomputes it from the log alone.

Membership intervals derived from the log answer "was this paper in the project when its README
changed?", so the timeline shows source updates only for periods when the item was a member.

Visibility modes (``SCOPES``): ``project`` shows members only, ``related`` adds every item one link
away from a member, and ``vault`` applies no filter.
"""

from __future__ import annotations

import json
from typing import Any

from devos.core import DevosError, canonical, utcnow
from devos.ports import Storage

ACTOR = "local-user"
SCOPES = ("project", "related", "vault")
ROLES = ("source", "reference", "output")
STATUSES = ("active", "archived")
COLORS = ("blue", "green", "amber", "purple", "rose", "teal", "slate")
RESEARCH_TYPES = ("paper", "repository", "hf_model", "hf_dataset", "package", "tool", "web_page", "note")
# Things that hold no project context of their own and cannot be members.
NOT_MEMBERS = frozenset({"project", "topic"})
MAX_NAME = 200
MAX_GOAL = 5000
MAX_NOTE = 5000
MAX_TAGS = 20
MAX_TAG = 40
MAX_BULK = 200

# Event kinds that change the member projection. Everything else is history only.
_MEMBER_KINDS = ("member_added", "member_removed", "role_changed", "note_changed", "member_merged")


def _text(value: Any, name: str, limit: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str) or len(value) > limit:
        raise DevosError("invalid_input", f"{name} must be text of at most {limit} characters.")
    value = value.strip()
    if required and not value:
        raise DevosError("invalid_input", f"{name} is required.")
    return value


def _role(role: str | None) -> str | None:
    if role in (None, ""):
        return None
    if role not in ROLES:
        raise DevosError("invalid_input", "Role must be source, reference, or output.")
    return role


def _tags(tags: list[str] | None) -> list[str]:
    if tags is None:
        return []
    if not isinstance(tags, list) or len(tags) > MAX_TAGS:
        raise DevosError("invalid_input", f"A membership can hold at most {MAX_TAGS} tags.")
    clean: list[str] = []
    for tag in tags:
        if not isinstance(tag, str) or not tag.strip() or len(tag.strip()) > MAX_TAG:
            raise DevosError("invalid_input", f"Each tag must be nonempty text of at most {MAX_TAG} characters.")
        if tag.strip() not in clean:
            clean.append(tag.strip())
    return clean


def check_scope(scope: str) -> str:
    if scope not in SCOPES:
        raise DevosError("invalid_input", "Scope must be project, related, or vault.")
    return scope


def scope_clause(project_id: str | None, scope: str, column: str) -> tuple[str, tuple[Any, ...]]:
    """An ``AND column IN (...)`` filter for a visibility mode; empty for the whole vault.

    ``related`` is the members plus their immediate neighbours over active links (one hop).
    """
    check_scope(scope)
    if project_id is None or scope == "vault":
        return "", ()
    members = "SELECT entity_id FROM project_members WHERE project_id=?"
    if scope == "project":
        return f" AND {column} IN ({members})", (project_id,)
    hop = ("SELECT e.{other} FROM edges e JOIN claims c ON c.edge_id=e.id AND c.state='active' "
           "JOIN project_members m ON m.entity_id=e.{this} WHERE m.project_id=?")
    related = " UNION ".join((members, hop.format(other="object_id", this="subject_id"),
                              hop.format(other="subject_id", this="object_id")))
    return f" AND {column} IN ({related}) AND {column}<>?", (project_id, project_id, project_id, project_id)


def log(store: Storage, project_id: str, kind: str, *, entity_id: str | None = None,
        payload: dict[str, Any] | None = None, actor: str = ACTOR, at: str | None = None) -> int:
    """Append one event. Callers own the transaction."""
    cursor = store.execute("INSERT INTO project_events (project_id,entity_id,kind,actor,at,payload_json) "
                           "VALUES (?,?,?,?,?,?)",
                           (project_id, entity_id, kind, actor, at or utcnow(), canonical(payload or {})))
    store.execute("UPDATE entities SET updated_at=? WHERE id=?", (utcnow(), project_id))
    return int(cursor.lastrowid)


def add_member(store: Storage, project_id: str, entity_id: str, *, role: str | None = None, note: str = "",
               tags: list[str] | None = None, actor: str = ACTOR) -> bool:
    """Add a live item to a project unless it is already a member. Callers own the transaction."""
    entity = store.entity(entity_id)
    entity_id = entity["id"]
    if entity["type_key"] in NOT_MEMBERS:
        raise DevosError("invalid_input", "Projects and topics cannot be added to a project.")
    if store.one("SELECT 1 FROM project_members WHERE project_id=? AND entity_id=?", (project_id, entity_id)):
        return False
    role, note, tags = _role(role), _text(note, "Project note", MAX_NOTE), _tags(tags)
    now = utcnow()
    log(store, project_id, "member_added", entity_id=entity_id, payload={"role": role, "note": note, "tags": tags},
        actor=actor, at=now)
    store.execute("INSERT INTO project_members VALUES (?,?,?,?,?,?,?)",
                  (project_id, entity_id, role, note, canonical(tags), now, actor))
    return True


def projects_of(store: Storage, entity_id: str) -> list[str]:
    return [row["project_id"] for row in store.all(
        "SELECT project_id FROM project_members WHERE entity_id=? ORDER BY project_id", (entity_id,))]


def log_for_member(store: Storage, entity_id: str, kind: str, payload: dict[str, Any]) -> None:
    """Record an event on an item in every project that holds it. Callers own the transaction."""
    for project_id in projects_of(store, store.canonical_id(entity_id)):
        log(store, project_id, kind, entity_id=store.canonical_id(entity_id), payload=payload)


def follow_merge(store: Storage, survivor: str, redirected: str) -> None:
    """Keep memberships when two items merge. Callers own the transaction.

    Only ``project_members`` is rewritten; the event log keeps the original IDs and a
    ``member_merged`` event records the redirect.
    """
    for row in store.all("SELECT * FROM project_members WHERE entity_id=? ORDER BY project_id", (redirected,)):
        project_id = row["project_id"]
        kept = store.one("SELECT * FROM project_members WHERE project_id=? AND entity_id=?", (project_id, survivor))
        log(store, project_id, "member_merged", entity_id=redirected, payload={"into": survivor})
        if kept:
            # The survivor keeps its own context; it gains the other's where it had none.
            tags = _merge_tags(kept["tags_json"], row["tags_json"])
            store.execute("UPDATE project_members SET role=COALESCE(role,?),note=CASE WHEN note='' THEN ? ELSE note END,"
                          "tags_json=?,added_at=min(added_at,?) WHERE project_id=? AND entity_id=?",
                          (row["role"], row["note"], canonical(tags), row["added_at"], project_id, survivor))
            store.execute("DELETE FROM project_members WHERE project_id=? AND entity_id=?", (project_id, redirected))
        else:
            store.execute("UPDATE project_members SET entity_id=? WHERE project_id=? AND entity_id=?",
                          (survivor, project_id, redirected))


def _merge_tags(first: str, second: str) -> list[str]:
    tags = list(json.loads(first))
    tags.extend(tag for tag in json.loads(second) if tag not in tags)
    return tags[:MAX_TAGS]


def replay(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The member projection computed from events alone, keyed by entity ID."""
    members: dict[str, dict[str, Any]] = {}
    for event in events:
        kind, entity_id = event["kind"], event["entity_id"]
        if kind not in _MEMBER_KINDS or entity_id is None:
            continue
        payload = json.loads(event["payload_json"])
        if kind == "member_added":
            members[entity_id] = {"entity_id": entity_id, "role": payload.get("role"), "note": payload.get("note", ""),
                                  "tags": payload.get("tags", []), "added_at": event["at"], "added_by": event["actor"]}
        elif kind == "member_removed":
            members.pop(entity_id, None)
        elif kind == "role_changed" and entity_id in members:
            members[entity_id]["role"] = payload.get("role")
        elif kind == "note_changed" and entity_id in members:
            members[entity_id]["note"] = payload.get("note", "")
            members[entity_id]["tags"] = payload.get("tags", [])
        elif kind == "member_merged" and entity_id in members:
            gone, into = members.pop(entity_id), payload["into"]
            if into in members:
                kept = members[into]
                kept["role"] = kept["role"] or gone["role"]
                kept["note"] = kept["note"] or gone["note"]
                kept["tags"] = (kept["tags"] + [t for t in gone["tags"] if t not in kept["tags"]])[:MAX_TAGS]
                kept["added_at"] = min(kept["added_at"], gone["added_at"])
            else:
                members[into] = {**gone, "entity_id": into}
    return members


class ProjectService:
    def __init__(self, store: Storage):
        from devos.services import VaultService  # services imports this module's helpers

        self.store = store
        self.vault = VaultService(store)

    # Writes

    def create(self, name: str, *, goal: str | None = None, color: str | None = None) -> dict[str, Any]:
        name = _text(name, "Project name", MAX_NAME, required=True)
        goal = _text(goal, "Goal", MAX_GOAL)
        color = self._color(color) if color else COLORS[self._count() % len(COLORS)]
        with self.store.transaction():
            project_id = self.vault._new_entity("project")
            self.vault._claim(entity_id=project_id, predicate="name", value=name)
            if goal:
                self.vault._claim(entity_id=project_id, predicate="description", value=goal)
            order = self.store.one("SELECT COALESCE(max(sort_order),0)+1 AS n FROM project_state")["n"]
            self.store.execute("INSERT INTO project_state (project_id,status,color,sort_order) VALUES (?,'active',?,?)",
                               (project_id, color, order))
            log(self.store, project_id, "project_created", payload={"name": name})
            self.store.rebuild_view(project_id)
        return self.summary(project_id)

    def edit(self, project: str, *, name: str | None = None, goal: str | None = None,
             color: str | None = None) -> dict[str, Any]:
        project_id = self.resolve(project)
        values: dict[str, Any] = {}
        if name is not None:
            values["name"] = _text(name, "Project name", MAX_NAME, required=True)
        if goal is not None:
            values["description"] = _text(goal, "Goal", MAX_GOAL)
        with self.store.transaction():
            old = self.store.entity(project_id)["values"]
            for predicate, value in values.items():
                if old.get(predicate, "") == value:
                    continue
                self.store.execute("UPDATE claims SET state='superseded' WHERE entity_id=? AND predicate=? "
                                   "AND origin='manual' AND state='active'", (project_id, predicate))
                if value:
                    self.vault._claim(entity_id=project_id, predicate=predicate, value=value)
                log(self.store, project_id, "project_renamed",
                    payload={"field": "name" if predicate == "name" else "goal", "from": old.get(predicate, ""),
                             "to": value})
            if color is not None:
                self.store.execute("UPDATE project_state SET color=? WHERE project_id=?", (self._color(color), project_id))
            self.store.rebuild_view(project_id)
        return self.summary(project_id)

    def archive(self, project: str, *, archived: bool = True) -> dict[str, Any]:
        project_id = self.resolve(project)
        with self.store.transaction():
            status = self._state(project_id)["status"]
            if (status == "archived") != archived:
                self.store.execute("UPDATE project_state SET status=?,archived_at=? WHERE project_id=?",
                                   ("archived" if archived else "active", utcnow() if archived else None, project_id))
                log(self.store, project_id, "project_archived" if archived else "project_unarchived")
        return self.summary(project_id)

    def add(self, project: str, entity_ids: list[str], *, role: str | None = None, note: str | None = None,
            tags: list[str] | None = None) -> dict[str, Any]:
        """Add items (bulk from a Library selection). Items already in the project keep their context."""
        if not entity_ids or len(entity_ids) > MAX_BULK:
            raise DevosError("invalid_input", f"Add from 1 to {MAX_BULK} items at a time.")
        project_id = self.resolve(project)
        added, already = [], []
        with self.store.transaction():
            self._writable(project_id)
            for entity_id in dict.fromkeys(entity_ids):
                canonical_id = self.store.entity(entity_id)["id"]
                if add_member(self.store, project_id, canonical_id, role=role, note=note or "", tags=tags):
                    added.append(canonical_id)
                else:
                    already.append(canonical_id)
        return {"project": self.summary(project_id), "added": added, "already": already}

    def remove(self, project: str, entity_id: str, *, reason: str | None = None) -> dict[str, Any]:
        """Take an item out of a project. The item itself is never deleted."""
        project_id = self.resolve(project)
        reason = _text(reason, "Reason", MAX_NOTE)
        with self.store.transaction():
            entity_id = self.store.canonical_id(entity_id)
            row = self.store.one("SELECT * FROM project_members WHERE project_id=? AND entity_id=?",
                                 (project_id, entity_id))
            if not row:
                raise DevosError("not_found", "That item is not in this project.")
            log(self.store, project_id, "member_removed", entity_id=entity_id, payload={"reason": reason})
            self.store.execute("DELETE FROM project_members WHERE project_id=? AND entity_id=?", (project_id, entity_id))
        return {"project": self.summary(project_id), "removed": entity_id}

    def update_member(self, project: str, entity_id: str, *, role: str | None = None, note: str | None = None,
                      tags: list[str] | None = None, clear_role: bool = False) -> dict[str, Any]:
        """Change what an item means to this project: its role, note, and project tags."""
        project_id = self.resolve(project)
        with self.store.transaction():
            entity_id = self.store.canonical_id(entity_id)
            row = self.store.one("SELECT * FROM project_members WHERE project_id=? AND entity_id=?",
                                 (project_id, entity_id))
            if not row:
                raise DevosError("not_found", "That item is not in this project; add it first.")
            if role is not None or clear_role:
                new_role = None if clear_role else _role(role)
                if new_role != row["role"]:
                    log(self.store, project_id, "role_changed", entity_id=entity_id,
                        payload={"role": new_role, "from": row["role"]})
                    self.store.execute("UPDATE project_members SET role=? WHERE project_id=? AND entity_id=?",
                                       (new_role, project_id, entity_id))
            if note is not None or tags is not None:
                new_note = row["note"] if note is None else _text(note, "Project note", MAX_NOTE)
                new_tags = json.loads(row["tags_json"]) if tags is None else _tags(tags)
                if new_note != row["note"] or new_tags != json.loads(row["tags_json"]):
                    log(self.store, project_id, "note_changed", entity_id=entity_id,
                        payload={"note": new_note, "tags": new_tags})
                    self.store.execute("UPDATE project_members SET note=?,tags_json=? WHERE project_id=? AND entity_id=?",
                                       (new_note, canonical(new_tags), project_id, entity_id))
        return self.membership(project_id, entity_id)

    def rebuild_members(self, project: str) -> dict[str, Any]:
        """Recompute project_members from the event log (a repair tool and a test oracle)."""
        project_id = self.resolve(project)
        with self.store.transaction():
            members = replay(self._events(project_id))
            self.store.execute("DELETE FROM project_members WHERE project_id=?", (project_id,))
            for item in members.values():
                self.store.execute("INSERT INTO project_members VALUES (?,?,?,?,?,?,?)",
                                   (project_id, item["entity_id"], item["role"], item["note"],
                                    canonical(item["tags"]), item["added_at"], item["added_by"]))
        return {"project": self.summary(project_id), "members": len(members)}

    # Reads

    def resolve(self, project: str) -> str:
        """A project by ID, or by exact name (case ignored) among projects with that name."""
        if not isinstance(project, str) or not project.strip():
            raise DevosError("invalid_input", "Name a project by its ID or name.")
        row = self.store.one("SELECT e.id,e.type_key FROM entities e WHERE e.id=?", (self.store.canonical_id(project),))
        if row:
            if row["type_key"] != "project":
                raise DevosError("invalid_input", "That item is not a project.")
            return str(row["id"])
        rows = self.store.all("SELECT e.id,s.status FROM entities e JOIN entity_views v ON v.entity_id=e.id "
                              "JOIN project_state s ON s.project_id=e.id WHERE e.type_key='project' "
                              "AND e.merged_into_id IS NULL AND lower(v.name)=lower(?) ORDER BY s.status,e.created_at",
                              (project.strip(),))
        if not rows:
            raise DevosError("not_found", f"No project named “{project.strip()}”. List them with: devos project list")
        live = [row for row in rows if row["status"] == "active"] or rows
        if len(live) > 1:
            raise DevosError("ambiguous", "Several projects have that name; use the project ID instead.")
        return str(live[0]["id"])

    def list_projects(self, *, include_archived: bool = False) -> dict[str, Any]:
        rows = self.store.all(
            "SELECT e.id FROM entities e JOIN project_state s ON s.project_id=e.id WHERE e.type_key='project' "
            "AND e.merged_into_id IS NULL AND (?=1 OR s.status='active') ORDER BY s.status,s.sort_order,e.created_at",
            (int(include_archived),))
        archived = self.store.one("SELECT count(*) AS n FROM project_state s JOIN entities e ON e.id=s.project_id "
                                  "WHERE s.status='archived' AND e.merged_into_id IS NULL")["n"]
        return {"items": [self.summary(row["id"]) for row in rows], "archived_count": archived}

    def summary(self, project: str) -> dict[str, Any]:
        project_id = self.resolve(project)
        entity = self.store.entity(project_id)
        state = self._state(project_id)
        counts = {key: 0 for key in ("members", "research", "decisions", "experiments", "reading")}
        for row in self.store.all("SELECT e.type_key,count(*) AS n FROM project_members m JOIN entities e "
                                  "ON e.id=m.entity_id WHERE m.project_id=? GROUP BY e.type_key", (project_id,)):
            counts["members"] += row["n"]
            if row["type_key"] == "decision":
                counts["decisions"] += row["n"]
            elif row["type_key"] == "experiment":
                counts["experiments"] += row["n"]
            elif row["type_key"] in RESEARCH_TYPES:
                counts["research"] += row["n"]
        counts["reading"] = len(self._reading_ids(project_id))
        last = self.store.one("SELECT max(at) AS at FROM project_events WHERE project_id=?", (project_id,))
        return {"id": project_id, "name": entity["values"].get("name", project_id),
                "goal": entity["values"].get("description") or "", "status": state["status"], "color": state["color"],
                "sort_order": state["sort_order"], "archived_at": state["archived_at"],
                "created_at": entity["created_at"], "updated_at": entity["updated_at"],
                "last_activity_at": last["at"] if last else None, "counts": counts}

    def home(self, project: str, *, limit: int = 8) -> dict[str, Any]:
        """Everything the project home shows: summary, decisions, experiments, and recent timeline."""
        from devos.decisions import DecisionService
        from devos.experiments import ExperimentService

        project_id = self.resolve(project)
        decided = DecisionService(self.store)
        decisions = [{**decided._summary(row["id"]), "membership": self._member_view(row)}
                     for row in self._member_rows(project_id, ("decision",))]
        decisions.sort(key=lambda item: item["updated_at"], reverse=True)
        decisions.sort(key=lambda item: (item["status"] != "needs_review", item["status"] == "retired"))
        experiments = ExperimentService(self.store).list_experiments(project=project_id, limit=200)["items"]
        return {"project": self.summary(project_id), "decisions": decisions, "experiments": experiments,
                "timeline": self.timeline(project_id, limit=limit)}

    def items(self, project: str, *, scope: str = "project", panel: str = "research", query: str = "",
              entity_type: str | None = None, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        """Items in a visibility mode for one panel (research or reading), each marked in or out of the project."""
        from devos.queue import ReadingQueue

        project_id = self.resolve(project)
        check_scope(scope)
        if panel not in ("research", "reading"):
            raise DevosError("invalid_input", "Panel must be research or reading.")
        if not 1 <= limit <= 200 or offset < 0:
            raise DevosError("invalid_input", "Limit must be from 1 to 200 and offset nonnegative.")
        if panel == "reading":
            states = ("reading", "to_read", "done")
            listed = ReadingQueue(self.store).list(states=states, limit=200,
                                                   entity_ids=self.scoped_ids(project_id, scope))
            rows = listed["items"]
            total, counts = listed["total"], listed["counts"]
            rows = rows[offset:offset + limit]
        else:
            types = (entity_type,) if entity_type else RESEARCH_TYPES
            if entity_type and entity_type not in RESEARCH_TYPES:
                raise DevosError("invalid_input", "Research shows papers, repositories, models, datasets, packages, "
                                                  "tools, and notes.")
            clause, args = scope_clause(project_id, scope, "e.id")
            marks = ",".join("?" for _ in types)
            where = f"e.merged_into_id IS NULL AND e.type_key IN ({marks}){clause}"
            params: list[Any] = [*types, *args]
            if query.strip():
                terms = " AND ".join('"' + term.replace('"', '""') + '"' for term in query.split())
                where += " AND e.id IN (SELECT entity_id FROM entity_search WHERE entity_search MATCH ?)"
                params.append(terms)
            total = self.store.one(f"SELECT count(*) AS n FROM entities e WHERE {where}", tuple(params))["n"]
            rows = self.store.all(
                f"SELECT e.id,e.type_key,v.name,v.description,v.canonical_url FROM entities e "
                f"JOIN entity_views v ON v.entity_id=e.id LEFT JOIN project_members m ON m.project_id=? "
                f"AND m.entity_id=e.id WHERE {where} ORDER BY m.entity_id IS NULL,e.updated_at DESC,e.id "
                f"LIMIT ? OFFSET ?", (project_id, *params, limit, offset))
            counts = None
        members = {row["entity_id"]: row for row in self.store.all(
            "SELECT * FROM project_members WHERE project_id=?", (project_id,))}
        items = []
        for row in rows:
            member = members.get(row["id"])
            items.append({**row, "in_project": member is not None,
                          "membership": self._member_view(member) if member else None})
        outside = 0
        if scope != "vault" and panel == "research":
            everything = self.items(project_id, scope="vault", panel="research", query=query,
                                    entity_type=entity_type, limit=1)["total"]
            outside = everything - total
        return {"items": items, "total": total, "outside": outside, "scope": scope, "panel": panel,
                "counts": counts, "limit": limit, "offset": offset}

    def scoped_ids(self, project_id: str | None, scope: str) -> set[str] | None:
        """IDs visible in a mode, or None for the whole vault."""
        clause, args = scope_clause(project_id, scope, "e.id")
        if not clause:
            return None
        return {row["id"] for row in self.store.all(
            f"SELECT e.id FROM entities e WHERE e.merged_into_id IS NULL{clause}", args)}

    def membership(self, project: str, entity_id: str) -> dict[str, Any]:
        project_id = self.resolve(project)
        row = self.store.one("SELECT * FROM project_members WHERE project_id=? AND entity_id=?",
                             (project_id, self.store.canonical_id(entity_id)))
        if not row:
            raise DevosError("not_found", "That item is not in this project.")
        return {"project": {"id": project_id, "name": self.summary(project_id)["name"]}, **self._member_view(row)}

    def memberships(self, entity_id: str) -> list[dict[str, Any]]:
        """Every project an item is in, with what it means there."""
        entity_id = self.store.entity(entity_id)["id"]
        rows = self.store.all(
            "SELECT m.*,v.name,s.status,s.color FROM project_members m JOIN entity_views v ON v.entity_id=m.project_id "
            "JOIN project_state s ON s.project_id=m.project_id WHERE m.entity_id=? ORDER BY s.status,v.name",
            (entity_id,))
        return [{"project": {"id": row["project_id"], "name": row["name"], "status": row["status"],
                             "color": row["color"]}, **self._member_view(row)} for row in rows]

    def timeline(self, project: str, *, limit: int = 50, before: int | None = None) -> dict[str, Any]:
        """Project events and source updates on items while they were members, newest first."""
        from devos.changes import ChangeService

        if not 1 <= limit <= 200:
            raise DevosError("invalid_input", "Timeline limit must be from 1 to 200.")
        project_id = self.resolve(project)
        events = self._events(project_id)
        entries: list[dict[str, Any]] = []
        names = self._names({event["entity_id"] for event in events if event["entity_id"]})
        logged = {(event["entity_id"], event["seq"] - 1) for event in events if event["kind"] == "experiment_logged"}
        for event in events:
            if event["kind"] == "member_added" and (event["entity_id"], event["seq"]) in logged:
                continue  # Logging an experiment adds it too; the timeline says it once.
            payload = json.loads(event["payload_json"])
            entries.append({"type": "event", "seq": event["seq"], "kind": event["kind"], "at": event["at"],
                            "actor": event["actor"], "entity": names.get(event["entity_id"]) if event["entity_id"] else None,
                            "payload": payload})
        changes = ChangeService(self.store)
        for entity_id, spans in self.intervals(project_id).items():
            ids = self.store.merged_ids(entity_id)
            marks = ",".join("?" for _ in ids)
            for row in self.store.all(f"SELECT id,detected_at FROM change_events WHERE entity_id IN ({marks}) "
                                      "ORDER BY detected_at", tuple(ids)):
                if any(start <= row["detected_at"] and (end is None or row["detected_at"] < end) for start, end in spans):
                    change = changes.present_id(row["id"])
                    if change:
                        entries.append({"type": "change", "seq": None, "kind": "source_updated",
                                        "at": row["detected_at"], "actor": "source", "entity": change["entity"],
                                        "payload": {"change_id": change["id"], "summary": change["summary"],
                                                    "significance": change["significance"]}})
        entries.sort(key=lambda entry: (entry["at"], entry["seq"] or 0), reverse=True)
        if before is not None:
            entries = entries[before:]
        return {"items": entries[:limit], "total": len(entries) + (before or 0),
                "next": (before or 0) + limit if len(entries) > limit else None}

    def intervals(self, project: str) -> dict[str, list[tuple[str, str | None]]]:
        """When each item (by its current ID) was a member: [(start, end or None), ...]."""
        project_id = self.resolve(project)
        spans: dict[str, list[list[Any]]] = {}
        alias: dict[str, str] = {}

        def current(entity_id: str) -> str:
            seen = set()
            while entity_id in alias and entity_id not in seen:
                seen.add(entity_id)
                entity_id = alias[entity_id]
            return entity_id

        for event in self._events(project_id):
            if event["entity_id"] is None or event["kind"] not in ("member_added", "member_removed", "member_merged"):
                continue
            entity_id = current(event["entity_id"])
            if event["kind"] == "member_added":
                spans.setdefault(entity_id, []).append([event["at"], None])
            elif event["kind"] == "member_removed":
                if spans.get(entity_id) and spans[entity_id][-1][1] is None:
                    spans[entity_id][-1][1] = event["at"]
            else:
                into = json.loads(event["payload_json"])["into"]
                alias[entity_id] = into
                spans.setdefault(into, []).extend(spans.pop(entity_id, []))
        return {self.store.canonical_id(key): [(start, end) for start, end in sorted(value, key=lambda s: s[0])]
                for key, value in spans.items()}

    # Helpers

    def _events(self, project_id: str) -> list[dict[str, Any]]:
        return self.store.all("SELECT * FROM project_events WHERE project_id=? ORDER BY seq", (project_id,))

    def _state(self, project_id: str) -> dict[str, Any]:
        state = self.store.one("SELECT * FROM project_state WHERE project_id=?", (project_id,))
        if not state:
            raise DevosError("invalid_vault", "Project state is missing.")
        return state

    def _writable(self, project_id: str) -> None:
        if self._state(project_id)["status"] == "archived":
            raise DevosError("invalid_input", "This project is archived. Restore it before adding items.")

    def _count(self) -> int:
        return int(self.store.one("SELECT count(*) AS n FROM project_state")["n"])

    @staticmethod
    def _color(color: str) -> str:
        if color not in COLORS:
            raise DevosError("invalid_input", f"Colour must be one of: {', '.join(COLORS)}.")
        return color

    def _reading_ids(self, project_id: str) -> set[str]:
        rows = self.store.all("SELECT DISTINCT c.entity_id FROM claims c JOIN project_members m ON m.entity_id=c.entity_id "
                              "WHERE m.project_id=? AND c.predicate='status' AND c.origin='manual' AND c.state='active'",
                              (project_id,))
        return {row["entity_id"] for row in rows}

    def _member_rows(self, project_id: str, types: tuple[str, ...]) -> list[dict[str, Any]]:
        marks = ",".join("?" for _ in types)
        return self.store.all(f"SELECT m.*,e.id FROM project_members m JOIN entities e ON e.id=m.entity_id "
                              f"WHERE m.project_id=? AND e.type_key IN ({marks}) ORDER BY m.added_at",
                              (project_id, *types))

    @staticmethod
    def _member_view(row: dict[str, Any]) -> dict[str, Any]:
        return {"entity_id": row["entity_id"], "role": row["role"], "note": row["note"],
                "tags": json.loads(row["tags_json"]), "added_at": row["added_at"], "added_by": row["added_by"]}

    def _names(self, entity_ids: set[str]) -> dict[str, dict[str, Any]]:
        names: dict[str, dict[str, Any]] = {}
        for entity_id in entity_ids:
            canonical_id = self.store.canonical_id(entity_id)
            row = self.store.one("SELECT e.id,e.type_key,v.name FROM entities e JOIN entity_views v ON v.entity_id=e.id "
                                 "WHERE e.id=?", (canonical_id,))
            names[entity_id] = ({"id": row["id"], "type_key": row["type_key"], "name": row["name"]} if row
                                else {"id": entity_id, "type_key": None, "name": entity_id})
        return names
