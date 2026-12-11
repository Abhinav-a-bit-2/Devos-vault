import io
import json
import sqlite3
import unittest
from contextlib import redirect_stderr, redirect_stdout
from importlib.resources import files
from unittest.mock import patch

from devos.cli import main
from devos.core import DevosError
from devos.reviews import ReviewService
from devos.services import IngestService
from devos.storage import SQLiteStore
from devos.storage.sqlite import APPLICATION_ID
from tests.helpers import VaultCase, repo

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False

HEADERS = {"X-Devos-Request": "1", "Content-Type": "application/json"}


class ReviewFixtures(VaultCase):
    def setUp(self):
        super().setUp()
        self.reviews = ReviewService(self.store)

    def open_review(self, existing, incoming):
        with self.store.transaction():
            IngestService(self.store)._review("identifier_conflict", {
                "namespace": "url", "value": "https://github.com/example/alias",
                "existing_entity": existing, "incoming_entity": incoming})
        return self.store.one("SELECT id FROM review_items WHERE state='open' ORDER BY created_at DESC")["id"]

    def duplicate_pair(self):
        """A manual repository and an imported one that are the same project."""
        manual = self.vault.add("repository", "Alias name", url="https://github.com/example/alias",
                                description="My notes on this repository")["id"]
        imported, _, _ = self.ingest()
        package = self.vault.add("package", "numpy")["id"]
        note = self.vault.add("note", "Reading list")["id"]
        self.vault.link(manual, "depends_on", package)
        self.vault.link(imported, "depends_on", package)
        self.vault.link(note, "mentions", manual)
        return manual, imported, package, note


class ReviewTests(ReviewFixtures):
    def test_merge_redirects_and_folds_links(self):
        manual, imported, package, note = self.duplicate_pair()
        review_id = self.open_review(manual, imported)
        before = self.vault.overview()["entities"]
        result = self.reviews.resolve(review_id, "merge", survivor=imported)
        self.assertEqual(result["state"], "resolved")
        self.assertEqual((result["decision"], result["result_entity_id"]), ("merge", imported))
        self.assertEqual(self.vault.overview()["entities"], before - 1)
        shown = self.vault.show(manual)
        self.assertEqual((shown["id"], shown["redirected_from"]), (imported, manual))
        self.assertIn("https://github.com/example/alias", {i["normalized_value"] for i in shown["identifiers"]})
        # The manual override from the merged entity still wins over source values.
        self.assertEqual(shown["values"]["description"], "My notes on this repository")
        relations = {(e["subject_id"], e["relation_key"], e["object_id"]) for e in shown["relations"]}
        self.assertEqual(relations, {(imported, "depends_on", package), (note, "mentions", imported)})
        self.assertEqual(self.count("edges", f"subject_id='{manual}' OR object_id='{manual}'"), 0)
        self.assertEqual([n["id"] for n in self.vault.impact(package)["nodes"] if n["depth"] == 1], [imported])
        self.assertEqual(self.count("merge_events"), 1)
        self.assertEqual([r["id"] for r in self.vault.search("notes")], [imported])
        # Re-importing lands on the survivor, and links made with the old ID follow the redirect.
        again, _, _ = self.ingest()
        self.assertEqual(again, imported)
        edge = self.vault.link(note, "cites", self.vault.add("paper", "A paper")["id"])
        self.assertEqual(edge["subject_id"], note)
        self.assertEqual(self.vault.link(manual, "mentions", note)["subject_id"], imported)
        self.assertEqual(self.vault.edit(manual, {"name": "Renamed"})["id"], imported)

    def test_link_between_merged_entities_becomes_history(self):
        manual, imported, _, _ = self.duplicate_pair()
        self.vault.link(manual, "similar_to", imported)
        self.reviews.resolve(self.open_review(manual, imported), "merge", survivor=manual)
        self.assertEqual(self.count("claims", "state='active' AND edge_id IN (SELECT id FROM edges WHERE relation_key='similar_to')"), 0)
        self.assertEqual(self.vault.show(imported)["id"], manual)

    def test_keep_separate_does_not_reopen_and_provider_ids_block_merge(self):
        old, _, _ = self.ingest()
        self.ingest(metadata=repo(id=202))
        review_id = self.reviews.list_reviews()[0]["id"]
        detail = self.reviews.show(review_id)
        self.assertEqual(len(detail["entities"]), 2)
        with self.assertRaises(DevosError) as error:
            self.reviews.resolve(review_id, "merge", survivor=old)
        self.assertEqual(error.exception.code, "identity_conflict")
        self.assertEqual(self.count("merge_events"), 0)
        result = self.reviews.resolve(review_id, "keep_separate", reason="Repository name was reused")
        self.assertEqual((result["state"], result["decision"], result["result_entity_id"]), ("resolved", "keep_separate", None))
        self.ingest(metadata=repo(id=202))
        self.assertEqual(self.reviews.list_reviews(), [])
        self.assertEqual(self.vault.overview()["reviews"], 0)
        self.assertEqual(len(self.reviews.list_reviews(state="resolved")), 1)
        with self.assertRaises(DevosError) as error:
            self.reviews.resolve(review_id, "keep_separate")
        self.assertEqual(error.exception.code, "already_resolved")

    def test_invalid_merges_change_nothing(self):
        manual, imported, _, _ = self.duplicate_pair()
        review_id = self.open_review(manual, imported)
        for survivor, code in ((None, "invalid_input"), ("someone-else", "invalid_input")):
            with self.assertRaises(DevosError) as error:
                self.reviews.resolve(review_id, "merge", survivor=survivor)
            self.assertEqual(error.exception.code, code)
        paper = self.vault.add("paper", "Different type")["id"]
        with self.assertRaises(DevosError) as error:
            self.reviews.resolve(self.open_review(manual, paper), "merge", survivor=manual)
        self.assertEqual(error.exception.code, "invalid_relation")
        with patch.object(self.store, "rebuild_view", side_effect=RuntimeError("fault")):
            with self.assertRaises(RuntimeError):
                self.reviews.resolve(review_id, "merge", survivor=imported)
        self.assertIsNone(self.store.one("SELECT merged_into_id FROM entities WHERE id=?", (manual,))["merged_into_id"])
        self.assertEqual(self.count("review_items", "state='open'"), 2)
        self.assertEqual(self.count("identifiers", f"entity_id='{manual}'"), 1)

    def test_cli_review_commands(self):
        manual, imported, _, _ = self.duplicate_pair()
        review_id = self.open_review(manual, imported)

        def cli(*args):
            output, errors = io.StringIO(), io.StringIO()
            with redirect_stdout(output), redirect_stderr(errors):
                code = main(["--vault", str(self.path), "--json", *args])
            return code, output.getvalue(), errors.getvalue()

        code, text, errors = cli("reviews")
        self.assertEqual((code, json.loads(text)[0]["id"]), (0, review_id), errors)
        code, text, _ = cli("reviews", "show", review_id)
        self.assertEqual({e["id"] for e in json.loads(text)["entities"]}, {manual, imported})
        code, _, errors = cli("reviews", "resolve", review_id, "--merge-into", "nope")
        self.assertEqual(code, 1)
        self.assertIn("invalid_input", errors)
        code, text, errors = cli("reviews", "resolve", review_id, "--merge-into", imported)
        self.assertEqual((code, json.loads(text)["decision"]), (0, "merge"), errors)
        code, text, _ = cli("reviews", "list", "--state", "resolved")
        self.assertEqual(json.loads(text)[0]["result_entity_id"], imported)

    def test_schema_2_vault_upgrades_to_review_decisions(self):
        old_path = self.path.with_name("v2.sqlite3")
        connection = sqlite3.connect(old_path)
        for name in ("001_initial.sql", "002_provider_leases.sql"):
            connection.executescript(files("devos.storage").joinpath(f"migrations/{name}").read_text())
        connection.execute(f"PRAGMA application_id={APPLICATION_ID}")
        connection.execute("PRAGMA user_version=2")
        connection.execute("INSERT INTO review_items VALUES ('r1','k1','identifier_conflict','{}','open','then')")
        connection.commit()
        connection.close()
        upgraded = SQLiteStore(old_path)
        try:
            self.assertEqual(upgraded.execute("PRAGMA user_version").fetchone()[0], 6)
            row = upgraded.one("SELECT * FROM review_items WHERE id='r1'")
            self.assertIsNone(row["decision"])
            self.assertEqual(len(list(old_path.parent.glob("v2.sqlite3.v2-*.bak"))), 1)
        finally:
            upgraded.close()


@unittest.skipUnless(WEB_AVAILABLE, "Install the web/dev extras for API tests")
class ReviewAPITests(ReviewFixtures):
    def test_api_resolves_reviews(self):
        manual, imported, _, _ = self.duplicate_pair()
        review_id = self.open_review(manual, imported)
        with TestClient(create_app(self.path, run_worker=False), base_url="http://localhost") as client:
            self.assertEqual(client.get("/api/reviews").json()[0]["id"], review_id)
            detail = client.get(f"/api/reviews/{review_id}").json()
            self.assertEqual(len(detail["entities"]), 2)
            self.assertEqual(client.get("/api/reviews/missing").status_code, 404)
            body = {"decision": "merge", "survivor": imported}
            self.assertEqual(client.post(f"/api/reviews/{review_id}/resolve", json=body).status_code, 403)
            self.assertEqual(client.post(f"/api/reviews/{review_id}/resolve", json={"decision": "drop"}, headers=HEADERS).status_code, 422)
            resolved = client.post(f"/api/reviews/{review_id}/resolve", json=body, headers=HEADERS)
            self.assertEqual(resolved.status_code, 200, resolved.text)
            self.assertEqual(resolved.json()["result_entity_id"], imported)
            self.assertEqual(client.get("/api/reviews").json(), [])
            self.assertEqual(client.get(f"/api/entities/{manual}").json()["id"], imported)
