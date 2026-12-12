"""A sample vault built offline, so a new user can try Devos without importing anything.

The repositories, models, and datasets are fictional; the papers are real arXiv titles and
abstracts. Every provider response comes from :class:`DemoTransport`, so building the demo
makes no network requests.
"""

from __future__ import annotations

import base64
import copy
import json
import zlib
from pathlib import Path
from typing import Any

from devos.core import DevosError
from devos.ports import Response
from devos.runtime import HTTPTransport

MARKER = "About this demo vault"
DEFAULT_PATH = Path.home() / ".devos" / "demo.sqlite3"

_REPOS: dict[str, dict[str, Any]] = {
    "lumen-ai/vectorkit": dict(
        desc="Fast local vector search with HNSW and product quantization", lang="Python",
        topics=["vector-search", "ann", "embeddings"], lic="MIT", stars=4210,
        readme="# VectorKit\nLocal approximate nearest-neighbour search.\nImplements ideas from "
               "https://arxiv.org/abs/1702.08734\nWorks with https://huggingface.co/lumen-ai/minilm-embed\n"
               + "\n".join(f"Usage line {i}" for i in range(30)),
        reqs="numpy>=1.26\nfaiss-cpu==1.8.0\nscipy\n"),
    "lumen-ai/fastindex": dict(
        desc="A GPU-first ANN index for billion-scale retrieval", lang="C++",
        topics=["ann", "gpu", "retrieval"], lic="Apache-2.0", stars=1880,
        readme="# FastIndex\nBillion-scale retrieval on one GPU.\nBased on https://arxiv.org/abs/1702.08734\n",
        reqs=None),
    "orbit-labs/tinyattn": dict(
        desc="Minimal, readable transformer attention kernels for teaching", lang="Python",
        topics=["transformers", "attention", "education"], lic="MIT", stars=932,
        readme="# tinyattn\nReference implementation of https://arxiv.org/abs/1706.03762\n"
               "Trained on https://huggingface.co/datasets/orbit-labs/tiny-stories-clean\n",
        reqs="torch>=2.3\nnumpy>=1.26\neinops\n"),
    "orbit-labs/rag-pipeline": dict(
        desc="Retrieval-augmented generation pipeline with pluggable retrievers", lang="Python",
        topics=["rag", "llm", "retrieval"], lic="BSD-3-Clause", stars=2675,
        readme="# rag-pipeline\nImplements https://arxiv.org/abs/2005.11401 with VectorKit retrieval.\n"
               "Uses https://github.com/lumen-ai/vectorkit\nGenerator: https://huggingface.co/orbit-labs/rag-gen-7b\n",
        reqs="torch>=2.3\ntransformers==4.44.0\nnumpy>=1.26\nvectorkit\n"),
    "notesmith/lora-lab": dict(
        desc="Low-rank adaptation experiments and training scripts", lang="Jupyter Notebook",
        topics=["lora", "fine-tuning", "peft"], lic="Apache-2.0", stars=511,
        readme="# lora-lab\nExperiments reproducing https://arxiv.org/abs/2106.09685\n",
        reqs="torch>=2.3\ntransformers==4.44.0\npeft\n"),
}
_PAPERS: dict[str, tuple[str, str, list[str], str | None]] = {
    "1706.03762": ("Attention Is All You Need",
                   "The dominant sequence transduction models are based on complex recurrent or convolutional neural "
                   "networks. We propose a new simple network architecture, the Transformer, based solely on "
                   "attention mechanisms.", ["Ashish Vaswani", "Noam Shazeer", "Niki Parmar"],
                   "https://github.com/orbit-labs/tinyattn"),
    "2005.11401": ("Retrieval-Augmented Generation for Knowledge-Intensive NLP Tasks",
                   "Large pre-trained language models store factual knowledge in their parameters. We explore a "
                   "general-purpose fine-tuning recipe for retrieval-augmented generation.",
                   ["Patrick Lewis", "Ethan Perez"], "https://github.com/orbit-labs/rag-pipeline"),
    "2106.09685": ("LoRA: Low-Rank Adaptation of Large Language Models",
                   "We propose Low-Rank Adaptation, or LoRA, which freezes the pre-trained model weights and injects "
                   "trainable rank decomposition matrices into each layer.", ["Edward J. Hu", "Yelong Shen"], None),
    "1702.08734": ("Billion-scale similarity search with GPUs",
                   "Similarity search finds application in specialized database systems handling complex data such "
                   "as images or videos. We propose a design for k-selection on GPUs.",
                   ["Jeff Johnson", "Matthijs Douze", "Hervé Jégou"], "https://github.com/lumen-ai/fastindex"),
}
_MODELS: dict[str, dict[str, Any]] = {
    "lumen-ai/minilm-embed": dict(
        desc="Small sentence-embedding model tuned for local search", tag="sentence-similarity",
        lib="sentence-transformers", card={"datasets": ["orbit-labs/tiny-stories-clean"], "license": "apache-2.0"},
        arxiv="1702.08734"),
    "orbit-labs/rag-gen-7b": dict(
        desc="7B generator fine-tuned for retrieval-augmented answering", tag="text-generation", lib="transformers",
        card={"base_model": "orbit-labs/base-7b", "base_model_relation": "finetune",
              "datasets": ["orbit-labs/wiki-qa-pairs"], "license": "llama3"}, arxiv="2005.11401"),
}
_DATASETS: dict[str, dict[str, Any]] = {
    "orbit-labs/tiny-stories-clean": dict(desc="Deduplicated short stories for small-model pretraining",
                                          lic="cdla-sharing-1.0"),
    "orbit-labs/wiki-qa-pairs": dict(desc="Question and answer pairs grounded in Wikipedia passages",
                                     lic="cc-by-sa-4.0"),
}
_WATCHED = ("lumen-ai/vectorkit", "orbit-labs/rag-pipeline", "hf:orbit-labs/rag-gen-7b")
_PROVIDER_HOSTS = ("api.github.com", "export.arxiv.org", "huggingface.co")


def _json(value: Any) -> Response:
    return Response(200, {"etag": '"demo"'}, json.dumps(value).encode())


def _b64(path: str, text: str) -> dict[str, str]:
    return {"path": path, "encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


class DemoTransport:
    """Answers provider requests for the demo items from built-in data.

    ``changed=True`` serves the "after" state: the upstream edits the demo uses to fill the
    change inbox. Requests for anything else go to ``fallback`` (or get a 404 when it is None).
    """

    def __init__(self, *, changed: bool = False, fallback: Any = None):
        self.repos = copy.deepcopy(_REPOS)
        self.models = copy.deepcopy(_MODELS)
        self.fallback = fallback
        if changed:
            self.apply_upstream_changes()

    def apply_upstream_changes(self) -> None:
        vectorkit = self.repos["lumen-ai/vectorkit"]
        vectorkit.update(lic="Apache-2.0", desc="Fast local vector search with HNSW, PQ and filtering",
                         readme=vectorkit["readme"].replace("Usage line 3", "Breaking: index format v2")
                         + "\nNew: metadata filtering\n", sha="b7e1d93c0a2f4e6b8d0c2a4e6f8b0d2c4e6a8b0c")
        rag = self.repos["orbit-labs/rag-pipeline"]
        rag["readme"] = rag["readme"].replace("Uses https://github.com/lumen-ai/vectorkit\n",
                                              "Uses https://github.com/lumen-ai/fastindex\n")
        generator = self.models["orbit-labs/rag-gen-7b"]
        generator["card"] = {**generator["card"], "license": "other",
                             "datasets": ["orbit-labs/wiki-qa-pairs", "orbit-labs/tiny-stories-clean"]}
        generator["sha"] = "rev-ffe901"

    def get(self, url: str, headers: dict[str, str]) -> Response:
        response = self._answer(url)
        if response is not None:
            return response
        if self.fallback is not None:
            return self.fallback.get(url, headers)
        return Response(404, {}, b"")

    def _answer(self, url: str) -> Response | None:
        github = "https://api.github.com/repos/"
        if url.startswith(github):
            parts = url[len(github):].split("?")[0].split("/")
            slug, tail = "/".join(parts[:2]), "/".join(parts[2:])
            repo = self.repos.get(slug)
            if repo is None:
                return None
            if not tail:
                return _json({"id": zlib.crc32(slug.encode()) % 10**6, "full_name": slug, "private": False,
                              "description": repo["desc"], "language": repo["lang"], "topics": repo["topics"],
                              "license": {"spdx_id": repo["lic"]}, "stargazers_count": repo["stars"],
                              "forks_count": repo["stars"] // 9, "archived": False, "default_branch": "main"})
            if tail == "readme":
                return _json(_b64("README.md", repo["readme"]))
            if tail == "contents/requirements.txt":
                return _json(_b64("requirements.txt", repo["reqs"])) if repo["reqs"] else Response(404, {}, b"")
            if tail.startswith("commits"):
                return _json([{"sha": repo.get("sha", "9f1c2a7e5b3d4a6f8e0c2b4d6f8a0c2e4b6d8f0a"),
                               "commit": {"committer": {"date": "2026-12-01T10:00:00Z"}, "message": "demo"}}])
            return Response(404, {}, b"")
        if url.startswith("https://export.arxiv.org/api/query?id_list="):
            paper_id = url.split("=", 1)[1].split("&")[0].replace("%2F", "/").split("v")[0]
            return Response(200, {}, self._arxiv(paper_id)) if paper_id in _PAPERS else None
        if url.startswith("https://huggingface.co/api/models/"):
            model_id = url.split("/api/models/", 1)[1]
            model = self.models.get(model_id)
            if model is None:
                return None
            return _json({"_id": "m-" + model_id, "id": model_id, "private": False, "description": model["desc"],
                          "pipeline_tag": model["tag"], "library_name": model["lib"], "author": model_id.split("/")[0],
                          "tags": [f"arxiv:{model['arxiv']}", model["tag"]], "downloads": 48210, "likes": 312,
                          "sha": model.get("sha", "rev-a1b2c3"), "lastModified": "2026-11-20T12:00:00Z",
                          "gated": False, "cardData": model["card"]})
        if url.startswith("https://huggingface.co/api/datasets/"):
            dataset_id = url.split("/api/datasets/", 1)[1]
            dataset = _DATASETS.get(dataset_id)
            if dataset is None:
                return None
            return _json({"_id": "d-" + dataset_id, "id": dataset_id, "private": False, "description": dataset["desc"],
                          "tags": ["text", "language:en"], "downloads": 9120, "likes": 87, "sha": "rev-d4e5",
                          "cardData": {"license": dataset["lic"], "language": ["en"]}})
        if url.startswith("https://huggingface.co/") and url.endswith("/raw/main/README.md"):
            name = url[len("https://huggingface.co/"):-len("/raw/main/README.md")]
            known = name in self.models or name.removeprefix("datasets/") in _DATASETS
            return Response(200, {}, f"# {name.split('/')[-1]}\nModel card for {name}.\n".encode()) if known else None
        return None

    @staticmethod
    def _arxiv(paper_id: str) -> bytes:
        title, summary, authors, code = _PAPERS[paper_id]
        names = "".join(f"<author><name>{name}</name></author>" for name in authors)
        comment = f"<arxiv:comment>Code: {code}</arxiv:comment>" if code else ""
        return (f'<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom" '
                f'xmlns:arxiv="http://arxiv.org/schemas/atom"><entry>'
                f"<id>http://arxiv.org/abs/{paper_id}v3</id><updated>2023-08-02T00:00:00Z</updated>"
                f"<published>2020-06-12T00:00:00Z</published><title>{title}</title><summary>{summary}</summary>"
                f'{names}{comment}<category term="cs.CL"/><category term="cs.LG"/></entry></feed>').encode()


def serving_transport() -> DemoTransport:
    """Demo items answer offline; anything you import yourself goes to the real provider."""
    return DemoTransport(changed=True, fallback=HTTPTransport(allowed_hosts=_PROVIDER_HOSTS))


def is_demo_vault(path: Path) -> bool:
    from devos.services import VaultService
    from devos.storage import SQLiteStore

    try:
        store = SQLiteStore(path, read_only=True)
    except Exception:
        return False
    try:
        return any(item["name"] == MARKER for item in VaultService(store).search(MARKER, entity_type="note"))
    except Exception:
        return False
    finally:
        store.close()


def remove_demo_vault(path: Path) -> None:
    if not is_demo_vault(path):
        raise DevosError("invalid_input", f"{path} is not a Devos demo vault, so it was left alone.")
    for suffix in ("", "-wal", "-shm"):
        Path(f"{path}{suffix}").unlink(missing_ok=True)


def build(path: Path) -> dict[str, Any]:
    """Create the demo vault at ``path``, which must not exist yet."""
    from devos.changes import ChangeService
    from devos.decisions import DecisionService
    from devos.experiments import ExperimentService
    from devos.projects import ProjectService
    from devos.queue import ReadingQueue
    from devos.reports import ReportService
    from devos.services import IngestService, VaultService
    from devos.storage import SQLiteStore
    from devos.watches import WatchService

    if path.exists():
        raise DevosError("invalid_input", f"{path} already exists.")
    path.parent.mkdir(parents=True, exist_ok=True)
    transport = DemoTransport()
    store = SQLiteStore(path, create=True)
    try:
        vault = VaultService(store)
        ingest = IngestService(store, transport=transport)
        inputs = (list(_REPOS) + [f"arxiv:{paper}" for paper in _PAPERS] + [f"hf:{model}" for model in _MODELS]
                  + [f"hf:datasets/{dataset}" for dataset in _DATASETS])
        job = ingest.ingest(inputs)
        ids = {target["input"]: target["result"]["entity_id"] for target in job["targets"]
               if target["state"] in ("complete", "committed")}
        missing = [item for item in inputs if item not in ids]
        if missing:
            raise DevosError("operation_failed", "The demo could not import: " + ", ".join(missing))

        vault.add("note", MARKER, description="Sample data for trying Devos. Safe to delete.",
                  body="Everything here was built offline by `devos demo`. The papers are real arXiv papers. "
                       "The repositories, models, and datasets, and the links between them, are made up.\n\n"
                       "Your own vault is a separate file and was not touched. Rebuild this one with "
                       "`devos demo --reset`.")
        notes = vault.add("note", "Retrieval stack notes",
                          description="What I learned comparing ANN libraries for the notes app.",
                          body="VectorKit is easier to embed; FastIndex wins at scale but needs a GPU.\n\n"
                               "Open question: does rag-pipeline pin transformers?")["id"]
        vault.add("topic", "Retrieval", description="Search, indexing and RAG")
        vault.link(notes, "mentions", ids["lumen-ai/vectorkit"])
        vault.link(notes, "mentions", ids["lumen-ai/fastindex"])

        # A manual entry that looks like an imported one, so the Reviews page has something to resolve.
        alias = vault.add("repository", "vectorkit (my fork notes)", url="https://github.com/lumen-ai/vectorkit-alias",
                          description="Notes I kept before importing")["id"]
        with store.transaction():
            ingest._review("identifier_conflict", {"namespace": "url", "value": "https://github.com/lumen-ai/vectorkit-alias",
                                                   "existing_entity": alias, "incoming_entity": ids["lumen-ai/vectorkit"]})

        queue = ReadingQueue(store)
        queue.set(ids["arxiv:2005.11401"], "reading", priority="high")
        queue.set(ids["arxiv:2106.09685"], "to_read")
        queue.set(ids["arxiv:1702.08734"], "to_read", priority="low")
        queue.set(ids["orbit-labs/rag-pipeline"], "to_read", priority="high")
        queue.set(ids["arxiv:1706.03762"], "done")

        projects = ProjectService(store)
        search = projects.create("Notes app: on-device search", color="blue",
                                 goal="Pick a vector search library that runs on a laptop without a GPU, and show it is fast enough.")
        projects.add(search["id"], [ids["lumen-ai/vectorkit"], ids["lumen-ai/fastindex"], ids["arxiv:1702.08734"]], role="source")
        projects.add(search["id"], [ids["orbit-labs/rag-pipeline"], ids["arxiv:2005.11401"]], role="reference")
        projects.add(search["id"], [notes])
        projects.update_member(search["id"], ids["lumen-ai/vectorkit"], note="Current choice. CPU only, MIT licensed.")
        lora = projects.create("Course project: LoRA fine-tune", color="purple",
                               goal="Fine-tune a small model with LoRA on one 24 GB GPU and write up what worked.")
        projects.add(lora["id"], [ids["notesmith/lora-lab"], ids["arxiv:2106.09685"]], role="source")

        decisions = DecisionService(store)
        decisions.create(
            "Use VectorKit over FastIndex for local search", project=search["id"],
            context="The notes app needs on-device semantic search on laptops without a GPU.",
            outcome="VectorKit: CPU-only, MIT licensed, and small enough to bundle. Revisit FastIndex if we add a server tier.",
            chosen=[ids["lumen-ai/vectorkit"]], rejected=[ids["lumen-ai/fastindex"]],
            local_evidence=[{"text": "My benchmark: 18 ms p95 on 200k vectors, M2 laptop", "role": "supports"}])
        decisions.create("Fine-tune with LoRA instead of full fine-tuning", context="We have one 24 GB GPU.",
                         outcome="LoRA via lora-lab scripts.", chosen=[ids["notesmith/lora-lab"]], project=lora["id"])

        experiments = ExperimentService(store)
        experiments.create("VectorKit latency on 200k notes", project=search["id"], uses=[ids["lumen-ai/vectorkit"]],
                           run_status="completed", objective="Is search fast enough on a laptop?",
                           metrics=[{"name": "p95 latency", "value": 18, "unit": "ms"},
                                    {"name": "recall@10", "value": 0.94, "unit": ""}],
                           conclusion="Fast enough. Keep VectorKit.")
        experiments.create("FastIndex on CPU only", project=search["id"], uses=[ids["lumen-ai/fastindex"]],
                           run_status="failed", result="Would not build without CUDA.")
        experiments.create("Rank 8 vs rank 16 adapters", project=lora["id"], run_status="running",
                           hypothesis="Rank 8 is as good as 16 for this dataset.")

        reports = ReportService(store, transport=transport)
        report = reports.create("RAG baseline, December", description="Everything the December RAG baseline ran on.")
        reports.add(report["id"], [ids["orbit-labs/rag-pipeline"], ids["lumen-ai/vectorkit"],
                                   ids["hf:orbit-labs/rag-gen-7b"]], offline=True)

        watches = WatchService(store)
        for key in _WATCHED:
            watches.watch(ids[key])
        # Change upstream, then refresh, so the inbox and a decision show what changed.
        transport.apply_upstream_changes()
        ingest.ingest(list(_WATCHED))
        changes = len(ChangeService(store).list_changes()["items"])
        return {"vault": str(store.path), "items": len(ids), "changes": changes}
    except BaseException:
        store.close()
        for suffix in ("", "-wal", "-shm"):
            Path(f"{path}{suffix}").unlink(missing_ok=True)
        raise
    finally:
        store.close()
