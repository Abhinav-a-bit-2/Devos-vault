"""Reading queue and onboarding imports (GitHub stars, BibTeX). Offline: every request is faked."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from devos.cli import main
from devos.core import DevosError
from devos.imports import ImportService
from devos.mcp_server import AgentReader
from devos.queue import ReadingQueue
from devos.reviews import ReviewService
from devos.services import IngestService
from tests.helpers import REPO_URL, FakeTransport, VaultCase, readme, repo, response
from tests.test_providers import ARXIV_URL, provider_routes

try:
    import bibtexparser  # noqa: F401
    BIBTEX_AVAILABLE = True
except ImportError:
    BIBTEX_AVAILABLE = False

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False

STARS = "https://api.github.com/users/octocat/starred?per_page=100&page={}"
LIBRARY = r"""
@article{vaswani2017,
  title = {Attention Is All You Need},
  author = {Vaswani, Ashish and Shazeer, Noam and Parmar, Niki},
  journal = {arXiv preprint arXiv:1706.03762},
  year = {2017}
}
@misc{eprint-style,
  title = {Same paper, eprint fields},
  eprint = {1706.03762v5},
  archivePrefix = {arXiv}
}
@software{vectorkit,
  title = {VectorKit},
  url = {https://github.com/example/vectorkit}
}
@article{nature,
  title = {A {Journal} Paper},
  author = {Doe, Jane and Roe, Richard},
  journal = {Nature},
  year = {2020},
  doi = {https://doi.org/10.1038/s41586-020-0000-0}
}
@misc{empty-entry,
  year = {2021}
}
"""


def star(full_name, **extra):
    return {"full_name": full_name, "private": False, **extra}


def github_routes():
    return {REPO_URL: response(repo()), REPO_URL + "/readme": response(readme())}


class QueueTests(VaultCase):
    def setUp(self):
        super().setUp()
        self.queue = ReadingQueue(self.store)
        self.paper = self.vault.add("paper", "Attention", url="https://arxiv.org/abs/1706.03762")["id"]
        self.repo = self.vault.add("repository", "VectorKit", url="https://github.com/example/vectorkit")["id"]
        self.model = self.vault.add("hf_model", "BERT")["id"]

    def test_queue_orders_reading_then_priority_then_oldest(self):
        self.queue.set(self.paper, "to_read")
        self.queue.set(self.repo, "to_read", priority="high")
        self.queue.set(self.model, "reading")
        result = self.queue.list()
        self.assertEqual([item["id"] for item in result["items"]], [self.model, self.repo, self.paper])
        self.assertEqual(result["counts"], {"to_read": 2, "reading": 1, "done": 0})
        self.queue.set(self.model, "done")
        self.assertEqual([item["id"] for item in self.queue.list()["items"]], [self.repo, self.paper])
        self.assertEqual([item["id"] for item in self.queue.list(states=("done",))["items"]], [self.model])
        self.assertEqual([item["id"] for item in self.queue.list(entity_type="paper")["items"]], [self.paper])
        self.assertTrue(self.queue.list(limit=1)["truncated"])

    def test_every_change_is_kept_as_claim_history(self):
        self.queue.set(self.paper, "to_read", priority="low")
        self.queue.set(self.paper, "reading")
        self.queue.set(self.paper, "to_read")
        history = self.queue.history(self.paper)["history"]
        self.assertEqual([step["state"] for step in history], ["to_read", "reading", "to_read"])
        self.assertEqual([step["claim_state"] for step in history], ["superseded", "superseded", "active"])
        self.assertEqual(history[-1]["priority"], "low")  # kept when not given
        self.assertEqual(self.vault.show(self.paper)["values"]["status"]["state"], "to_read")
        self.queue.remove(self.paper)
        self.assertEqual(self.queue.history(self.paper)["history"][-1]["claim_state"], "retracted")
        self.assertIsNone(self.queue.item(self.paper)["status"])
        self.assertNotIn("status", self.vault.show(self.paper)["values"])
        with self.assertRaises(DevosError):
            self.queue.remove(self.paper)

    def test_rejects_notes_bad_states_and_generic_edits(self):
        note = self.vault.add("note", "Idea")["id"]
        for call in (lambda: self.queue.set(note, "to_read"), lambda: self.queue.set(self.paper, "later"),
                     lambda: self.queue.set(self.paper, "to_read", priority="urgent"),
                     lambda: self.vault.edit(self.paper, {"status": "done"}),
                     lambda: self.queue.list(states=("later",))):
            with self.assertRaises(DevosError):
                call()

    def test_merge_keeps_one_status_and_newest_wins(self):
        other = self.vault.add("paper", "Attention (duplicate)")["id"]
        self.queue.set(self.paper, "to_read")
        self.queue.set(other, "reading")
        with self.store.transaction():
            ReviewService(self.store).merge(self.paper, other, reason="test")
        result = self.queue.list()
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["items"][0]["status"]["state"], "reading")
        self.assertEqual(self.queue.set(other, "done")["id"], self.paper)  # old ID redirects
        self.assertEqual(self.store.one("SELECT count(*) AS n FROM claims WHERE entity_id=? AND predicate='status' "
                                        "AND state='active'", (self.paper,))["n"], 1)

    def test_overview_counts_active_queue(self):
        self.queue.set(self.paper, "to_read")
        self.queue.set(self.repo, "done")
        self.assertEqual(self.vault.overview()["queue"], 1)

    def test_mcp_reading_queue_is_cited_and_read_only(self):
        self.queue.set(self.paper, "to_read")
        self.queue.set(self.repo, "reading")
        answer = AgentReader(self.store).reading_queue()
        self.assertEqual([item["id"] for item in answer["items"]], [self.repo, self.paper])
        self.assertEqual({fact["claim_id"] for fact in answer["facts"]},
                         {self.queue.item(self.paper)["status"]["claim_id"], self.queue.item(self.repo)["status"]["claim_id"]})
        self.assertEqual(AgentReader(self.store).reading_queue(state="done")["items"], [])
        with self.assertRaises(DevosError):
            AgentReader(self.store).reading_queue(state="later")

    def test_cli_queue(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--vault", str(self.path), "queue", "set", self.paper, "to_read", "--priority", "high"]), 0)
            self.assertEqual(main(["--vault", str(self.path), "queue"]), 0)
        self.assertIn("To read 1", out.getvalue())
        self.assertIn("Attention (high)", out.getvalue())
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--vault", str(self.path), "--json", "queue", "list", "--state", "done"]), 0)
        self.assertEqual(json.loads(out.getvalue())["items"], [])


class StarsImportTests(VaultCase):
    def routes(self, *pages):
        routes = github_routes()
        for number, page in enumerate(pages, start=1):
            routes[STARS.format(number)] = response(page)
        return routes

    def test_stars_become_one_github_job_and_can_queue_items(self):
        transport = FakeTransport(self.routes([star("example/vectorkit"), star("secret/thing", private=True), {"x": 1}]))
        result = ImportService(self.store, transport=transport).github_stars("@Octocat", queue="to_read", priority="high")
        self.assertEqual(result["inputs"], ["example/vectorkit"])
        self.assertEqual([item["reason"] for item in result["skipped"]], ["private repository", "not a repository"])
        job = IngestService(self.store, transport=transport).resume(result["job_id"])
        self.assertEqual(job["state"], "complete", job)
        self.assertTrue(job["targets"][0]["result"]["queued"])
        entity_id = job["targets"][0]["result"]["entity_id"]
        self.assertEqual(ReadingQueue(self.store).item(entity_id)["status"]["priority"], "high")
        self.assertNotIn("Authorization", transport.calls[0][1])  # no token configured, none sent

    def test_existing_status_is_not_overwritten_by_import(self):
        transport = FakeTransport(self.routes([star("example/vectorkit")]))
        entity_id, _, _ = self.ingest()
        ReadingQueue(self.store).set(entity_id, "done")
        result = ImportService(self.store, transport=transport).github_stars("octocat", queue="to_read")
        job = IngestService(self.store, transport=transport).resume(result["job_id"])
        self.assertFalse(job["targets"][0]["result"]["queued"])
        self.assertEqual(ReadingQueue(self.store).item(entity_id)["status"]["state"], "done")

    def test_pagination_limit_and_offline_replay(self):
        first = [star(f"owner/repo{i}") for i in range(100)]
        second = [star("owner/last"), star("owner/repo1")]
        transport = FakeTransport(self.routes(first, second))
        result = ImportService(self.store, transport=transport).github_stars("octocat", limit=1000)
        self.assertEqual(result["found"], 101)
        self.assertFalse(result["truncated"])
        limited = ImportService(self.store, transport=transport).github_stars("octocat", limit=50, offline=True)
        self.assertEqual(len(limited["inputs"]), 50)
        self.assertTrue(limited["truncated"])
        self.assertEqual(limited["listing_freshness"], ["cached"])
        self.assertEqual(len([url for url, _ in transport.calls if "starred" in url]), 2)

    def test_token_is_the_adapters_own_and_bad_input_is_rejected(self):
        transport = FakeTransport(self.routes([]))
        with patch.dict("os.environ", {"GITHUB_TOKEN": "ghp_fixture"}):
            result = ImportService(self.store, transport=transport).github_stars("octocat")
        self.assertEqual(transport.calls[0][1]["Authorization"], "Bearer ghp_fixture")
        self.assertIsNone(result["job_id"])
        for kwargs in ({"user": "bad/user"}, {"user": "octocat", "limit": 0},
                       {"user": "octocat", "priority": "high"}, {"user": "octocat", "queue": "later"}):
            with self.assertRaises(DevosError):
                ImportService(self.store, transport=transport).github_stars(**kwargs)
        with self.assertRaises(DevosError) as caught:
            ImportService(self.store, transport=FakeTransport({})).github_stars("nobody")
        self.assertEqual(caught.exception.code, "not_found")

    def test_cli_import_runs_the_job(self):
        transport = FakeTransport(self.routes([star("example/vectorkit")]))
        out = io.StringIO()
        with patch("devos.imports.HTTPTransport", return_value=transport), \
                patch("devos.services.HTTPTransport", return_value=transport), redirect_stdout(out):
            code = main(["--vault", str(self.path), "import", "github-stars", "octocat", "--queue"])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("1 to fetch", out.getvalue())
        self.assertIn("complete", out.getvalue())
        self.assertEqual(ReadingQueue(self.store).list()["total"], 1)


@unittest.skipUnless(BIBTEX_AVAILABLE, "Install the bibtex extra for BibTeX tests")
class BibtexImportTests(VaultCase):
    def test_entries_map_to_adapter_inputs_and_manual_papers(self):
        result = ImportService(self.store).bibtex(LIBRARY)
        self.assertEqual(result["found"], 5)
        self.assertEqual(result["inputs"], ["arxiv:1706.03762", "example/vectorkit"])
        self.assertEqual([item["name"] for item in result["added"]], ["A Journal Paper"])
        self.assertEqual([item["input"] for item in result["skipped"]], ["empty-entry"])
        paper = self.vault.show(result["added"][0]["entity_id"])
        self.assertEqual(paper["values"]["canonical_url"], "https://doi.org/10.1038/s41586-020-0000-0")
        self.assertEqual(paper["values"]["description"], "Doe, Jane and Roe, Richard (2020) Nature")
        self.assertIn({"namespace": "doi", "normalized_value": "10.1038/s41586-020-0000-0", "kind": "alias"},
                      paper["identifiers"])
        again = ImportService(self.store).bibtex(LIBRARY)
        self.assertEqual([item["entity_id"] for item in again["existing"]], [paper["id"]])
        self.assertEqual(self.count("entities", "type_key='paper'"), 1)

    def test_job_fetches_and_queues_everything(self):
        routes = {**provider_routes(), **github_routes()}
        transport = FakeTransport(routes)
        result = ImportService(self.store, transport=transport).bibtex(LIBRARY, queue="to_read")
        job = IngestService(self.store, transport=transport).resume(result["job_id"])
        self.assertEqual(job["state"], "complete", job)
        self.assertIn(ARXIV_URL, [url for url, _ in transport.calls])
        self.assertEqual(ReadingQueue(self.store).list()["counts"]["to_read"], 3)

    def test_skip_unmatched_and_invalid_input(self):
        result = ImportService(self.store).bibtex(LIBRARY, add_unmatched=False)
        self.assertEqual(result["added"], [])
        self.assertIn("nature", [item["input"] for item in result["skipped"]])
        self.assertEqual(ImportService(self.store).bibtex("not bibtex at all")["found"], 0)
        with self.assertRaises(DevosError):
            ImportService(self.store).bibtex("x" * (5 * 1024 * 1024 + 1))

    def test_cli_reads_a_file_without_running(self):
        bib = self.path.parent / "library.bib"
        bib.write_text(LIBRARY, encoding="utf-8")
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--vault", str(self.path), "--json", "import", "bibtex", str(bib), "--no-run"])
        self.assertEqual(code, 0)
        result = json.loads(out.getvalue())
        self.assertNotIn("job", result)
        self.assertEqual(self.vault.job(result["job_id"])["state"], "pending")


class MissingBibtexTests(VaultCase):
    def test_clear_error_without_the_extra(self):
        with patch.dict("sys.modules", {"bibtexparser": None}):
            with self.assertRaises(DevosError) as caught:
                ImportService(self.store).bibtex(LIBRARY)
        self.assertEqual(caught.exception.code, "bibtex_unavailable")


@unittest.skipUnless(WEB_AVAILABLE, "Install the web/dev extras for API tests")
class OnboardingWebTests(VaultCase):
    HEADERS = {"X-Devos-Request": "1", "Content-Type": "application/json"}

    def test_queue_and_import_endpoints(self):
        routes = github_routes()
        routes[STARS.format(1)] = response([star("example/vectorkit")])
        app = create_app(self.path, transport=FakeTransport(routes), run_worker=False)
        paper = self.vault.add("paper", "Attention")["id"]
        with TestClient(app, base_url="http://localhost") as client:
            put = client.put(f"/api/queue/{paper}", json={"state": "reading"}, headers=self.HEADERS)
            self.assertEqual(put.status_code, 200, put.text)
            self.assertEqual(put.json()["status"]["state"], "reading")
            self.assertEqual(client.put(f"/api/queue/{paper}", json={"state": "later"}, headers=self.HEADERS).status_code, 422)
            page = client.get("/api/queue?state=reading&state=to_read").json()
            self.assertEqual(page["counts"]["reading"], 1)
            self.assertEqual(client.get("/api/overview").json()["queue"], 1)
            self.assertEqual(client.put(f"/api/queue/{paper}", json={"state": "done"}).status_code, 403)
            removed = client.request("DELETE", f"/api/queue/{paper}", json={}, headers=self.HEADERS)
            self.assertIsNone(removed.json()["status"])
            stars = client.post("/api/imports/github-stars", json={"user": "octocat", "queue": "to_read"}, headers=self.HEADERS)
            self.assertEqual(stars.status_code, 202, stars.text)
            self.assertEqual(stars.json()["inputs"], ["example/vectorkit"])
            self.assertEqual(client.get(f"/api/jobs/{stars.json()['job_id']}").json()["state"], "pending")
            if BIBTEX_AVAILABLE:
                bib = client.post("/api/imports/bibtex", json={"text": LIBRARY, "add_unmatched": False}, headers=self.HEADERS)
                self.assertEqual(bib.status_code, 202, bib.text)
                self.assertEqual(bib.json()["inputs"], ["arxiv:1706.03762", "example/vectorkit"])


if __name__ == "__main__":
    unittest.main()
