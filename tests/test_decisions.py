"""Decision records: pinned evidence, flags from the change inbox, re-affirming, and every surface."""

import io
import json
import sqlite3
import unittest
from contextlib import closing, redirect_stdout

from devos.changes import ChangeService
from devos.cli import main
from devos.core import DevosError
from devos.decisions import DecisionService
from devos.mcp_server import AgentReader
from devos.reviews import ReviewService
from devos.storage import SQLiteStore
from tests.helpers import repo
from tests.test_changes import README_V1, ChangeCase

try:
    from fastapi.testclient import TestClient
    from devos.web import create_app
    WEB_AVAILABLE = True
except ImportError:
    WEB_AVAILABLE = False


class DecisionCase(ChangeCase):
    def setUp(self):
        super().setUp()
        self.repo_id = self.fetch_repo()["entity_id"]
        self.other = self.vault.add("repository", "FastIndex", url="https://github.com/example/fastindex")["id"]
        self.decisions = DecisionService(self.store)

    def claim(self, predicate, entity_id=None):
        rows = self.store.claims_with_provenance(entity_id=entity_id or self.repo_id)
        return next(row["id"] for row in rows if row["predicate"] == predicate and row["origin"] == "extracted")

    def decide(self, **kwargs):
        return self.decisions.create("Use VectorKit over FastIndex", context="Need local vector search",
                                     outcome="VectorKit is smaller", chosen=[self.repo_id], rejected=[self.other],
                                     **kwargs)


class RecordTests(DecisionCase):
    def test_create_shows_options_evidence_and_local_evidence(self):
        description = self.claim("description")
        decision = self.decide(evidence=[{"claim_id": description, "role": "supports", "note": "small"}],
                               local_evidence=[{"text": "Benchmark: 2x faster on my laptop", "role": "supports"}])
        self.assertEqual(decision["status"], "active")
        self.assertEqual([e["id"] for e in decision["chosen"]], [self.repo_id])
        self.assertEqual([e["id"] for e in decision["rejected"]], [self.other])
        self.assertEqual(decision["context"], "Need local vector search")
        pinned = {item["claim_id"]: item for item in decision["evidence"]}
        self.assertEqual(pinned[description]["note"], "small")
        self.assertEqual(pinned[description]["entity"]["id"], self.repo_id)
        self.assertIsNotNone(pinned[description]["claim"]["source_url"])
        local = [item for item in decision["evidence"] if item["local"]]
        self.assertEqual(local[0]["claim"]["origin"], "manual")
        self.assertEqual(self.decisions.counts(), {"active": 1, "needs_review": 0, "retired": 0})
        self.assertEqual([d["id"] for d in self.decisions.decisions_for(self.repo_id)], [decision["id"]])
        self.assertEqual(self.decisions.decisions_for(self.other)[0]["involvement"], ["rejected"])
        # The record is searchable like a note, and appears in the graph through its links.
        self.assertTrue(self.vault.search("smaller"))

    def test_validation(self):
        with self.assertRaises(DevosError):
            self.vault.add("decision", "Bypass")
        with self.assertRaises(DevosError):
            self.decisions.create(" ")
        decision = self.decide()
        with self.assertRaises(DevosError):
            self.decisions.add_evidence(decision["id"], "missing")
        name = self.store.claims_with_provenance(entity_id=decision["id"])[0]["id"]
        with self.assertRaises(DevosError):
            self.decisions.add_evidence(decision["id"], name)  # its own title
        with self.assertRaises(DevosError):
            self.decisions.set_option(decision["id"], decision["id"], "chosen")
        with self.assertRaises(DevosError):
            self.decisions.show(self.repo_id)

    def test_switching_and_removing_options_and_evidence(self):
        decision = self.decide(evidence=[{"claim_id": self.claim("description")}])
        switched = self.decisions.set_option(decision["id"], self.other, "chosen")
        self.assertEqual({e["id"] for e in switched["chosen"]}, {self.repo_id, self.other})
        self.assertEqual(switched["rejected"], [])
        removed = self.decisions.remove_option(decision["id"], self.other)
        self.assertEqual([e["id"] for e in removed["chosen"]], [self.repo_id])
        cleared = self.decisions.remove_evidence(decision["id"], self.claim("description"))
        self.assertEqual(cleared["evidence"], [])
        with self.assertRaises(DevosError):
            self.decisions.remove_option(decision["id"], self.other)

    def test_evidence_picker_lists_values_and_links(self):
        self.vault.link(self.repo_id, "depends_on", self.other)
        options = self.decisions.evidence_options(self.repo_id)
        predicates = {item["predicate"] for item in options["items"]}
        self.assertTrue({"name", "description", "readme"} <= predicates)
        link = next(item for item in options["items"] if item["relation"] and item["relation"]["key"] == "depends_on")
        self.assertEqual(link["relation"]["other_id"], self.other)
        decision = self.decide(evidence=[{"claim_id": link["claim_id"], "role": "against"}])
        self.assertEqual(decision["evidence"][0]["role"], "against")
        # Decision links are options, never pickable evidence.
        self.assertFalse(any(item["relation"] and item["relation"]["key"].startswith("decided")
                             for item in self.decisions.evidence_options(self.repo_id)["items"]))


class FlagTests(DecisionCase):
    def test_flag_on_evidence_change_and_reaffirm_pins_new_claim(self):
        old = self.claim("description")
        decision = self.decide(evidence=[{"claim_id": old}])
        self.fetch_repo(repo(description="A fast vector search library"))
        flagged = self.decisions.show(decision["id"])
        self.assertEqual(flagged["status"], "needs_review")
        reasons = {flag["reason"] for flag in flagged["flags"]}
        self.assertTrue({"evidence", "chosen"} <= reasons)
        item = flagged["evidence"][0]
        self.assertTrue(item["changed"])
        self.assertEqual(item["current"]["value"], "A fast vector search library")
        self.assertIsNotNone(flagged["flagged_by_change_id"])
        # The inbox event links back to the decision.
        event = ChangeService(self.store).show(item["change_id"])
        self.assertEqual([d["id"] for d in event["decisions"]], [decision["id"]])
        self.assertEqual(self.vault.overview()["decisions_needing_review"], 1)
        again = self.decisions.reaffirm(decision["id"])
        self.assertEqual(again["status"], "active")
        self.assertEqual(again["flags"], [])
        self.assertIsNotNone(again["reviewed_at"])
        self.assertEqual(again["evidence"][0]["claim_id"], self.claim("description"))
        self.assertEqual(again["evidence"][0]["replaced_claim_id"], old)
        self.assertFalse(again["evidence"][0]["changed"])

    def test_flag_on_minor_change_to_chosen_entity(self):
        decision = self.decide()
        self.fetch_repo(text=README_V1 + "\nOne more line")
        flagged = self.decisions.show(decision["id"])
        self.assertEqual(flagged["status"], "needs_review")
        self.assertEqual([(f["reason"], f["significance"]) for f in flagged["flags"]], [("chosen", "minor")])

    def test_volatile_metadata_never_flags(self):
        decision = self.decide(evidence=[{"claim_id": self.claim("metadata")}])
        self.fetch_repo(repo(stargazers_count=99999, forks_count=5))
        self.assertEqual(self.decisions.show(decision["id"])["status"], "active")

    def test_unrelated_decision_and_retired_decision_are_not_flagged(self):
        unrelated = self.decisions.create("Pick FastIndex for demos", chosen=[self.other])
        retired = self.decisions.retire(self.decide()["id"])
        self.assertEqual(retired["status"], "retired")
        self.fetch_repo(repo(description="v2"))
        self.assertEqual(self.decisions.show(unrelated["id"])["status"], "active")
        self.assertEqual(self.decisions.show(retired["id"])["status"], "retired")
        listed = self.decisions.list_decisions(statuses=("needs_review",))
        self.assertEqual(listed["items"], [])

    def test_reaffirm_follows_a_chain_of_changes(self):
        decision = self.decide(evidence=[{"claim_id": self.claim("description")}])
        self.fetch_repo(repo(description="v2"))
        self.fetch_repo(repo(description="v3"))
        item = self.decisions.show(decision["id"])["evidence"][0]
        self.assertEqual(item["current"]["value"], "v3")
        self.assertEqual(self.decisions.reaffirm(decision["id"])["evidence"][0]["claim"]["value"], "v3")


class MergeAndExportTests(DecisionCase):
    def test_decision_on_merged_entity_follows_the_redirect(self):
        decision = self.decide(evidence=[{"claim_id": self.claim("description")}])
        survivor = self.vault.add("repository", "VectorKit (manual)")["id"]
        with self.store.transaction():
            ReviewService(self.store).merge(survivor, self.repo_id, reason="test")
        shown = self.decisions.show(decision["id"])
        self.assertEqual([e["id"] for e in shown["chosen"]], [survivor])
        self.assertEqual(shown["evidence"][0]["entity"]["id"], survivor)
        self.assertEqual([d["id"] for d in self.decisions.decisions_for(self.repo_id)], [decision["id"]])
        self.assertEqual(self.decisions.list_decisions(entity_id=survivor)["total"], 1)

    def test_merging_two_decisions_keeps_both_evidence_sets(self):
        first = self.decide(evidence=[{"claim_id": self.claim("description")}])
        second = self.decisions.create("Duplicate record", evidence=[{"claim_id": self.claim("name")}])
        with self.store.transaction():
            ReviewService(self.store).merge(first["id"], second["id"], reason="same decision")
        self.assertEqual(len(self.decisions.show(first["id"])["evidence"]), 2)
        self.assertEqual(self.decisions.show(second["id"])["id"], first["id"])
        self.assertEqual(self.decisions.counts()["active"], 1)

    def test_export_includes_decision_tables(self):
        decision = self.decide(evidence=[{"claim_id": self.claim("description")}])
        self.fetch_repo(repo(description="v2"))
        data = self.vault.export()["data"]
        self.assertEqual(data["decision_evidence"][0]["decision_id"], decision["id"])
        self.assertEqual(data["decision_state"][0]["status"], "needs_review")
        self.assertTrue(data["decision_flags"])
        self.assertIn("decision", {row["type_key"] for row in data["entity_types"]})

    def test_schema_4_vault_upgrades(self):
        self.store.close()
        with closing(sqlite3.connect(self.path)) as db:
            db.executescript("DROP TABLE extension_tokens; DROP TABLE pairing_codes; "
                             "DELETE FROM entity_types WHERE type_key='web_page';"
                             "DROP TABLE project_events; DROP TABLE project_members; DROP TABLE project_state;"
                             "DELETE FROM entity_types WHERE type_key IN ('project','experiment');"
                             "DROP TABLE bundle_imports; DROP TABLE bundle_exports; DROP TABLE report_exports; DROP TABLE decision_flags; DROP TABLE decision_state; DROP TABLE decision_evidence;"
                             "DELETE FROM relation_types WHERE relation_key LIKE 'decided%';"
                             "DELETE FROM entity_types WHERE type_key='decision'; PRAGMA user_version=4;")
        self.store = SQLiteStore(self.path)
        self.assertEqual(self.store.one("PRAGMA user_version")["user_version"], 9)
        self.assertIsNotNone(self.store.one("SELECT 1 FROM relation_types WHERE relation_key='decided_for'"))
        policy = json.loads(self.store.one("SELECT policy FROM relation_types WHERE relation_key='mentions'")["policy"])
        self.assertIn("decision", policy[0])
        DecisionService(self.store).create("After upgrade", chosen=[self.repo_id])


class SurfaceTests(DecisionCase):
    def run_cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = main(["--vault", str(self.path), *args])
        return code, output.getvalue()

    def test_cli_decide_list_show_reaffirm(self):
        description = self.claim("description")
        code, text = self.run_cli("decide", "Use VectorKit", "--for", self.repo_id, "--against", self.other,
                                  "--evidence", description, "--local", "Ran it locally", "--outcome", "Smaller")
        self.assertEqual(code, 0)
        self.assertIn("Chosen: Example/VectorKit", text)
        decision_id = DecisionService(self.store).list_decisions()["items"][0]["id"]
        code, claims = self.run_cli("decisions", "claims", self.repo_id)
        self.assertIn(description, claims)
        self.fetch_repo(repo(description="v2"))
        code, listing = self.run_cli("decisions", "--needs-review")
        self.assertIn("1 need review", listing)
        code, shown = self.run_cli("decisions", "show", decision_id)
        self.assertIn("CHANGED, now: description: v2", shown)
        self.assertIn("reaffirm", shown)
        code, raw = self.run_cli("--json", "decisions", "reaffirm", decision_id)
        self.assertEqual(json.loads(raw)["status"], "active")
        code, _ = self.run_cli("decisions", "evidence", decision_id, "--local", "Second run", "--against")
        self.assertEqual(code, 0)
        code, _ = self.run_cli("decisions", "option", decision_id, self.other, "--remove")
        self.assertEqual(code, 0)
        code, _ = self.run_cli("decisions", "retire", decision_id)
        self.assertEqual(DecisionService(self.store).show(decision_id)["status"], "retired")

    def test_mcp_reads_decisions(self):
        decision = self.decide(evidence=[{"claim_id": self.claim("description")}])
        self.fetch_repo(repo(description="v2"))
        self.store.close()
        self.store = SQLiteStore(self.path, read_only=True)
        reader = AgentReader(self.store)
        result = reader.get_decision(decision["id"])
        self.assertEqual(result["decision"]["status"], "needs_review")
        self.assertEqual({fact["pin"] for fact in result["facts"]}, {"pinned", "current"})
        self.assertTrue(result["flags"])
        related = reader.decisions_for(self.repo_id)
        self.assertEqual(related["decisions"][0]["involvement"], ["chosen", "evidence"])

    @unittest.skipUnless(WEB_AVAILABLE, "web extra not installed")
    def test_web_api_round_trip(self):
        client = TestClient(create_app(self.path, run_worker=False), base_url="http://localhost",
                            headers={"X-Devos-Request": "1", "Content-Type": "application/json"})
        description = self.claim("description")
        created = client.post("/api/decisions", json={"title": "Use VectorKit", "chosen": [self.repo_id],
                                                      "evidence": [{"claim_id": description}]})
        self.assertEqual(created.status_code, 201, created.text)
        decision_id = created.json()["id"]
        options = client.get(f"/api/entities/{self.repo_id}/evidence-options").json()
        self.assertTrue(any(item["claim_id"] == description for item in options["items"]))
        self.assertEqual(client.put(f"/api/decisions/{decision_id}/options",
                                    json={"entity_id": self.other, "kind": "rejected"}).json()["rejected"][0]["id"],
                         self.other)
        local = client.post(f"/api/decisions/{decision_id}/local-evidence", json={"text": "My benchmark"}).json()
        self.assertEqual(len(local["evidence"]), 2)
        edited = client.patch(f"/api/decisions/{decision_id}", json={"outcome": "Smaller and faster"}).json()
        self.assertEqual(edited["outcome"], "Smaller and faster")
        self.fetch_repo(repo(description="v2"))
        listing = client.get("/api/decisions", params={"status": "needs_review"}).json()
        self.assertEqual(listing["counts"]["needs_review"], 1)
        changes = client.get("/api/changes").json()["items"]
        self.assertTrue(any(item["decisions"] for item in changes))
        self.assertEqual(client.get(f"/api/entities/{self.repo_id}/decisions").json()[0]["id"], decision_id)
        self.assertEqual(client.get("/api/overview").json()["decisions_needing_review"], 1)
        again = client.post(f"/api/decisions/{decision_id}/status", json={"action": "reaffirm"}).json()
        self.assertEqual(again["status"], "active")
        removed = client.delete(f"/api/decisions/{decision_id}/evidence/{again['evidence'][0]['claim_id']}")
        self.assertEqual(removed.status_code, 200)
        self.assertEqual(client.delete(f"/api/decisions/{decision_id}/options/{self.other}").json()["rejected"], [])
        self.assertEqual(client.get("/api/decisions/missing").status_code, 404)
        self.assertEqual(client.post("/api/entities", json={"type": "decision", "name": "x"}).status_code, 400)
