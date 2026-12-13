"""Read-only, evidence-aware agent access to a vault over MCP (stdio).

Every tool answers with the same envelope so an agent can cite what it uses:

    {"facts": [...], "conflicts": [...], "missing": [...], "as_of": "...", ...tool-specific keys}

``facts`` carry the claim ID, origin, source URL, snapshot dates, and exact locator. ``conflicts``
are open identity reviews touching the entities in the answer. ``missing`` lists what the vault
knows it does not have (fetch warnings, incomplete scopes, items never imported).

``AgentReader`` holds the logic and needs only the standard library. ``create_server`` wraps it
with the optional ``mcp`` extra. The vault is opened read-only for every call, so an agent can
never write to or upgrade it, and each answer sees the latest committed data.
"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable

from devos import __version__
from devos.changes import STATES as CHANGE_STATES, ChangeService
from devos.core import RELATIONS, DevosError, utcnow
from devos.decisions import DecisionService
from devos.experiments import ExperimentService
from devos.navigator import NavigatorService
from devos.ports import Storage
from devos.projects import ProjectService, check_scope, scope_clause
from devos.queue import STATES, ReadingQueue
from devos.reports import ReportService
from devos.reviews import ReviewService
from devos.services import VaultService
from devos.storage import SQLiteStore

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

LONG_TEXT = {"readme", "body"}
SCOPE_RULE = {"project": "items the user added to the project", "related": "project items plus everything one link "
              "away from them (not yet in the project)", "vault": "the whole vault, no filter"}
SHORT_TEXT_LIMIT = 2000
MAX_TEXT_LIMIT = 20000

INSTRUCTIONS = """\
Devos is the user's local research vault: GitHub repositories, arXiv papers, Hugging Face models
and datasets, packages, and their notes, with the evidence behind every value.

Every tool returns {facts, conflicts, missing, as_of} plus tool-specific keys.
- facts: each value with claim_id, origin (manual = the user's own edit, extracted = read from a
  source, inferred = mentioned by another item), source_url, observed_at (when the source was
  observed), and locator (where in the source). selected=true marks the value the vault shows.
- conflicts: open identity reviews (two entities may be the same item). Say so when you rely on one.
- missing: what the vault knows it lacks, such as a README that was not found.
- as_of: when this answer was read.
Cite source_url and observed_at when you repeat a fact. Use get_evidence(claim_id) for full
provenance. The vault is read-only here; ask the user to run devos to import or change items.
Long text (readme, body) is paged with text_offset and text_limit.
Projects group the user's work (list_projects, get_project, project_timeline). search, reading_queue,
and list_changes take project and scope (project, related, or vault) to answer within one project.
"""


def _check_range(name: str, value: int, low: int, high: int) -> None:
    if not low <= value <= high:
        raise DevosError("invalid_input", f"{name} must be from {low} to {high}.")


class AgentReader:
    """Evidence envelopes over a vault. Read-only: it never writes through the store."""

    def __init__(self, store: Storage):
        self.store = store
        self.vault = VaultService(store)

    # Tools

    def search(self, query: str, *, entity_type: str | None = None, limit: int = 10,
               offset: int = 0, project: str | None = None, scope: str = "project") -> dict[str, Any]:
        _check_range("limit", limit, 1, 50)
        check_scope(scope)
        if not query.strip():
            raise DevosError("invalid_input", "Search needs text; use get_entity when you have an ID.")
        page = self.vault.browse(query=query, entity_type=entity_type, limit=limit, offset=offset, project=project,
                                 scope=scope if project else "vault")
        items = [{"id": row["id"], "type": row["type_key"], "name": row["name"],
                  "description": self._cap(row["description"] or "")[0], "canonical_url": row["canonical_url"],
                  "connections": row["connections"], "reference_only": row["reference_only"]}
                 for row in page["items"]]
        missing = [f"{item['id']}: known only from links in other items; never imported"
                   for item in items if item["reference_only"]]
        extra: dict[str, Any] = {}
        if project:
            for item, row in zip(items, page["items"]):
                item["in_project"] = row.get("in_project", False)
            extra = {"project": ProjectService(self.store).resolve(project), "scope": scope,
                     "outside_scope": page["outside"]}
            if page["outside"]:
                missing.append(f"{page['outside']} more matches outside scope {scope}; pass scope=vault to see them")
        return self._envelope(facts=[], conflicts=self._conflicts({item["id"] for item in items}),
                              missing=missing, items=items, total=page["total"], limit=limit, offset=offset,
                              next_offset=offset + limit if offset + limit < page["total"] else None, **extra)

    def get_entity(self, entity_id: str, *, text_offset: int = 0, text_limit: int = 4000) -> dict[str, Any]:
        _check_range("text_limit", text_limit, 1, MAX_TEXT_LIMIT)
        if text_offset < 0:
            raise DevosError("invalid_input", "text_offset must be zero or more.")
        entity = self.store.entity(entity_id)
        canonical_id = entity["id"]
        selected = set(self.store.entity_view_claims(canonical_id).values())
        claims = self.store.claims_with_provenance(entity_id=canonical_id)
        facts: list[dict[str, Any]] = []
        text: dict[str, Any] = {}
        for claim in claims:
            fact = self._fact(claim, selected, text_offset=text_offset, text_limit=text_limit)
            if "text" in fact:
                text.setdefault(claim["predicate"], fact["text"])
            facts.append(fact)
        edges = self.store.active_edges(canonical_id, limit=101)
        summary = {"id": canonical_id, "type": entity["type_key"], "name": entity["values"].get("name", canonical_id),
                   "canonical_url": entity["values"].get("canonical_url"), "identifiers": entity["identifiers"],
                   "created_at": entity["created_at"], "updated_at": entity["updated_at"]}
        if "redirected_from" in entity:
            summary["redirected_from"] = entity["redirected_from"]
        return self._envelope(
            facts=facts, conflicts=self._conflicts({canonical_id}), missing=self._missing(canonical_id, claims),
            entity=summary, text=text, relations=[self._relation(edge) for edge in edges[:100]],
            relations_truncated=len(edges) > 100)

    def get_evidence(self, claim_id: str, *, text_offset: int = 0, text_limit: int = 4000) -> dict[str, Any]:
        _check_range("text_limit", text_limit, 1, MAX_TEXT_LIMIT)
        rows = self.store.claims_with_provenance(claim_id=claim_id, state=None)
        if not rows:
            raise DevosError("not_found", "Claim not found.")
        claim = rows[0]
        if claim["entity_id"]:
            entity_ids = {self.store.canonical_id(claim["entity_id"])}
            selected = set(self.store.entity_view_claims(claim["entity_id"]).values())
            siblings = self.store.claims_with_provenance(entity_id=claim["entity_id"], state=None)
            subject: dict[str, Any] = {"entity": self._brief(claim["entity_id"])}
        else:
            edge = self.store.one("SELECT * FROM edges WHERE id=?", (claim["edge_id"],))
            assert edge
            entity_ids = {edge["subject_id"], edge["object_id"]}
            selected = set()
            siblings = self.store.claims_with_provenance(edge_ids=[edge["id"]], state=None)
            subject = {"edge": {"id": edge["id"], "relation": edge["relation_key"],
                                "subject": self._brief(edge["subject_id"]), "object": self._brief(edge["object_id"]),
                                "qualifiers": json.loads(edge["qualifiers_json"])}}
        observations = self.store.claim_observations(claim_id, limit=50)
        history = [self._fact(row, selected, text_offset=0, text_limit=SHORT_TEXT_LIMIT) for row in siblings
                   if row["id"] != claim_id and row["predicate"] == claim["predicate"]][:20]
        missing = []
        if claim["origin"] == "manual":
            missing.append("manual value: entered by the user, no external source")
        if any(row["availability"] == "pruned" for row in observations):
            missing.append("raw snapshot body pruned; locators remain but the source text is not retained")
        return self._envelope(
            facts=[self._fact(claim, selected, text_offset=text_offset, text_limit=text_limit)],
            conflicts=self._conflicts(entity_ids), missing=missing, **subject,
            observations=observations, other_values=history)

    def neighbors(self, entity_id: str, *, relation: str | None = None, direction: str = "both",
                  limit: int = 50) -> dict[str, Any]:
        _check_range("limit", limit, 1, 200)
        if direction not in {"in", "out", "both"}:
            raise DevosError("invalid_input", "direction must be in, out, or both.")
        if relation is not None and relation not in RELATIONS:
            raise DevosError("invalid_input", f"Unknown relation. Use one of: {', '.join(sorted(RELATIONS))}.")
        root = self.store.entity(entity_id)["id"]
        edges = self.store.active_edges(root, relation=relation, direction=direction, limit=limit + 1)
        truncated, edges = len(edges) > limit, edges[:limit]
        relations = [self._relation(edge) for edge in edges]
        others = {edge["other_id"] for edge in edges}
        return self._envelope(
            facts=self._edge_facts([edge["id"] for edge in edges]), conflicts=self._conflicts({root} | others),
            missing=[], root=self._brief(root), relations=relations, truncated=truncated)

    def downstream_impact(self, entity_id: str, *, depth: int = 3, limit: int = 50) -> dict[str, Any]:
        result = self.vault.impact(entity_id, depth=depth, limit=limit)
        nodes = [{"id": node["id"], "type": node["type_key"], "name": node["name"],
                  "canonical_url": node["canonical_url"], "depth": node["depth"]} for node in result["nodes"]]
        edges = [{"edge_id": edge["id"], "subject_id": edge["subject_id"], "relation": edge["relation_key"],
                  "object_id": edge["object_id"]} for edge in result["edges"]]
        missing = []
        if result["truncated"]:
            missing.append("impact truncated: more downstream items exist; raise limit to see them")
        return self._envelope(
            facts=self._edge_facts([edge["edge_id"] for edge in edges]),
            conflicts=self._conflicts({node["id"] for node in nodes}), missing=missing,
            root=self._brief(result["root"]), nodes=nodes, edges=edges, truncated=result["truncated"],
            max_depth=depth, relations_followed=["depends_on", "fine_tuned_from", "derived_from"])

    def paper_trail(self, paper_id: str, *, depth: int = 3, limit: int = 50) -> dict[str, Any]:
        result = NavigatorService(self.store).trail(paper_id, depth=depth, limit=limit)
        groups: dict[str, list[dict[str, Any]]] = {}
        edge_ids: list[str] = []
        for key in ("implementations", "models", "datasets"):
            groups[key] = []
            for item in result[key]:
                edge_ids.extend(dict.fromkeys(e["edge_id"] for e in item["evidence"]))
                groups[key].append({"id": item["id"], "type": item["type_key"], "name": item["name"],
                                    "canonical_url": item["canonical_url"], "depth": item["depth"],
                                    "label": item["label"], "reason": item["reason"], "imported": item["imported"],
                                    "via": item["via"], "edge_ids": sorted({e["edge_id"] for e in item["evidence"]})})
        ids = {result["paper"]["id"], *(item["id"] for key in groups for item in groups[key])}
        return self._envelope(facts=self._edge_facts(list(dict.fromkeys(edge_ids))), conflicts=self._conflicts(ids),
                              missing=[gap["message"] for gap in result["missing"]], paper=result["paper"],
                              counts=result["counts"], truncated=result["truncated"], max_depth=depth,
                              label_rule={"confirmed": "a manual implements link, or the paper and the item link each other",
                                          "author_linked": "the paper links the item; the item does not link back",
                                          "mentioned": "only the item points at the paper"},
                              **groups)

    def list_reviews(self, *, state: str = "open", limit: int = 50) -> dict[str, Any]:
        _check_range("limit", limit, 1, 200)
        rows = ReviewService(self.store).list_reviews(state=state)
        reviews = [self._review(row) for row in rows[:limit]]
        return self._envelope(facts=[], conflicts=[], missing=[], reviews=reviews,
                              truncated=len(rows) > limit, state=state)

    def reading_queue(self, *, state: str = "active", limit: int = 20, project: str | None = None,
                      scope: str = "project") -> dict[str, Any]:
        _check_range("limit", limit, 1, 100)
        check_scope(scope)
        if state not in {"active", "all", *STATES}:
            raise DevosError("invalid_input", "state must be active, all, to_read, reading, or done.")
        states = ("reading", "to_read") if state == "active" else STATES if state == "all" else (state,)
        scoped = None
        if project:
            projects = ProjectService(self.store)
            scoped = projects.scoped_ids(projects.resolve(project), scope)
        result = ReadingQueue(self.store).list(states=states, limit=limit, entity_ids=scoped)
        facts = [{"predicate": "status", "value": {key: item["status"][key] for key in ("state", "priority", "set_at")},
                  "claim_id": item["status"]["claim_id"], "entity_id": item["id"], "origin": "manual",
                  "selected": True} for item in result["items"]]
        items = [{"id": item["id"], "type": item["type_key"], "name": item["name"],
                  "canonical_url": item["canonical_url"], "state": item["status"]["state"],
                  "priority": item["status"]["priority"], "since": item["status"]["set_at"]}
                 for item in result["items"]]
        return self._envelope(facts=facts, conflicts=self._conflicts({item["id"] for item in items}), missing=[],
                              items=items, counts=result["counts"], total=result["total"],
                              truncated=result["truncated"], state=state)

    def list_changes(self, *, state: str = "unread", significance: str | None = None,
                     entity_id: str | None = None, limit: int = 20, project: str | None = None,
                     scope: str = "project") -> dict[str, Any]:
        _check_range("limit", limit, 1, 100)
        check_scope(scope)
        if state not in {"active", "all", *CHANGE_STATES}:
            raise DevosError("invalid_input", "state must be unread, seen, dismissed, active, or all.")
        states = ("unread", "seen") if state == "active" else CHANGE_STATES if state == "all" else (state,)
        _, within = self._scope(project, scope)
        result = ChangeService(self.store).list_changes(states=states, significance=significance, entity_id=entity_id,
                                                limit=limit, within=within)
        facts: list[dict[str, Any]] = []
        changes = []
        for item in result["items"]:
            for role in ("old", "new"):
                claim_id = item[f"{role}_claim_id"]
                for claim in self.store.claims_with_provenance(claim_id=claim_id, state=None) if claim_id else []:
                    fact = self._fact(claim, set(), text_offset=0, text_limit=SHORT_TEXT_LIMIT)
                    fact.pop("selected")
                    fact.update(change_id=item["id"], role=role, entity_id=item["entity"]["id"])
                    if item["edge_id"]:
                        fact.update(predicate=item["predicate"], edge_id=claim["edge_id"])
                    facts.append(fact)
            changes.append({"change_id": item["id"], "entity": self._brief(item["entity"]["id"]),
                            "summary": item["summary"], "predicate": item["predicate"], "kind": item["kind"],
                            "significance": item["significance"], "state": item["state"],
                            "detected_at": item["detected_at"], "old_claim_id": item["old_claim_id"],
                            "new_claim_id": item["new_claim_id"], "detail": item["detail"],
                            "other": self._brief(item["other"]["id"]) if item["other"] else None})
        return self._envelope(facts=facts, conflicts=self._conflicts({c["entity"]["id"] for c in changes}),
                              missing=[], changes=changes, total=result["total"], counts=result["counts"],
                              truncated=result["total"] > len(changes), state=state)

    def get_decision(self, decision_id: str) -> dict[str, Any]:
        result = DecisionService(self.store).show(decision_id)
        facts: list[dict[str, Any]] = []
        evidence = []
        for item in result["evidence"]:
            for role, claim_id in (("pinned", item["claim_id"]), ("current", (item["current"] or {}).get("claim_id"))):
                if not claim_id or (role == "current" and claim_id == item["claim_id"]):
                    continue
                for claim in self.store.claims_with_provenance(claim_id=claim_id, state=None):
                    fact = self._fact(claim, set(), text_offset=0, text_limit=SHORT_TEXT_LIMIT)
                    fact.pop("selected")
                    fact.update(evidence_role=item["role"], pin=role, entity_id=(item["entity"] or {}).get("id"))
                    facts.append(fact)
            evidence.append({"claim_id": item["claim_id"], "role": item["role"], "note": item["note"],
                             "local": item["local"], "changed": item["changed"], "added_at": item["added_at"],
                             "current_claim_id": (item["current"] or {}).get("claim_id"), "change_id": item["change_id"],
                             "entity": self._brief(item["entity"]["id"]) if item["entity"] else None})
        missing = [f"evidence {item['claim_id']} changed and was later removed from its source"
                   for item in result["evidence"] if item["changed"] and not item["current"]]
        ids = {result["id"], *(entity["id"] for entity in result["chosen"] + result["rejected"])}
        decision = {key: result[key] for key in ("id", "title", "status", "context", "outcome", "created_at",
                                                 "updated_at", "reviewed_at")}
        return self._envelope(facts=facts, conflicts=self._conflicts(ids), missing=missing, decision=decision,
                              chosen=[self._brief(entity["id"]) for entity in result["chosen"]],
                              rejected=[self._brief(entity["id"]) for entity in result["rejected"]],
                              evidence=evidence,
                              flags=[{key: flag[key] for key in ("change_id", "reason", "summary", "detected_at")}
                                     for flag in result["flags"]])

    def decisions_for(self, entity_id: str, *, include_retired: bool = False) -> dict[str, Any]:
        rows = DecisionService(self.store).decisions_for(entity_id)
        if not include_retired:
            rows = [row for row in rows if row["status"] != "retired"]
        decisions = [{"id": row["id"], "title": row["title"], "status": row["status"],
                      "involvement": row["involvement"], "chosen": row["chosen_names"],
                      "evidence_count": row["evidence_count"], "open_flags": row["open_flags"],
                      "updated_at": row["updated_at"]} for row in rows]
        return self._envelope(facts=[], conflicts=self._conflicts({self.store.canonical_id(entity_id)}), missing=[],
                              entity=self._brief(entity_id), decisions=decisions)

    def describe_report(self, report_id: str) -> dict[str, Any]:
        result = ReportService(self.store).show(report_id)
        facts: list[dict[str, Any]] = []
        missing: list[str] = []
        reasons = {"not_pinned": "a version was seen but not pinned", "not_seen": "its source was read before Devos "
                   "kept versions; ask the user to run devos report refresh", "not_imported": "never imported",
                   "manual": "a manual item with no source to ask"}
        for item in result["items"]:
            if item["latest"]:
                for claim in self.store.claims_with_provenance(entity_id=item["entity"]["id"]):
                    if claim["predicate"] == "revision" and claim["origin"] == "extracted":
                        fact = self._fact(claim, set(), text_offset=0, text_limit=SHORT_TEXT_LIMIT)
                        fact.pop("selected")
                        fact["entity_id"] = item["entity"]["id"]
                        facts.append(fact)
            if item["status"] == "missing":
                missing.append(f"no pinned version for {item['entity']['name']} ({item['entity']['id']}): "
                               f"{reasons[item['missing_reason']]}")
        items = [{"entity": self._brief(item["entity"]["id"]), "role": item["role"], "status": item["status"],
                  "revision": item["revision"], "newest_seen": item["latest"], "pinned_at": item["pinned_at"],
                  "fetch": item["fetch"]} for item in result["items"]]
        report = {key: result[key] for key in ("id", "title", "description", "counts")}
        return self._envelope(facts=facts, conflicts=self._conflicts({i["entity"]["id"] for i in result["items"]}),
                              missing=missing, report=report, items=items,
                              last_export=result["exports"][0] if result["exports"] else None)

    def list_projects(self, *, include_archived: bool = False) -> dict[str, Any]:
        result = ProjectService(self.store).list_projects(include_archived=include_archived)
        projects = [{key: item[key] for key in ("id", "name", "goal", "status", "counts", "created_at",
                                                "last_activity_at")} for item in result["items"]]
        return self._envelope(facts=[], conflicts=[], missing=[], projects=projects,
                              archived_count=result["archived_count"])

    def get_project(self, project: str, *, scope: str = "project", limit: int = 50) -> dict[str, Any]:
        _check_range("limit", limit, 1, 200)
        projects = ProjectService(self.store)
        project_id = projects.resolve(project)
        home = projects.home(project_id, limit=10)
        research = projects.items(project_id, scope=scope, panel="research", limit=limit)
        reading = projects.items(project_id, scope=scope, panel="reading", limit=limit)

        def item(row: dict[str, Any]) -> dict[str, Any]:
            return {"id": row["id"], "type": row["type_key"], "name": row["name"],
                    "canonical_url": row.get("canonical_url"), "in_project": row["in_project"],
                    "membership": row["membership"]}

        reading_items = [{**item(row), "state": row["status"]["state"], "priority": row["status"]["priority"]}
                         for row in reading["items"]]
        decisions = [{"id": row["id"], "title": row["title"], "status": row["status"],
                      "chosen": row["chosen_names"], "open_flags": row["open_flags"], "membership": row["membership"]}
                     for row in home["decisions"]]
        experiments = [{key: row[key] for key in ("id", "title", "status", "objective", "result", "metrics",
                                                  "updated_at")} for row in home["experiments"]]
        facts = []
        selected = set(self.store.entity_view_claims(project_id).values())
        for claim in self.store.claims_with_provenance(entity_id=project_id):
            facts.append(self._fact(claim, selected, text_offset=0, text_limit=SHORT_TEXT_LIMIT))
        missing = []
        if research["outside"]:
            missing.append(f"{research['outside']} research items are outside scope {scope}; "
                           "pass scope=related or scope=vault to see them")
        ids = {row["id"] for row in research["items"]} | {row["id"] for row in reading["items"]}
        return self._envelope(facts=facts, conflicts=self._conflicts(ids), missing=missing,
                              project={key: home["project"][key] for key in ("id", "name", "goal", "status", "counts",
                                                                             "created_at", "last_activity_at")},
                              scope=scope, scope_rule=SCOPE_RULE, research=[item(row) for row in research["items"]],
                              research_total=research["total"], reading=reading_items, decisions=decisions,
                              experiments=experiments)

    def project_timeline(self, project: str, *, limit: int = 30) -> dict[str, Any]:
        _check_range("limit", limit, 1, 200)
        result = ProjectService(self.store).timeline(project, limit=limit)
        entries = [{"at": entry["at"], "kind": entry["kind"], "actor": entry["actor"], "entity": entry["entity"],
                    "detail": entry["payload"]} for entry in result["items"]]
        return self._envelope(facts=[], conflicts=[], missing=[], timeline=entries, total=result["total"],
                              truncated=result["next"] is not None,
                              kind_rule="source_updated entries are changes to an item's sources while it was a "
                                        "member; every other kind is a project event recorded by the user")

    def get_experiment(self, experiment_id: str) -> dict[str, Any]:
        result = ExperimentService(self.store).show(experiment_id)
        canonical_id = result["id"]
        selected = set(self.store.entity_view_claims(canonical_id).values())
        facts = [self._fact(claim, selected, text_offset=0, text_limit=SHORT_TEXT_LIMIT)
                 for claim in self.store.claims_with_provenance(entity_id=canonical_id)]
        uses = self.store.active_edges(canonical_id, relation="experiment_uses", direction="out", limit=60)
        facts.extend(self._edge_facts([edge["id"] for edge in uses]))
        missing = [f"no {field.replace('_', ' ')} recorded" for field in ("objective", "result", "conclusion")
                   if not result[field]]
        if result["artifacts"]:
            missing.append("artifacts are paths or URLs on the user's machine; their contents are not in the vault")
        experiment = {key: result[key] for key in ("id", "title", "status", "objective", "hypothesis", "setup",
                                                   "environment", "result", "derived_result", "conclusion",
                                                   "metrics", "artifacts", "created_at", "updated_at")}
        return self._envelope(facts=facts, conflicts=self._conflicts({canonical_id}), missing=missing,
                              experiment=experiment, code_ref=result["code_ref"],
                              uses=[self._brief(use["id"]) for use in result["uses"]], projects=result["projects"])

    def _scope(self, project: str | None, scope: str) -> tuple[str | None, tuple[str, tuple[Any, ...]] | None]:
        if project is None:
            return None, None
        project_id = ProjectService(self.store).resolve(project)
        return project_id, scope_clause(project_id, scope, "c.entity_id")

    # Envelope parts

    @staticmethod
    def _envelope(*, facts: list[dict[str, Any]], conflicts: list[dict[str, Any]], missing: list[str],
                  **extra: Any) -> dict[str, Any]:
        return {"facts": facts, "conflicts": conflicts, "missing": missing, "as_of": utcnow(), **extra}

    @staticmethod
    def _cap(value: str, offset: int = 0, limit: int = SHORT_TEXT_LIMIT) -> tuple[str, dict[str, Any] | None]:
        if offset == 0 and len(value) <= limit:
            return value, None
        end = min(offset + limit, len(value))
        return value[offset:end], {"offset": offset, "returned_chars": max(end - offset, 0),
                                   "total_chars": len(value), "next_offset": end if end < len(value) else None}

    def _fact(self, claim: dict[str, Any], selected: set[str], *, text_offset: int,
              text_limit: int) -> dict[str, Any]:
        fact: dict[str, Any] = {
            "predicate": claim["predicate"], "value": claim["value"], "claim_id": claim["id"],
            "origin": claim["origin"], "state": claim["state"], "selected": claim["id"] in selected,
            "source_url": claim["source_url"], "observed_at": claim["observed_at"],
            "retrieved_at": claim["retrieved_at"], "locator": claim["locator"],
        }
        if claim["origin"] == "manual":
            fact.update(actor=claim["actor"], recorded_at=claim["last_seen_at"])
        else:
            fact.update(producer=claim["producer_key"], snapshot_id=claim["snapshot_id"])
        if claim["confidence"] is not None:
            fact["confidence"] = claim["confidence"]
        if isinstance(claim["value"], str):
            long = claim["predicate"] in LONG_TEXT
            value, paging = self._cap(claim["value"], text_offset if long else 0,
                                      text_limit if long else min(text_limit, SHORT_TEXT_LIMIT))
            if paging:
                fact["value"], fact["text"] = value, paging
        return fact

    def _edge_facts(self, edge_ids: list[str]) -> list[dict[str, Any]]:
        if not edge_ids:
            return []
        edges = {row["id"]: row for row in self.store.all(
            f"SELECT id,subject_id,relation_key,object_id FROM edges WHERE id IN ({','.join('?' for _ in edge_ids)})",
            tuple(edge_ids))}
        facts = []
        for claim in self.store.claims_with_provenance(edge_ids=edge_ids):
            edge = edges[claim["edge_id"]]
            fact = self._fact(claim, set(), text_offset=0, text_limit=SHORT_TEXT_LIMIT)
            fact.pop("selected")
            fact.update(predicate=edge["relation_key"], value={"subject_id": edge["subject_id"],
                        "object_id": edge["object_id"]}, edge_id=edge["id"])
            facts.append(fact)
        return facts

    def _brief(self, entity_id: str) -> dict[str, Any]:
        row = self.store.one("SELECT e.id,e.type_key,v.name,v.canonical_url FROM entities e "
                             "JOIN entity_views v ON v.entity_id=e.id WHERE e.id=?",
                             (self.store.canonical_id(entity_id),))
        if not row:
            return {"id": entity_id, "type": None, "name": None, "canonical_url": None}
        return {"id": row["id"], "type": row["type_key"], "name": row["name"], "canonical_url": row["canonical_url"]}

    @staticmethod
    def _relation(edge: dict[str, Any]) -> dict[str, Any]:
        return {"edge_id": edge["id"], "relation": edge["relation_key"], "direction": edge["direction"],
                "qualifiers": edge["qualifiers"],
                "other": {"id": edge["other_id"], "type": edge["other_type"], "name": edge["other_name"],
                          "canonical_url": edge["other_url"]}}

    def _review(self, row: dict[str, Any]) -> dict[str, Any]:
        evidence = row["evidence"] if isinstance(row["evidence"], dict) else {}
        ids = [evidence.get("existing_entity"), evidence.get("incoming_entity")]
        return {"review_id": row["id"], "reason": row["reason"], "state": row["state"],
                "namespace": evidence.get("namespace"), "value": evidence.get("value"),
                "entities": [self._brief(entity_id) for entity_id in dict.fromkeys(i for i in ids if isinstance(i, str))],
                "created_at": row["created_at"], "decision": row.get("decision"),
                "result_entity_id": row.get("result_entity_id")}

    def _conflicts(self, entity_ids: set[str]) -> list[dict[str, Any]]:
        if not entity_ids:
            return []
        conflicts = []
        for row in ReviewService(self.store).list_reviews(state="open"):
            evidence = row["evidence"] if isinstance(row["evidence"], dict) else {}
            ids = {self.store.canonical_id(value) for key in ("existing_entity", "incoming_entity")
                   if isinstance(value := evidence.get(key), str)}
            if ids & entity_ids:
                conflicts.append(self._review(row))
        return conflicts

    def _missing(self, entity_id: str, claims: list[dict[str, Any]]) -> list[str]:
        missing: list[str] = []
        if not any(claim["origin"] in {"manual", "extracted"} for claim in claims):
            missing.append("never imported: known only from links in other items; run devos extract on its URL")
        for result in self.store.latest_ingest_results(self.store.merged_ids(entity_id)):
            missing.extend(str(warning) for warning in result.get("warnings", []))
            missing.extend(f"{scope['name']}: incomplete" for scope in result.get("scopes", [])
                           if isinstance(scope, dict) and not scope.get("complete", True))
        return list(dict.fromkeys(missing))


def _reader_call(vault_path: Path, fn: Callable[[AgentReader], dict[str, Any]]) -> dict[str, Any]:
    """Open the vault read-only for one call and convert errors into tool errors."""
    from mcp.server.mcpserver.exceptions import ToolError

    try:
        with closing(SQLiteStore(vault_path, read_only=True)) as store:
            return fn(AgentReader(store))
    except DevosError as exc:
        raise ToolError(f"{exc.code}: {exc}") from None
    except sqlite3.Error:
        raise ToolError("storage_unavailable: The vault could not be read; check that it exists and is readable.") from None


def create_server(vault_path: str | Path) -> MCPServer:
    """Build the MCP server. Needs the optional extra: pip install 'devos-vault[mcp]'."""
    from mcp.server.mcpserver import MCPServer
    from mcp.types import ToolAnnotations

    path = Path(vault_path).expanduser().resolve()
    server = MCPServer("devos", title="Devos vault", instructions=INSTRUCTIONS, version=__version__)
    read_only = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True,
                                open_world_hint=False)

    @server.tool(annotations=read_only)
    def search(query: str, entity_type: str | None = None, limit: int = 10, offset: int = 0,
               project: str | None = None, scope: str = "project") -> dict[str, Any]:
        """Full-text search over names, descriptions, READMEs, and notes in the user's vault.

        entity_type filters to one of: repository, package, tool, hf_model, hf_dataset, paper, web_page,
        note, topic, collection, decision, experiment, project. Returns items with IDs to pass to
        get_entity, plus open conflicts. project (ID or name) limits it to one project; scope is then
        project (default), related (also items one link away), or vault, and outside_scope counts the
        matches it hides.
        """
        return _reader_call(path, lambda r: r.search(query, entity_type=entity_type, limit=limit, offset=offset,
                                                     project=project, scope=scope))

    @server.tool(annotations=read_only)
    def get_entity(entity_id: str, text_offset: int = 0, text_limit: int = 4000) -> dict[str, Any]:
        """Everything the vault knows about one item: each value with its source and locator,
        its relations, open conflicts, and what is missing. Long text (readme, body) is paged:
        pass text_offset from text.<predicate>.next_offset to read on.
        """
        return _reader_call(path, lambda r: r.get_entity(entity_id, text_offset=text_offset, text_limit=text_limit))

    @server.tool(annotations=read_only)
    def get_evidence(claim_id: str, text_offset: int = 0, text_limit: int = 4000) -> dict[str, Any]:
        """Full provenance for one claim: every observation with snapshot dates, HTTP status,
        ETag and locator, the subject entity or link, and other values for the same predicate.
        """
        return _reader_call(path, lambda r: r.get_evidence(claim_id, text_offset=text_offset, text_limit=text_limit))

    @server.tool(annotations=read_only)
    def neighbors(entity_id: str, relation: str | None = None, direction: str = "both",
                  limit: int = 50) -> dict[str, Any]:
        """Items directly linked to an entity, with the evidence for each link.

        direction is out (entity is the subject), in, or both. relation filters to one of:
        source_repository, implements, depends_on, fine_tuned_from, derived_from, uses_dataset,
        cites, part_of, tagged_with, mentions, similar_to, decided_for, decided_against,
        experiment_uses.
        """
        return _reader_call(path, lambda r: r.neighbors(entity_id, relation=relation, direction=direction,
                                                        limit=limit))

    @server.tool(annotations=read_only)
    def downstream_impact(entity_id: str, depth: int = 3, limit: int = 50) -> dict[str, Any]:
        """Saved items that depend on, are fine-tuned from, or derive from this entity, up to
        depth hops (1-6), with the evidence for each link. Use it to answer "what is affected if
        this package or model changes?".
        """
        return _reader_call(path, lambda r: r.downstream_impact(entity_id, depth=depth, limit=limit))

    @server.tool(annotations=read_only)
    def paper_trail(paper_id: str, depth: int = 3, limit: int = 50) -> dict[str, Any]:
        """From a paper to its code, models, and datasets saved in the vault. Hop 1 is
        implementations (repositories), models, and datasets linked to the paper, each labelled
        confirmed (a manual implements link, or the paper and the item link each other),
        author_linked (the paper links it, it does not link back), or mentioned (only the item
        points at the paper). Later hops (depth 1-6) add fine-tunes and derivatives of those models
        and the datasets they use. missing lists gaps: no implementation, items mentioned but not
        imported, models without a dataset. Use it to answer "where is the code for this paper?".
        """
        return _reader_call(path, lambda r: r.paper_trail(paper_id, depth=depth, limit=limit))

    @server.tool(annotations=read_only)
    def list_reviews(state: str = "open", limit: int = 50) -> dict[str, Any]:
        """Identity reviews: places where two entities may be the same item. state is open,
        resolved, or all. Resolving them is a human action in devos.
        """
        return _reader_call(path, lambda r: r.list_reviews(state=state, limit=limit))

    @server.tool(annotations=read_only)
    def reading_queue(state: str = "active", limit: int = 20, project: str | None = None,
                      scope: str = "project") -> dict[str, Any]:
        """The user's reading queue: items they are reading, then items to read by priority
        (oldest first), with when each status was set. state is active (reading and to_read,
        the default), to_read, reading, done, or all. Use it to answer "what should I read next?".
        project (ID or name) and scope (project, related, vault) limit it to one project.
        Changing a status is a human action in devos.
        """
        return _reader_call(path, lambda r: r.reading_queue(state=state, limit=limit, project=project, scope=scope))

    @server.tool(annotations=read_only)
    def list_changes(state: str = "unread", significance: str | None = None, entity_id: str | None = None,
                     limit: int = 20, project: str | None = None, scope: str = "project") -> dict[str, Any]:
        """What changed in the sources behind saved items since they were last checked: a new
        license, an edited README, a removed paper link, a new base model. Newest first. Each change
        has a summary, significance (major or minor), and the old and new claims as facts (role old
        or new) with their sources. state is unread (default), seen, dismissed, active (unread and
        seen), or all. entity_id limits it to one item; project (ID or name) and scope (project,
        related, vault) limit it to one project. Use it to answer "did anything I rely on change?".
        Reading here does not mark changes seen; triage is a human action in devos.
        """
        return _reader_call(path, lambda r: r.list_changes(state=state, significance=significance,
                                                           entity_id=entity_id, limit=limit, project=project,
                                                           scope=scope))

    @server.tool(annotations=read_only)
    def get_decision(decision_id: str) -> dict[str, Any]:
        """A decision record: why the user chose something, the chosen and rejected items, and
        the evidence it rests on. Each evidence claim is a fact with evidence_role (supports or
        against) and pin (pinned = what the decision was based on, current = today's value when
        the source has changed since). status needs_review means evidence or an option changed;
        flags say what. Quote the reasoning with its evidence; reaffirming is a human action in devos.
        """
        return _reader_call(path, lambda r: r.get_decision(decision_id))

    @server.tool(annotations=read_only)
    def decisions_for(entity_id: str, include_retired: bool = False) -> dict[str, Any]:
        """Decisions that involve an item: chose it, rejected it, or cite its evidence
        (involvement). Decisions needing review come first. Use it before recommending or
        replacing an item, to answer "did we already decide about this, and why?".
        """
        return _reader_call(path, lambda r: r.decisions_for(entity_id, include_retired=include_retired))

    @server.tool(annotations=read_only)
    def describe_report(report_id: str) -> dict[str, Any]:
        """A pinned reproducibility report: each item with its role, pinned revision (commit SHA, Hugging
        Face revision, or arXiv version), the newest revision seen, and how to fetch that exact version.
        status is pinned, newer (a newer revision was seen since pinning), missing, or unversioned (notes,
        decisions, packages). missing lists items a reader could not get at an exact version."""
        return _reader_call(path, lambda r: r.describe_report(report_id))

    @server.tool(annotations=read_only)
    def list_projects(include_archived: bool = False) -> dict[str, Any]:
        """The user's projects ("my thesis", "the RAG prototype"): name, goal, and how many research
        items, reading items, decisions, and experiments each holds. Pass a project's id or exact name
        to get_project, project_timeline, or the project parameter of search, reading_queue, and
        list_changes. Creating or changing projects is a human action in devos.
        """
        return _reader_call(path, lambda r: r.list_projects(include_archived=include_archived))

    @server.tool(annotations=read_only)
    def get_project(project: str, scope: str = "project", limit: int = 50) -> dict[str, Any]:
        """One project's home: its goal, research items (papers, code, models, datasets, notes), reading
        status, decisions with their status, and experiments with results. Each item carries its
        membership: role (source, reference, output), the user's project note, and project tags.
        scope is project (items the user added, default), related (also everything one link away,
        marked in_project=false), or vault (no filter). project is an ID or exact name.
        """
        return _reader_call(path, lambda r: r.get_project(project, scope=scope, limit=limit))

    @server.tool(annotations=read_only)
    def project_timeline(project: str, limit: int = 30) -> dict[str, Any]:
        """What happened in a project, newest first: items added or removed (with the reason), notes and
        roles changed, decisions changing status, experiments logged or finished, and source updates to
        items while they were in the project. Use it for "what did I do on this project this week?".
        """
        return _reader_call(path, lambda r: r.project_timeline(project, limit=limit))

    @server.tool(annotations=read_only)
    def get_experiment(experiment_id: str) -> dict[str, Any]:
        """An experiment the user logged: objective, hypothesis, setup, environment, code reference
        (repository and commit), metrics rows (name, value, unit), result, status (planned, running,
        completed, failed), artifact paths, and conclusion, each field a fact with when it was recorded.
        uses lists the datasets, models, papers, and code it used. Empty fields are listed in missing.
        """
        return _reader_call(path, lambda r: r.get_experiment(experiment_id))

    @server.resource("devos://entity/{entity_id}", mime_type="application/json",
                     description="An entity with its facts, conflicts, and missing data, as get_entity returns it.")
    def entity_resource(entity_id: str) -> str:
        return json.dumps(_reader_call(path, lambda r: r.get_entity(entity_id)), ensure_ascii=False)

    return server


def run(vault_path: str | Path) -> None:
    """Check the vault opens read-only, then serve MCP over stdio until the client disconnects."""
    with closing(SQLiteStore(vault_path, read_only=True)):
        pass
    create_server(vault_path).run("stdio")


__all__ = ["AgentReader", "INSTRUCTIONS", "create_server", "run"]
