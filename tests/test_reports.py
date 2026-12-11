"""Pinned reproducibility reports: revision capture, pins, missing versions, export, and every surface."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from devos.changes import ChangeService
from devos.cli import main
from devos.core import DevosError
from devos.decisions import DecisionService
from devos.mcp_server import AgentReader
from devos.reports import ReportService
from devos.reviews import ReviewService
from devos.services import IngestService
from devos.storage import SQLiteStore
from tests.helpers import FIXTURES, HEAD_SHA, HEAD_URL, REPO_URL, FakeTransport, OfflineTransport, VaultCase, commits, \
    readme, repo, response
from tests.test_providers import MODEL_URL, provider_routes

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False

NEW_SHA = "9" * 40
TAG_URL = REPO_URL + "/commits?sha=v1.0&per_page=1"
OLD_SHA = "1234567" + "a" * 33
MODEL_REVISION_URL = MODEL_URL + "/revision/v0.1"


class ReportCase(VaultCase):
    def setUp(self):
        super().setUp()
        self.hf_env = patch.dict("os.environ", {"HF_TOKEN": ""})
        self.hf_env.start()
        self.repo_id = self.fetch_repo()["entity_id"]
        self.reports = ReportService(self.store)

    def tearDown(self):
        self.hf_env.stop()
        super().tearDown()

    def fetch_repo(self, sha=HEAD_SHA, *, head=True, **changes):
        routes = {REPO_URL: response(repo(**changes)),
                  REPO_URL + "/readme": response(readme("Vector search. Paper: https://arxiv.org/abs/1706.03762"))}
        if head:
            routes[HEAD_URL] = response(commits(sha), headers={"etag": f'"{sha}"'})
        job = IngestService(self.store, transport=FakeTransport(routes)).ingest(["example/vectorkit"])
        self.assertEqual(job["state"], "complete", job)
        return job["targets"][0]["result"]

    def fetch_providers(self):
        job = IngestService(self.store, transport=FakeTransport(provider_routes())).ingest(
            ["arxiv:1706.03762", "hf:example/research-model", "hf:datasets/example/research-corpus"])
        self.assertEqual(job["state"], "complete", job)
        return [target["result"]["entity_id"] for target in job["targets"]]

    def item(self, report, entity_id):
        return next(item for item in report["items"] if item["entity"]["id"] == entity_id)


class RevisionCaptureTests(ReportCase):
    def test_each_provider_records_a_revision(self):
        self.assertEqual(self.store.entity(self.repo_id)["values"]["revision"],
                         {"kind": "git_commit", "id": HEAD_SHA, "ref": "main", "date": "2026-11-30T09:20:00Z"})
        paper, model, dataset = self.fetch_providers()
        self.assertEqual(self.store.entity(paper)["values"]["revision"]["id"], "1706.03762v7")
        self.assertEqual(self.store.entity(model)["values"]["revision"],
                         {"kind": "hf_revision", "id": "fixture-revision-1", "ref": "main", "date": "2026-10-26T12:00:00Z"})
        self.assertNotIn("revision", self.store.entity(dataset)["values"])  # the fixture has no sha

    def test_new_commit_is_not_an_inbox_event(self):
        result = self.fetch_repo(NEW_SHA)
        self.assertEqual(result["changes"], 0)
        self.assertEqual(self.store.entity(self.repo_id)["values"]["revision"]["id"], NEW_SHA)
        self.assertEqual(ChangeService(self.store).list_changes()["items"], [])

    def test_new_hf_revision_is_not_an_inbox_event(self):
        self.fetch_providers()
        routes = provider_routes()
        value = json.loads((FIXTURES / "hf-model.json").read_text())
        routes[MODEL_URL] = response({**value, "sha": "fixture-revision-2"}, headers={"etag": '"v2"'})
        job = IngestService(self.store, transport=FakeTransport(routes)).ingest(["hf:example/research-model"])
        self.assertEqual(job["targets"][0]["result"]["changes"], 0)

    def test_head_failure_keeps_the_previous_revision(self):
        result = self.fetch_repo(head=False)
        self.assertIn("repository.head: not_found", result["warnings"])
        self.assertEqual(self.store.entity(self.repo_id)["values"]["revision"]["id"], HEAD_SHA)


class MembershipTests(ReportCase):
    def test_add_pins_observed_and_flags_missing(self):
        paper, model, dataset = self.fetch_providers()
        manual = self.vault.add("repository", "Lab fork", url="https://github.com/lab/fork")["id"]
        note = self.vault.add("note", "Setup", body="Run on one A100.")["id"]
        report = self.reports.create("Attention reproduction", description="What we ran")
        report = self.reports.add(report["id"], [self.repo_id, paper, model, dataset, manual, note])
        self.assertEqual(report["counts"], {"items": 6, "pinned": 3, "newer": 0, "missing": 2, "unversioned": 1})
        self.assertEqual(self.item(report, self.repo_id)["revision"]["id"], HEAD_SHA)
        self.assertEqual(self.item(report, self.repo_id)["revision"]["source"], "observed")
        self.assertEqual(self.item(report, dataset)["missing_reason"], "not_seen")
        self.assertEqual(self.item(report, manual)["missing_reason"], "manual")
        self.assertEqual(self.item(report, note)["status"], "unversioned")
        self.assertEqual([i["role"] for i in report["items"]][:2], ["paper", "code"])

    def test_reference_only_item_is_not_imported(self):
        stub = self.store.one("SELECT entity_id FROM identifiers WHERE namespace='arxiv'")["entity_id"]
        report = self.reports.add(self.reports.create("R")["id"], [stub])
        self.assertEqual(self.item(report, stub)["missing_reason"], "not_imported")

    def test_newer_revision_then_repin(self):
        report_id = self.reports.add(self.reports.create("R")["id"], [self.repo_id])["id"]
        self.fetch_repo(NEW_SHA)
        item = self.item(self.reports.show(report_id), self.repo_id)
        self.assertEqual((item["status"], item["revision"]["id"], item["latest"]["id"]), ("newer", HEAD_SHA, NEW_SHA))
        self.assertEqual(len(self.reports.check(report_id)["newer"]), 1)
        repinned = self.reports.pin(report_id, self.repo_id)
        self.assertEqual(self.item(repinned, self.repo_id)["status"], "pinned")
        history = self.count("claims", "edge_id IN (SELECT id FROM edges WHERE relation_key='part_of')")
        self.assertEqual(history, 2)  # the earlier pin is retracted, not deleted
        self.assertEqual(repinned["counts"]["items"], 1)

    def test_pin_observed_fills_missing(self):
        report_id = self.reports.create("R")["id"]
        self.vault.link(self.repo_id, "part_of", report_id)  # a plain link from before reports existed
        report = self.reports.show(report_id)
        self.assertEqual((self.item(report, self.repo_id)["status"], self.item(report, self.repo_id)["missing_reason"]),
                         ("missing", "not_pinned"))
        self.assertEqual(self.reports.pin_observed(report_id)["counts"]["pinned"], 1)

    def test_remove_and_validation(self):
        report_id = self.reports.add(self.reports.create("R")["id"], [self.repo_id])["id"]
        self.assertEqual(self.reports.remove(report_id, self.repo_id)["items"], [])
        with self.assertRaises(DevosError) as caught:
            self.reports.remove(report_id, self.repo_id)
        self.assertEqual(caught.exception.code, "not_found")
        with self.assertRaises(DevosError):
            self.reports.add(self.repo_id, [report_id])  # a repository is not a report
        with self.assertRaises(DevosError):
            self.reports.add(report_id, [report_id])
        note = self.vault.add("note", "n")["id"]
        with self.assertRaises(DevosError):
            self.reports.add(report_id, [note], revision="v1")
        with self.assertRaises(DevosError):
            self.reports.add(report_id, [self.repo_id], revision="main; rm -rf /")

    def test_merge_keeps_membership(self):
        report_id = self.reports.add(self.reports.create("R")["id"], [self.repo_id])["id"]
        twin = self.vault.add("repository", "Twin")["id"]
        with self.store.transaction():
            ReviewService(self.store).merge(twin, self.repo_id, reason="test")
        report = self.reports.show(report_id)
        self.assertEqual([i["entity"]["id"] for i in report["items"]], [twin])
        self.assertEqual(report["items"][0]["revision"]["id"], HEAD_SHA)

    def test_refresh_missing_enqueues_jobs(self):
        _, _, dataset = self.fetch_providers()
        report_id = self.reports.add(self.reports.create("R")["id"], [dataset, self.repo_id])["id"]
        result = self.reports.refresh_missing(report_id)
        self.assertEqual((result["entity_ids"], len(result["job_ids"])), ([dataset], 1))


class ExplicitPinTests(ReportCase):
    def service(self, routes):
        return ReportService(self.store, transport=FakeTransport(routes))

    def test_github_tag_resolves_to_a_commit(self):
        report_id = self.reports.create("R")["id"]
        service = self.service({TAG_URL: response(commits(OLD_SHA))})
        item = self.item(service.add(report_id, [self.repo_id], revision="v1.0"), self.repo_id)
        self.assertEqual((item["revision"]["id"], item["revision"]["ref"], item["revision"]["source"]),
                         (OLD_SHA, "v1.0", "explicit"))
        self.assertEqual(item["status"], "newer")  # the default branch has moved on

    def test_github_unknown_revision_is_refused(self):
        report_id = self.reports.add(self.reports.create("R")["id"], [self.repo_id])["id"]
        with self.assertRaises(DevosError) as caught:
            self.service({}).pin(report_id, self.repo_id, revision="deadbeef")
        self.assertEqual(caught.exception.code, "not_found")
        prefix = REPO_URL + "/commits?sha=1234567&per_page=1"
        with self.assertRaises(DevosError):  # GitHub answered with a different commit than the short SHA
            self.service({prefix: response(commits(NEW_SHA))}).pin(report_id, self.repo_id, revision="1234567")
        item = self.item(self.service({prefix: response(commits(OLD_SHA))}).pin(report_id, self.repo_id,
                                                                                 revision="1234567"), self.repo_id)
        self.assertEqual((item["revision"]["id"], item["revision"]["ref"]), (OLD_SHA, None))

    def test_huggingface_and_arxiv_revisions(self):
        paper, model, _ = self.fetch_providers()
        report_id = self.reports.create("R")["id"]
        value = json.loads((FIXTURES / "hf-model.json").read_text())
        service = self.service({MODEL_REVISION_URL: response({**value, "sha": "b" * 40})})
        report = service.add(report_id, [model], revision="v0.1")
        self.assertEqual(self.item(report, model)["revision"]["id"], "b" * 40)
        report = self.reports.add(report_id, [paper], revision="v3")
        self.assertEqual(self.item(report, paper)["revision"]["id"], "1706.03762v3")
        self.assertEqual(self.item(report, paper)["status"], "newer")
        with self.assertRaises(DevosError):
            self.reports.pin(report_id, paper, revision="v9")
        with self.assertRaises(DevosError):
            self.reports.pin(report_id, paper, revision="2401.00001v1")

    def test_manual_item_keeps_unchecked_text(self):
        manual = self.vault.add("repository", "Lab fork; rm -rf ~", url="https://github.com/lab/fork")["id"]
        report = self.reports.add(self.reports.create("R")["id"], [manual], revision="abc123")
        item = self.item(report, manual)
        self.assertEqual((item["revision"]["verified"], item["fetch"]), (False, None))

    def test_offline_pin_uses_only_retained_answers(self):
        report_id = self.reports.add(self.reports.create("R")["id"], [self.repo_id])["id"]
        offline = ReportService(self.store, transport=OfflineTransport())
        with self.assertRaises(DevosError):
            offline.pin(report_id, self.repo_id, revision="v1.0", offline=True)
        self.service({TAG_URL: response(commits(OLD_SHA))}).pin(report_id, self.repo_id, revision="v1.0")
        item = self.item(offline.pin(report_id, self.repo_id, revision="v1.0", offline=True), self.repo_id)
        self.assertEqual(item["revision"]["id"], OLD_SHA)


class ExportTests(ReportCase):
    def build(self):
        paper, model, dataset = self.fetch_providers()
        package = self.vault.add("package", "numpy")["id"]
        self.vault.link(self.repo_id, "depends_on", package, {"ecosystem": "pypi", "specifier": "==2.1"})
        note = self.vault.add("note", "Hardware", body="One A100, CUDA 12.")["id"]
        decision = DecisionService(self.store).create("Use VectorKit", outcome="It is small.", chosen=[self.repo_id])
        report = self.reports.create("Attention | repro", description="For the reading group.")
        return self.reports.add(report["id"], [self.repo_id, paper, model, dataset, note, decision["id"]])["id"]

    def test_markdown_and_json(self):
        report_id = self.build()
        result = self.reports.export(report_id)
        data, markdown = result["json"], result["markdown"]
        self.assertEqual((data["format"], data["format_version"]), ("devos-pinned-report", 1))
        self.assertEqual([m["name"] for m in data["missing"]], ["example/research-corpus"])
        repo_item = next(i for i in data["items"] if i["id"] == self.repo_id)
        self.assertIn(["github.com:repository", "101"], [[x["namespace"], x["value"]] for x in repo_item["identifiers"]])
        self.assertTrue(data["environment"][0]["matches_pin"])
        self.assertEqual(data["environment"][0]["dependencies"][0]["specifier"], "==2.1")
        self.assertEqual(data["decisions"][0]["chosen"], ["Example/VectorKit"])
        self.assertEqual(data["notes"][0]["body"], "One A100, CUDA 12.")
        self.assertIn("# Attention \\| repro", markdown)
        self.assertIn("- [ ] example/research-corpus (hf dataset)", markdown)
        self.assertIn(f"git clone https://github.com/example/vectorkit.git && git -C vectorkit checkout {HEAD_SHA}", markdown)
        self.assertIn("hf download example/research-model --revision fixture-revision-1", markdown)
        self.assertIn("<https://arxiv.org/abs/1706.03762v7>", markdown)
        self.assertIn("numpy `==2.1` (pypi)", markdown)
        row = self.store.one("SELECT * FROM report_exports")
        self.assertEqual((row["item_count"], row["missing_count"]), (6, 1))
        import hashlib
        self.assertEqual(row["markdown_sha256"], hashlib.sha256(markdown.encode()).hexdigest())
        self.assertEqual(row["json_sha256"], hashlib.sha256(result["json_text"].encode()).hexdigest())
        self.assertEqual(self.reports.show(report_id)["exports"][0]["id"], row["id"])
        self.assertIn("report_exports", self.vault.export()["data"])

    def test_report_reads_offline(self):
        report_id = self.build()
        self.store.close()
        self.store = SQLiteStore(self.path)
        ReportService(self.store, transport=OfflineTransport()).export(report_id)


class SurfaceTests(ReportCase):
    def run_cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--vault", str(self.path), *args])
        return code, output.getvalue()

    def test_cli_flow(self):
        _, _, dataset = self.fetch_providers()
        code, raw = self.run_cli("--json", "report", "new", "Repro", "--description", "d")
        report_id = json.loads(raw)["id"]
        code, text = self.run_cli("report", "add", report_id, self.repo_id, dataset)
        self.assertEqual(code, 0)
        self.assertIn("MISSING", text)
        self.assertIn(HEAD_SHA[:12], text)
        code, text = self.run_cli("report", "check", report_id)
        self.assertEqual(code, 1)  # missing versions fail the check, for scripts and CI
        self.assertIn("example/research-corpus", text)
        code, listing = self.run_cli("report", "list")
        self.assertIn("Repro", listing)
        with tempfile.TemporaryDirectory() as folder:
            md, js = Path(folder) / "r.md", Path(folder) / "r.json"
            code, text = self.run_cli("report", "export", report_id, "--markdown", str(md), "--json", str(js))
            self.assertEqual(code, 0, text)
            self.assertIn("## Missing versions", md.read_text())
            self.assertEqual(json.loads(js.read_text())["report"]["id"], report_id)
            code, _ = self.run_cli("report", "export", report_id, "--markdown", str(md))
            self.assertEqual(code, 1)  # never overwrites
        code, text = self.run_cli("report", "export", report_id)
        self.assertIn("# Repro", text)
        code, _ = self.run_cli("report", "remove", report_id, dataset)
        code, text = self.run_cli("report", "check", report_id)
        self.assertEqual(code, 0)

    def test_mcp_describe_report(self):
        report_id = self.reports.add(self.reports.create("R")["id"], [self.repo_id])["id"]
        self.store.close()
        self.store = SQLiteStore(self.path, read_only=True)
        result = AgentReader(self.store).describe_report(report_id)
        self.assertEqual(result["report"]["counts"]["pinned"], 1)
        self.assertEqual(result["items"][0]["revision"]["id"], HEAD_SHA)
        self.assertEqual(result["facts"][0]["predicate"], "revision")
        self.assertEqual(result["missing"], [])

    @unittest.skipUnless(WEB_AVAILABLE, "web extra not installed")
    def test_web_api_round_trip(self):
        _, _, dataset = self.fetch_providers()
        routes = {TAG_URL: response(commits(OLD_SHA))}
        client = TestClient(create_app(self.path, run_worker=False, transport=FakeTransport(routes)),
                            base_url="http://localhost",
                            headers={"X-Devos-Request": "1", "Content-Type": "application/json"})
        created = client.post("/api/reports", json={"title": "Repro", "description": "d"})
        self.assertEqual(created.status_code, 201, created.text)
        report_id = created.json()["id"]
        added = client.put(f"/api/reports/{report_id}/items", json={"entity_ids": [self.repo_id, dataset]})
        self.assertEqual(added.json()["counts"]["missing"], 1, added.text)
        pinned = client.put(f"/api/reports/{report_id}/items/{self.repo_id}", json={"revision": "v1.0"})
        self.assertEqual(self.item(pinned.json(), self.repo_id)["revision"]["id"], OLD_SHA, pinned.text)
        latest = client.put(f"/api/reports/{report_id}/items/{self.repo_id}", json={})
        self.assertEqual(self.item(latest.json(), self.repo_id)["revision"]["id"], HEAD_SHA)
        self.assertEqual(client.post(f"/api/reports/{report_id}/pin-observed", json={}).status_code, 200)
        refreshed = client.post(f"/api/reports/{report_id}/refresh", json={}).json()
        self.assertEqual(refreshed["entity_ids"], [dataset])
        exported = client.post(f"/api/reports/{report_id}/export", json={})
        self.assertEqual(exported.status_code, 200, exported.text)
        self.assertIn("## Missing versions", exported.json()["markdown"])
        self.assertEqual(client.get("/api/reports").json()[0]["last_export_at"], exported.json()["export"]["created_at"])
        self.assertEqual(client.delete(f"/api/reports/{report_id}/items/{dataset}").json()["counts"]["items"], 1)
        self.assertEqual(client.get(f"/api/reports/{self.repo_id}").status_code, 400)
        self.assertEqual(client.get("/api/reports/missing").status_code, 404)
        self.assertEqual(client.post("/api/reports", json={"title": "x"}, headers={"X-Devos-Request": ""}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
