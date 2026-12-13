import json
import time
import unittest
from unittest.mock import patch

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False

from devos.capture import CaptureService, classify
from devos.core import DevosError
from devos.projects import ProjectService
from devos.services import IngestService, VaultService
from tests.helpers import FakeTransport, VaultCase
from tests.test_providers import provider_routes

CHROME = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
FIREFOX = "moz-extension://0f8c1f9e-3a59-4b8e-9d2a-6f0b3c1d2e4f"
HEADERS = {"X-Devos-Request": "1", "Content-Type": "application/json"}


class ClassifyTests(unittest.TestCase):
    def test_known_sites_become_import_inputs_and_other_pages_web_pages(self):
        self.assertEqual(classify("https://arxiv.org/abs/1706.03762v7")["input"], "arxiv:1706.03762")
        self.assertEqual(classify("https://arxiv.org/pdf/1706.03762")["type"], "paper")
        self.assertEqual(classify("https://github.com/Example/VectorKit/tree/main/src")["input"], "example/vectorkit")
        self.assertEqual(classify("https://huggingface.co/datasets/example/research-corpus")["type"], "hf_dataset")
        self.assertEqual(classify("https://huggingface.co/example/research-model")["input"],
                         "https://huggingface.co/example/research-model")
        for url in ("https://github.com/orgs/example", "https://huggingface.co/spaces/a/b",
                    "https://blog.example.com/post#section"):
            self.assertEqual(classify(url)["type"], "web_page", url)
        self.assertEqual(classify("https://blog.example.com/post#section")["url"], "https://blog.example.com/post")
        for url in ("file:///etc/passwd", "chrome://settings", "https://user:pw@example.com/",
                    "https://example.com/?token=abc", ""):
            with self.assertRaises(DevosError):
                classify(url)


class CaptureServiceTests(VaultCase):
    def setUp(self):
        super().setUp()
        self.captures = CaptureService(self.store)
        self.project = ProjectService(self.store).create("Thesis")["id"]

    def pair(self):
        return self.captures.pair(self.captures.create_pairing_code()["code"], "Chrome on laptop")

    def test_pairing_code_works_once_and_only_a_hash_is_stored(self):
        code = self.captures.create_pairing_code()["code"]
        paired = self.captures.pair(code, "Chrome")
        self.assertTrue(paired["token"].startswith("devos_"))
        self.assertEqual(self.captures.authenticate(paired["token"])["name"], "Chrome")
        stored = json.dumps(self.store.all("SELECT * FROM extension_tokens"))
        self.assertNotIn(paired["token"], stored)
        self.assertNotIn(code, json.dumps(self.store.all("SELECT * FROM pairing_codes")))
        with self.assertRaises(DevosError) as reused:
            self.captures.pair(code)
        self.assertEqual(reused.exception.code, "pairing_failed")

    def test_wrong_guesses_kill_live_codes_and_codes_expire(self):
        code = self.captures.create_pairing_code()["code"]
        wrong = f"{(int(code) + 1) % 1_000_000:06d}"
        for _ in range(5):
            with self.assertRaises(DevosError):
                self.captures.pair(wrong)
        with self.assertRaises(DevosError):
            self.captures.pair(code)
        code = self.captures.create_pairing_code()["code"]
        with patch("devos.capture.time.time", return_value=time.time() + 601):
            with self.assertRaises(DevosError):
                self.captures.pair(code)

    def test_revoked_and_unknown_tokens_are_refused(self):
        paired = self.pair()
        for token in (None, "", "devos_nope", "x" * 300):
            with self.assertRaises(DevosError) as error:
                self.captures.authenticate(token)
            self.assertEqual(error.exception.code, "unauthorized")
        self.captures.revoke(paired["id"])
        with self.assertRaises(DevosError):
            self.captures.authenticate(paired["token"])
        self.assertTrue(self.captures.tokens()[0]["revoked_at"])

    def test_web_page_with_note_and_highlight_is_saved_into_the_project(self):
        result = self.captures.save("https://blog.example.com/rag?x=1#top", title="  A RAG post ",
                                    project="Thesis", note="Compare with our retriever", highlight="Chunk size matters")
        self.assertEqual(result["outcome"], "added")
        self.assertFalse(result["queued"])
        page = self.store.entity(result["entity_id"])
        self.assertEqual(page["type_key"], "web_page")
        self.assertEqual(page["values"]["name"], "A RAG post")
        self.assertEqual(len(result["note_ids"]), 2)
        members = {row["entity_id"] for row in self.store.all(
            "SELECT entity_id FROM project_members WHERE project_id=?", (self.project,))}
        self.assertEqual(members, {result["entity_id"], *result["note_ids"]})
        for note_id in result["note_ids"]:
            note = self.store.entity(note_id)
            self.assertEqual(note["type_key"], "note")
            claim = self.store.one("SELECT actor,origin FROM claims WHERE entity_id=? AND predicate='body'", (note_id,))
            self.assertEqual((claim["origin"], claim["actor"]), ("manual", "local-user"))
            self.assertEqual(self.count("edges", f"subject_id='{note_id}' AND relation_key='mentions' "
                                                 f"AND object_id='{result['entity_id']}'"), 1)
        check = self.captures.check("https://blog.example.com/rag?x=1")
        self.assertTrue(check["saved"])
        self.assertEqual([p["name"] for p in check["projects"]], ["Thesis"])
        again = self.captures.save("https://blog.example.com/rag?x=1", title="Other", project="Thesis")
        self.assertEqual((again["outcome"], again["entity_id"], again["added_to_project"]),
                         ("existing", result["entity_id"], False))
        self.assertEqual(self.count("entities", "type_key='web_page'"), 1)

    def test_paper_import_queues_by_default_and_links_the_note_when_the_job_commits(self):
        result = self.captures.save("https://arxiv.org/abs/1706.03762v7", title="Attention", project=self.project,
                                    note="Baseline for chapter 2")
        self.assertEqual(result["outcome"], "importing")
        self.assertTrue(self.captures.check("https://arxiv.org/abs/1706.03762")["pending"])
        job = IngestService(self.store, transport=FakeTransport(provider_routes())).resume(result["job_id"])
        self.assertEqual(job["state"], "complete", job)
        paper_id = job["targets"][0]["result"]["entity_id"]
        self.assertTrue(job["targets"][0]["result"]["queued"])
        self.assertEqual(self.count("edges", f"subject_id='{result['note_ids'][0]}' AND object_id='{paper_id}'"), 1)
        check = self.captures.check("https://arxiv.org/pdf/1706.03762v2")
        self.assertEqual((check["saved"], check["entity_id"], check["pending"]), (True, paper_id, False))
        other = ProjectService(self.store).create("RAG prototype")["id"]
        moved = self.captures.save("https://arxiv.org/abs/1706.03762", project=other, queue=False,
                                   highlight="Scaled dot-product attention")
        self.assertEqual((moved["outcome"], moved["job_id"]), ("existing", None))
        self.assertEqual(len(self.captures.check("https://arxiv.org/abs/1706.03762")["projects"]), 2)

    def test_archived_projects_cannot_be_saved_into_or_listed(self):
        ProjectService(self.store).archive(self.project)
        self.assertEqual(self.captures.projects(), [])
        with self.assertRaises(DevosError):
            self.captures.save("https://example.com/", project=self.project)


@unittest.skipUnless(WEB_AVAILABLE, "Install the web/dev extras for API tests")
class CaptureApiTests(VaultCase):
    def setUp(self):
        super().setUp()
        self.project = ProjectService(self.store).create("Thesis")["id"]

    def client(self):
        return TestClient(create_app(self.path, transport=FakeTransport(provider_routes()), run_worker=False),
                          base_url="http://127.0.0.1:8765")

    def token(self, client):
        code = client.post("/api/extension/pairing-code", json={}, headers=HEADERS)
        self.assertEqual(code.status_code, 200, code.text)
        paired = client.post("/api/capture/pair", json={"code": code.json()["code"], "name": "Chrome"},
                             headers={"Origin": CHROME})
        self.assertEqual(paired.status_code, 200, paired.text)
        self.assertEqual(paired.headers["access-control-allow-origin"], CHROME)
        return paired.json()["token"]

    def test_extension_pairs_lists_projects_checks_and_saves(self):
        with self.client() as client:
            token = self.token(client)
            auth = {"Authorization": f"Bearer {token}", "Origin": FIREFOX}
            projects = client.get("/api/capture/projects", headers=auth)
            self.assertEqual(projects.json(), [{"id": self.project, "name": "Thesis", "color": "blue"}])
            self.assertEqual(projects.headers["access-control-allow-origin"], FIREFOX)
            preflight = client.options("/api/capture/save", headers={"Origin": CHROME,
                                                                     "Access-Control-Request-Method": "POST"})
            self.assertEqual(preflight.status_code, 204)
            self.assertIn("Authorization", preflight.headers["access-control-allow-headers"])
            saved = client.post("/api/capture/save", json={"url": "https://example.com/post", "title": "Post",
                                                           "project": self.project, "note": "Useful"}, headers=auth)
            self.assertEqual(saved.status_code, 201, saved.text)
            self.assertEqual(saved.json()["outcome"], "added")
            check = client.post("/api/capture/check", json={"url": "https://example.com/post"}, headers=auth)
            self.assertTrue(check.json()["saved"])
            self.assertEqual(client.get("/api/capture/status", headers=auth).json()["ok"], True)
            tokens = client.get("/api/extension/tokens").json()
            self.assertEqual(tokens[0]["name"], "Chrome")
            self.assertTrue(tokens[0]["last_used_at"])

    def test_a_token_cannot_reach_other_routes(self):
        with self.client() as client:
            token = self.token(client)
            auth = {"Authorization": f"Bearer {token}", "Origin": CHROME}
            self.assertEqual(client.get("/api/entities", headers=auth).status_code, 403)
            self.assertEqual(client.get("/api/export", headers=auth).status_code, 403)
            self.assertEqual(client.get(f"/api/projects/{self.project}", headers=auth).status_code, 403)
            self.assertEqual(client.post("/api/entities", json={"type": "note", "name": "x"},
                                         headers={**auth, **HEADERS}).status_code, 403)
            self.assertEqual(client.post("/api/extension/pairing-code", json={},
                                         headers={**auth, **HEADERS}).status_code, 403)
            listed = client.get("/api/extension/tokens", headers=auth)
            self.assertEqual(listed.status_code, 403)

    def test_a_web_page_cannot_call_capture_routes(self):
        with self.client() as client:
            token = self.token(client)
            for origin in ("https://evil.test", "http://localhost:3000", "chrome-extension://short"):
                headers = {"Authorization": f"Bearer {token}", "Origin": origin}
                self.assertEqual(client.get("/api/capture/projects", headers=headers).status_code, 403, origin)
                response = client.post("/api/capture/save", headers=headers,
                                       json={"url": "https://example.com/", "project": self.project})
                self.assertEqual(response.status_code, 403, origin)
                self.assertNotIn("access-control-allow-origin", response.headers)
                self.assertEqual(client.options("/api/capture/save", headers={"Origin": origin}).status_code, 403)
            self.assertEqual(client.get("/api/capture/projects",
                                        headers={"Sec-Fetch-Site": "cross-site", "Origin": "https://evil.test"}
                                        ).status_code, 403)
        self.assertEqual(self.count("entities", "type_key='web_page'"), 0)

    def test_capture_routes_need_a_token_and_pinned_origins_are_enforced(self):
        with self.client() as client:
            self.assertEqual(client.get("/api/capture/projects", headers={"Origin": CHROME}).status_code, 401)
            self.assertEqual(client.post("/api/capture/save", headers={"Origin": CHROME, "Authorization": "Bearer x"},
                                         json={"url": "https://example.com/", "project": "Thesis"}).status_code, 401)
            wrong = client.post("/api/capture/pair", json={"code": "000000"}, headers={"Origin": CHROME})
            self.assertEqual(wrong.status_code, 403)
            big = client.post("/api/capture/save", content="x" * 100_001,
                              headers={"Origin": CHROME, "Content-Type": "application/json"})
            self.assertEqual(big.status_code, 413)
        with patch.dict("os.environ", {"DEVOS_EXTENSION_ORIGINS": FIREFOX}):
            with self.client() as client:
                self.assertEqual(client.post("/api/capture/pair", json={"code": "1"},
                                             headers={"Origin": CHROME}).status_code, 403)
                self.assertEqual(client.post("/api/capture/pair", json={"code": "1"},
                                             headers={"Origin": FIREFOX}).headers.get("access-control-allow-origin"),
                                 FIREFOX)


class CaptureMigrationTests(VaultCase):
    def test_schema_8_vault_upgrades_with_a_backup(self):
        import sqlite3
        from contextlib import closing
        from devos.storage import SQLiteStore
        self.store.close()
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("DROP TABLE extension_tokens; DROP TABLE pairing_codes;"
                             "DELETE FROM entity_types WHERE type_key='web_page'; PRAGMA user_version=8;")
        self.store = SQLiteStore(self.path)
        self.assertEqual(self.store.one("PRAGMA user_version")["user_version"], 9)
        self.assertTrue(list(self.path.parent.glob("vault.sqlite3.v8-*.bak")))
        project = ProjectService(self.store).create("Thesis")["id"]
        captures = CaptureService(self.store)
        self.assertEqual(captures.save("https://example.com/", project=project)["outcome"], "added")
        exported = VaultService(self.store).export()
        self.assertNotIn("extension_tokens", exported["data"])
        self.assertNotIn("pairing_codes", exported["data"])
        self.assertIn("web_page", {row["type_key"] for row in exported["data"]["entity_types"]})
