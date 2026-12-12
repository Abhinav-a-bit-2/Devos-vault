import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from devos import demo
from devos.changes import ChangeService
from devos.cli import main
from devos.core import DevosError
from devos.decisions import DecisionService
from devos.queue import ReadingQueue
from devos.reviews import ReviewService
from devos.services import VaultService
from devos.storage import SQLiteStore


class NoNetwork:
    def get(self, url, headers):
        raise AssertionError(f"demo made a network request: {url}")


class DemoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "demo.sqlite3"
        env = patch.dict("os.environ", {"GITHUB_TOKEN": "", "HF_TOKEN": ""})
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args):
        output, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            code = main(["--vault", str(Path(self.tmp.name) / "mine.sqlite3"), "--json", *args])
        return code, output.getvalue(), errors.getvalue()

    def test_build_fills_every_page_offline(self):
        with patch("devos.runtime.HTTPTransport", side_effect=AssertionError("no HTTP transport in a build")):
            result = demo.build(self.path)
        self.assertEqual(result["items"], 13)
        self.assertGreater(result["changes"], 0)
        store = SQLiteStore(self.path)
        self.addCleanup(store.close)
        self.assertTrue(VaultService(store).search(demo.MARKER, entity_type="note"))
        self.assertTrue(ReadingQueue(store).list()["items"])
        self.assertTrue(ChangeService(store).list_changes()["items"])
        self.assertTrue(ReviewService(store).list_reviews())
        decisions = DecisionService(store).list_decisions()["items"]
        self.assertEqual(len(decisions), 2)
        self.assertTrue(any(item["status"] == "needs_review" for item in decisions))
        self.assertTrue(demo.is_demo_vault(self.path))

    def test_build_refuses_an_existing_file(self):
        self.path.write_bytes(b"")
        with self.assertRaises(DevosError):
            demo.build(self.path)

    def test_reset_never_removes_a_vault_that_is_not_a_demo(self):
        SQLiteStore(self.path, create=True).close()
        self.assertFalse(demo.is_demo_vault(self.path))
        with self.assertRaises(DevosError):
            demo.remove_demo_vault(self.path)
        self.assertTrue(self.path.exists())
        code, _, errors = self.cli("demo", "--path", str(self.path), "--no-serve", "--reset")
        self.assertEqual(code, 1)
        self.assertIn("not a Devos demo vault", errors)
        self.assertTrue(self.path.exists())

    def test_cli_builds_reuses_and_resets(self):
        code, text, errors = self.cli("demo", "--path", str(self.path), "--no-serve")
        self.assertEqual(code, 0, errors)
        self.assertEqual(json.loads(text)["status"], "created")
        code, text, errors = self.cli("demo", "--path", str(self.path), "--no-serve")
        self.assertEqual(json.loads(text)["status"], "existing")
        code, text, errors = self.cli("demo", "--path", str(self.path), "--no-serve", "--reset")
        self.assertEqual(code, 0, errors)
        self.assertEqual(json.loads(text)["status"], "created")

    def test_cli_refuses_to_use_your_vault_as_the_demo(self):
        code, _, errors = self.cli("demo", "--path", str(Path(self.tmp.name) / "mine.sqlite3"), "--no-serve")
        self.assertEqual(code, 1)
        self.assertIn("its own file", errors)

    def test_serving_transport_answers_demo_items_and_forwards_the_rest(self):
        transport = demo.DemoTransport(changed=True, fallback=NoNetwork())
        response = transport.get("https://api.github.com/repos/lumen-ai/vectorkit", {})
        self.assertEqual(json.loads(response.body)["license"]["spdx_id"], "Apache-2.0")
        with self.assertRaises(AssertionError):
            transport.get("https://api.github.com/repos/someone/real-project", {})


if __name__ == "__main__":
    unittest.main()
