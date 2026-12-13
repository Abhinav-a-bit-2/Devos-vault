"""Experiments: what you tried, how, and what happened, recorded in seconds.

An experiment is an entity of type ``experiment``. Only a title is required. Every other field is
optional, can be added later, and is a manual claim on the experiment, so each edit keeps history:

==============  =====================================================================
Field           Stored as (predicate: value)
==============  =====================================================================
objective       text
hypothesis      text
setup           text; the dataset, model, and code items it used are ``experiment_uses`` links
environment     text; ``capture_environment()`` fills Python, OS, CPU/GPU, and a package hash
code_ref        ``{"repository_id": ..., "commit": ...}`` plus an ``experiment_uses`` link
metrics         ``[{"name", "value", "unit"}]`` rows, comparable across experiments
result          text (when empty, views derive it from the metrics)
run_status      planned, running, completed, or failed (default planned)
artifacts       paths or URLs; files are referenced, never copied into the vault
conclusion      text
==============  =====================================================================

Creating one inside a project adds it as a member and logs ``experiment_logged``. Later edits log
``experiment_updated`` in every project that holds it.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import platform
import shutil
import subprocess
import sys
from importlib import metadata
from typing import Any

from devos.core import EXPERIMENT_INPUTS, DevosError, canonical, digest, uid, utcnow
from devos.ports import Storage
from devos.projects import ProjectService, add_member, log, log_for_member

STATUSES = ("planned", "running", "completed", "failed")
TEXT_FIELDS = ("objective", "hypothesis", "setup", "environment", "result", "conclusion")
FIELDS = (*TEXT_FIELDS, "code_ref", "metrics", "run_status", "artifacts")
MAX_TITLE = 300
MAX_TEXT = 20000
MAX_ROWS = 50
MAX_ARTIFACT = 2048
MAX_USES = 50


def _text(value: Any, name: str, limit: int = MAX_TEXT) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise DevosError("invalid_input", f"{name} must be text of at most {limit} characters.")
    return value.strip()


def _metrics(rows: Any) -> list[dict[str, Any]]:
    if not isinstance(rows, list) or len(rows) > MAX_ROWS:
        raise DevosError("invalid_input", f"Metrics must be a list of at most {MAX_ROWS} rows.")
    clean = []
    for row in rows:
        if not isinstance(row, dict) or set(row) - {"name", "value", "unit"}:
            raise DevosError("invalid_input", "Each metric has a name, a value, and an optional unit.")
        name = _text(row.get("name", ""), "Metric name", 100)
        value = row.get("value")
        if isinstance(value, bool) or not isinstance(value, (int, float, str)) or (
                isinstance(value, float) and not math.isfinite(value)):
            raise DevosError("invalid_input", f"Metric {name or '?'} needs a number or short text value.")
        if isinstance(value, str):
            value = _text(value, "Metric value", 200)
        if not name or value == "":
            raise DevosError("invalid_input", "Each metric needs a name and a value.")
        clean.append({"name": name, "value": value, "unit": _text(row.get("unit") or "", "Metric unit", 40)})
    return clean


def parse_metric(text: str) -> dict[str, Any]:
    """``recall@10=0.82`` or ``latency=35ms`` as a metric row (CLI input)."""
    name, sep, raw = text.partition("=")
    if not sep or not name.strip() or not raw.strip():
        raise DevosError("invalid_input", "Write a metric as name=value, for example recall@10=0.82 or latency=35ms.")
    raw = raw.strip()
    number, unit = raw, ""
    for index in range(len(raw), 0, -1):
        try:
            value: Any = float(raw[:index])
        except ValueError:
            continue
        number, unit = raw[:index], raw[index:].strip()
        value = int(value) if value.is_integer() and "." not in number and "e" not in number.lower() else value
        return {"name": name.strip(), "value": value, "unit": unit}
    return {"name": name.strip(), "value": raw, "unit": ""}


def metric_text(rows: list[dict[str, Any]]) -> str:
    return ", ".join(f"{row['name']} = {row['value']}{row.get('unit') or ''}" for row in rows)


def capture_environment() -> str:
    """Python, OS, CPU/GPU, and a hash of the installed packages, as text."""
    packages = sorted({f"{dist.metadata['Name']}=={dist.version}".lower()
                       for dist in metadata.distributions() if dist.metadata["Name"]})
    package_hash = hashlib.sha256("\n".join(packages).encode()).hexdigest()[:16]
    gpu = "none detected"
    if shutil.which("nvidia-smi"):
        try:
            found = subprocess.run(["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], capture_output=True,
                                   text=True, timeout=5, check=False).stdout.strip()
            gpu = ", ".join(line.strip() for line in found.splitlines() if line.strip()) or gpu
        except (OSError, subprocess.SubprocessError):
            pass
    lines = [f"Python {platform.python_version()} ({sys.implementation.name})",
             f"OS: {platform.system()} {platform.release()} ({platform.machine()})",
             f"CPU: {platform.processor() or platform.machine()} · {os.cpu_count() or '?'} cores",
             f"GPU: {gpu}",
             f"Packages: {len(packages)} installed · sha256 {package_hash}"]
    return "\n".join(lines)


def current_commit(path: str | None = None) -> str | None:
    """The commit checked out in a git working tree, or None outside one."""
    if not shutil.which("git"):
        return None
    try:
        found = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path or os.getcwd(), capture_output=True, text=True,
                               timeout=5, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    sha = found.stdout.strip()
    return sha if found.returncode == 0 and len(sha) in (40, 64) else None


class ExperimentService:
    def __init__(self, store: Storage):
        from devos.services import VaultService

        self.store = store
        self.vault = VaultService(store)
        self.projects = ProjectService(store)

    def create(self, title: str, *, project: str | None = None, uses: list[str] | None = None,
               **fields: Any) -> dict[str, Any]:
        title = _text(title, "Title", MAX_TITLE)
        if not title:
            raise DevosError("invalid_input", "An experiment needs a title.")
        values = self._values(fields)
        values.setdefault("run_status", "planned")
        project_id = self.projects.resolve(project) if project else None
        with self.store.transaction():
            if project_id:
                self.projects._writable(project_id)
            experiment_id = self.vault._new_entity("experiment")
            self.vault._claim(entity_id=experiment_id, predicate="name", value=title)
            for predicate, value in values.items():
                if value not in ("", [], None):
                    self.vault._claim(entity_id=experiment_id, predicate=predicate, value=value)
            self._link_inputs(experiment_id, values, uses or [])
            self.store.rebuild_view(experiment_id)
            if project_id:
                add_member(self.store, project_id, experiment_id, role="output")
                log(self.store, project_id, "experiment_logged", entity_id=experiment_id,
                    payload={"title": title, "status": values["run_status"]})
        return self.show(experiment_id)

    def update(self, experiment_id: str, *, title: str | None = None, uses: list[str] | None = None,
               **fields: Any) -> dict[str, Any]:
        """Set fields. A value of None leaves a field alone; an empty value clears it (history is kept)."""
        values = self._values(fields)
        if title is not None:
            title = _text(title, "Title", MAX_TITLE)
            if not title:
                raise DevosError("invalid_input", "An experiment needs a title.")
            values["name"] = title
        with self.store.transaction():
            entity = self._experiment(experiment_id)
            experiment_id, current = entity["id"], entity["values"]
            changed = []
            for predicate, value in values.items():
                if current.get(predicate, "" if predicate not in ("metrics", "artifacts") else []) == value:
                    continue
                self.store.execute("UPDATE claims SET state='superseded' WHERE entity_id=? AND predicate=? "
                                   "AND origin='manual' AND state='active'", (experiment_id, predicate))
                if value not in ("", [], None):
                    self.vault._claim(entity_id=experiment_id, predicate=predicate, value=value)
                changed.append("title" if predicate == "name" else predicate)
            if self._link_inputs(experiment_id, values, uses or []):
                changed.append("uses")
            if changed:
                self.store.rebuild_view(experiment_id)
                payload: dict[str, Any] = {"fields": changed}
                if "run_status" in values and "run_status" in changed:
                    payload["status"] = values["run_status"]
                log_for_member(self.store, experiment_id, "experiment_updated", payload)
        return self.show(experiment_id)

    def show(self, experiment_id: str) -> dict[str, Any]:
        entity = self._experiment(experiment_id)
        experiment_id = entity["id"]
        result = self._summary(experiment_id, entity["values"])
        for field in TEXT_FIELDS:
            result[field] = entity["values"].get(field) or ""
        result["derived_result"] = not result["result"] and bool(result["metrics"])
        if result["derived_result"]:
            result["result"] = metric_text(result["metrics"])
        result["artifacts"] = list(entity["values"].get("artifacts") or [])
        code = entity["values"].get("code_ref") or {}
        result["code_ref"] = {"repository": self._brief(code["repository_id"]) if code.get("repository_id") else None,
                              "commit": code.get("commit")} if code else None
        uses = self.store.all("SELECT DISTINCT e.object_id FROM edges e JOIN claims c ON c.edge_id=e.id AND "
                              "c.state='active' WHERE e.subject_id=? AND e.relation_key='experiment_uses' "
                              "ORDER BY e.created_at,e.id", (experiment_id,))
        briefs = self.store.entity_briefs([row["object_id"] for row in uses])
        result["uses"] = [briefs[row["object_id"]] for row in uses if row["object_id"] in briefs]
        result["projects"] = [item["project"] for item in self.projects.memberships(experiment_id)]
        if "redirected_from" in entity:
            result["redirected_from"] = entity["redirected_from"]
        return result

    def list_experiments(self, *, project: str | None = None, status: str | None = None,
                         limit: int = 50) -> dict[str, Any]:
        if status is not None and status not in STATUSES:
            raise DevosError("invalid_input", "Status must be planned, running, completed, or failed.")
        if not 1 <= limit <= 200:
            raise DevosError("invalid_input", "Limit must be from 1 to 200.")
        where, args = ["e.type_key='experiment'", "e.merged_into_id IS NULL"], []
        if project:
            where.append("e.id IN (SELECT entity_id FROM project_members WHERE project_id=?)")
            args.append(self.projects.resolve(project))
        rows = self.store.all(f"SELECT e.id,v.values_json FROM entities e JOIN entity_views v ON v.entity_id=e.id "
                              f"WHERE {' AND '.join(where)} ORDER BY e.created_at DESC,e.id", tuple(args))
        items = [self._summary(row["id"], json.loads(row["values_json"])) for row in rows]
        counts = {state: sum(item["status"] == state for item in items) for state in STATUSES}
        if status:
            items = [item for item in items if item["status"] == status]
        return {"items": items[:limit], "total": len(items), "counts": counts}

    # Helpers

    def _experiment(self, experiment_id: str) -> dict[str, Any]:
        entity = self.store.entity(experiment_id)
        if entity["type_key"] != "experiment":
            raise DevosError("invalid_input", "That item is not an experiment.")
        return entity

    def _summary(self, experiment_id: str, values: dict[str, Any]) -> dict[str, Any]:
        row = self.store.one("SELECT created_at,updated_at FROM entities WHERE id=?", (experiment_id,))
        assert row
        metrics = list(values.get("metrics") or [])
        result = values.get("result") or (metric_text(metrics) if metrics else "")
        return {"id": experiment_id, "title": values.get("name", experiment_id),
                "status": values.get("run_status") or "planned", "objective": values.get("objective") or "",
                "result": result, "metrics": metrics, "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def _values(self, fields: dict[str, Any]) -> dict[str, Any]:
        unknown = set(fields) - set(FIELDS)
        if unknown:
            raise DevosError("invalid_input", f"Unknown experiment field: {', '.join(sorted(unknown))}.")
        values: dict[str, Any] = {}
        for field, value in fields.items():
            if value is None:
                continue
            if field in TEXT_FIELDS:
                values[field] = _text(value, field.replace("_", " ").capitalize())
            elif field == "run_status":
                if value not in STATUSES:
                    raise DevosError("invalid_input", "Status must be planned, running, completed, or failed.")
                values[field] = value
            elif field == "metrics":
                values[field] = _metrics(value)
            elif field == "artifacts":
                if (not isinstance(value, list) or len(value) > MAX_ROWS
                        or not all(isinstance(item, str) for item in value)):
                    raise DevosError("invalid_input", f"Artifacts are at most {MAX_ROWS} paths or URLs.")
                values[field] = [_text(item, "Artifact", MAX_ARTIFACT) for item in value if item.strip()]
            elif field == "code_ref":
                values[field] = self._code_ref(value)
        return values

    def _code_ref(self, value: Any) -> dict[str, Any]:
        if value in ({}, ""):
            return {}
        if not isinstance(value, dict) or set(value) - {"repository_id", "commit"}:
            raise DevosError("invalid_input", "A code reference is a repository and an optional commit.")
        ref: dict[str, Any] = {}
        if value.get("repository_id"):
            repo = self.store.entity(str(value["repository_id"]))
            if repo["type_key"] != "repository":
                raise DevosError("invalid_input", "The code reference must be a repository.")
            ref["repository_id"] = repo["id"]
        commit = value.get("commit")
        if commit:
            commit = _text(commit, "Commit", 64)
            if not all(ch in "0123456789abcdefABCDEF" for ch in commit) or len(commit) < 7:
                raise DevosError("invalid_input", "A commit is a git SHA of 7 to 64 hexadecimal characters.")
            ref["commit"] = commit.lower()
        return ref

    def _link_inputs(self, experiment_id: str, values: dict[str, Any], uses: list[str]) -> bool:
        """Link the items an experiment used. Returns whether a new link was made."""
        targets = list(uses)
        if values.get("code_ref", {}).get("repository_id"):
            targets.append(values["code_ref"]["repository_id"])
        if len(targets) > MAX_USES:
            raise DevosError("invalid_input", f"An experiment can link at most {MAX_USES} items.")
        made = False
        for target in dict.fromkeys(targets):
            entity = self.store.entity(target)
            if entity["type_key"] not in EXPERIMENT_INPUTS:
                raise DevosError("invalid_relation", "An experiment uses papers, code, models, datasets, packages, "
                                                     "or tools.")
            qualifiers: dict[str, Any] = {}
            cursor = self.store.execute("INSERT OR IGNORE INTO edges VALUES (?,?,?,?,?,?,?)",
                                        (uid(), experiment_id, "experiment_uses", entity["id"], canonical(qualifiers),
                                         digest(qualifiers), utcnow()))
            edge = self.store.one("SELECT id FROM edges WHERE subject_id=? AND relation_key='experiment_uses' "
                                  "AND object_id=? AND qualifier_hash=?", (experiment_id, entity["id"], digest(qualifiers)))
            assert edge
            active = self.store.one("SELECT 1 FROM claims WHERE edge_id=? AND state='active'", (edge["id"],))
            self.vault._claim(edge_id=edge["id"], predicate="exists", value=True)
            made = made or bool(cursor.rowcount) or not active
        return made

    def _brief(self, entity_id: str) -> dict[str, Any] | None:
        canonical_id = self.store.canonical_id(entity_id)
        return self.store.entity_briefs([canonical_id]).get(canonical_id)
