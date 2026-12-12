"""P0b JSON import (restore) and importable bundles: round trips, tampering, and overlap with an existing vault."""

import io
import json
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from devos.bundles import BundleService
from devos.cli import main
from devos.core import DevosError
from devos.decisions import DecisionService
from devos.reports import ReportService
from devos.services import IngestService, VaultService
from devos.storage import SQLiteStore
from devos.storage.sqlite import SCHEMA_VERSION
from devos.transfer import export_vault, restore_vault
from tests.helpers import HEAD_SHA, HEAD_URL, REPO_URL, FakeTransport, OfflineTransport, VaultCase, commits, \
    readme, repo, response

VOLATILE = {"exported_at", "updated_at"}


def _comparable(document):
    """Export data without fields a restore is allowed to change."""
    data = json.loads(json.dumps(document["data"]))
    for snapshot in data["snapshots"]:
        snapshot.pop("raw_included", None)
    for entity in data["entities"]:
        entity.pop("updated_at")
    return data


class TransferCase(VaultCase):
    def other(self, name="other.sqlite3"):
        store = SQLiteStore(Path(self.tmp.name) / name, create=True)
        self.addCleanup(store.close)
        return store

    def build(self):
        repo_id, _, _ = self.ingest()
        note = self.vault.add("note", "Why vectorkit", body="Fast enough for local search")
        self.vault.link(note["id"], "mentions", repo_id)
        decision = DecisionService(self.store).create("Use vectorkit", chosen=[repo_id],
                                                      local_evidence=[{"text": "Benchmarked locally"}])
        return repo_id, note["id"], decision["id"]


class RestoreTests(TransferCase):
    def test_round_trip_keeps_ids_evidence_and_search(self):
        repo_id, note_id, decision_id = self.build()
        first = export_vault(self.store)
        target = self.other()
        result = restore_vault(target, json.loads(json.dumps(first)))
        self.assertEqual(result["counts"]["entities"], 3)
        second = export_vault(target)
        expected = _comparable(first)
        actual = _comparable(second)
        # Without raw bodies the restored snapshots are marked pruned.
        for snapshot in expected["snapshots"]:
            snapshot["artifact_hash"], snapshot["availability"] = None, "pruned"
        self.assertEqual(expected, actual)
        self.assertEqual(VaultService(target).search("vector")[0]["id"], repo_id)
        self.assertEqual(target.entity(note_id)["values"]["body"], "Fast enough for local search")
        self.assertEqual(DecisionService(target).show(decision_id)["chosen"][0]["id"], repo_id)
        self.assertEqual(target.one("SELECT updated_at FROM entities WHERE id=?", (repo_id,))["updated_at"],
                         self.store.one("SELECT updated_at FROM entities WHERE id=?", (repo_id,))["updated_at"])

    def test_raw_round_trip_is_exact_and_replays_offline(self):
        repo_id, _, _ = self.build()
        first = export_vault(self.store, include_raw=True)
        target = self.other()
        restore_vault(target, json.loads(json.dumps(first)))
        self.assertEqual(_comparable(first), _comparable(export_vault(target, include_raw=True)))
        job = IngestService(target, transport=OfflineTransport()).ingest(["example/vectorkit"], replay=True)
        self.assertEqual(job["state"], "complete", job)
        self.assertEqual(job["targets"][0]["result"]["entity_id"], repo_id)

    def test_format_1_export_restores_onto_a_synthetic_job(self):
        repo_id, _, _ = self.build()
        document = json.loads(json.dumps(export_vault(self.store)))
        document["format_version"] = 1
        for key in ("jobs", "job_targets", "attempt_snapshots"):
            document["data"].pop(key)
        for snapshot in document["data"]["snapshots"]:
            snapshot.pop("cache_scope")
        for attempt in document["data"]["extractions"]:
            attempt.pop("job_target_id")
            attempt.pop("number")
        target = self.other()
        restore_vault(target, document, origin="old.json")
        self.assertEqual(target.one("SELECT DISTINCT cache_scope FROM snapshots")["cache_scope"], "imported")
        job = target.one("SELECT * FROM jobs")
        self.assertEqual(json.loads(job["config_json"])["imported_from"], "old.json")
        self.assertEqual(target.entity(repo_id)["values"]["name"], "Example/VectorKit")

    def test_refuses_tampered_newer_and_non_empty(self):
        self.build()
        document = json.loads(json.dumps(export_vault(self.store, include_raw=True)))
        tampered = json.loads(json.dumps(document))
        tampered["data"]["artifacts"][0]["body_base64"] = "dGFtcGVyZWQ="
        with self.assertRaises(DevosError) as caught:
            restore_vault(self.other("a.sqlite3"), tampered)
        self.assertEqual(caught.exception.code, "checksum_mismatch")
        newer = {**document, "schema_version": SCHEMA_VERSION + 1}
        with self.assertRaises(DevosError) as caught:
            restore_vault(self.other("b.sqlite3"), newer)
        self.assertEqual(caught.exception.code, "newer_schema")
        with self.assertRaises(DevosError) as caught:
            restore_vault(self.store, document)
        self.assertEqual(caught.exception.code, "vault_not_empty")
        broken = json.loads(json.dumps(document))
        broken["data"]["claims"][0]["entity_id"] = "missing-entity"
        target = self.other("c.sqlite3")
        with self.assertRaises(DevosError):
            restore_vault(target, broken)
        self.assertIsNone(target.one("SELECT 1 FROM entities"))  # nothing half-written

    def test_cli_restore_and_cleanup_on_failure(self):
        self.build()
        export = Path(self.tmp.name) / "export.json"
        export.write_text(json.dumps(export_vault(self.store)))
        new_vault = Path(self.tmp.name) / "restored.sqlite3"
        with redirect_stdout(io.StringIO()) as out:
            code = main(["--vault", str(new_vault), "--json", "import", "vault", str(export)])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["counts"]["entities"], 3)
        bad = Path(self.tmp.name) / "bad.json"
        bad.write_text(json.dumps({"format": "devos-vault", "format_version": 2, "schema_version": 999, "data": {}}))
        failed = Path(self.tmp.name) / "failed.sqlite3"
        with redirect_stderr(io.StringIO()):
            code = main(["--vault", str(failed), "import", "vault", str(bad)])
        self.assertEqual(code, 1)
        self.assertFalse(failed.exists())


class BundleCase(TransferCase):
    def setUp(self):
        super().setUp()
        self.repo_id, self.note_id, self.decision_id = self.build()
        self.reports = ReportService(self.store)
        self.report_id = self.reports.create("Vector baseline")["id"]
        self.reports.add(self.report_id, [self.repo_id, self.note_id, self.decision_id])
        self.bundles = BundleService(self.store)

    def receive(self, data, store=None, **kwargs):
        store = store or self.other()
        return store, BundleService(store).import_bundle(data, **kwargs)


class BundleTests(BundleCase):
    def test_create_writes_manifest_with_checksums_and_records_it(self):
        made = self.bundles.create(self.report_id)
        with zipfile.ZipFile(io.BytesIO(made["data"])) as archive:
            self.assertEqual(sorted(archive.namelist()), ["manifest.json", "report.json", "report.md", "vault.json"])
            manifest = json.loads(archive.read("manifest.json"))
        self.assertEqual(manifest["format"], "devos-bundle")
        repo_item = next(item for item in manifest["items"] if item["id"] == self.repo_id)
        self.assertEqual(repo_item["revision"]["id"], HEAD_SHA)
        self.assertEqual(set(manifest["files"]), {"vault.json", "report.md", "report.json"})
        row = self.store.one("SELECT * FROM bundle_exports")
        self.assertEqual(row["collection_id"], self.report_id)
        self.assertEqual(row["manifest_sha256"], made["bundle"]["manifest_sha256"])
        self.assertTrue(self.bundles.verify(made["data"])["verified"])
        check = self.bundles.check(self.report_id)
        self.assertEqual(check["bundle"]["entities"], 4)
        self.assertEqual(check["missing"], [])

    def test_import_into_empty_vault_recreates_the_report(self):
        made = self.bundles.create(self.report_id, include_raw=True)
        store, result = self.receive(made["data"])
        self.assertFalse(result["dry_run"])
        self.assertEqual(result["counts"]["entities_new"], 4)
        report = ReportService(store).show(result["report_id"])
        self.assertEqual(report["title"], "Vector baseline")
        repo_item = next(item for item in report["items"] if item["entity"]["id"] == self.repo_id)
        self.assertEqual(repo_item["revision"]["id"], HEAD_SHA)
        self.assertEqual(repo_item["status"], "pinned")
        decision = DecisionService(store).show(self.decision_id)
        self.assertEqual(decision["chosen"][0]["id"], self.repo_id)
        self.assertTrue(decision["evidence"])
        # Bundle captures never serve this vault's cache.
        self.assertTrue(all(row["cache_scope"].startswith("bundle:")
                            for row in store.all("SELECT cache_scope FROM snapshots")))
        self.assertEqual(store.one("SELECT count(*) AS n FROM bundle_imports")["n"], 1)
        self.assertEqual(store.all("PRAGMA foreign_key_check"), [])

    def test_overlap_matches_existing_item_and_keeps_receiver_current(self):
        made = self.bundles.create(self.report_id)
        receiver = self.other()
        transport = FakeTransport({
            REPO_URL: response(repo(description="The receiver's newer description")),
            REPO_URL + "/readme": response(readme("Receiver readme")),
            HEAD_URL: response(commits("8" * 40)),
        })
        job = IngestService(receiver, transport=transport).ingest(["example/vectorkit"])
        local_id = job["targets"][0]["result"]["entity_id"]
        _, result = self.receive(made["data"], receiver)
        self.assertEqual(receiver.one("SELECT count(*) AS n FROM entities WHERE type_key='repository'")["n"], 1)
        self.assertIn({"bundle_entity": self.repo_id, "entity": local_id}, result["matched"])
        values = receiver.entity(local_id)["values"]
        self.assertEqual(values["description"], "The receiver's newer description")
        self.assertEqual(values["revision"]["id"], "8" * 40)
        self.assertGreater(result["counts"]["claims_as_history"], 0)
        history = receiver.one("SELECT state FROM claims WHERE entity_id=? AND predicate='description' "
                               "AND value_json=?", (local_id, json.dumps("A small vector search library")))
        self.assertEqual(history["state"], "historical")
        report = ReportService(receiver).show(result["report_id"])
        item = next(i for i in report["items"] if i["entity"]["id"] == local_id)
        self.assertEqual(item["revision"]["id"], HEAD_SHA)  # the sender's pin travels
        self.assertEqual(item["status"], "newer")
        self.assertEqual(result["counts"]["reviews_opened"], 0)

    def test_alias_on_a_different_item_opens_a_review_instead_of_merging(self):
        made = self.bundles.create(self.report_id)
        receiver = self.other()
        # The receiver's repository shares the URL alias but has another GitHub ID: not the same repository.
        transport = FakeTransport({REPO_URL: response(repo(id=999)), REPO_URL + "/readme": response(readme()),
                                   HEAD_URL: response(commits())})
        job = IngestService(receiver, transport=transport).ingest(["example/vectorkit"])
        local_id = job["targets"][0]["result"]["entity_id"]
        _, result = self.receive(made["data"], receiver)
        self.assertEqual(receiver.one("SELECT count(*) AS n FROM entities WHERE type_key='repository'")["n"], 2)
        self.assertNotIn(local_id, [m["entity"] for m in result["matched"]])
        self.assertEqual(result["counts"]["reviews_opened"], 1)
        review = receiver.one("SELECT * FROM review_items")
        evidence = json.loads(review["evidence_json"])
        self.assertEqual((evidence["namespace"], evidence["existing_entity"]), ("url", local_id))
        self.assertEqual(receiver.all("SELECT normalized_value FROM identifiers WHERE entity_id=? "
                                      "AND namespace='github.com:repository'", (local_id,)), [{"normalized_value": "999"}])

    def test_reimport_is_idempotent_and_dry_run_writes_nothing(self):
        made = self.bundles.create(self.report_id)
        receiver = self.other()
        _, dry = self.receive(made["data"], receiver, dry_run=True)
        self.assertTrue(dry["dry_run"])
        self.assertIsNone(receiver.one("SELECT 1 FROM entities"))
        _, first = self.receive(made["data"], receiver)
        claims = receiver.one("SELECT count(*) AS n FROM claims")["n"]
        _, second = self.receive(made["data"], receiver)
        self.assertEqual(second["report_id"], first["report_id"])
        self.assertEqual(second["counts"]["entities_new"], 0)
        self.assertEqual(second["counts"]["claims_added"], 0)
        self.assertEqual(receiver.one("SELECT count(*) AS n FROM claims")["n"], claims)

    def test_tampered_or_foreign_zip_is_rejected(self):
        made = self.bundles.create(self.report_id)
        source = zipfile.ZipFile(io.BytesIO(made["data"]))
        changed = io.BytesIO()
        with zipfile.ZipFile(changed, "w") as archive:
            for name in source.namelist():
                body = source.read(name)
                if name == "report.md":
                    body += b"\nInjected line\n"
                archive.writestr(name, body)
        with self.assertRaises(DevosError) as caught:
            self.receive(changed.getvalue())
        self.assertEqual(caught.exception.code, "checksum_mismatch")
        extra = io.BytesIO()
        with zipfile.ZipFile(extra, "w") as archive:
            for name in source.namelist():
                archive.writestr(name, source.read(name))
            archive.writestr("../evil.sh", b"echo")
        with self.assertRaises(DevosError):
            self.receive(extra.getvalue())
        with self.assertRaises(DevosError):
            self.receive(b"not a zip")

    def test_cli_create_verify_import(self):
        out = Path(self.tmp.name) / "bundle.zip"
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(main(["--vault", str(self.path), "bundle", "create", self.report_id, "-o", str(out)]), 0)
        self.assertIn("manifest SHA-256", text.getvalue())
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            self.assertEqual(main(["--vault", str(self.path), "bundle", "create", self.report_id, "-o", str(out)]), 1)
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(main(["--vault", str(self.path), "bundle", "verify", str(out)]), 0)
        self.assertTrue(text.getvalue().startswith("OK: Vector baseline"))
        receiver = Path(self.tmp.name) / "receiver.sqlite3"
        SQLiteStore(receiver, create=True).close()
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(main(["--vault", str(receiver), "bundle", "import", str(out), "--dry-run"]), 0)
        self.assertIn("Nothing was written", text.getvalue())
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(main(["--vault", str(receiver), "--json", "bundle", "import", str(out)]), 0)
        self.assertEqual(json.loads(text.getvalue())["counts"]["entities_new"], 4)
        with redirect_stdout(io.StringIO()) as text:
            self.assertEqual(main(["--vault", str(self.path), "bundle", "check", self.report_id]), 0)
        self.assertIn("A bundle would carry 4 items", text.getvalue())


try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False


class BundleWebTests(BundleCase):
    def test_api_creates_a_bundle_that_imports(self):
        if not WEB_AVAILABLE:
            self.skipTest("web extra not installed")
        import base64
        self.store.close()
        with TestClient(create_app(self.path, run_worker=False), base_url="http://127.0.0.1") as client:
            headers = {"X-Devos-Request": "1", "Content-Type": "application/json"}
            made = client.post(f"/api/reports/{self.report_id}/bundle", json={}, headers=headers)
            self.assertEqual(made.status_code, 200, made.text)
            body = made.json()
            self.assertTrue(body["filename"].endswith(".zip"))
            self.assertEqual(body["missing"], [])
            detail = client.get(f"/api/reports/{self.report_id}").json()
            self.assertEqual(detail["bundles"][0]["manifest_sha256"], body["bundle"]["manifest_sha256"])
            refused = client.post(f"/api/reports/{self.report_id}/bundle", json={})
            self.assertEqual(refused.status_code, 403)
        self.store = SQLiteStore(self.path)
        _, result = self.receive(base64.b64decode(body["data_base64"]))
        self.assertEqual(result["counts"]["entities_new"], 4)
