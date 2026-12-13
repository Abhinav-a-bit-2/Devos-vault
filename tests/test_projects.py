"""Projects (0.5): memberships over an append-only event log, visibility modes, experiments, every surface."""

import io
import json
import sqlite3
import unittest
from contextlib import redirect_stdout

from devos.bundles import BundleService
from devos.changes import ChangeService
from devos.cli import main
from devos.core import DevosError
from devos.decisions import DecisionService
from devos.experiments import ExperimentService, capture_environment, parse_metric
from devos.mcp_server import AgentReader
from devos.projects import ProjectService, replay
from devos.queue import ReadingQueue
from devos.reports import ReportService
from devos.reviews import ReviewService
from devos.services import IngestService
from devos.storage import SQLiteStore
from devos.transfer import export_vault, restore_vault
from tests.helpers import REPO_URL, FakeTransport, readme, repo, response
from tests.test_changes import README_V1, ChangeCase

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False

HEADERS = {"X-Devos-Request": "1", "Content-Type": "application/json"}


class ProjectCase(ChangeCase):
    def setUp(self):
        super().setUp()
        self.projects = ProjectService(self.store)
        self.experiments = ExperimentService(self.store)
        self.thesis = self.projects.create("My thesis", goal="Retrieval over code identifiers")["id"]
        self.paper = self.vault.add("paper", "Dense Passage Retrieval", description="DPR for open-domain QA")["id"]
        self.dataset = self.vault.add("hf_dataset", "Code identifiers")["id"]
        self.model = self.vault.add("hf_model", "Dense encoder")["id"]
        self.other = self.vault.add("note", "Unrelated grocery list")["id"]
        self.vault.link(self.model, "uses_dataset", self.dataset)

    def live(self, project_id):
        rows = self.store.all("SELECT * FROM project_members WHERE project_id=? ORDER BY entity_id", (project_id,))
        return {row["entity_id"]: {"entity_id": row["entity_id"], "role": row["role"], "note": row["note"],
                                   "tags": json.loads(row["tags_json"]), "added_at": row["added_at"],
                                   "added_by": row["added_by"]} for row in rows}

    def replayed(self, project_id):
        return replay(self.store.all("SELECT * FROM project_events WHERE project_id=? ORDER BY seq", (project_id,)))

    def kinds(self, project_id):
        return [row["kind"] for row in self.store.all(
            "SELECT kind FROM project_events WHERE project_id=? ORDER BY seq", (project_id,))]


class ProjectRecordTests(ProjectCase):
    def test_create_list_resolve_and_edit(self):
        summary = self.projects.summary(self.thesis)
        self.assertEqual(summary["name"], "My thesis")
        self.assertEqual(summary["goal"], "Retrieval over code identifiers")
        self.assertEqual(summary["status"], "active")
        self.assertEqual(self.projects.resolve("my THESIS"), self.thesis)
        with self.assertRaises(DevosError) as caught:
            self.projects.resolve("nope")
        self.assertEqual(caught.exception.code, "not_found")
        with self.assertRaises(DevosError):
            self.projects.resolve(self.paper)  # an item, not a project
        with self.assertRaises(DevosError):
            self.projects.create("  ")
        # Name and goal are manual claims: searchable, with history.
        self.assertEqual(self.vault.search("identifiers", entity_type="project")[0]["id"], self.thesis)
        self.projects.edit(self.thesis, name="Thesis 2026", goal="")
        entity = self.store.entity(self.thesis)
        self.assertEqual(entity["values"]["name"], "Thesis 2026")
        self.assertNotIn("description", entity["values"])
        self.assertEqual(self.kinds(self.thesis), ["project_created", "project_renamed", "project_renamed"])
        second = self.projects.create("RAG prototype")
        self.assertEqual([p["name"] for p in self.projects.list_projects()["items"]], ["Thesis 2026", "RAG prototype"])
        self.assertNotEqual(second["color"], summary["color"])

    def test_archive_hides_the_project_and_blocks_adding(self):
        self.projects.archive(self.thesis)
        self.assertEqual(self.projects.list_projects()["items"], [])
        self.assertEqual(self.projects.list_projects()["archived_count"], 1)
        self.assertEqual(len(self.projects.list_projects(include_archived=True)["items"]), 1)
        with self.assertRaises(DevosError):
            self.projects.add(self.thesis, [self.paper])
        self.projects.archive(self.thesis, archived=False)
        self.projects.add(self.thesis, [self.paper])
        self.assertEqual(self.kinds(self.thesis)[-3:], ["project_archived", "project_unarchived", "member_added"])

    def test_add_note_and_remove_keep_intrinsic_facts_separate(self):
        result = self.projects.add(self.thesis, [self.paper, self.paper, self.dataset], role="source",
                                   note="Core method", tags=["baseline"])
        self.assertEqual(result["added"], [self.paper, self.dataset])
        self.assertEqual(self.projects.add(self.thesis, [self.paper])["already"], [self.paper])
        rag = self.projects.create("RAG prototype")["id"]
        self.projects.add(rag, [self.paper], role="reference", note="Background only")
        # The same paper means different things in two projects; its own facts are untouched.
        roles = {m["project"]["name"]: (m["role"], m["note"]) for m in self.projects.memberships(self.paper)}
        self.assertEqual(roles, {"My thesis": ("source", "Core method"), "RAG prototype": ("reference", "Background only")})
        self.assertEqual(self.store.entity(self.paper)["values"]["description"], "DPR for open-domain QA")
        updated = self.projects.update_member(self.thesis, self.paper, role="output", note="Now our method",
                                              tags=["core", "core", "method"])
        self.assertEqual((updated["role"], updated["note"], updated["tags"]), ("output", "Now our method", ["core", "method"]))
        self.projects.update_member(self.thesis, self.paper, clear_role=True)
        self.assertIsNone(self.projects.membership(self.thesis, self.paper)["role"])
        self.projects.remove(self.thesis, self.paper, reason="Out of scope")
        self.assertNotIn(self.paper, self.live(self.thesis))
        self.assertEqual(self.store.entity(self.paper)["id"], self.paper)  # leaving a project never deletes
        with self.assertRaises(DevosError):
            self.projects.remove(self.thesis, self.paper)
        with self.assertRaises(DevosError):
            self.projects.update_member(self.thesis, self.paper, note="x")
        for bad in ({"role": "owner"}, {"tags": ["x" * 41]}, {"tags": [str(n) for n in range(21)]}):
            with self.assertRaises(DevosError):
                self.projects.add(rag, [self.dataset], **bad)
        with self.assertRaises(DevosError):
            self.projects.add(self.thesis, [rag])  # a project cannot be a member

    def test_event_log_is_append_only(self):
        self.projects.add(self.thesis, [self.paper])
        for statement in ("UPDATE project_events SET kind='member_removed'", "DELETE FROM project_events"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.store.execute(statement)
        self.assertEqual(self.kinds(self.thesis), ["project_created", "member_added"])

    def test_projection_rebuilt_from_the_log_equals_live_state(self):
        self.projects.add(self.thesis, [self.paper, self.dataset, self.model], role="source", note="n", tags=["a"])
        self.projects.update_member(self.thesis, self.paper, role="reference", note="changed", tags=["b"])
        self.projects.remove(self.thesis, self.dataset, reason="gone")
        self.projects.add(self.thesis, [self.dataset], note="back again")
        self.projects.update_member(self.thesis, self.model, clear_role=True)
        live = self.live(self.thesis)
        self.assertEqual(self.replayed(self.thesis), live)
        self.store.execute("DELETE FROM project_members")
        self.assertEqual(self.projects.rebuild_members(self.thesis)["members"], 3)
        self.assertEqual(self.live(self.thesis), live)


class VisibilityTests(ProjectCase):
    def setUp(self):
        super().setUp()
        self.projects.add(self.thesis, [self.paper, self.model])
        ReadingQueue(self.store).set(self.paper, "reading")
        ReadingQueue(self.store).set(self.dataset, "to_read")

    def ids(self, page):
        return {row["id"] for row in page["items"]}

    def test_scopes_filter_members_related_and_vault(self):
        project = self.projects.items(self.thesis, scope="project")
        self.assertEqual(self.ids(project), {self.paper, self.model})
        self.assertEqual(project["outside"], 2)
        related = self.projects.items(self.thesis, scope="related")
        self.assertEqual(self.ids(related), {self.paper, self.model, self.dataset})
        marked = {row["id"]: row["in_project"] for row in related["items"]}
        self.assertFalse(marked[self.dataset])
        self.assertTrue(marked[self.paper])
        vault = self.projects.items(self.thesis, scope="vault")
        self.assertEqual(self.ids(vault), {self.paper, self.model, self.dataset, self.other})
        self.assertEqual(vault["outside"], 0)
        with self.assertRaises(DevosError):
            self.projects.items(self.thesis, scope="team")

    def test_library_search_queue_changes_and_graph_respect_scope(self):
        page = self.vault.browse(project=self.thesis, scope="project")
        self.assertEqual(self.ids(page), {self.paper, self.model})
        self.assertEqual(page["outside"], 2)  # dataset and note; projects are not listed as items
        listed = self.vault.browse()
        self.assertNotIn("project", {row["type_key"] for row in listed["items"]})
        self.assertEqual(self.vault.browse(entity_type="project")["total"], 1)
        self.assertTrue(all(row["in_project"] for row in page["items"]))
        search = self.vault.browse(query="dense", project=self.thesis, scope="project")
        self.assertEqual(self.ids(search), {self.paper, self.model})
        search = self.vault.browse(query="identifiers", project=self.thesis, scope="project")
        self.assertEqual((search["total"], search["outside"]), (0, 1))  # the dataset; the project's own goal is not an item
        reading = ReadingQueue(self.store).list(entity_ids=self.projects.scoped_ids(self.thesis, "project"))
        self.assertEqual(self.ids(reading), {self.paper})
        reading = ReadingQueue(self.store).list(entity_ids=self.projects.scoped_ids(self.thesis, "related"))
        self.assertEqual(self.ids(reading), {self.paper, self.dataset})
        graph = self.vault.graph(project=self.thesis, scope="related")
        self.assertEqual({node["id"] for node in graph["nodes"]}, {self.paper, self.model, self.dataset})
        self.assertEqual(len(graph["edges"]), 1)
        self.assertEqual({n["id"] for n in graph["nodes"] if not n["in_project"]}, {self.dataset})

    def test_reading_panel_uses_one_status_per_item(self):
        panel = self.projects.items(self.thesis, panel="reading")
        self.assertEqual([row["id"] for row in panel["items"]], [self.paper])
        self.assertEqual(panel["counts"]["reading"], 1)
        rag = self.projects.create("RAG")["id"]
        self.projects.add(rag, [self.paper])
        ReadingQueue(self.store).set(self.paper, "done")
        # Finishing a paper in one project marks it read everywhere (the plan's recommendation).
        self.assertEqual(self.projects.items(rag, panel="reading")["items"][0]["status"]["state"], "done")


class TimelineTests(ProjectCase):
    def test_changes_appear_only_while_an_item_was_a_member(self):
        repo_id = self.fetch_repo()["entity_id"]
        self.projects.add(self.thesis, [repo_id])
        self.fetch_repo(text=README_V1 + "\nFirst edit")
        self.projects.remove(self.thesis, repo_id, reason="Switched libraries")
        self.fetch_repo(text=README_V1 + "\nSecond edit, after removal")
        timeline = self.projects.timeline(self.thesis)["items"]
        changes = [entry for entry in timeline if entry["type"] == "change"]
        self.assertEqual(len(changes), 1)
        self.assertEqual(changes[0]["entity"]["id"], repo_id)
        self.assertEqual(len(ChangeService(self.store).list_changes(states=("unread",))["items"]), 2)
        kinds = [entry["kind"] for entry in timeline]
        self.assertEqual(kinds[:3], ["member_removed", "source_updated", "member_added"])
        self.assertEqual(timeline[0]["payload"]["reason"], "Switched libraries")
        spans = self.projects.intervals(self.thesis)[repo_id]
        self.assertEqual(len(spans), 1)
        self.assertIsNotNone(spans[0][1])

    def test_decision_lifecycle_is_logged_in_its_projects(self):
        repo_id = self.fetch_repo()["entity_id"]
        decisions = DecisionService(self.store)
        decision = decisions.create("Use VectorKit", chosen=[repo_id], project=self.thesis)
        self.assertIn(decision["id"], self.live(self.thesis))
        self.fetch_repo(repo(description="A different description"))
        self.assertEqual(decisions.show(decision["id"])["status"], "needs_review")
        decisions.reaffirm(decision["id"])
        decisions.retire(decision["id"])
        states = [json.loads(row["payload_json"])["status"] for row in self.store.all(
            "SELECT payload_json FROM project_events WHERE kind='decision_state_changed' ORDER BY seq")]
        self.assertEqual(states, ["needs_review", "active", "retired"])
        home = self.projects.home(self.thesis)
        self.assertEqual([d["id"] for d in home["decisions"]], [decision["id"]])


class MergeAndTransferTests(ProjectCase):
    def test_merge_rewrites_members_only_and_logs_the_redirect(self):
        twin = self.vault.add("paper", "DPR (duplicate)")["id"]
        self.projects.add(self.thesis, [twin], role="source", note="From the reading group", tags=["x"])
        self.projects.add(self.thesis, [self.paper], tags=["y"])
        rag = self.projects.create("RAG")["id"]
        self.projects.add(rag, [twin], note="Only here as the twin")
        with self.store.transaction():
            ReviewService(self.store).merge(self.paper, twin, reason="same paper")
        members = self.live(self.thesis)
        self.assertNotIn(twin, members)
        self.assertEqual((members[self.paper]["role"], members[self.paper]["note"], members[self.paper]["tags"]),
                         ("source", "From the reading group", ["y", "x"]))
        self.assertEqual(self.live(rag)[self.paper]["note"], "Only here as the twin")
        # The log keeps the original ID; replaying it gives the same state.
        self.assertTrue(self.store.one("SELECT 1 FROM project_events WHERE entity_id=? AND kind='member_added'", (twin,)))
        self.assertEqual(self.replayed(self.thesis), members)
        self.assertEqual(self.replayed(rag), self.live(rag))
        self.assertIn(self.paper, self.projects.intervals(self.thesis))

    def test_export_restore_round_trip_keeps_projects_and_the_log(self):
        self.projects.add(self.thesis, [self.paper], role="source", note="n")
        self.experiments.create("Baseline", project=self.thesis, metrics=[{"name": "recall", "value": 0.8}])
        document = json.loads(json.dumps(export_vault(self.store)))
        self.assertTrue(document["data"]["project_events"])
        target = SQLiteStore(self.path.with_name("restored.sqlite3"), create=True)
        self.addCleanup(target.close)
        restore_vault(target, document)
        restored = ProjectService(target)
        self.assertEqual(restored.home(self.thesis)["experiments"][0]["title"], "Baseline")
        self.assertEqual(restored.membership(self.thesis, self.paper)["note"], "n")
        self.assertEqual(target.all("SELECT * FROM project_events ORDER BY seq"),
                         self.store.all("SELECT * FROM project_events ORDER BY seq"))
        restored.add(self.thesis, [self.dataset])  # the restored log keeps counting

    def test_bundle_from_a_project_vault_imports_without_project_context(self):
        self.projects.add(self.thesis, [self.paper])
        reports = ReportService(self.store)
        report_id = reports.create("Repro")["id"]
        reports.add(report_id, [self.paper])
        made = BundleService(self.store).create(report_id)
        receiver = SQLiteStore(self.path.with_name("receiver.sqlite3"), create=True)
        self.addCleanup(receiver.close)
        result = BundleService(receiver).import_bundle(made["data"])
        self.assertEqual(result["counts"]["entities_new"], 2)
        self.assertEqual(receiver.one("SELECT count(*) AS n FROM project_members")["n"], 0)

    def test_schema_7_vault_upgrades(self):
        self.store.close()
        with sqlite3.connect(self.path) as db:
            db.executescript("DROP TABLE extension_tokens; DROP TABLE pairing_codes; "
                             "DELETE FROM entity_types WHERE type_key='web_page';"
                             "DROP TABLE project_events; DROP TABLE project_members; DROP TABLE project_state;"
                             "DELETE FROM claims WHERE entity_id IN (SELECT id FROM entities WHERE type_key='project');"
                             "DELETE FROM entity_views WHERE entity_id IN (SELECT id FROM entities WHERE type_key='project');"
                             "DELETE FROM entity_search WHERE entity_id IN (SELECT id FROM entities WHERE type_key='project');"
                             "DELETE FROM entities WHERE type_key='project';"
                             "DELETE FROM entity_types WHERE type_key IN ('project','experiment');"
                             "DELETE FROM relation_types WHERE relation_key='experiment_uses'; PRAGMA user_version=7;")
        db.close()
        self.store = SQLiteStore(self.path)
        self.projects = ProjectService(self.store)
        self.assertEqual(self.store.one("PRAGMA user_version")["user_version"], 9)
        self.assertTrue(list(self.path.parent.glob("vault.sqlite3.v7-*.bak")))
        self.projects.create("After upgrade")
        self.assertTrue(self.store.one("SELECT 1 FROM relation_types WHERE relation_key='experiment_uses'"))


class ExperimentTests(ProjectCase):
    def test_title_only_is_enough(self):
        experiment = self.experiments.create("BM25 vs dense on IDs")
        self.assertEqual(experiment["status"], "planned")
        self.assertEqual((experiment["objective"], experiment["result"], experiment["metrics"]), ("", "", []))
        with self.assertRaises(DevosError):
            self.experiments.create("   ")

    def test_full_record_links_inputs_and_logs_in_the_project(self):
        repo_id = self.fetch_repo()["entity_id"]
        experiment = self.experiments.create(
            "BM25 vs dense", project=self.thesis, objective="Evaluate retrieval accuracy",
            hypothesis="BM25 wins on exact identifiers", setup="Code IDs, dense encoder", environment="Python 3.12",
            code_ref={"repository_id": repo_id, "commit": "3F2A9C1"}, metrics=[{"name": "Recall@10", "value": 0.82}],
            run_status="completed", artifacts=["results/run1.csv"], conclusion="Retain hybrid retrieval",
            uses=[self.dataset, self.model])
        self.assertEqual(experiment["result"], "Recall@10 = 0.82")
        self.assertTrue(experiment["derived_result"])
        self.assertEqual(experiment["code_ref"]["commit"], "3f2a9c1")
        self.assertEqual(experiment["code_ref"]["repository"]["id"], repo_id)
        self.assertEqual({u["id"] for u in experiment["uses"]}, {self.dataset, self.model, repo_id})
        self.assertEqual([p["id"] for p in experiment["projects"]], [self.thesis])
        self.assertEqual(self.kinds(self.thesis)[-2:], ["member_added", "experiment_logged"])
        timeline = self.projects.timeline(self.thesis)["items"]
        self.assertEqual([e["kind"] for e in timeline], ["experiment_logged", "project_created"])
        # Linked inputs make the dataset related to the project.
        self.assertIn(self.dataset, {r["id"] for r in self.projects.items(self.thesis, scope="related")["items"]})

    def test_edits_keep_history_and_log_status_changes(self):
        experiment = self.experiments.create("Sweep", project=self.thesis, objective="first")
        updated = self.experiments.update(experiment["id"], objective="second", run_status="running", result="ok")
        self.assertEqual((updated["objective"], updated["status"], updated["result"]), ("second", "running", "ok"))
        history = self.store.all("SELECT value_json,state FROM claims WHERE entity_id=? AND predicate='objective' "
                                 "ORDER BY first_seen_at", (experiment["id"],))
        self.assertEqual([(json.loads(r["value_json"]), r["state"]) for r in history],
                         [("first", "superseded"), ("second", "active")])
        cleared = self.experiments.update(experiment["id"], result="")
        self.assertEqual(cleared["result"], "")
        payloads = [json.loads(r["payload_json"]) for r in self.store.all(
            "SELECT payload_json FROM project_events WHERE kind='experiment_updated' ORDER BY seq")]
        self.assertEqual(payloads[0]["status"], "running")
        self.assertEqual(payloads[1], {"fields": ["result"]})
        before = len(payloads)
        self.experiments.update(experiment["id"], objective="second")  # no change, no event
        self.assertEqual(self.store.one("SELECT count(*) AS n FROM project_events WHERE kind='experiment_updated'")["n"],
                         before)

    def test_validation(self):
        for fields in ({"run_status": "done"}, {"metrics": [{"name": "x"}]}, {"metrics": [{"name": "x", "value": True}]},
                       {"metrics": [{"name": "", "value": 1}]}, {"artifacts": "one.csv"},
                       {"code_ref": {"commit": "not-a-sha"}}, {"code_ref": {"repository_id": self.paper}},
                       {"colour": "red"}):
            with self.assertRaises(DevosError, msg=fields):
                self.experiments.create("Bad", **fields)
        with self.assertRaises(DevosError):
            self.experiments.create("Bad", uses=[self.other])  # a note is not an experiment input
        with self.assertRaises(DevosError):
            self.experiments.show(self.paper)

    def test_metric_parsing_and_environment_capture(self):
        self.assertEqual(parse_metric("recall@10=0.82"), {"name": "recall@10", "value": 0.82, "unit": ""})
        self.assertEqual(parse_metric("latency=35ms"), {"name": "latency", "value": 35, "unit": "ms"})
        self.assertEqual(parse_metric("verdict=good"), {"name": "verdict", "value": "good", "unit": ""})
        with self.assertRaises(DevosError):
            parse_metric("nothing")
        environment = capture_environment()
        self.assertIn("Python", environment)
        self.assertIn("Packages:", environment)


class IngestIntoProjectTests(ProjectCase):
    def test_import_job_adds_items_to_the_project(self):
        result = self.fetch_repo(project=self.thesis)
        self.assertIn(result["entity_id"], self.live(self.thesis))
        config = json.loads(self.store.one("SELECT config_json FROM jobs ORDER BY created_at DESC LIMIT 1")["config_json"])
        self.assertEqual(config["project"], self.thesis)
        with self.assertRaises(DevosError):
            IngestService(self.store).enqueue(["example/vectorkit"], project="No such project")


class CLITests(ProjectCase):
    def run_cli(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["--vault", str(self.path), *args])
        return code, out.getvalue()

    def test_project_commands_in_plain_language(self):
        self.store.close()
        code, text = self.run_cli("project", "new", "RAG prototype", "--goal", "Ship a demo")
        self.assertEqual(code, 0)
        self.assertIn("Started project", text)
        code, _ = self.run_cli("project", "add", "rag prototype", self.paper, "--role", "source", "--note", "Core")
        self.assertEqual(code, 0)
        self.assertEqual(self.run_cli("project", "note", "RAG prototype", self.paper, "--tag", "key")[0], 0)
        code, text = self.run_cli("project", "show", "RAG prototype", "--scope", "related")
        self.assertEqual(code, 0)
        for words in ("Showing: Related resources", "Dense Passage Retrieval · source", "Core", "Experiments (0)"):
            self.assertIn(words, text)
        code, text = self.run_cli("exp", "Try BM25", "--project", "RAG prototype", "--metric", "recall=0.7")
        self.assertEqual(code, 0)
        self.assertIn("recall: 0.7", text)
        code, text = self.run_cli("--json", "exp", "list", "--project", "RAG prototype")
        experiment_id = json.loads(text)["items"][0]["id"]
        code, text = self.run_cli("exp", "set", experiment_id, "--status", "completed", "--metric", "recall=0.75",
                                  "--metric", "latency=30ms")
        self.assertIn("Completed", text)
        self.assertIn("recall: 0.75", text)
        self.assertIn("latency: 30ms", text)
        self.assertEqual(self.run_cli("exp", "new", "list")[0], 0)  # a title that looks like a command
        code, text = self.run_cli("project", "timeline", "RAG prototype")
        self.assertIn("Experiment “Try BM25” is now completed", text)
        self.assertIn("Added Dense Passage Retrieval as source", text)
        code, text = self.run_cli("project", "list")
        self.assertIn("RAG prototype", text)
        code, text = self.run_cli("search", "dense", "--project", "RAG prototype")
        self.assertIn("Dense Passage Retrieval", text)
        self.assertIn("1 more results outside this project", text)
        code, text = self.run_cli("decide", "Use BM25", "--project", "RAG prototype")
        self.assertEqual(code, 0)
        self.run_cli("queue", "set", self.dataset, "to_read", "--project", "RAG prototype")
        code, text = self.run_cli("queue", "list", "--project", "RAG prototype")
        self.assertIn("Code identifiers", text)
        code, text = self.run_cli("project", "archive", "RAG prototype")
        self.assertIn("Nothing was deleted", text)
        code, _ = self.run_cli("project", "show", "Nope")
        self.assertEqual(code, 1)


class MCPTests(ProjectCase):
    def setUp(self):
        super().setUp()
        self.projects.add(self.thesis, [self.paper, self.model], role="source", note="Why it matters")
        ReadingQueue(self.store).set(self.paper, "reading")
        self.experiment = self.experiments.create("Baseline", project=self.thesis, uses=[self.dataset],
                                                  metrics=[{"name": "recall", "value": 0.8, "unit": ""}])["id"]
        self.store.close()
        self.store = SQLiteStore(self.path, read_only=True)
        self.reader = AgentReader(self.store)

    def test_project_tools_read_without_writing(self):
        before = self.path.read_bytes()
        projects = self.reader.list_projects()
        self.assertEqual(projects["projects"][0]["name"], "My thesis")
        project = self.reader.get_project("My thesis")
        self.assertEqual({row["id"] for row in project["research"]}, {self.paper, self.model})
        self.assertEqual(project["research"][0]["membership"]["note"], "Why it matters")
        self.assertEqual(project["reading"][0]["state"], "reading")
        self.assertEqual(project["experiments"][0]["id"], self.experiment)
        self.assertTrue(any(fact["predicate"] == "description" for fact in project["facts"]))
        self.assertTrue(project["missing"])  # items outside the default scope are named
        related = self.reader.get_project(self.thesis, scope="related")
        self.assertIn(self.dataset, {row["id"] for row in related["research"] if not row["in_project"]})
        timeline = self.reader.project_timeline(self.thesis)
        self.assertEqual(timeline["timeline"][0]["kind"], "experiment_logged")
        experiment = self.reader.get_experiment(self.experiment)
        self.assertEqual(experiment["experiment"]["metrics"][0]["value"], 0.8)
        self.assertIn("experiment_uses", {fact["predicate"] for fact in experiment["facts"]})
        self.assertIn("no objective recorded", experiment["missing"])
        found = self.reader.search("dense", project="My thesis")
        self.assertEqual({item["id"] for item in found["items"]}, {self.paper, self.model})
        queue = self.reader.reading_queue(project=self.thesis)
        self.assertEqual([item["id"] for item in queue["items"]], [self.paper])
        self.assertEqual(self.reader.list_changes(project=self.thesis, state="all")["changes"], [])
        with self.assertRaises(DevosError):
            self.reader.get_project(self.thesis, scope="everything")
        with self.assertRaises(sqlite3.OperationalError):
            self.store.execute("INSERT INTO project_events (project_id,kind,actor,at) VALUES ('x','member_added','a','b')")
        self.assertEqual(self.path.read_bytes(), before)


@unittest.skipUnless(WEB_AVAILABLE, "Install the web/dev extras for API tests")
class WebTests(ProjectCase):
    def client(self):
        return TestClient(create_app(self.path, transport=FakeTransport({
            REPO_URL: response(repo()), REPO_URL + "/readme": response(readme())}), run_worker=False),
            base_url="http://localhost")

    def test_project_api_round_trip(self):
        with self.client() as client:
            created = client.post("/api/projects", json={"name": "Web project", "goal": "From the browser"},
                                  headers=HEADERS)
            self.assertEqual(created.status_code, 201, created.text)
            project_id = created.json()["id"]
            self.assertEqual(client.get("/api/overview").json()["projects"], 2)
            added = client.put(f"/api/projects/{project_id}/members",
                               json={"entity_ids": [self.paper, self.model], "role": "source"}, headers=HEADERS)
            self.assertEqual(added.json()["added"], [self.paper, self.model], added.text)
            edited = client.patch(f"/api/projects/{project_id}/members/{self.paper}",
                                  json={"note": "Key paper", "tags": ["core"]}, headers=HEADERS)
            self.assertEqual(edited.json()["note"], "Key paper", edited.text)
            items = client.get(f"/api/projects/{project_id}/items?scope=related").json()
            self.assertEqual({row["id"] for row in items["items"]}, {self.paper, self.model, self.dataset})
            library = client.get(f"/api/entities?project={project_id}&scope=project").json()
            self.assertEqual(library["total"], 2)
            self.assertGreater(library["outside"], 0)
            self.assertEqual(len(client.get(f"/api/graph?project={project_id}").json()["nodes"]), 3)
            self.assertEqual(client.get(f"/api/queue?project={project_id}").json()["total"], 0)
            self.assertEqual(client.get(f"/api/changes?project={project_id}").json()["total"], 0)
            experiment = client.post("/api/experiments", json={"title": "Quick one", "project": project_id},
                                     headers=HEADERS)
            self.assertEqual(experiment.status_code, 201, experiment.text)
            experiment_id = experiment.json()["id"]
            patched = client.patch(f"/api/experiments/{experiment_id}", json={
                "status": "completed", "metrics": [{"name": "recall", "value": 0.9, "unit": ""}],
                "code_ref": {"commit": "abcdef1"}}, headers=HEADERS)
            self.assertEqual(patched.json()["result"], "recall = 0.9", patched.text)
            decision = client.post("/api/decisions", json={"title": "Pick it", "project": project_id}, headers=HEADERS)
            self.assertEqual(decision.status_code, 201, decision.text)
            home = client.get(f"/api/projects/{project_id}").json()
            self.assertEqual(home["project"]["counts"]["experiments"], 1)
            self.assertEqual(home["decisions"][0]["title"], "Pick it")
            self.assertEqual(home["timeline"]["items"][0]["kind"], "member_added")
            memberships = client.get(f"/api/entities/{self.paper}/projects").json()
            self.assertEqual(memberships[0]["project"]["name"], "Web project")
            removed = client.request("DELETE", f"/api/projects/{project_id}/members/{self.model}",
                                     json={"reason": "not needed"}, headers=HEADERS)
            self.assertEqual(removed.json()["removed"], self.model, removed.text)
            renamed = client.patch(f"/api/projects/{project_id}", json={"name": "Renamed"}, headers=HEADERS)
            self.assertEqual(renamed.json()["name"], "Renamed")
            archived = client.post(f"/api/projects/{project_id}/archive", json={"archived": True}, headers=HEADERS)
            self.assertEqual(archived.json()["status"], "archived")
            timeline = client.get(f"/api/projects/{project_id}/timeline?limit=2").json()
            self.assertEqual(timeline["items"][0]["kind"], "project_archived")
            self.assertEqual(timeline["next"], 2)
            self.assertEqual(client.post("/api/projects", json={"name": ""}, headers=HEADERS).status_code, 422)
            self.assertEqual(client.get(f"/api/projects/{project_id}/items?scope=team").status_code, 422)
            self.assertEqual(client.get("/api/projects/missing").status_code, 404)

    def test_import_job_into_a_project(self):
        with self.client() as client:
            accepted = client.post("/api/jobs", json={"inputs": ["example/vectorkit"], "project": self.thesis},
                                   headers=HEADERS)
            self.assertEqual(accepted.status_code, 202, accepted.text)
            transport = FakeTransport({REPO_URL: response(repo()), REPO_URL + "/readme": response(readme())})
            job = IngestService(self.store, transport=transport).resume(accepted.json()["id"])
            self.assertEqual(job["state"], "complete", job)
            entity_id = job["targets"][0]["result"]["entity_id"]
            self.assertTrue(client.get(f"/api/entities/{entity_id}/projects").json())


if __name__ == "__main__":
    unittest.main()
