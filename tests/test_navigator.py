"""Paper-to-implementation navigator: labels, lineage hops, missing links, and HF discovery. Offline."""

import io
import json
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from devos.cli import main
from devos.core import DevosError
from devos.mcp_server import AgentReader
from devos.navigator import NavigatorService, label_for
from devos.services import IngestService
from tests.helpers import REPO_URL, FakeTransport, OfflineTransport, VaultCase, readme, repo, response
from tests.test_providers import ARXIV_URL, provider_routes

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False

MODELS = "https://huggingface.co/api/models?filter=arxiv:1706.03762&sort=downloads&limit={}"
DATASETS = "https://huggingface.co/api/datasets?filter=arxiv:1706.03762&sort=downloads&limit={}"
REPO_README_WITH_PAPER = "Reference implementation of https://arxiv.org/abs/1706.03762"


class NavigatorTests(VaultCase):
    def setUp(self):
        super().setUp()
        self.hf_env = patch.dict("os.environ", {"HF_TOKEN": ""})
        self.hf_env.start()
        self.nav = NavigatorService(self.store)

    def tearDown(self):
        self.hf_env.stop()
        super().tearDown()

    def run_ingest(self, inputs, routes=None):
        job = IngestService(self.store, transport=FakeTransport(routes or provider_routes())).ingest(inputs)
        self.assertEqual(job["state"], "complete", job)
        return [target["result"]["entity_id"] for target in job["targets"]]

    def paper(self):
        return self.run_ingest(["arxiv:1706.03762"])[0]

    def repo_routes(self, text):
        return {REPO_URL: response(repo()), REPO_URL + "/readme": response(readme(text))}

    def by_name(self, items, name):
        return next(item for item in items if item["name"] == name)

    def test_rule_table(self):
        self.assertEqual(label_for(manual_implements=True, from_paper=False, to_paper=False), "confirmed")
        self.assertEqual(label_for(manual_implements=False, from_paper=True, to_paper=True), "confirmed")
        self.assertEqual(label_for(manual_implements=False, from_paper=True, to_paper=False), "author_linked")
        self.assertEqual(label_for(manual_implements=False, from_paper=False, to_paper=True), "mentioned")

    def test_author_linked_stub_then_mutual_after_import(self):
        paper = self.paper()  # The fixture comment links github.com/example/vectorkit.
        trail = self.nav.trail(paper)
        repo_item = trail["implementations"][0]
        self.assertEqual((repo_item["label"], repo_item["imported"], repo_item["can_confirm"]),
                         ("author_linked", False, True))
        self.assertIn("Import it", repo_item["reason"])
        self.assertEqual(repo_item["evidence"][0]["side"], "from_paper")
        self.assertTrue(repo_item["evidence"][0]["source_url"].startswith("https://export.arxiv.org/"))
        missing = {(m["kind"], m["entity_id"]) for m in trail["missing"]}
        self.assertIn(("not_imported", repo_item["id"]), missing)
        self.assertNotIn("no_implementation", {m["kind"] for m in trail["missing"]})

        # The repository's README links back: the link becomes mutual and confirmed.
        self.run_ingest(["example/vectorkit"], self.repo_routes(REPO_README_WITH_PAPER))
        repo_item = self.nav.trail(paper)["implementations"][0]
        self.assertEqual((repo_item["label"], repo_item["imported"]), ("confirmed", True))
        self.assertEqual({e["side"] for e in repo_item["evidence"]}, {"from_paper", "to_paper"})
        self.assertFalse(repo_item["can_confirm"])

    def test_repository_without_link_back_stays_author_linked(self):
        paper = self.paper()
        self.run_ingest(["example/vectorkit"], self.repo_routes("No paper link here."))
        item = self.nav.trail(paper)["implementations"][0]
        self.assertEqual((item["label"], item["imported"]), ("author_linked", True))
        self.assertNotIn("Import it", item["reason"])

    def test_mention_only_and_manual_confirmation(self):
        paper = self.vault.add("paper", "A paper", url="https://arxiv.org/abs/2501.00001")["id"]
        self.assertIn("no_implementation", {m["kind"] for m in self.nav.trail(paper)["missing"]})
        code = self.vault.add("repository", "someone/code", url="https://github.com/someone/code")["id"]
        self.vault.link(code, "cites", paper)
        item = self.nav.trail(paper)["implementations"][0]
        self.assertEqual((item["label"], item["can_confirm"]), ("mentioned", True))
        self.nav.confirm(code, paper)
        item = self.nav.trail(paper)["implementations"][0]
        self.assertEqual(item["label"], "confirmed")
        self.assertEqual(item["reason"], "You marked this as an implementation.")
        self.assertEqual(self.nav.trail(paper)["counts"], {"confirmed": 1, "author_linked": 0, "mentioned": 0})

    def test_model_lineage_and_datasets(self):
        model = self.run_ingest(["hf:example/research-model"])[0]
        paper = self.store.one("SELECT entity_id FROM identifiers WHERE namespace='arxiv'")["entity_id"]
        child = self.vault.add("hf_model", "someone/child", url="https://huggingface.co/someone/child")["id"]
        self.vault.link(child, "fine_tuned_from", model)
        trail = self.nav.trail(paper)
        parent = self.by_name(trail["models"], "example/research-model")
        self.assertEqual((parent["label"], parent["depth"]), ("mentioned", 1))
        self.assertEqual(parent["evidence"][0]["side"], "to_paper")
        descendant = self.by_name(trail["models"], "someone/child")
        self.assertEqual((descendant["depth"], descendant["label"]), (2, None))
        self.assertEqual(descendant["via"]["relation"], "fine_tuned_from")
        self.assertEqual(descendant["via"]["entity_id"], model)
        dataset = self.by_name(trail["datasets"], "example/research-corpus")
        self.assertEqual((dataset["depth"], dataset["imported"]), (2, False))
        missing = {(m["kind"], m["entity_id"]) for m in trail["missing"]}
        self.assertIn(("no_dataset", child), missing)
        self.assertNotIn(("no_dataset", model), missing)
        self.assertIn(("not_imported", dataset["id"]), missing)
        self.assertIn("paper_not_imported", {m["kind"] for m in trail["missing"]})
        # The card's README mentions vectorkit, but it does not point at the paper: not in the trail.
        self.assertEqual(trail["implementations"], [])

        shallow = self.nav.trail(paper, depth=1)
        self.assertEqual([m["name"] for m in shallow["models"]], ["example/research-model"])
        self.assertEqual(shallow["datasets"], [])
        self.assertNotIn(("no_dataset", model), {(m["kind"], m["entity_id"]) for m in shallow["missing"]})

    def test_limits_and_validation(self):
        paper = self.vault.add("paper", "A paper")["id"]
        for index in range(4):
            code = self.vault.add("repository", f"repo-{index}")["id"]
            self.vault.link(code, "cites", paper)
        trail = self.nav.trail(paper, limit=3)
        self.assertEqual(len(trail["implementations"]), 2)
        self.assertTrue(trail["truncated"])
        self.assertIn("truncated", {m["kind"] for m in trail["missing"]})
        with self.assertRaises(DevosError):
            self.nav.trail(paper, depth=7)
        with self.assertRaises(DevosError):
            self.nav.trail(code)

    # Discovery

    def discover_routes(self, models, datasets=None, limit=20):
        return {MODELS.format(limit + 1): response(models), DATASETS.format(limit + 1): response(datasets or [])}

    def test_discover_marks_known_items_and_imports_the_rest(self):
        model = self.run_ingest(["hf:example/research-model"])[0]
        paper = self.store.one("SELECT entity_id FROM identifiers WHERE namespace='arxiv'")["entity_id"]
        rows = [{"id": "example/research-model", "downloads": 9, "likes": 1, "pipeline_tag": "text-generation"},
                {"id": "Other/New-Model", "downloads": 5}, {"id": "secret/model", "private": True}, "junk"]
        transport = FakeTransport(self.discover_routes(rows, [{"id": "example/research-corpus"}]))
        result = NavigatorService(self.store, transport=transport).discover(paper)
        self.assertEqual([c["repo_id"] for c in result["candidates"]],
                         ["example/research-model", "Other/New-Model", "example/research-corpus"])
        known, new, dataset = result["candidates"]
        self.assertEqual((known["entity_id"], known["imported"], known["in_trail"]), (model, True, True))
        self.assertEqual((new["entity_id"], new["imported"], new["url"]), (None, False, "https://huggingface.co/Other/New-Model"))
        self.assertEqual((dataset["kind"], dataset["imported"], dataset["in_trail"]), ("dataset", False, True))
        self.assertEqual(result["listing_freshness"], ["fresh"])

        # Offline discovery reuses the retained listing.
        offline = NavigatorService(self.store, transport=OfflineTransport()).discover(paper, offline=True)
        self.assertEqual(len(offline["candidates"]), 3)

        job_id = NavigatorService(self.store).import_found([new["input"]])
        self.assertEqual(self.store.one("SELECT config_json FROM jobs WHERE id=?", (job_id,))["config_json"].count("huggingface"), 1)
        with self.assertRaises(DevosError):
            NavigatorService(self.store).import_found(["example/vectorkit-not-hf/extra/path"])

    def test_discover_errors(self):
        manual = self.vault.add("paper", "No arXiv ID")["id"]
        with self.assertRaises(DevosError) as caught:
            self.nav.discover(manual)
        self.assertEqual(caught.exception.code, "unsupported_input")
        paper = self.paper()
        transport = FakeTransport({MODELS.format(21): response({"error": "nope"})})
        with self.assertRaises(DevosError) as caught:
            NavigatorService(self.store, transport=transport).discover(paper, kinds=("model",))
        self.assertEqual(caught.exception.code, "invalid_payload")
        with self.assertRaises(DevosError):
            self.nav.discover(paper, limit=0)
        with self.assertRaises(DevosError):
            self.nav.discover(paper, kinds=("space",))

    def test_truncated_discovery(self):
        paper = self.paper()
        rows = [{"id": f"org/m{index}"} for index in range(3)]
        transport = FakeTransport(self.discover_routes(rows, limit=2))
        result = NavigatorService(self.store, transport=transport).discover(paper, kinds=("model",), limit=2)
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual(result["truncated"], {"model": True})

    # Surfaces

    def test_cli_trail_and_confirm(self):
        paper = self.paper()
        repo_id = self.nav.trail(paper)["implementations"][0]["id"]
        self.store.close()
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--vault", str(self.path), "trail", paper]), 0)
        text = out.getvalue()
        self.assertIn("Implementations", text)
        self.assertIn("author linked", text)
        self.assertIn("not imported", text)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["--vault", str(self.path), "--json", "trail", paper, "--confirm", repo_id]), 0)
        self.assertEqual(json.loads(out.getvalue())["implementations"][0]["label"], "confirmed")
        self.store = type(self.store)(self.path)

    def test_mcp_paper_trail_envelope(self):
        paper = self.paper()
        result = AgentReader(self.store).paper_trail(paper)
        self.assertEqual(set(result) >= {"facts", "conflicts", "missing", "as_of", "paper", "implementations"}, True)
        self.assertEqual(result["implementations"][0]["label"], "author_linked")
        self.assertTrue(result["facts"] and all(fact["edge_id"] for fact in result["facts"]))
        self.assertTrue(any("not imported" in line for line in result["missing"]))


@unittest.skipUnless(WEB_AVAILABLE, "web extra not installed")
class NavigatorWebTests(VaultCase):
    def setUp(self):
        super().setUp()
        self.hf_env = patch.dict("os.environ", {"HF_TOKEN": ""})
        self.hf_env.start()

    def tearDown(self):
        self.hf_env.stop()
        super().tearDown()

    def test_trail_and_discover_endpoints(self):
        routes = {**provider_routes(), MODELS.format(21): response([{"id": "org/model"}]), DATASETS.format(21): response([])}
        job = IngestService(self.store, transport=FakeTransport(routes)).ingest(["arxiv:1706.03762"])
        paper = job["targets"][0]["result"]["entity_id"]
        client = TestClient(create_app(self.path, transport=FakeTransport(routes), run_worker=False), base_url="http://127.0.0.1")
        trail = client.get(f"/api/entities/{paper}/trail")
        self.assertEqual(trail.status_code, 200, trail.text)
        self.assertEqual(trail.json()["implementations"][0]["label"], "author_linked")
        self.assertEqual(client.get(f"/api/entities/{paper}/trail?depth=9").status_code, 422)
        headers = {"X-Devos-Request": "1"}
        found = client.post(f"/api/entities/{paper}/discover", json={}, headers=headers)
        self.assertEqual(found.status_code, 200, found.text)
        self.assertEqual(found.json()["candidates"][0]["repo_id"], "org/model")
        self.assertEqual(client.post(f"/api/entities/{paper}/discover", json={}).status_code, 403)
        self.assertEqual(ARXIV_URL in routes, True)
