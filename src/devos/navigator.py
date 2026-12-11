"""Paper-to-implementation navigator: from a paper to its code, models, and datasets.

``trail`` reads only the vault. Hop 1 collects repositories, models, and datasets that point at
the paper (``implements``, ``cites``, ``mentions``) or that the paper's own abstract or comment
links (``mentions``). Later hops follow model lineage in reverse (fine-tunes and derivatives of a
model) and ``uses_dataset`` forward. Each hop-1 link gets a label computed at read time from the
edges' active claims, never stored:

- ``confirmed``: a manual ``implements`` link, or the link is mutual (the paper links the item
  and the item links the paper).
- ``author_linked``: the paper links the item, but the item does not link back.
- ``mentioned``: only the item points at the paper.

``discover`` is the one networked call: it asks Hugging Face for models and datasets tagged
``arxiv:<id>`` so users can import them. Results are not stored as claims; importing them runs a
normal ingest job, after which they appear in the trail as ``mentioned`` through their arXiv tag.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import quote

from devos.adapters.references import hf_resource
from devos.core import DevosError
from devos.ports import Storage, Transport
from devos.runtime import HTTPTransport, SnapshotFetcher
from devos.services import IngestService, VaultService
from devos.traversal import Step, walk

LABELS = ("confirmed", "author_linked", "mentioned")
GROUPS = {"repository": "implementations", "hf_model": "models", "hf_dataset": "datasets"}
POINTS_AT_PAPER = {"implements", "cites", "mentions"}
LINEAGE_STEPS: tuple[Step, ...] = ((("fine_tuned_from", "derived_from"), "in"), (("uses_dataset",), "out"))
HOP1_EDGE_LIMIT = 400
DISCOVER_KINDS = ("model", "dataset")
MAX_DISCOVER = 100


def _check(depth: int, limit: int) -> None:
    if not 1 <= depth <= 6 or not 1 <= limit <= 200:
        raise DevosError("invalid_input", "Trail depth must be 1–6 and item limit must be 1–200.")


def label_for(*, manual_implements: bool, from_paper: bool, to_paper: bool) -> str:
    """The verification rule. Kept separate so the rule is easy to read and test."""
    if manual_implements or (from_paper and to_paper):
        return "confirmed"
    return "author_linked" if from_paper else "mentioned"


def _reason(label: str, *, manual: bool, imported: bool) -> str:
    if label == "confirmed":
        return "You marked this as an implementation." if manual else \
            "The paper links it, and it links back to the paper."
    if label == "author_linked":
        return "The paper links it, but it does not link back." + \
            ("" if imported else " Import it to check whether it does.")
    return "It points at the paper; the paper does not link it."


class NavigatorService:
    def __init__(self, store: Storage, *, transport: Transport | None = None):
        self.store = store
        self.transport = transport

    def _paper(self, paper_id: str) -> dict[str, Any]:
        entity = self.store.entity(paper_id)
        if entity["type_key"] != "paper":
            raise DevosError("invalid_input", "A trail starts from a paper.")
        return entity

    # Trail

    def trail(self, paper_id: str, *, depth: int = 3, limit: int = 100) -> dict[str, Any]:
        _check(depth, limit)
        paper = self._paper(paper_id)
        root = paper["id"]
        edges = self.store.active_edges(root, direction="both", limit=HOP1_EDGE_LIMIT + 1)
        truncated = len(edges) > HOP1_EDGE_LIMIT
        hop1: dict[str, list[dict[str, Any]]] = {}
        for edge in edges[:HOP1_EDGE_LIMIT]:
            if edge["other_type"] not in GROUPS or edge["other_id"] == root:
                continue
            if edge["direction"] == "in" and edge["relation_key"] in POINTS_AT_PAPER or \
                    edge["direction"] == "out" and edge["relation_key"] == "mentions":
                if edge["other_id"] not in hop1 and len(hop1) >= limit - 1:
                    truncated = True
                    continue
                hop1.setdefault(edge["other_id"], []).append(edge)

        found = walk(self.store, {root: 1, **{entity_id: 1 for entity_id in hop1}}, LINEAGE_STEPS,
                     depth=depth, limit=limit) if depth > 1 else None
        later: dict[str, dict[str, Any]] = {}  # entity -> the edge that first reached it
        if found:
            truncated = truncated or found.truncated
            for edge in found.edges.values():
                for other in (edge["subject_id"], edge["object_id"]):
                    if other != root and other not in hop1 and other not in later and found.distances.get(other, 0) > 1:
                        parent = edge["object_id"] if other == edge["subject_id"] else edge["subject_id"]
                        if found.distances.get(parent, 99) < found.distances[other]:
                            later[other] = edge

        hop1_edge_ids = [edge["id"] for group in hop1.values() for edge in group]
        claims: dict[str, list[dict[str, Any]]] = {}
        for claim in self.store.claims_with_provenance(edge_ids=hop1_edge_ids + [e["id"] for e in later.values()]):
            claims.setdefault(claim["edge_id"], []).append(claim)
        ids = list(hop1) + list(later)
        briefs = self.store.entity_briefs(ids)
        imported = self.store.imported_ids(ids + [root])
        datasets_used = {entity_id for entity_id in ids if briefs[entity_id]["type_key"] == "hf_model"
                         and self.store.walk_edges(entity_id, ("uses_dataset",), "out", limit=1)}

        items: list[dict[str, Any]] = []
        for entity_id, group in hop1.items():
            manual = any(edge["relation_key"] == "implements" and edge["direction"] == "in" and
                         any(c["origin"] == "manual" for c in claims.get(edge["id"], [])) for edge in group)
            from_paper = any(edge["direction"] == "out" for edge in group)
            to_paper = any(edge["direction"] == "in" for edge in group)
            label = label_for(manual_implements=manual, from_paper=from_paper, to_paper=to_paper)
            items.append(self._item(briefs[entity_id], depth=1, label=label,
                                    reason=_reason(label, manual=manual, imported=entity_id in imported),
                                    imported=entity_id in imported, via=None,
                                    evidence=[self._evidence(edge["id"], edge["relation_key"],
                                                             "from_paper" if edge["direction"] == "out" else "to_paper", c)
                                              for edge in group for c in claims.get(edge["id"], [])]))
        for entity_id, edge in later.items():
            parent = edge["object_id"] if entity_id == edge["subject_id"] else edge["subject_id"]
            relation = edge["relation_key"]
            parent_name = (briefs.get(parent) or {}).get("name") or parent
            reason = f"Dataset declared by {parent_name}." if relation == "uses_dataset" else \
                f"{'Fine-tuned' if relation == 'fine_tuned_from' else 'Derived'} from {parent_name}."
            items.append(self._item(briefs[entity_id], depth=found.distances[entity_id] if found else 2, label=None,
                                    reason=reason, imported=entity_id in imported,
                                    via={"entity_id": parent, "relation": relation, "edge_id": edge["id"]},
                                    evidence=[self._evidence(edge["id"], relation, "lineage", c)
                                              for c in claims.get(edge["id"], [])]))
        rank = {label: index for index, label in enumerate(LABELS)}
        items.sort(key=lambda item: (rank.get(item["label"], 9), item["depth"], (item["name"] or "").lower(), item["id"]))
        groups: dict[str, list[dict[str, Any]]] = {name: [] for name in GROUPS.values()}
        for item in items:
            groups[GROUPS[item["type_key"]]].append(item)
        missing = self._missing(paper, root in imported, groups, datasets_used, truncated)
        counts = {label: sum(1 for item in items if item["label"] == label) for label in LABELS}
        return {"paper": {"id": root, "name": paper["values"].get("name"),
                          "canonical_url": paper["values"].get("canonical_url"),
                          "arxiv_id": self.store.identifier_value(root, "arxiv"), "imported": root in imported},
                "implementations": groups["implementations"], "models": groups["models"],
                "datasets": groups["datasets"], "missing": missing, "counts": counts,
                "truncated": truncated, "max_depth": depth}

    @staticmethod
    def _item(brief: dict[str, Any], *, depth: int, label: str | None, reason: str, imported: bool,
              via: dict[str, Any] | None, evidence: list[dict[str, Any]]) -> dict[str, Any]:
        return {"id": brief["id"], "type_key": brief["type_key"], "name": brief["name"],
                "canonical_url": brief["canonical_url"], "depth": depth, "label": label, "reason": reason,
                "imported": imported, "via": via, "evidence": evidence,
                "can_confirm": brief["type_key"] == "repository" and depth == 1 and label != "confirmed"}

    @staticmethod
    def _evidence(edge_id: str, relation: str, side: str, claim: dict[str, Any]) -> dict[str, Any]:
        return {"edge_id": edge_id, "relation": relation, "side": side, "claim_id": claim["id"],
                "origin": claim["origin"], "source_url": claim["source_url"], "observed_at": claim["observed_at"],
                "locator": claim["locator"]}

    @staticmethod
    def _missing(paper: dict[str, Any], paper_imported: bool, groups: dict[str, list[dict[str, Any]]],
                 datasets_used: set[str], truncated: bool) -> list[dict[str, Any]]:
        missing: list[dict[str, Any]] = []
        if not paper_imported:
            missing.append({"kind": "paper_not_imported", "entity_id": paper["id"],
                            "input": paper["values"].get("canonical_url"),
                            "message": "The paper is only referenced. Import it to read the links in its abstract."})
        if not groups["implementations"]:
            missing.append({"kind": "no_implementation", "entity_id": None, "input": None,
                            "message": "No implementation found: no saved repository links this paper, "
                                       "and the paper links none."})
        for group in ("implementations", "models", "datasets"):
            for item in groups[group]:
                if not item["imported"]:
                    noun = {"implementations": "Repository", "models": "Model", "datasets": "Dataset"}[group]
                    missing.append({"kind": "not_imported", "entity_id": item["id"], "input": item["canonical_url"],
                                    "message": f"{noun} {item['name']} is referenced but not imported."})
        for item in groups["models"]:
            if item["imported"] and item["id"] not in datasets_used:
                missing.append({"kind": "no_dataset", "entity_id": item["id"], "input": None,
                                "message": f"Model {item['name']} declares no dataset."})
        if truncated:
            missing.append({"kind": "truncated", "entity_id": None, "input": None,
                            "message": "The trail was cut short; raise the depth or item limit to see more."})
        return missing

    def confirm(self, repository_id: str, paper_id: str) -> dict[str, Any]:
        """Mark a repository as an implementation: a manual ``implements`` link upgrades it to confirmed."""
        paper = self._paper(paper_id)
        return VaultService(self.store).link(repository_id, "implements", paper["id"])

    # Discovery (networked)

    def discover(self, paper_id: str, *, kinds: tuple[str, ...] = DISCOVER_KINDS, limit: int = 20,
                 offline: bool = False) -> dict[str, Any]:
        """Hugging Face models and datasets tagged with the paper's arXiv ID, most downloaded first."""
        if not 1 <= limit <= MAX_DISCOVER:
            raise DevosError("invalid_input", f"Discovery limit must be from 1 to {MAX_DISCOVER}.")
        if not kinds or set(kinds) - set(DISCOVER_KINDS):
            raise DevosError("invalid_input", "Discover models, datasets, or both.")
        paper = self._paper(paper_id)
        arxiv = self.store.identifier_value(paper["id"], "arxiv")
        if not arxiv:
            raise DevosError("unsupported_input", "Discovery needs a paper with an arXiv ID.")
        transport = self.transport or HTTPTransport(allowed_hosts=("huggingface.co",))
        # The Hugging Face adapter's fetcher: HF_TOKEN, retained listings for offline use, and pacing.
        fetcher = SnapshotFetcher(self.store, transport, adapter="huggingface", offline=offline)
        trail_ids = {item["id"] for group in ("implementations", "models", "datasets")
                     for item in self.trail(paper["id"], limit=200)[group]}
        candidates: list[dict[str, Any]] = []
        truncated: dict[str, bool] = {}
        freshness: set[str] = set()
        for kind in DISCOVER_KINDS:
            if kind not in kinds:
                continue
            tag = quote(f"arxiv:{arxiv}", safe=":")
            document = fetcher.fetch(f"discover/{kind}s/arxiv:{arxiv}/{limit}",
                                     f"https://huggingface.co/api/{kind}s?filter={tag}&sort=downloads&limit={limit + 1}")
            freshness.add(document.freshness)
            try:
                rows = json.loads(document.body)
                if not isinstance(rows, list):
                    raise ValueError
            except (ValueError, UnicodeError):
                raise DevosError("invalid_payload", "Hugging Face returned a malformed search result.") from None
            truncated[kind] = len(rows) > limit
            found: list[tuple[str, dict[str, Any]]] = []
            for row in rows[:limit]:
                if not isinstance(row, dict) or row.get("private") is True or not isinstance(row.get("id"), str):
                    continue
                try:
                    _, repo_id = hf_resource(row["id"], default_kind=kind)
                except DevosError:
                    continue
                found.append((repo_id, row))
            known = self.store.entities_by_identifier(f"huggingface:{kind}", [repo_id.lower() for repo_id, _ in found])
            imported = self.store.imported_ids(list(known.values()))
            for repo_id, row in found:
                entity_id = known.get(repo_id.lower())
                url = f"https://huggingface.co/{'datasets/' if kind == 'dataset' else ''}{repo_id}"
                candidates.append({"kind": kind, "repo_id": repo_id, "url": url, "input": url,
                                   "downloads": row.get("downloads") if isinstance(row.get("downloads"), int) else None,
                                   "likes": row.get("likes") if isinstance(row.get("likes"), int) else None,
                                   "pipeline_tag": row.get("pipeline_tag") if isinstance(row.get("pipeline_tag"), str) else None,
                                   "entity_id": entity_id, "imported": entity_id in imported,
                                   "in_trail": entity_id in trail_ids})
        return {"paper": {"id": paper["id"], "name": paper["values"].get("name"), "arxiv_id": arxiv},
                "candidates": candidates, "truncated": truncated, "listing_freshness": sorted(freshness),
                "source": "huggingface"}

    def import_found(self, inputs: list[str], *, offline: bool = False) -> str | None:
        """Enqueue discovered Hugging Face items as one normal ingest job."""
        if not inputs:
            return None
        for value in inputs:
            hf_resource(value)  # Only Hugging Face model and dataset URLs are accepted here.
        return IngestService(self.store, transport=self.transport).enqueue(inputs, offline=offline, adapter="huggingface")
