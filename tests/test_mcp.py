import asyncio
import io
import json
import shutil
import sqlite3
import sys
import unittest
from contextlib import closing, redirect_stderr
from unittest.mock import patch

from devos.cli import main
from devos.core import DevosError
from devos.mcp_server import AgentReader
from devos.reviews import ReviewService
from devos.services import IngestService
from devos.storage import SQLiteStore
from tests.helpers import REPO_URL, FakeTransport, VaultCase, readme, repo, response

try:
    from mcp import Client
    from devos.mcp_server import create_server
    MCP_AVAILABLE = True
except ImportError:
    MCP_AVAILABLE = False

README = "VectorKit implements https://arxiv.org/abs/2401.00001 for local search.\n" + "Details. " * 900
ENVELOPE = {"facts", "conflicts", "missing", "as_of"}


class MCPFixtures(VaultCase):
    def setUp(self):
        super().setUp()
        self.repo_id, _, _ = self.ingest(text=README)
        self.package = self.vault.add("package", "numpy")["id"]
        self.vault.link(self.repo_id, "depends_on", self.package)
        self.app = self.vault.add("repository", "Search app", url="https://github.com/example/app")["id"]
        self.vault.link(self.app, "depends_on", self.repo_id)
        from devos.reports import ReportService
        reports = ReportService(self.store)
        self.report_id = reports.add(reports.create("Repro")["id"], [self.package])["id"]
        self.store.close()
        # Every agent read goes through a read-only connection, as in production.
        self.store = SQLiteStore(self.path, read_only=True)
        self.reader = AgentReader(self.store)

    def writable(self):
        return closing(SQLiteStore(self.path))

    def open_review(self, existing, incoming):
        with self.writable() as store:
            with store.transaction():
                IngestService(store)._review("identifier_conflict", {
                    "namespace": "url", "value": "https://github.com/example/alias",
                    "existing_entity": existing, "incoming_entity": incoming})
            return store.one("SELECT id FROM review_items ORDER BY created_at DESC")["id"]


class AgentReaderTests(MCPFixtures):
    def fact(self, envelope, predicate):
        return next(f for f in envelope["facts"] if f["predicate"] == predicate)

    def test_entity_facts_carry_source_snapshot_and_locator(self):
        result = self.reader.get_entity(self.repo_id)
        self.assertLessEqual(ENVELOPE, set(result))
        name = self.fact(result, "name")
        self.assertEqual(name["value"], "Example/VectorKit")
        self.assertEqual((name["origin"], name["selected"]), ("extracted", True))
        self.assertEqual(name["source_url"], REPO_URL)
        self.assertEqual(name["locator"], {"json_pointer": "/full_name"})
        self.assertTrue(name["observed_at"] and name["retrieved_at"] and name["snapshot_id"])
        self.assertEqual(result["entity"]["type"], "repository")
        self.assertEqual({r["relation"] for r in result["relations"]}, {"depends_on", "cites"})
        self.assertEqual((result["conflicts"], result["missing"]), ([], []))

    def test_long_text_is_paged(self):
        first = self.reader.get_entity(self.repo_id, text_limit=500)
        text = self.fact(first, "readme")
        self.assertEqual(len(text["value"]), 500)
        self.assertEqual(text["text"]["total_chars"], len(README))
        self.assertEqual(first["text"]["readme"]["next_offset"], 500)
        second = self.reader.get_entity(self.repo_id, text_offset=500, text_limit=500)
        self.assertEqual(self.fact(second, "readme")["value"], README[500:1000])
        last = self.reader.get_entity(self.repo_id, text_offset=len(README) - 10, text_limit=500)
        self.assertIsNone(self.fact(last, "readme")["text"]["next_offset"])
        # Short fields are not offset, only capped.
        self.assertEqual(self.fact(second, "name")["value"], "Example/VectorKit")

    def test_manual_override_shows_both_values(self):
        with self.writable() as store:
            from devos.services import VaultService
            VaultService(store).edit(self.repo_id, {"description": "My own summary"})
        facts = [f for f in self.reader.get_entity(self.repo_id)["facts"] if f["predicate"] == "description"]
        self.assertEqual([(f["origin"], f["selected"]) for f in facts], [("manual", True), ("extracted", False)])
        self.assertEqual(facts[0]["actor"], "local-user")
        self.assertIsNone(facts[0]["source_url"])

    def test_missing_lists_warnings_and_reference_only_items(self):
        transport = FakeTransport({REPO_URL: response(repo())})
        with self.writable() as store:
            job = IngestService(store, transport=transport).ingest(["example/vectorkit"])
        self.assertEqual(job["state"], "complete")
        self.assertIn("repository.readme: not_found", self.reader.get_entity(self.repo_id)["missing"])
        paper = next(r["other"]["id"] for r in self.reader.get_entity(self.repo_id)["relations"]
                     if r["relation"] == "cites")
        paper_view = self.reader.get_entity(paper)
        self.assertTrue(any(m.startswith("never imported") for m in paper_view["missing"]))
        self.assertEqual(self.fact(paper_view, "canonical_url")["origin"], "inferred")

    def test_conflicts_name_open_reviews(self):
        review_id = self.open_review(self.app, self.repo_id)
        conflicts = self.reader.get_entity(self.repo_id)["conflicts"]
        self.assertEqual([c["review_id"] for c in conflicts], [review_id])
        self.assertEqual({e["id"] for e in conflicts[0]["entities"]}, {self.app, self.repo_id})
        self.assertEqual(self.reader.get_entity(self.package)["conflicts"], [])
        self.assertEqual(self.reader.search("vector")["conflicts"][0]["review_id"], review_id)
        listed = self.reader.list_reviews()
        self.assertEqual([r["review_id"] for r in listed["reviews"]], [review_id])
        with self.writable() as store:
            ReviewService(store).resolve(review_id, "keep_separate")
        self.assertEqual(self.reader.get_entity(self.repo_id)["conflicts"], [])
        self.assertEqual(self.reader.list_reviews(state="resolved")["reviews"][0]["decision"], "keep_separate")

    def test_merged_ids_redirect_and_keep_warnings(self):
        transport = FakeTransport({REPO_URL: response(repo())})
        with self.writable() as store:
            IngestService(store, transport=transport).ingest(["example/vectorkit"])
            with store.transaction():
                ReviewService(store).merge(self.app, self.repo_id, reason="test")
        result = self.reader.get_entity(self.repo_id)
        self.assertEqual((result["entity"]["id"], result["entity"]["redirected_from"]), (self.app, self.repo_id))
        self.assertIn("repository.readme: not_found", result["missing"])

    def test_evidence_for_entity_and_edge_claims(self):
        name = self.fact(self.reader.get_entity(self.repo_id), "name")
        evidence = self.reader.get_evidence(name["claim_id"])
        self.assertEqual(evidence["entity"]["id"], self.repo_id)
        self.assertEqual(evidence["facts"][0]["claim_id"], name["claim_id"])
        observation = evidence["observations"][0]
        self.assertEqual((observation["status"], observation["etag"]), (200, '"fixture-v1"'))
        self.assertEqual(observation["locator"], {"json_pointer": "/full_name"})
        edge = self.reader.neighbors(self.repo_id, relation="cites")["facts"][0]
        edge_evidence = self.reader.get_evidence(edge["claim_id"])
        self.assertEqual(edge_evidence["edge"]["relation"], "cites")
        self.assertEqual(edge_evidence["edge"]["subject"]["id"], self.repo_id)
        manual = self.reader.neighbors(self.repo_id, relation="depends_on", direction="out")["facts"][0]
        self.assertIn("manual value: entered by the user, no external source", self.reader.get_evidence(manual["claim_id"])["missing"])
        with self.assertRaises(DevosError) as caught:
            self.reader.get_evidence("missing")
        self.assertEqual(caught.exception.code, "not_found")

    def test_evidence_lists_superseded_values(self):
        transport = FakeTransport({REPO_URL: response(repo(description="New description")),
                                   REPO_URL + "/readme": response(readme(README))})
        with self.writable() as store:
            IngestService(store, transport=transport).ingest(["example/vectorkit"])
        current = self.fact(self.reader.get_entity(self.repo_id), "description")
        self.assertEqual(current["value"], "New description")
        older = self.reader.get_evidence(current["claim_id"])["other_values"]
        self.assertEqual([o["state"] for o in older], ["superseded"])

    def test_neighbors_directions_and_limits(self):
        out = self.reader.neighbors(self.repo_id, direction="out")
        self.assertEqual({r["other"]["id"] for r in out["relations"] if r["relation"] == "depends_on"}, {self.package})
        inbound = self.reader.neighbors(self.repo_id, direction="in")
        self.assertEqual([r["other"]["id"] for r in inbound["relations"]], [self.app])
        self.assertTrue(all(f["edge_id"] for f in inbound["facts"]))
        limited = self.reader.neighbors(self.repo_id, limit=1)
        self.assertEqual((len(limited["relations"]), limited["truncated"]), (1, True))
        for kwargs in ({"direction": "sideways"}, {"relation": "nope"}, {"limit": 0}):
            with self.assertRaises(DevosError):
                self.reader.neighbors(self.repo_id, **kwargs)

    def test_downstream_impact_with_edge_evidence(self):
        result = self.reader.downstream_impact(self.package)
        self.assertEqual([(n["id"], n["depth"]) for n in result["nodes"]],
                         [(self.package, 0), (self.repo_id, 1), (self.app, 2)])
        self.assertEqual({f["edge_id"] for f in result["facts"]}, {e["edge_id"] for e in result["edges"]})
        self.assertEqual(result["root"]["name"], "numpy")
        with self.assertRaises(DevosError):
            self.reader.downstream_impact(self.package, depth=9)

    def test_search_pages_and_validates(self):
        page = self.reader.search("vector", limit=1)
        self.assertEqual(page["items"][0]["id"], self.repo_id)
        self.assertLessEqual(ENVELOPE, set(page))
        everything = self.reader.search("search", limit=1)
        self.assertEqual((everything["total"], everything["next_offset"]), (2, 1))
        for kwargs in ({"limit": 51}, {"entity_type": "spaceship"}):
            with self.assertRaises(DevosError):
                self.reader.search("vector", **kwargs)
        with self.assertRaises(DevosError):
            self.reader.search("   ")


class ReadOnlyStoreTests(MCPFixtures):
    def test_writes_are_refused(self):
        with self.assertRaises(sqlite3.OperationalError):
            self.store.execute("DELETE FROM claims")
        with self.assertRaises(sqlite3.OperationalError):
            with self.store.transaction():
                pass
        self.assertGreater(self.count("claims"), 0)

    def test_older_schema_is_not_upgraded(self):
        older = self.path.with_name("older.sqlite3")
        shutil.copy(self.path, older)
        with closing(sqlite3.connect(older)) as db:
            db.execute("PRAGMA user_version=2")
            db.commit()
        with self.assertRaises(DevosError) as caught:
            SQLiteStore(older, read_only=True)
        self.assertEqual(caught.exception.code, "upgrade_required")
        with closing(sqlite3.connect(older)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)

    def test_create_and_missing_vault(self):
        with self.assertRaises(DevosError):
            SQLiteStore(self.path.with_name("new.sqlite3"), create=True, read_only=True)
        with self.assertRaises(DevosError) as caught:
            SQLiteStore(self.path.with_name("absent.sqlite3"), read_only=True)
        self.assertEqual(caught.exception.code, "vault_missing")


class CLITests(VaultCase):
    def test_mcp_without_extra_explains_install(self):
        stderr = io.StringIO()
        with patch.dict(sys.modules, {"mcp.server.mcpserver": None}), redirect_stderr(stderr):
            code = main(["--vault", str(self.path), "--json", "mcp"])
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(stderr.getvalue())["error"]["code"], "mcp_unavailable")

    @unittest.skipUnless(MCP_AVAILABLE, "mcp extra not installed")
    def test_mcp_with_missing_vault_fails_before_serving(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = main(["--vault", str(self.path.with_name("absent.sqlite3")), "mcp"])
        self.assertEqual(code, 1)
        self.assertIn("vault_missing", stderr.getvalue())


@unittest.skipUnless(MCP_AVAILABLE, "mcp extra not installed")
class MCPProtocolTests(MCPFixtures):
    def call(self, tool, arguments):
        async def run():
            async with Client(create_server(self.path)) as client:
                return await client.call_tool(tool, arguments)
        return asyncio.run(run())

    def test_tools_are_declared_read_only(self):
        async def run():
            async with Client(create_server(self.path)) as client:
                return (await client.list_tools()).tools, client.instructions
        tools, instructions = asyncio.run(run())
        self.assertEqual({t.name for t in tools}, {"search", "get_entity", "get_evidence", "neighbors",
                                                   "downstream_impact", "list_reviews", "reading_queue", "list_changes",
                                                   "paper_trail", "get_decision", "decisions_for", "describe_report",
                                                   "list_projects", "get_project", "project_timeline", "get_experiment"})
        for tool in tools:
            self.assertTrue(tool.annotations.read_only_hint, tool.name)
            self.assertFalse(tool.annotations.destructive_hint, tool.name)
        self.assertIn("source_url", instructions)

    def test_every_tool_returns_the_envelope(self):
        name = next(f for f in self.reader.get_entity(self.repo_id)["facts"] if f["predicate"] == "name")
        calls = {
            "search": {"query": "vector"},
            "get_entity": {"entity_id": self.repo_id, "text_limit": 100},
            "get_evidence": {"claim_id": name["claim_id"]},
            "neighbors": {"entity_id": self.repo_id},
            "downstream_impact": {"entity_id": self.package},
            "list_reviews": {},
            "paper_trail": {"paper_id": self.store.one("SELECT entity_id FROM identifiers WHERE namespace='arxiv'")["entity_id"]},
            "describe_report": {"report_id": self.report_id},
        }
        for tool, arguments in calls.items():
            result = self.call(tool, arguments)
            self.assertFalse(result.is_error, (tool, result.content))
            self.assertLessEqual(ENVELOPE, set(result.structured_content), tool)
            self.assertEqual(json.loads(result.content[0].text), result.structured_content)

    def test_errors_are_tool_errors(self):
        result = self.call("get_entity", {"entity_id": "missing"})
        self.assertTrue(result.is_error)
        self.assertIn("not_found", result.content[0].text)
        result = self.call("search", {"query": "x", "limit": 500})
        self.assertTrue(result.is_error)
        self.assertIn("invalid_input", result.content[0].text)

    def test_entity_resource(self):
        async def run():
            async with Client(create_server(self.path)) as client:
                return await client.read_resource(f"devos://entity/{self.repo_id}")
        contents = asyncio.run(run()).contents[0]
        self.assertEqual(json.loads(contents.text)["entity"]["id"], self.repo_id)

    def test_server_never_writes(self):
        before = self.path.stat().st_mtime_ns, self.count("claims")
        self.test_every_tool_returns_the_envelope()
        self.assertEqual((self.path.stat().st_mtime_ns, self.count("claims")), before)
