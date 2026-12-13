"""Onboarding imports: GitHub stars and BibTeX libraries become normal ingest jobs.

Neither import fetches item details itself. It works out which inputs the existing adapters
accept (GitHub repositories, arXiv papers, Hugging Face models and datasets) and enqueues one
durable job for them, so retries, rate limits, provenance, and identity reviews behave exactly
as for ``devos extract``. BibTeX entries no adapter can fetch (for example a journal paper with
only a DOI) can be added as manual paper items so the library is not lost.
"""

from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import urlsplit

from devos.core import DevosError, github_slug, safe_url, uid, utcnow
from devos.ports import Storage, Transport
from devos.projects import ProjectService, add_member
from devos.queue import ReadingQueue, check_intent
from devos.adapters.references import arxiv_id, hf_resource
from devos.runtime import HTTPTransport, SnapshotFetcher
from devos.services import IngestService, VaultService

GITHUB_USER = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}")
STARS_PAGE = 100
MAX_STARS = 1000
MAX_BIBTEX_BYTES = 5 * 1024 * 1024
MAX_BIBTEX_ENTRIES = 5000
DOI = re.compile(r"10\.\d{4,9}/\S+")


def _queue_config(queue: str | None, priority: str | None) -> dict[str, Any] | None:
    if queue is None:
        if priority is not None:
            raise DevosError("invalid_input", "Set a queue status to use a priority.")
        return None
    check_intent(queue, priority)
    return {"state": queue, "priority": priority}


class ImportService:
    def __init__(self, store: Storage, *, transport: Transport | None = None):
        self.store = store
        self.transport = transport

    # GitHub stars

    def github_stars(self, user: str, *, limit: int = 100, offline: bool = False,
                     queue: str | None = None, priority: str | None = None,
                     project: str | None = None) -> dict[str, Any]:
        """List a user's public starred repositories and enqueue them as one job."""
        user = user.strip().removeprefix("@")
        if not GITHUB_USER.fullmatch(user):
            raise DevosError("invalid_input", "Use a GitHub username, such as octocat.")
        if not 1 <= limit <= MAX_STARS:
            raise DevosError("invalid_input", f"Star limit must be from 1 to {MAX_STARS}.")
        queue_config = _queue_config(queue, priority)
        user = user.lower()
        transport = self.transport or HTTPTransport(allowed_hosts=("api.github.com",))
        # The same fetcher and GITHUB_TOKEN as the GitHub adapter: retained pages, ETags, and pacing.
        fetcher = SnapshotFetcher(self.store, transport, adapter="github", offline=offline)
        slugs: list[str] = []
        skipped: list[dict[str, str]] = []
        page, truncated, freshness = 1, False, set()
        while len(slugs) < limit:
            document = fetcher.fetch(f"stars/{user}/page/{page}",
                                     f"https://api.github.com/users/{user}/starred?per_page={STARS_PAGE}&page={page}")
            freshness.add(document.freshness)
            try:
                rows = json.loads(document.body)
                if not isinstance(rows, list):
                    raise ValueError
            except (ValueError, UnicodeError):
                raise DevosError("invalid_payload", "GitHub returned a malformed star list.") from None
            for row in rows:
                repo = row.get("repo", row) if isinstance(row, dict) else None
                if not isinstance(repo, dict) or not isinstance(name := repo.get("full_name"), str):
                    skipped.append({"input": "(unknown)", "reason": "not a repository"})
                    continue
                if repo.get("private") is True:
                    skipped.append({"input": name, "reason": "private repository"})
                    continue
                try:
                    slug = github_slug(name)
                except DevosError:
                    skipped.append({"input": name, "reason": "not a repository"})
                    continue
                if slug in slugs:
                    continue
                if len(slugs) >= limit:
                    truncated = True
                    break
                slugs.append(slug)
            if len(rows) < STARS_PAGE:
                break
            page += 1
            if len(slugs) >= limit:
                truncated = True
        job_id = None
        if slugs:
            job_id = IngestService(self.store, transport=self.transport).enqueue(
                slugs, offline=offline, adapter="github", queue=queue_config, project=project)
        return {"source": "github_stars", "user": user, "job_id": job_id, "inputs": slugs,
                "found": len(slugs), "truncated": truncated, "skipped": skipped, "added": [],
                "existing": [], "listing_freshness": sorted(freshness)}

    # BibTeX

    def bibtex(self, text: str, *, offline: bool = False, add_unmatched: bool = True,
               queue: str | None = None, priority: str | None = None,
               project: str | None = None) -> dict[str, Any]:
        """Map BibTeX entries to adapter inputs, enqueue them, and add the rest as manual papers."""
        if len(text.encode("utf-8", "surrogatepass")) > MAX_BIBTEX_BYTES:
            raise DevosError("invalid_input", "BibTeX input must be at most 5 MB.")
        queue_config = _queue_config(queue, priority)
        project_id = ProjectService(self.store).resolve(project) if project else None
        try:
            import bibtexparser
        except ImportError:
            raise DevosError("bibtex_unavailable",
                             "Install the bibtex extra: pip install 'devos-vault[bibtex]'.") from None
        library = bibtexparser.parse_string(text)
        entries = library.entries
        if len(entries) > MAX_BIBTEX_ENTRIES:
            raise DevosError("invalid_input", f"BibTeX input must have at most {MAX_BIBTEX_ENTRIES} entries.")
        inputs: list[str] = []
        unmatched: list[dict[str, Any]] = []
        skipped: list[dict[str, str]] = [{"input": "(unparsed block)", "reason": "invalid BibTeX"}
                                         for _ in library.failed_blocks]
        for entry in entries:
            fields = {key.lower(): _clean(str(field.value)) for key, field in entry.fields_dict.items()}
            match = _entry_input(fields)
            if match:
                if match not in inputs:
                    inputs.append(match)
            elif fields.get("title"):
                unmatched.append({"key": entry.key, **fields})
            else:
                skipped.append({"input": entry.key, "reason": "no title, arXiv ID, or supported URL"})
        added: list[dict[str, str]] = []
        existing: list[dict[str, str]] = []
        for fields in unmatched:
            if not add_unmatched:
                skipped.append({"input": fields["key"], "reason": "no arXiv ID or supported URL"})
                continue
            outcome = self._manual_paper(fields, queue_config, project_id)
            (added if outcome["outcome"] == "added" else existing).append(outcome)
        job_id = None
        if inputs:
            job_id = IngestService(self.store, transport=self.transport).enqueue(
                inputs, offline=offline, queue=queue_config, project=project_id)
        return {"source": "bibtex", "job_id": job_id, "inputs": inputs, "found": len(entries),
                "truncated": False, "skipped": skipped, "added": added, "existing": existing,
                "listing_freshness": []}

    def _manual_paper(self, fields: dict[str, str], queue: dict[str, Any] | None,
                      project_id: str | None = None) -> dict[str, str]:
        doi = _doi(fields)
        url = f"https://doi.org/{doi}" if doi else fields.get("url")
        try:
            url = safe_url(url) if url else None
        except DevosError:
            url = None
        with self.store.transaction():
            found = None
            if doi:
                found = self.store.one("SELECT entity_id FROM identifiers WHERE namespace='doi' AND normalized_value=?",
                                       (doi.lower(),))
            if not found and url:
                found = self.store.one("SELECT entity_id FROM identifiers WHERE namespace='url' AND normalized_value=?",
                                       (url,))
            if found:
                entity_id = self.store.canonical_id(found["entity_id"])
                outcome = "existing"
            else:
                vault = VaultService(self.store)
                entity_id = vault._new_entity("paper")
                values = {"name": fields["title"], "description": _citation(fields), "canonical_url": url}
                for predicate, value in values.items():
                    if value:
                        vault._claim(entity_id=entity_id, predicate=predicate, value=value)
                for namespace, value in (("url", url), ("doi", doi.lower() if doi else None)):
                    if value:
                        self.store.execute("INSERT INTO identifiers VALUES (?,?,?,?,?,?)",
                                           (uid(), entity_id, namespace, value, "alias", utcnow()))
                self.store.rebuild_view(entity_id)
                outcome = "added"
            if queue:
                ReadingQueue(self.store).ensure(entity_id, queue["state"], queue["priority"])
            if project_id:
                add_member(self.store, project_id, entity_id)
        return {"input": fields["key"], "entity_id": entity_id, "name": fields["title"], "outcome": outcome}


def _clean(value: str) -> str:
    return " ".join(value.replace("{", "").replace("}", "").split())


def _doi(fields: dict[str, str]) -> str | None:
    raw = fields.get("doi", "")
    raw = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:)", "", raw.strip(), flags=re.I)
    return raw if DOI.fullmatch(raw) else None


def _entry_input(fields: dict[str, str]) -> str | None:
    """The adapter input for an entry, or None. arXiv wins over URLs: it is the fetchable record."""
    candidates: list[str] = []
    prefix = (fields.get("archiveprefix") or fields.get("eprinttype") or "").lower()
    if fields.get("eprint") and prefix in {"arxiv", ""}:
        candidates.append(fields["eprint"])
    doi = _doi(fields) or ""
    if doi.lower().startswith("10.48550/arxiv."):
        candidates.append(doi[len("10.48550/arxiv."):])
    for key in ("journal", "note", "howpublished"):
        found = re.search(r"arxiv[:\s]+([a-z.-]*/?\d{4}\.?\d{3,5}(?:v\d+)?)", fields.get(key, ""), re.I)
        if found:
            candidates.append(found.group(1))
    for candidate in candidates:
        try:
            return "arxiv:" + re.sub(r"v\d+$", "", arxiv_id(candidate))
        except DevosError:
            continue
    url = fields.get("url", "").strip()
    if not url:
        return None
    try:
        host = urlsplit(safe_url(url)).hostname
        if host in {"arxiv.org", "www.arxiv.org", "export.arxiv.org"}:
            return "arxiv:" + re.sub(r"v\d+$", "", arxiv_id(url))
        if host in {"github.com", "www.github.com"}:
            parts = urlsplit(url).path.strip("/").split("/")
            return github_slug("/".join(parts[:2])) if len(parts) >= 2 else None
        if host in {"huggingface.co", "www.huggingface.co"}:
            kind, repo_id = hf_resource(url)
            return f"https://huggingface.co/{'datasets/' if kind == 'dataset' else ''}{repo_id}"
    except DevosError:
        return None
    return None


def _citation(fields: dict[str, str]) -> str | None:
    authors = fields.get("author", "")
    names = [name.strip() for name in authors.split(" and ") if name.strip()]
    who = names[0] + (" et al." if len(names) > 2 else f" and {names[1]}" if len(names) == 2 else "") if names else ""
    venue = fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or ""
    parts = [part for part in (who, f"({fields['year']})" if fields.get("year") else "", venue) if part]
    return " ".join(parts) or None
