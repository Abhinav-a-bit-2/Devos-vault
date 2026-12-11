"""Change inbox: claim diffs on refresh, opt-in watches, and every surface. Offline fixtures only."""

import io
import json
import time
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from devos.changes import ChangeService, detect, metadata_changes
from devos.cli import main
from devos.core import DevosError
from devos.jobs import JobRunner
from devos.mcp_server import AgentReader
from devos.ports import Response
from devos.reviews import ReviewService
from devos.services import IngestService
from devos.storage import SQLiteStore
from devos.watches import WatchService, parse_interval, refresh_input
from tests.helpers import FIXTURES, REPO_URL, FakeTransport, OfflineTransport, VaultCase, readme, repo, response
from tests.test_providers import MODEL_URL, provider_routes

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False

README_V1 = "\n".join(["# VectorKit", "Vector search for local vaults.", "See https://arxiv.org/abs/1706.03762"]
                      + [f"Line {n}" for n in range(40)])
BASE_URL = "https://huggingface.co/api/models/example/base-model"
BASE_CARD = "https://huggingface.co/example/base-model/raw/main/README.md"


def model(**changes):
    value = json.loads((FIXTURES / "hf-model.json").read_text())
    card = {**value["cardData"], **changes.pop("cardData", {})}
    return {**value, **changes, "cardData": card}


class ChangeCase(VaultCase):
    def setUp(self):
        super().setUp()
        self.hf_env = patch.dict("os.environ", {"HF_TOKEN": ""})
        self.hf_env.start()

    def tearDown(self):
        self.hf_env.stop()
        super().tearDown()

    def fetch_repo(self, metadata=None, text=README_V1, *, readme_response=None, **kwargs):
        transport = FakeTransport({
            REPO_URL: response(repo() if metadata is None else metadata),
            REPO_URL + "/readme": readme_response or response(readme(text)),
        })
        job = IngestService(self.store, transport=transport).ingest(["example/vectorkit"], **kwargs)
        self.assertIn(job["state"], {"complete"}, job)
        return job["targets"][0]["result"]

    def events(self, **kwargs):
        return ChangeService(self.store).list_changes(states=("unread", "seen", "dismissed"), **kwargs)["items"]


class DetectionTests(ChangeCase):
    def test_first_import_and_identical_refresh_report_nothing(self):
        first = self.fetch_repo()
        self.assertEqual(first["changes"], 0)
        again = self.fetch_repo()
        self.assertEqual(again["changes"], 0)
        self.assertEqual(self.events(), [])

    def test_repository_v2_produces_classified_events(self):
        entity_id = self.fetch_repo()["entity_id"]
        text = README_V1.replace("See https://arxiv.org/abs/1706.03762", "See https://github.com/example/other") + "\nOne more line"
        result = self.fetch_repo(repo(description="A fast vector search library", license={"spdx_id": "Apache-2.0"},
                                      stargazers_count=9000, topics=["search"]), text)
        events = {(e["predicate"], e["kind"]): e for e in self.events()}
        self.assertEqual(result["changes"], len(events))
        self.assertEqual(events[("description", "changed")]["significance"], "major")
        metadata = events[("metadata", "changed")]
        self.assertEqual(metadata["significance"], "major")
        self.assertEqual({c["key"] for c in metadata["detail"]["keys"]}, {"license", "topics"})
        self.assertIn("license", ChangeService(self.store).list_changes()["items"][0]["summary"] + metadata["summary"])
        readme_event = events[("readme", "changed")]
        self.assertEqual(readme_event["significance"], "minor")  # 2 of 44 lines
        self.assertEqual((readme_event["detail"]["lines_added"], readme_event["detail"]["lines_removed"]), (2, 1))
        self.assertEqual(events[("cites", "removed")]["significance"], "major")
        self.assertEqual(events[("mentions", "added")]["significance"], "major")
        self.assertTrue(all(e["entity"]["id"] == entity_id and e["state"] == "unread" for e in self.events()))
        self.assertIn("Link removed: cites", events[("cites", "removed")]["summary"])

    def test_star_count_change_produces_no_event_but_updates_the_claim(self):
        self.fetch_repo()
        result = self.fetch_repo(repo(stargazers_count=43, forks_count=4))
        self.assertEqual(result["changes"], 0)
        self.assertEqual(self.events(), [])
        self.assertEqual(self.count("claims", "predicate='metadata' AND state='active'"), 1)

    def test_cached_offline_refresh_produces_no_event(self):
        self.fetch_repo()
        result = IngestService(self.store, transport=OfflineTransport()).ingest(["example/vectorkit"], offline=True)
        self.assertEqual(result["targets"][0]["result"]["changes"], 0)
        self.assertEqual(self.events(), [])

    def test_failed_optional_readme_does_not_report_removals(self):
        self.fetch_repo()
        result = self.fetch_repo(repo(description="Renamed"), readme_response=response(status=500))
        kinds = {(e["predicate"], e["kind"]) for e in self.events()}
        self.assertEqual(kinds, {("description", "changed")})
        self.assertEqual(result["changes"], 1)

    def test_large_readme_rewrite_is_major(self):
        self.fetch_repo()
        self.fetch_repo(text="# VectorKit\nRewritten from scratch.")
        event = next(e for e in self.events() if e["predicate"] == "readme")
        self.assertEqual(event["significance"], "major")
        detail = ChangeService(self.store).show(event["id"])
        self.assertTrue(any(line.startswith("+Rewritten") for line in detail["diff"]))
        self.assertEqual(detail["old"]["value"], README_V1)
        self.assertEqual(detail["new"]["source_url"], REPO_URL + "/readme")

    def test_model_card_datasets_and_base_model(self):
        routes = provider_routes()
        IngestService(self.store, transport=FakeTransport(routes)).ingest(["hf:example/research-model"])
        routes[MODEL_URL] = response(model(downloads=99999, likes=1, lastModified="2026-12-01T00:00:00Z",
                                           cardData={"datasets": ["example/new-corpus"]}))
        job = IngestService(self.store, transport=FakeTransport(routes)).ingest(["hf:example/research-model"])
        self.assertEqual(job["state"], "complete", job)
        events = {(e["predicate"], e["kind"]): e for e in self.events()}
        metadata = events[("metadata", "changed")]
        self.assertEqual([c["key"] for c in metadata["detail"]["keys"]], ["card_data.datasets"])
        self.assertEqual(metadata["significance"], "major")
        self.assertEqual(metadata["summary"], 'datasets changed: example/research-corpus → example/new-corpus')
        self.assertIn(("uses_dataset", "added"), events)
        self.assertIn(("uses_dataset", "removed"), events)  # the card text only "mentions" the old one

    def test_qualifier_change_pairs_into_one_link_change(self):
        before = [{"id": "c1", "entity_id": None, "edge_id": "e1", "predicate": "exists", "value": True,
                   "relation_key": "depends_on", "object_id": "pkg", "qualifiers": {"specifier": ">=1"}}]
        after = [{**before[0], "id": "c2", "edge_id": "e2", "qualifiers": {"specifier": ">=2"}}]
        [event] = detect(before, after)
        self.assertEqual((event["kind"], event["significance"], event["old_claim_id"], event["new_claim_id"]),
                         ("changed", "minor", "c1", "c2"))
        self.assertEqual(event["detail"]["old_qualifiers"], {"specifier": ">=1"})
        self.assertEqual(metadata_changes({"stargazers_count": 1, "card_data": {"likes": 2}},
                                          {"stargazers_count": 5, "card_data": {"likes": 9}}), [])

    def test_affected_items_come_from_impact(self):
        routes = provider_routes()
        routes[BASE_URL] = response({"_id": "base-001", "id": "example/base-model", "description": "Base v1"})
        routes[BASE_CARD] = Response(200, {}, b"# Base model")
        ingest = IngestService(self.store, transport=FakeTransport(routes))
        ingest.ingest(["hf:example/research-model", "hf:example/base-model"])
        routes[BASE_URL] = response({"_id": "base-001", "id": "example/base-model", "description": "Base v2"})
        IngestService(self.store, transport=FakeTransport(routes)).ingest(["hf:example/base-model"])
        [event] = self.events()
        detail = ChangeService(self.store).show(event["id"])
        self.assertEqual([node["name"] for node in detail["affected"]], ["example/research-model"])
        self.assertEqual(detail["diff"][-1], "+Base v2")

    def test_triage_states_and_counts(self):
        self.fetch_repo()
        self.fetch_repo(repo(description="v2"), README_V1 + "\nmore")
        service = ChangeService(self.store)
        items = service.list_changes()["items"]
        self.assertEqual(service.counts(), {"unread": 2, "unread_major": 1})
        service.show(items[0]["id"], mark_seen=True)
        self.assertEqual(service.counts()["unread"], 1)
        service.set_state([items[1]["id"]], "dismissed")
        self.assertEqual([i["id"] for i in service.list_changes()["items"]], [items[0]["id"]])
        self.assertEqual(service.list_changes(significance="major")["total"], 1 if items[0]["significance"] == "major" else 0)
        self.assertEqual(service.mark_all_seen()["counts"]["unread"], 0)
        with self.assertRaises(DevosError):
            service.set_state(["missing"], "seen")
        with self.assertRaises(DevosError):
            service.list_changes(states=("bogus",))

    def test_merge_moves_events_and_watches(self):
        entity_id = self.fetch_repo()["entity_id"]
        self.fetch_repo(repo(description="v2"))
        WatchService(self.store).watch(entity_id)
        note = self.vault.add("repository", "Duplicate")["id"]
        with self.store.transaction():
            ReviewService(self.store).merge(note, entity_id, reason="test")
        self.assertEqual({e["entity"]["id"] for e in self.events()}, {note})
        self.assertEqual(self.store.one("SELECT entity_id FROM watches")["entity_id"], note)
        self.assertEqual(len(ChangeService(self.store).list_changes(entity_id=entity_id)["items"]), 1)


class WatchTests(ChangeCase):
    def test_interval_parsing_and_inputs(self):
        self.assertEqual(parse_interval("2w"), 14 * 86400)
        self.assertEqual(parse_interval("3"), 3 * 86400)
        for bad in ("1h", "0d", "400d", "soon"):
            with self.assertRaises(DevosError):
                parse_interval(bad)
        self.assertEqual(refresh_input("github", "example/vectorkit/metadata"), "example/vectorkit")
        self.assertEqual(refresh_input("arxiv", "1706.03762/metadata"), "arxiv:1706.03762")
        self.assertEqual(refresh_input("huggingface", "dataset/example/data/metadata"), "hf:datasets/example/data")
        self.assertEqual(refresh_input("huggingface", "model/example/m/metadata"), "hf:example/m")
        self.assertIsNone(refresh_input("github", "example/vectorkit/readme"))

    def test_watch_defaults_and_notes_cannot_be_watched(self):
        entity_id = self.fetch_repo()["entity_id"]
        status = WatchService(self.store).watch(entity_id)
        self.assertEqual((status["watched"], status["interval_seconds"]), (True, 7 * 86400))
        note = self.vault.add("note", "Thoughts")["id"]
        with self.assertRaises(DevosError) as caught:
            WatchService(self.store).watch(note)
        self.assertEqual(caught.exception.code, "not_refreshable")
        self.assertFalse(WatchService(self.store).get(note)["refreshable"])
        self.assertFalse(WatchService(self.store).unwatch(entity_id)["watched"])
        with self.assertRaises(DevosError):
            WatchService(self.store).unwatch(entity_id)
        self.assertEqual(WatchService(self.store).list_watches(), [])

    def test_papers_default_to_monthly(self):
        IngestService(self.store, transport=FakeTransport(provider_routes())).ingest(["arxiv:1706.03762"])
        paper = self.store.one("SELECT entity_id FROM identifiers WHERE namespace='arxiv'")["entity_id"]
        self.assertEqual(WatchService(self.store).watch(paper)["interval_seconds"], 30 * 86400)

    def test_due_watch_enqueues_exactly_one_job_across_processes(self):
        entity_id = self.fetch_repo()["entity_id"]
        WatchService(self.store).watch(entity_id, interval=86400)
        later = time.time() + 2 * 86400
        other = SQLiteStore(self.path, clock=lambda: later)
        try:
            self.store.clock = lambda: later
            first = WatchService(self.store).enqueue_due()
            second = WatchService(other).enqueue_due()
        finally:
            other.close()
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        job = self.store.one("SELECT * FROM jobs WHERE id=?", (first[0],))
        config = json.loads(job["config_json"])
        self.assertEqual((config["adapter"], config["refresh"]), ("github", "watch"))
        self.assertEqual(self.store.one("SELECT input FROM job_targets WHERE job_id=?", (first[0],))["input"], "example/vectorkit")
        # Still pending when due again: no second job piles up.
        self.store.clock = lambda: later + 3 * 86400
        self.assertEqual(WatchService(self.store).enqueue_due(), [])

    def test_manual_refresh_finds_changes_and_restarts_the_schedule(self):
        entity_id = self.fetch_repo()["entity_id"]
        WatchService(self.store).watch(entity_id)
        [job_id] = WatchService(self.store).refresh([entity_id])
        transport = FakeTransport({REPO_URL: response(repo(description="New")), REPO_URL + "/readme": response(readme(README_V1))})
        job = IngestService(self.store, transport=transport).resume(job_id)
        self.assertEqual(job["targets"][0]["result"]["changes"], 1)
        status = WatchService(self.store).get(entity_id)
        self.assertEqual((status["last_job_id"], status["last_job_state"]), (job_id, "complete"))

    def test_background_worker_runs_due_watches(self):
        entity_id = self.fetch_repo()["entity_id"]
        WatchService(self.store).watch(entity_id)
        self.store.execute("UPDATE watches SET next_due_at=0")
        transport = FakeTransport({REPO_URL: response(repo(description="Worker")), REPO_URL + "/readme": response(readme(README_V1))})
        runner = JobRunner(self.path, transport=transport)
        runner.start()
        try:
            deadline = time.time() + 10
            while time.time() < deadline and not self.events():
                time.sleep(0.1)
        finally:
            runner.stop()
        self.assertEqual([e["predicate"] for e in self.events()], ["description"])


class SurfaceTests(ChangeCase):
    def run_cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--vault", str(self.path), *args])
        return code, output.getvalue()

    def test_cli_watch_refresh_and_changes(self):
        entity_id = self.fetch_repo()["entity_id"]
        code, out = self.run_cli("watch", entity_id, "--every", "2w")
        self.assertEqual(code, 0, out)
        code, out = self.run_cli("watch")
        self.assertIn("every 14d", out)
        transport = FakeTransport({REPO_URL: response(repo(archived=True)), REPO_URL + "/readme": response(readme(README_V1))})
        with patch("devos.services.HTTPTransport", return_value=transport):
            code, out = self.run_cli("refresh", entity_id)
        self.assertEqual(code, 0, out)
        self.assertIn("1 change(s) found", out)
        code, out = self.run_cli("changes", "--unread", "--major")
        self.assertIn("1 unread (1 major)", out)
        self.assertIn("archived changed: false → true", out)
        change_id = self.events()[0]["id"]
        code, out = self.run_cli("changes", "show", change_id)
        self.assertIn("archived: false -> true", out)
        self.assertEqual(self.events()[0]["state"], "seen")
        code, out = self.run_cli("--json", "changes", "mark", change_id, "--as", "dismissed")
        self.assertEqual(json.loads(out)["state"], "dismissed")
        code, out = self.run_cli("changes")
        self.assertIn("0 unread", out)
        code, out = self.run_cli("refresh", "--due")
        self.assertIn("Nothing is due.", out)
        self.assertEqual(self.run_cli("refresh")[0], 1)
        self.assertEqual(self.run_cli("unwatch", entity_id)[0], 0)

    def test_mcp_list_changes_is_cited_and_does_not_mark_seen(self):
        self.fetch_repo()
        self.fetch_repo(repo(description="Agents read this"))
        read_only = SQLiteStore(self.path, read_only=True)
        try:
            result = AgentReader(read_only).list_changes()
        finally:
            read_only.close()
        [change] = result["changes"]
        self.assertEqual(change["summary"], "Description changed")
        roles = {fact["role"]: fact for fact in result["facts"]}
        self.assertEqual(roles["new"]["value"], "Agents read this")
        self.assertEqual(roles["old"]["value"], "A small vector search library")
        self.assertEqual(roles["new"]["source_url"], REPO_URL)
        self.assertEqual(result["counts"]["unread"], 1)
        self.assertEqual(self.events()[0]["state"], "unread")
        with self.assertRaises(DevosError):
            AgentReader(self.store).list_changes(state="bogus")

    @unittest.skipUnless(WEB_AVAILABLE, "web extra not installed")
    def test_change_and_watch_endpoints(self):
        entity_id = self.fetch_repo()["entity_id"]
        self.fetch_repo(repo(description="Web v2"))
        headers = {"X-Devos-Request": "1"}
        with TestClient(create_app(self.path, run_worker=False), base_url="http://127.0.0.1") as client:
            self.assertEqual(client.get("/api/overview").json()["changes"], 1)
            page = client.get("/api/changes").json()
            self.assertEqual(page["counts"], {"unread": 1, "unread_major": 1})
            change_id = page["items"][0]["id"]
            detail = client.get(f"/api/changes/{change_id}?mark_seen=true").json()
            self.assertEqual(detail["new"]["value"], "Web v2")
            self.assertEqual(detail["state"], "seen")
            self.assertEqual(client.post(f"/api/changes/{change_id}/state", json={"state": "unread"}, headers=headers).json()["counts"]["unread"], 1)
            self.assertEqual(client.post("/api/changes/mark-all-seen", json={}, headers=headers).json()["counts"]["unread"], 0)
            self.assertEqual(client.get("/api/changes?state=unread").json()["total"], 0)
            self.assertEqual(client.get("/api/changes/missing").status_code, 404)
            self.assertFalse(client.get(f"/api/entities/{entity_id}/watch").json()["watched"])
            watched = client.put(f"/api/entities/{entity_id}/watch", json={"watched": True, "interval_days": 30}, headers=headers).json()
            self.assertEqual((watched["watched"], watched["interval_seconds"]), (True, 30 * 86400))
            self.assertFalse(client.put(f"/api/entities/{entity_id}/watch", json={"watched": False}, headers=headers).json()["watched"])
            self.assertEqual(client.put(f"/api/entities/{entity_id}/watch", json={"watched": True}).status_code, 403)
