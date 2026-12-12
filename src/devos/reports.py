"""Pinned reproducibility reports: a collection of items, each held at an exact version.

A report is a ``collection`` entity. Members are ``part_of`` links from the item to the collection,
with qualifiers ``{"role": ..., "revision": {...}}`` (docs/roadmap.md, F2). A revision is a property
of an observation, not an entity: the item stays one entity and the pin lives on its membership.

Where a pin comes from:

- ``observed``: the newest ``revision`` claim the item's source produced (GitHub default-branch
  head commit, Hugging Face revision sha, arXiv versioned ID). Adding an item pins this by default.
- ``explicit``: a revision the user named. GitHub and Hugging Face revisions are checked against
  the provider (one request) and resolved to a full commit SHA; arXiv versions are checked against
  the latest version Devos saw. Items without a source (manual entries) keep the text as given,
  marked unverified.

Re-pinning retracts the old membership claim and writes a new one, so earlier pins stay in history.
The report itself (Markdown plus JSON) is rendered from the vault; each export is recorded with the
SHA-256 of both files. Importable bundles (zip plus P0b import) come later and reuse this membership.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from devos import __version__
from devos.core import DevosError, canonical, digest, uid, utcnow
from devos.ports import Storage, Transport

FORMAT = "devos-pinned-report"
FORMAT_VERSION = 1
ROLES = {"repository": "code", "package": "code", "tool": "code", "hf_model": "model", "hf_dataset": "dataset",
         "paper": "paper", "note": "note", "decision": "decision"}
VERSIONED = frozenset({"repository", "hf_model", "hf_dataset", "paper"})
ROLE_ORDER = ("paper", "code", "model", "dataset", "note", "decision")
STATUSES = ("pinned", "newer", "missing", "unversioned")
MAX_ITEMS = 200
MAX_REVISION = 200


def _text(value: str | None, name: str, *, limit: int, required: bool = False) -> str | None:
    if value is None or (not required and isinstance(value, str) and not value.strip()):
        if required:
            raise DevosError("invalid_input", f"{name} is required.")
        return None
    if not isinstance(value, str) or len(value) > limit or not value.strip():
        raise DevosError("invalid_input", f"{name} must be nonempty text of at most {limit} characters.")
    return value.strip()


def _md(value: Any) -> str:
    """Inline Markdown text: one line, with table pipes and emphasis characters escaped."""
    text = " ".join(str(value or "").split())
    return re.sub(r"([\\`*_|<>\[\]])", r"\\\1", text)


def _short(revision: dict[str, Any] | None) -> str:
    if not revision:
        return ""
    value = str(revision.get("id") or "")
    return value[:12] if revision.get("kind") in {"git_commit", "hf_revision"} and len(value) == 40 else value


class ReportService:
    def __init__(self, store: Storage, *, transport: Transport | None = None):
        from devos.services import VaultService  # services imports change detection; keep imports one-way

        self.store = store
        self.transport = transport
        self.vault = VaultService(store)

    # Writes

    def create(self, title: str, *, description: str | None = None) -> dict[str, Any]:
        title = _text(title, "Title", limit=500, required=True) or ""
        description = _text(description, "Description", limit=10000)
        entity = self.vault.add("collection", title, description=description)
        return self.show(entity["id"])

    def add(self, report_id: str, entity_ids: list[str], *, revision: str | None = None,
            offline: bool = False) -> dict[str, Any]:
        """Add items, pinning each to its newest observed revision (or ``revision`` for a single item)."""
        if not entity_ids:
            raise DevosError("invalid_input", "Name at least one item to add.")
        if revision is not None and len(entity_ids) != 1:
            raise DevosError("invalid_input", "Give a revision for one item at a time.")
        report_id = self._report(report_id)["id"]
        if len(self._members(report_id)) + len(entity_ids) > MAX_ITEMS:
            raise DevosError("invalid_input", f"A report holds at most {MAX_ITEMS} items.")
        # Explicit revisions are checked before the write transaction, so no lock is held during HTTP.
        pins = {entity_id: self._resolve_pin(entity_id, revision, offline=offline) for entity_id in entity_ids}
        with self.store.transaction():
            for entity_id, pin in pins.items():
                self._set_member(report_id, entity_id, pin)
            self._touch(report_id)
        return self.show(report_id)

    def pin(self, report_id: str, entity_id: str, *, revision: str | None = None,
            offline: bool = False) -> dict[str, Any]:
        """Pin one member again: to its newest observed revision, or to a named revision."""
        report_id = self._report(report_id)["id"]
        member_id = self.store.entity(entity_id)["id"]
        if member_id not in self._members(report_id):
            raise DevosError("not_found", "That item is not in this report; add it first.")
        pin = self._resolve_pin(member_id, revision, offline=offline)
        with self.store.transaction():
            self._set_member(report_id, member_id, pin)
            self._touch(report_id)
        return self.show(report_id)

    def pin_observed(self, report_id: str) -> dict[str, Any]:
        """Pin every member that has no version yet to the newest revision Devos has seen for it."""
        report_id = self._report(report_id)["id"]
        with self.store.transaction():
            changed = False
            for member_id, edge in self._members(report_id).items():
                entity = self.store.entity(member_id)
                if entity["type_key"] not in VERSIONED or self._qualifiers(edge).get("revision"):
                    continue
                pin = self._observed_pin(member_id)
                if pin:
                    self._set_member(report_id, member_id, pin)
                    changed = True
            if changed:
                self._touch(report_id)
        return self.show(report_id)

    def remove(self, report_id: str, entity_id: str) -> dict[str, Any]:
        with self.store.transaction():
            report_id = self._report(report_id)["id"]
            member_id = self.store.entity(entity_id)["id"]
            if not self._retract(report_id, member_id):
                raise DevosError("not_found", "That item is not in this report.")
            self._touch(report_id)
        return self.show(report_id)

    def refresh_missing(self, report_id: str) -> dict[str, Any]:
        """Re-fetch members that have no version because their source was read before Devos kept one."""
        from devos.watches import WatchService

        report = self.show(report_id)
        ids = [item["entity"]["id"] for item in report["items"]
               if item["status"] == "missing" and item["missing_reason"] == "not_seen"]
        jobs = WatchService(self.store).refresh(ids) if ids else []
        return {"report_id": report["id"], "entity_ids": ids, "job_ids": jobs}

    def export(self, report_id: str) -> dict[str, Any]:
        """Render the report as JSON and Markdown and record the export with both checksums."""
        data = self.document(report_id)
        markdown = self.markdown(data)
        json_text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        record = {"id": uid(), "collection_id": data["report"]["id"], "created_at": data["generated_at"],
                  "json_sha256": _sha(json_text), "markdown_sha256": _sha(markdown),
                  "item_count": len(data["items"]), "missing_count": len(data["missing"])}
        with self.store.transaction():
            self.store.execute("INSERT INTO report_exports VALUES (?,?,?,?,?,?,?)", tuple(record.values()))
        return {"export": record, "json": data, "json_text": json_text, "markdown": markdown}

    # Reads

    def list_reports(self) -> list[dict[str, Any]]:
        rows = self.store.all("SELECT e.id FROM entities e WHERE e.type_key='collection' AND e.merged_into_id IS NULL "
                              "ORDER BY e.updated_at DESC,e.id LIMIT 500")
        return [self._summary(row["id"]) for row in rows]

    def show(self, report_id: str) -> dict[str, Any]:
        entity = self._report(report_id)
        report_id = entity["id"]
        items = [self._item(member_id, edge) for member_id, edge in self._members(report_id).items()]
        items.sort(key=lambda item: (ROLE_ORDER.index(item["role"]) if item["role"] in ROLE_ORDER else 99,
                                     item["entity"]["name"].lower()))
        exports = self.store.all("SELECT * FROM report_exports WHERE collection_id IN "
                                 f"({','.join('?' for _ in self.store.merged_ids(report_id))}) "
                                 "ORDER BY created_at DESC LIMIT 5", tuple(self.store.merged_ids(report_id)))
        bundles = self.store.all("SELECT * FROM bundle_exports WHERE collection_id IN "
                                 f"({','.join('?' for _ in self.store.merged_ids(report_id))}) "
                                 "ORDER BY created_at DESC LIMIT 5", tuple(self.store.merged_ids(report_id)))
        for bundle in bundles:
            bundle["raw_included"] = bool(bundle["raw_included"])
        result = {"id": report_id, "title": entity["values"].get("name", report_id),
                  "description": entity["values"].get("description") or "", "items": items,
                  "counts": self._counts(items), "exports": exports, "bundles": bundles}
        if "redirected_from" in entity:
            result["redirected_from"] = entity["redirected_from"]
        return result

    def check(self, report_id: str) -> dict[str, Any]:
        """Members a reader could not fetch at an exact version, and members with a newer revision seen."""
        report = self.show(report_id)
        return {"id": report["id"], "title": report["title"], "counts": report["counts"],
                "missing": [item for item in report["items"] if item["status"] == "missing"],
                "newer": [item for item in report["items"] if item["status"] == "newer"]}

    def document(self, report_id: str) -> dict[str, Any]:
        """The JSON report: everything a reader needs to fetch the same versions, without Devos."""
        report = self.show(report_id)
        items, notes, decisions, environment = [], [], [], []
        for item in report["items"]:
            entity = item["entity"]
            identifiers = self.store.all("SELECT namespace,normalized_value AS value FROM identifiers WHERE entity_id IN "
                                         f"({','.join('?' for _ in self.store.merged_ids(entity['id']))}) "
                                         "ORDER BY namespace,normalized_value", tuple(self.store.merged_ids(entity["id"])))
            items.append({"id": entity["id"], "type": entity["type_key"], "role": item["role"], "name": entity["name"],
                          "url": entity["canonical_url"], "identifiers": identifiers, "status": item["status"],
                          "revision": item["revision"], "latest_observed": item["latest"],
                          "fetch": item["fetch"], "pinned_at": item["pinned_at"]})
            if entity["type_key"] == "note":
                values = self.store.entity(entity["id"])["values"]
                notes.append({"id": entity["id"], "title": entity["name"], "body": values.get("body") or values.get("description") or ""})
            elif entity["type_key"] == "decision":
                from devos.decisions import DecisionService

                decision = DecisionService(self.store).show(entity["id"])
                decisions.append({"id": decision["id"], "title": decision["title"], "status": decision["status"],
                                  "context": decision["context"], "outcome": decision["outcome"],
                                  "chosen": [x["name"] for x in decision["chosen"]],
                                  "rejected": [x["name"] for x in decision["rejected"]]})
            elif entity["type_key"] == "repository":
                deps = self._dependencies(entity["id"])
                if deps:
                    environment.append({"repository": entity["name"], "repository_id": entity["id"],
                                        "observed_at": deps[0].pop("_observed_at", None),
                                        "matches_pin": item["status"] == "pinned" and item["revision"] is not None
                                        and item["latest"] is not None and item["revision"]["id"] == item["latest"]["id"],
                                        "dependencies": [{k: v for k, v in d.items() if not k.startswith("_")} for d in deps]})
        return {"format": FORMAT, "format_version": FORMAT_VERSION, "generated_at": utcnow(), "devos_version": __version__,
                "report": {"id": report["id"], "title": report["title"], "description": report["description"]},
                "counts": report["counts"], "items": items,
                "missing": [{"id": i["id"], "name": i["name"], "type": i["type"]} for i in items if i["status"] == "missing"],
                "environment": environment, "notes": notes, "decisions": decisions}

    @staticmethod
    def markdown(data: dict[str, Any]) -> str:
        report, counts = data["report"], data["counts"]
        lines = [f"# {_md(report['title'])}", ""]
        if report["description"]:
            lines += [report["description"].strip(), ""]
        lines += [f"Pinned reproducibility report from Devos {data['devos_version']}, generated {data['generated_at'][:19]}Z. "
                  f"{counts['items']} items: {counts['pinned']} pinned, {counts['newer']} with a newer revision seen, "
                  f"{counts['missing']} missing a version, {counts['unversioned']} without versions.", ""]
        if data["missing"]:
            lines += ["## Missing versions", "",
                      "These items are not pinned to an exact version, so a reader may get something different:", ""]
            lines += [f"- [ ] {_md(item['name'])} ({item['type'].replace('_', ' ')})" for item in data["missing"]]
            lines.append("")
        versioned = [item for item in data["items"] if item["type"] in VERSIONED or item["role"] == "code"]
        if versioned:
            lines += ["## Items", "", "| Role | Item | Pinned version | Status |", "| --- | --- | --- | --- |"]
            for item in versioned:
                name = f"[{_md(item['name'])}](<{item['url']}>)" if item["url"] else _md(item["name"])
                version = f"`{_md(item['revision']['id'])}`" if item["revision"] else "none"
                lines.append(f"| {item['role']} | {name} | {version} | {_status_text(item)} |")
            lines.append("")
            fetchable = [item for item in versioned if item["fetch"]]
            if fetchable:
                lines += ["## How to get these versions", ""]
                for item in fetchable:
                    if item["fetch"]["kind"] == "command":
                        lines += [f"**{_md(item['name'])}**", "", "```sh", item["fetch"]["value"], "```", ""]
                    else:
                        lines += [f"**{_md(item['name'])}**: <{item['fetch']['value']}>", ""]
        if data["environment"]:
            lines += ["## Environment", "",
                      "Dependencies as declared in each repository’s manifest when Devos last read it."]
            for env in data["environment"]:
                note = "" if env["matches_pin"] else " Read from the default branch, which may differ from the pinned commit."
                lines += ["", f"**{_md(env['repository'])}** (read {str(env['observed_at'] or '')[:10]}).{note}", ""]
                for dep in env["dependencies"]:
                    spec = f" `{_md(dep['specifier'])}`" if dep.get("specifier") else ""
                    lines.append(f"- {_md(dep['name'])}{spec} ({_md(dep.get('ecosystem') or 'unknown')})")
            lines.append("")
        if data["decisions"]:
            lines += ["## Decisions", ""]
            for decision in data["decisions"]:
                lines += [f"### {_md(decision['title'])}", "", f"Status: {decision['status'].replace('_', ' ')}."]
                if decision["chosen"]:
                    lines.append(f"Chose: {', '.join(_md(x) for x in decision['chosen'])}.")
                if decision["rejected"]:
                    lines.append(f"Over: {', '.join(_md(x) for x in decision['rejected'])}.")
                lines += ["", decision["outcome"].strip(), ""] if decision["outcome"].strip() else [""]
        if data["notes"]:
            lines += ["## Notes", ""]
            for note in data["notes"]:
                lines += [f"### {_md(note['title'])}", "", note["body"].strip(), ""]
        lines += ["---", "", f"Report ID `{report['id']}`. The JSON version of this report lists the same items with "
                  "identifiers, revisions, and dates."]
        return "\n".join(lines).rstrip() + "\n"

    # Helpers

    def _report(self, report_id: str) -> dict[str, Any]:
        entity = self.store.entity(report_id)
        if entity["type_key"] != "collection":
            raise DevosError("invalid_input", "That item is not a report. Reports are collections.")
        return entity

    def _touch(self, report_id: str) -> None:
        self.store.execute("UPDATE entities SET updated_at=? WHERE id=?", (utcnow(), report_id))

    @staticmethod
    def _qualifiers(edge: dict[str, Any]) -> dict[str, Any]:
        try:
            value = json.loads(edge["qualifiers_json"])
        except (TypeError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    def _members(self, report_id: str) -> dict[str, dict[str, Any]]:
        """Active membership edge per member, preferring a pinned one, then the newest."""
        ids = self.store.merged_ids(report_id)
        rows = self.store.all(
            "SELECT e.id,e.subject_id,e.qualifiers_json,max(c.last_seen_at) AS pinned_at FROM edges e "
            "JOIN claims c ON c.edge_id=e.id AND c.state='active' JOIN entities s ON s.id=e.subject_id "
            f"WHERE e.relation_key='part_of' AND e.object_id IN ({','.join('?' for _ in ids)}) "
            "GROUP BY e.id ORDER BY pinned_at DESC,e.id", tuple(ids))
        members: dict[str, dict[str, Any]] = {}
        for row in rows:
            member_id = self.store.canonical_id(row["subject_id"])
            if member_id == report_id:
                continue
            current = members.get(member_id)
            if current is None or (not self._qualifiers(current).get("revision") and self._qualifiers(row).get("revision")):
                members[member_id] = row
        return members

    def _retract(self, report_id: str, member_id: str) -> int:
        ids, members = self.store.merged_ids(report_id), self.store.merged_ids(member_id)
        return int(self.store.execute(
            "UPDATE claims SET state='retracted' WHERE state='active' AND edge_id IN (SELECT id FROM edges WHERE "
            f"relation_key='part_of' AND object_id IN ({','.join('?' for _ in ids)}) "
            f"AND subject_id IN ({','.join('?' for _ in members)}))", (*ids, *members)).rowcount)

    def _set_member(self, report_id: str, entity_id: str, pin: dict[str, Any] | None) -> None:
        entity = self.store.entity(entity_id)
        member_id = entity["id"]
        if member_id == report_id or entity["type_key"] not in ROLES:
            raise DevosError("invalid_relation", "Reports hold papers, code, models, datasets, notes, and decisions.")
        self._retract(report_id, member_id)
        qualifiers: dict[str, Any] = {"role": ROLES[entity["type_key"]]}
        if pin:
            qualifiers["revision"] = pin
        self.store.execute("INSERT OR IGNORE INTO edges VALUES (?,?,?,?,?,?,?)",
                           (uid(), member_id, "part_of", report_id, canonical(qualifiers), digest(qualifiers), utcnow()))
        edge = self.store.one("SELECT id FROM edges WHERE subject_id=? AND relation_key='part_of' AND object_id=? "
                              "AND qualifier_hash=?", (member_id, report_id, digest(qualifiers)))
        assert edge
        # A re-pin to an earlier pin's exact value reactivates that claim; history keeps both.
        self.vault._claim(edge_id=edge["id"], predicate="exists", value=True)

    def _latest(self, entity_id: str) -> dict[str, Any] | None:
        """Newest observed revision claim for an item, with the time its source was read."""
        ids = self.store.merged_ids(entity_id)
        row = self.store.one(
            "SELECT c.id,c.value_json,COALESCE(s.observed_at,c.last_seen_at) AS observed_at FROM claims c "
            f"LEFT JOIN snapshots s ON s.id=c.snapshot_id WHERE c.entity_id IN ({','.join('?' for _ in ids)}) "
            "AND c.predicate='revision' AND c.state='active' AND c.origin='extracted' "
            "ORDER BY observed_at DESC,c.id LIMIT 1", tuple(ids))
        if not row:
            return None
        value = json.loads(row["value_json"])
        if not isinstance(value, dict) or not value.get("id"):
            return None
        return {**value, "observed_at": row["observed_at"], "claim_id": row["id"]}

    def _observed_pin(self, entity_id: str) -> dict[str, Any] | None:
        latest = self._latest(entity_id)
        if not latest:
            return None
        return {"kind": latest["kind"], "id": latest["id"], "ref": latest.get("ref"), "date": latest.get("date"),
                "source": "observed", "verified": True, "observed_at": latest["observed_at"]}

    def _resolve_pin(self, entity_id: str, revision: str | None, *, offline: bool) -> dict[str, Any] | None:
        entity = self.store.entity(entity_id)
        if entity["type_key"] not in ROLES or entity["type_key"] == "collection":
            raise DevosError("invalid_relation", "Reports hold papers, code, models, datasets, notes, and decisions.")
        if entity["type_key"] not in VERSIONED:
            if revision is not None:
                raise DevosError("invalid_input", "Only papers, repositories, models, and datasets have versions.")
            return None
        if revision is None:
            return self._observed_pin(entity["id"])
        revision = _text(revision, "Revision", limit=MAX_REVISION, required=True) or ""
        if not re.fullmatch(r"[A-Za-z0-9._/+-]+", revision):
            raise DevosError("invalid_input", "A revision is a commit SHA, tag, branch, or version such as v2.")
        source = self._source(entity["id"])
        now = utcnow()
        if entity["type_key"] == "paper":
            return self._arxiv_pin(entity["id"], revision, now)
        if source is None:
            # A manual item has no provider to ask. Keep the text, and say it was not checked.
            return {"kind": "manual", "id": revision, "ref": None, "date": None, "source": "explicit",
                    "verified": False, "observed_at": now}
        adapter, key = source
        from devos.runtime import HTTPTransport, SnapshotFetcher

        if adapter == "github":
            from devos.adapters.github import commit_revision

            fetcher = SnapshotFetcher(self.store, self.transport or HTTPTransport(), adapter="github", offline=offline)
            document = fetcher.fetch(f"{key}/revision/{revision}",
                                     f"https://api.github.com/repos/{key}/commits?sha={quote(revision, safe='')}&per_page=1")
            try:
                items = json.loads(document.body)
            except (ValueError, UnicodeError):
                items = None
            if document.status >= 400 or not isinstance(items, list) or not items:
                raise DevosError("not_found", f"GitHub has no commit, branch, or tag {revision} in {key}.")
            value = commit_revision(items[0], None if re.fullmatch(r"[0-9a-f]{7,40}", revision) else revision)
            if re.fullmatch(r"[0-9a-f]{7,40}", revision) and not value["id"].startswith(revision):
                raise DevosError("not_found", f"GitHub has no commit {revision} in {key}.")
        elif adapter == "huggingface":
            kind, _, repo = key.partition("/")
            fetcher = SnapshotFetcher(self.store, self.transport or HTTPTransport(allowed_hosts=("huggingface.co",)),
                                      adapter="huggingface", offline=offline)
            document = fetcher.fetch(f"{key}/revision/{revision}",
                                     f"https://huggingface.co/api/{kind}s/{quote(repo, safe='/')}/revision/{quote(revision, safe='')}")
            try:
                raw = json.loads(document.body)
            except (ValueError, UnicodeError):
                raw = None
            if document.status >= 400 or not isinstance(raw, dict) or not isinstance(raw.get("sha"), str):
                raise DevosError("not_found", f"Hugging Face has no revision {revision} for {repo}.")
            value = {"kind": "hf_revision", "id": raw["sha"], "ref": None if raw["sha"].startswith(revision) else revision,
                     "date": raw.get("lastModified") if isinstance(raw.get("lastModified"), str) else None}
        else:
            raise DevosError("invalid_input", "Devos cannot check revisions for this source.")
        return {**value, "source": "explicit", "verified": True, "observed_at": now}

    def _arxiv_pin(self, entity_id: str, revision: str, now: str) -> dict[str, Any]:
        arxiv = self.store.identifier_value(entity_id, "arxiv")
        latest = self._latest(entity_id)
        match = re.fullmatch(r"(?:(.+?))?v(\d+)", revision)
        if not arxiv or not match or (match.group(1) and match.group(1).lower() != arxiv.lower()):
            raise DevosError("invalid_input", "Give an arXiv version such as v2 for this paper.")
        number = int(match.group(2))
        seen = re.search(r"v(\d+)$", str((latest or {}).get("id") or ""))
        if number < 1 or (seen and number > int(seen.group(1))):
            raise DevosError("not_found", f"arXiv {arxiv} has no version v{number} as of the last check.")
        return {"kind": "arxiv_version", "id": f"{arxiv}v{number}", "ref": None, "date": None, "source": "explicit",
                "verified": bool(seen), "observed_at": now}

    def _source(self, entity_id: str) -> tuple[str, str] | None:
        for row in self.store.refresh_sources(self.store.merged_ids(entity_id)):
            if row["adapter_key"] in {"github", "huggingface"} and row["resource_key"].endswith("/metadata"):
                return row["adapter_key"], row["resource_key"].removesuffix("/metadata")
        return None

    def _item(self, member_id: str, edge: dict[str, Any]) -> dict[str, Any]:
        brief = self.store.entity_briefs([member_id]).get(member_id) or {
            "id": member_id, "type_key": "note", "name": member_id, "canonical_url": None}
        qualifiers = self._qualifiers(edge)
        type_key = brief["type_key"]
        revision = qualifiers.get("revision") if isinstance(qualifiers.get("revision"), dict) else None
        latest = self._latest(member_id) if type_key in VERSIONED else None
        missing_reason = None
        if type_key not in VERSIONED:
            status = "unversioned"
        elif revision is None:
            status = "missing"
            if latest:
                missing_reason = "not_pinned"
            elif not self.store.imported_ids(self.store.merged_ids(member_id)):
                missing_reason = "not_imported"
            elif self.store.refresh_sources(self.store.merged_ids(member_id)):
                missing_reason = "not_seen"
            else:
                missing_reason = "manual"
        elif latest and latest["id"] != revision.get("id"):
            status = "newer"
        else:
            status = "pinned"
        return {"entity": {key: brief[key] for key in ("id", "type_key", "name", "canonical_url")},
                "role": ROLES.get(type_key, "note"), "status": status, "missing_reason": missing_reason,
                "revision": revision, "latest": {k: v for k, v in latest.items() if k != "claim_id"} if latest else None,
                "pinned_at": edge["pinned_at"], "fetch": _fetch(type_key, self._source(member_id), revision)}

    @staticmethod
    def _counts(items: list[dict[str, Any]]) -> dict[str, int]:
        counts = {status: 0 for status in STATUSES}
        for item in items:
            counts[item["status"]] += 1
        return {"items": len(items), **counts}

    def _summary(self, report_id: str) -> dict[str, Any]:
        entity = self.store.entity(report_id)
        items = [self._item(member_id, edge) for member_id, edge in self._members(entity["id"]).items()]
        last = self.store.one("SELECT max(created_at) AS at FROM report_exports WHERE collection_id=?", (entity["id"],))
        return {"id": entity["id"], "title": entity["values"].get("name", entity["id"]),
                "description": entity["values"].get("description") or "", "updated_at": entity["updated_at"],
                "counts": self._counts(items), "last_export_at": last["at"] if last else None}

    def _dependencies(self, repository_id: str) -> list[dict[str, Any]]:
        rows = self.store.all(
            "SELECT DISTINCT e.qualifiers_json,v.name,COALESCE(s.observed_at,c.last_seen_at) AS observed_at FROM edges e "
            "JOIN claims c ON c.edge_id=e.id AND c.state='active' JOIN entity_views v ON v.entity_id=e.object_id "
            "LEFT JOIN snapshots s ON s.id=c.snapshot_id WHERE e.subject_id=? AND e.relation_key='depends_on' "
            "ORDER BY v.name LIMIT 300", (repository_id,))
        deps = []
        for row in rows:
            qualifiers = self._qualifiers(row)
            deps.append({"name": row["name"], "ecosystem": qualifiers.get("ecosystem"),
                         "specifier": qualifiers.get("specifier") or None, "scope": qualifiers.get("scope"),
                         "_observed_at": row["observed_at"]})
        if deps:
            deps[0]["_observed_at"] = max(d["_observed_at"] or "" for d in deps) or None
        return deps


def _sha(text: str) -> str:
    import hashlib

    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _status_text(item: dict[str, Any]) -> str:
    if item["status"] == "newer":
        return f"pinned; newer `{_md(_short(item['latest_observed']))}` seen"
    if item["status"] == "pinned" and item["revision"] and not item["revision"].get("verified", True):
        return "pinned, not checked"
    return {"pinned": "pinned", "missing": "**missing**", "unversioned": "no versions"}[item["status"]]


def _fetch(type_key: str, source: tuple[str, str] | None, revision: dict[str, Any] | None) -> dict[str, str] | None:
    """How a reader gets exactly this version without Devos. Built only from provider identifiers."""
    rev = (revision or {}).get("id")
    safe = re.compile(r"[A-Za-z0-9._/+-]+")
    if not isinstance(rev, str) or revision is None or revision.get("kind") == "manual" or not safe.fullmatch(rev):
        return None  # Never put text Devos did not check into a shell command.
    if type_key == "paper":
        return {"kind": "link", "value": f"https://arxiv.org/abs/{rev}"}
    if source is None or not safe.fullmatch(source[1]) or ".." in source[1]:
        return None
    adapter, key = source
    if type_key == "repository" and adapter == "github":
        return {"kind": "command",
                "value": f"git clone https://github.com/{key}.git && git -C {key.rsplit('/', 1)[-1]} checkout {rev}"}
    if type_key in {"hf_model", "hf_dataset"} and adapter == "huggingface":
        kind, _, repo = key.partition("/")
        dataset = " --repo-type dataset" if kind == "dataset" else ""
        return {"kind": "command", "value": f"hf download {repo}{dataset} --revision {rev}"}
    return None
