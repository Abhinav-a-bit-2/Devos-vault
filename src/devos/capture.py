"""Browser extension capture: pairing, tokens, and the four things the extension may do.

The extension is a narrow door into the vault. After pairing it holds one long random token, and
that token works only on ``/api/capture/*`` (see ``web.py``): list projects, check a URL, save a
URL, save a highlight. It cannot read item content, delete anything, or reach the rest of the API.

Pairing: ``devos extension pair`` or the web app's Settings show a one-time six-digit code. The
extension exchanges it for a token. A code lives ten minutes, works once, and every live code dies
after five wrong guesses in a row, so guessing a code is not practical. Only SHA-256 hashes of codes
and tokens are stored.

Saving reuses the normal paths, so provenance is the same as adding a URL in the app:

- arXiv, GitHub, Hugging Face, and PyPI project URLs become a normal ingest job (or, when the item is already in
  the vault, are added to the project at once).
- Any other URL becomes a ``web_page`` item with its title and URL.
- A note or highlight becomes a ``note`` item whose text is a manual claim (actor and time), linked
  to the page with ``mentions``. For a pending import the link is made when the job commits.
"""

from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlsplit

from devos.adapters.pypi import pypi_name
from devos.adapters.references import arxiv_id, hf_resource
from devos.core import DevosError, github_slug, safe_url, uid, utcnow
from devos.ports import Storage
from devos.projects import ProjectService, add_member
from devos.queue import ReadingQueue
from devos.services import IngestService, VaultService

CODE_TTL = 600
CODE_ATTEMPTS = 5
MAX_TOKENS = 20
MAX_TITLE = 500
MAX_NOTE = 20_000
MAX_NAME = 80
# last_used_at is written at most this often, so a busy saved-tick does not write on every check.
TOUCH_INTERVAL = 60

KIND_LABELS = {"paper": "arXiv paper", "repository": "GitHub repository", "hf_model": "Hugging Face model",
               "hf_dataset": "Hugging Face dataset", "package": "PyPI package", "web_page": "Web page"}


def _hash(secret: str) -> str:
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()


def classify(url: str) -> dict[str, Any]:
    """What a page URL is: the item type, the ingest input (None for plain pages), and the identifiers
    that find it in the vault. Pure; never touches the network."""
    if not isinstance(url, str) or not url.strip() or len(url) > 2048:
        raise DevosError("invalid_input", "Save an HTTP(S) page URL of at most 2048 characters.")
    clean = safe_url(url.strip())
    host = (urlsplit(clean).hostname or "").removeprefix("www.")
    try:
        if host in {"arxiv.org", "export.arxiv.org"}:
            paper = re.sub(r"v\d+$", "", arxiv_id(clean))
            return {"url": clean, "type": "paper", "input": f"arxiv:{paper}",
                    "lookup": [("arxiv", paper), ("url", f"https://arxiv.org/abs/{paper}")]}
        if host == "github.com":
            parts = urlsplit(clean).path.strip("/").split("/")
            if len(parts) >= 2 and parts[0] not in {"orgs", "settings", "topics", "marketplace", "sponsors", "apps"}:
                slug = github_slug("/".join(parts[:2]))
                return {"url": clean, "type": "repository", "input": slug,
                        "lookup": [("url", f"https://github.com/{slug}")]}
        if host == "huggingface.co":
            kind, repo_id = hf_resource(clean)
            prefix = "datasets/" if kind == "dataset" else ""
            return {"url": clean, "type": f"hf_{kind}", "input": f"https://huggingface.co/{prefix}{repo_id}",
                    "lookup": [(f"huggingface:{kind}", repo_id.lower()),
                               ("url", f"https://huggingface.co/{prefix}{repo_id}")]}
        if host == "pypi.org":
            name = pypi_name(clean)
            # Only the pypi identifier finds it: a page saved as a plain web page before PyPI was a
            # source is imported as a package, and the shared URL goes to review instead of hiding it.
            return {"url": clean, "type": "package", "input": f"pypi:{name}", "lookup": [("pypi", name)]}
    except DevosError:
        pass  # A page on a known site that is not a fetchable record (an issue list, a Space) is a web page.
    return {"url": clean, "type": "web_page", "input": None, "lookup": [("url", clean)]}


class CaptureService:
    def __init__(self, store: Storage):
        self.store = store

    # Pairing and tokens

    def create_pairing_code(self) -> dict[str, Any]:
        code = f"{secrets.randbelow(1_000_000):06d}"
        now = time.time()
        with self.store.transaction():
            self.store.execute("DELETE FROM pairing_codes WHERE expires_at<? OR used_at IS NOT NULL", (now,))
            self.store.execute("INSERT OR REPLACE INTO pairing_codes VALUES (?,?,?,0,NULL)",
                               (_hash(code), utcnow(), now + CODE_TTL))
        return {"code": code, "expires_in": CODE_TTL}

    def pair(self, code: str, name: str = "Browser extension") -> dict[str, Any]:
        code = re.sub(r"\D", "", code or "")
        name = " ".join((name or "").split())[:MAX_NAME] or "Browser extension"
        now = time.time()
        with self.store.transaction():
            row = None
            if len(code) == 6:
                row = self.store.one("SELECT * FROM pairing_codes WHERE code_hash=? AND used_at IS NULL "
                                     "AND expires_at>=? AND failed_attempts<?", (_hash(code), now, CODE_ATTEMPTS))
            if not row:
                # Every wrong guess counts against every live code.
                self.store.execute("UPDATE pairing_codes SET failed_attempts=failed_attempts+1 WHERE used_at IS NULL")
                failed = True
            else:
                failed = False
                live = self.store.one("SELECT count(*) AS n FROM extension_tokens WHERE revoked_at IS NULL")["n"]
                if live >= MAX_TOKENS:
                    raise DevosError("invalid_input",
                                     f"At most {MAX_TOKENS} extensions can be paired. Revoke one first.")
                self.store.execute("UPDATE pairing_codes SET used_at=? WHERE code_hash=?", (utcnow(), row["code_hash"]))
                token = "devos_" + secrets.token_urlsafe(32)
                token_id = uid()
                self.store.execute("INSERT INTO extension_tokens VALUES (?,?,?,?,NULL,NULL)",
                                   (token_id, name, _hash(token), utcnow()))
        if failed:
            raise DevosError("pairing_failed",
                             "That code is wrong or has expired. Make a new one in Devos and try again.")
        return {"token": token, "id": token_id, "name": name}

    def authenticate(self, token: str | None) -> dict[str, Any]:
        if not token or not token.startswith("devos_") or len(token) > 200:
            raise DevosError("unauthorized", "Pair the extension with Devos first.")
        row = self.store.one("SELECT * FROM extension_tokens WHERE token_hash=?", (_hash(token),))
        if not row or not hmac.compare_digest(row["token_hash"], _hash(token)) or row["revoked_at"]:
            raise DevosError("unauthorized", "This extension is not paired any more. Pair it again in its options.")
        last = row["last_used_at"]
        if not last or last < _iso_ago(TOUCH_INTERVAL):
            with self.store.transaction():
                self.store.execute("UPDATE extension_tokens SET last_used_at=? WHERE id=?", (utcnow(), row["id"]))
        return {"id": row["id"], "name": row["name"]}

    def tokens(self) -> list[dict[str, Any]]:
        return self.store.all("SELECT id,name,created_at,last_used_at,revoked_at FROM extension_tokens "
                              "ORDER BY revoked_at IS NOT NULL,created_at DESC")

    def revoke(self, token_id: str) -> dict[str, Any]:
        with self.store.transaction():
            row = self.store.one("SELECT id FROM extension_tokens WHERE id=?", (token_id,))
            if not row:
                raise DevosError("not_found", "No paired extension with that ID.")
            self.store.execute("UPDATE extension_tokens SET revoked_at=coalesce(revoked_at,?) WHERE id=?",
                               (utcnow(), token_id))
        return self.store.one("SELECT id,name,created_at,last_used_at,revoked_at FROM extension_tokens WHERE id=?",
                              (token_id,)) or {}

    # What the extension may do

    def projects(self) -> list[dict[str, Any]]:
        rows = self.store.all(
            "SELECT e.id,v.name,s.color FROM entities e JOIN project_state s ON s.project_id=e.id "
            "JOIN entity_views v ON v.entity_id=e.id WHERE e.type_key='project' AND e.merged_into_id IS NULL "
            "AND s.status='active' ORDER BY s.sort_order,e.created_at")
        return [{"id": row["id"], "name": row["name"], "color": row["color"]} for row in rows]

    def check(self, url: str) -> dict[str, Any]:
        page = classify(url)
        entity_id = self._find(page)
        projects: list[dict[str, Any]] = []
        name = None
        if entity_id:
            name = self.store.one("SELECT name FROM entity_views WHERE entity_id=?", (entity_id,))["name"]
            projects = self.store.all(
                "SELECT m.project_id AS id,v.name,s.color FROM project_members m "
                "JOIN entity_views v ON v.entity_id=m.project_id JOIN project_state s ON s.project_id=m.project_id "
                "WHERE m.entity_id=? AND s.status='active' ORDER BY v.name", (entity_id,))
        return {"url": page["url"], "type": page["type"], "kind": KIND_LABELS[page["type"]],
                "saved": bool(entity_id), "entity_id": entity_id, "name": name, "projects": projects,
                "pending": bool(not entity_id and page["input"] and self._pending(page["input"]))}

    def save(self, url: str, *, title: str = "", project: str, note: str = "", highlight: str = "",
             queue: bool | None = None) -> dict[str, Any]:
        """Save a page into a project, with an optional note or highlight. ``queue`` None means the
        default: papers go to the reading queue, everything else does not."""
        page = classify(url)
        title = " ".join((title or "").split())[:MAX_TITLE]
        note, highlight = (note or "").strip(), (highlight or "").strip()
        if len(note) > MAX_NOTE or len(highlight) > MAX_NOTE:
            raise DevosError("invalid_input", f"A note or highlight must be at most {MAX_NOTE} characters.")
        projects = ProjectService(self.store)
        project_id = projects.resolve(project)
        projects._writable(project_id)
        if queue is None:
            queue = page["type"] == "paper"
        vault = IngestService(self.store)
        label = title or page["url"]
        with self.store.transaction():
            entity_id = self._find(page)
            outcome = "existing" if entity_id else None
            if not entity_id and page["input"] is None:
                entity_id = vault._new_entity("web_page")
                vault._claim(entity_id=entity_id, predicate="name", value=label)
                vault._claim(entity_id=entity_id, predicate="canonical_url", value=page["url"])
                self.store.execute("INSERT INTO identifiers VALUES (?,?,?,?,?,?)",
                                   (uid(), entity_id, "url", page["url"], "alias", utcnow()))
                self.store.rebuild_view(entity_id)
                outcome = "added"
            note_ids = [self._note(vault, kind, text, label, page["url"], project_id)
                        for kind, text in (("Note", note), ("Highlight", highlight)) if text]
            if entity_id:
                added = add_member(self.store, project_id, entity_id)
                queued = bool(queue) and ReadingQueue(self.store).ensure(entity_id, "to_read", None)
                for note_id in note_ids:
                    vault._link(note_id, "mentions", entity_id, {})
                result = {"outcome": outcome, "entity_id": entity_id, "job_id": None, "added_to_project": added,
                          "queued": queued}
        if not entity_id:
            # A fetchable record that is not in the vault yet: the normal import job, outside the write above.
            job_id = vault.enqueue([page["input"]], project=project_id, notes=note_ids,
                                   queue={"state": "to_read", "priority": None} if queue else None)
            result = {"outcome": "importing", "entity_id": None, "job_id": job_id, "added_to_project": True,
                      "queued": bool(queue)}
        return {**result, "url": page["url"], "type": page["type"], "kind": KIND_LABELS[page["type"]],
                "note_ids": note_ids, "project": {"id": project_id, "name": projects.summary(project_id)["name"]}}

    # Internals

    def _find(self, page: dict[str, Any]) -> str | None:
        for namespace, value in page["lookup"]:
            row = self.store.one("SELECT entity_id FROM identifiers WHERE namespace=? AND normalized_value=?",
                                 (namespace, value))
            if row:
                return self.store.canonical_id(row["entity_id"])
        return None

    def _pending(self, value: str) -> bool:
        return bool(self.store.one("SELECT 1 FROM job_targets WHERE input=? AND state IN "
                                   "('pending','running','retry_wait') LIMIT 1", (value,)))

    def _note(self, vault: VaultService, kind: str, text: str, title: str, url: str, project_id: str) -> str:
        note_id = vault._new_entity("note")
        name = f"{kind}: {title}"
        vault._claim(entity_id=note_id, predicate="name", value=name[:MAX_TITLE])
        vault._claim(entity_id=note_id, predicate="description", value=f"Saved from {url}")
        vault._claim(entity_id=note_id, predicate="body", value=text)
        self.store.rebuild_view(note_id)
        add_member(self.store, project_id, note_id)
        return note_id


def _iso_ago(seconds: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="microseconds")
