"""CLI presentation and composition; domain behavior lives in services."""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path
from typing import Any

from devos import __version__
from devos.core import MANUAL_ADD_TYPES, ENTITY_TYPES, RELATIONS, DevosError
from devos.changes import STATES as CHANGE_STATES, ChangeService
from devos.decisions import STATUSES as DECISION_STATUSES, DecisionService
from devos.reports import ReportService
from devos.imports import ImportService
from devos.navigator import NavigatorService
from devos.queue import PRIORITIES, QUEUEABLE, STATES, ReadingQueue
from devos.reviews import ReviewService
from devos.services import IngestService, VaultService
from devos.storage import SQLiteStore
from devos.storage.sqlite import SCHEMA_VERSION
from devos.watches import WatchService, parse_interval


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="devos", description="A local-first developer knowledge vault")
    root.add_argument("--version", action="version", version=f"devos {__version__}")
    root.add_argument("--vault", default=os.environ.get("DEVOS_VAULT", str(Path.home() / ".devos" / "vault.sqlite3")),
                      help="SQLite vault path (or DEVOS_VAULT)")
    root.add_argument("--json", action="store_true", help="Machine-readable output")
    commands = root.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="Create a vault with no external services")
    serve = commands.add_parser("serve", help="Run the local web interface and API")
    serve.add_argument("--host", choices=("127.0.0.1", "localhost", "::1"), default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8765)
    demo = commands.add_parser("demo", help="Build a sample vault offline and open it in the web app")
    demo.add_argument("--path", type=Path, default=None,
                      help="Demo vault file (default ~/.devos/demo.sqlite3); your own vault is never used")
    demo.add_argument("--reset", action="store_true", help="Rebuild the demo vault from scratch")
    demo.add_argument("--no-serve", action="store_true", help="Build the vault and exit")
    demo.add_argument("--port", type=int, default=8765)
    mcp = commands.add_parser("mcp", help="Serve read-only agent access over MCP on stdio (needs the mcp extra)")
    mcp.add_argument("--vault", default=argparse.SUPPRESS, help="SQLite vault path (same as the global --vault)")
    add = commands.add_parser("add", help="Create a manual entity")
    add.add_argument("type", choices=MANUAL_ADD_TYPES)
    add.add_argument("name")
    add.add_argument("--description")
    add.add_argument("--url")
    add.add_argument("--body")
    show = commands.add_parser("show", help="Inspect an entity and its links")
    show.add_argument("id")
    show.add_argument("--provenance", action="store_true")
    edit = commands.add_parser("edit", help="Set manual overrides without erasing source evidence")
    edit.add_argument("id")
    for name in ("name", "description", "body"):
        edit.add_argument(f"--{name}")
    edit.add_argument("--url", dest="canonical_url")
    for name in ("extract", "reextract"):
        cmd = commands.add_parser(name, help="Ingest inputs" if name == "extract" else "Reprocess retained snapshots offline")
        cmd.add_argument("inputs", nargs="+", help="GitHub owner/repo, arxiv:ID, hf:owner/name, or provider URL; - reads stdin")
        cmd.add_argument("--adapter")
        cmd.add_argument("--offline", action="store_true")
        if name == "reextract":
            cmd.add_argument("--snapshot", help="Historical metadata snapshot ID (one input only)")
    search = commands.add_parser("search", help="Search names, descriptions, README text and notes")
    search.add_argument("query")
    search.add_argument("--type", choices=ENTITY_TYPES)
    search.add_argument("--limit", type=int, default=20)
    search.add_argument("--offset", type=int, default=0)
    impact = commands.add_parser("impact", help="Find saved items downstream of a dependency or model")
    impact.add_argument("id")
    impact.add_argument("--depth", type=int, default=3)
    impact.add_argument("--limit", type=int, default=100)
    trail = commands.add_parser("trail", help="From a paper to its code, models, and datasets, with link strength")
    trail.add_argument("id", help="A paper")
    trail.add_argument("--depth", type=int, default=3, help="Hops to follow (1-6, default 3)")
    trail.add_argument("--limit", type=int, default=100, help="Most items to show (1-200, default 100)")
    trail.add_argument("--confirm", metavar="REPO", help="First mark this repository as an implementation")
    discover = commands.add_parser("discover", help="Find Hugging Face models and datasets tagged with a paper's arXiv ID")
    discover.add_argument("id", help="A paper with an arXiv ID")
    discover.add_argument("--kind", choices=("model", "dataset", "all"), default="all")
    discover.add_argument("--limit", type=int, default=20, help="Most results per kind (1-100, default 20)")
    discover.add_argument("--import", dest="import_found", action="store_true", help="Import every result not yet saved")
    discover.add_argument("--offline", action="store_true", help="Use the retained search result only")
    discover.add_argument("--no-run", action="store_true", help="Only create the import job; run it later with jobs resume")
    link = commands.add_parser("link", help="Create an evidenced, typed directed relation")
    link.add_argument("subject")
    link.add_argument("relation", choices=RELATIONS)
    link.add_argument("object")
    link.add_argument("--qualifiers", default="{}", help="JSON object, e.g. ecosystem/version/scope")
    export = commands.add_parser("export", help="Export portable versioned JSON")
    export.add_argument("--output", type=Path)
    export.add_argument("--include-raw", action="store_true")
    jobs = commands.add_parser("jobs", help="Inspect and resume durable jobs")
    job_commands = jobs.add_subparsers(dest="job_command", required=True)
    job_commands.add_parser("list")
    for name in ("show", "resume", "cancel"):
        cmd = job_commands.add_parser(name)
        cmd.add_argument("id")
    reviews = commands.add_parser("reviews", help="List and resolve identity conflicts")
    review_commands = reviews.add_subparsers(dest="review_command")
    review_list = review_commands.add_parser("list", help="List reviews (default: open)")
    review_list.add_argument("--state", choices=("open", "resolved", "all"), default="open")
    review_show = review_commands.add_parser("show", help="Show a review and the entities it involves")
    review_show.add_argument("id")
    resolve = review_commands.add_parser("resolve", help="Merge the two entities, or keep them separate")
    resolve.add_argument("id")
    choice = resolve.add_mutually_exclusive_group(required=True)
    choice.add_argument("--merge-into", metavar="ENTITY", help="Merge into this entity (one of the review's two)")
    choice.add_argument("--keep-separate", action="store_true", help="Record that these are different items")
    resolve.add_argument("--reason")
    queue = commands.add_parser("queue", help="Your reading queue: what to read next")
    queue_commands = queue.add_subparsers(dest="queue_command")
    queue_list = queue_commands.add_parser("list", help="List the queue (default: reading, then to read)")
    queue_list.add_argument("--state", choices=STATES, action="append",
                            help="Repeat to show several; default reading and to_read")
    queue_list.add_argument("--type", choices=QUEUEABLE)
    queue_list.add_argument("--limit", type=int, default=20)
    queue_set = queue_commands.add_parser("set", help="Set an item's status (adds it to the queue)")
    queue_set.add_argument("id")
    queue_set.add_argument("state", choices=STATES)
    queue_set.add_argument("--priority", choices=PRIORITIES)
    queue_remove = queue_commands.add_parser("remove", help="Take an item off the queue (history is kept)")
    queue_remove.add_argument("id")
    queue_history = queue_commands.add_parser("history", help="Every status an item has had")
    queue_history.add_argument("id")
    imports = commands.add_parser("import", help="Restore a vault export, or bring in GitHub stars or a BibTeX library")
    import_commands = imports.add_subparsers(dest="import_command", required=True)
    restore = import_commands.add_parser("vault", help="Restore a devos export into a new, empty vault (--vault NEW_PATH)")
    restore.add_argument("file", type=Path, help="A JSON file written by devos export")
    stars = import_commands.add_parser("github-stars", help="Import a user's public starred repositories")
    stars.add_argument("user")
    stars.add_argument("--limit", type=int, default=100, help="Most recent stars to import (1-1000, default 100)")
    bibtex = import_commands.add_parser("bibtex", help="Import a .bib file (needs the bibtex extra)")
    bibtex.add_argument("file", help="Path to a .bib file; - reads stdin")
    bibtex.add_argument("--skip-unmatched", action="store_true",
                        help="Do not add entries without an arXiv ID or supported URL as manual papers")
    for cmd in (stars, bibtex):
        cmd.add_argument("--queue", nargs="?", const="to_read", choices=STATES, metavar="STATUS",
                         help="Also put imported items on the reading queue (default status to_read)")
        cmd.add_argument("--priority", choices=PRIORITIES)
        cmd.add_argument("--offline", action="store_true", help="Use retained snapshots only")
        cmd.add_argument("--no-run", action="store_true", help="Only create the job; run it later with jobs resume")
    watch = commands.add_parser("watch", help="Re-check items for changes on a schedule; no IDs lists watches")
    watch.add_argument("ids", nargs="*", metavar="ID")
    watch.add_argument("--every", help="Interval such as 1d, 7d, or 2w (default: weekly; papers monthly)")
    unwatch = commands.add_parser("unwatch", help="Stop re-checking items")
    unwatch.add_argument("ids", nargs="+", metavar="ID")
    refresh = commands.add_parser("refresh", help="Re-fetch items now, or every watch that is due")
    refresh.add_argument("ids", nargs="*", metavar="ID")
    refresh.add_argument("--due", action="store_true", help="Refresh due watches (for cron or Task Scheduler)")
    refresh.add_argument("--no-run", action="store_true", help="Only create the jobs; run them with jobs resume")
    changes = commands.add_parser("changes", help="What changed in the sources you rely on")
    change_commands = changes.add_subparsers(dest="change_command")
    change_list = change_commands.add_parser("list", help="List changes (default: unread and seen)")
    for cmd in (changes, change_list):
        cmd.add_argument("--unread", action="store_true", default=argparse.SUPPRESS, help="Only unread changes")
        cmd.add_argument("--all", action="store_true", default=argparse.SUPPRESS, help="Include dismissed changes")
        cmd.add_argument("--major", action="store_true", default=argparse.SUPPRESS, help="Only major changes")
        cmd.add_argument("--entity", default=argparse.SUPPRESS, metavar="ID", help="Only changes to this item")
        cmd.add_argument("--limit", type=int, default=argparse.SUPPRESS)
    change_show = change_commands.add_parser("show", help="Old and new evidence, diff, and affected items; marks it seen")
    change_show.add_argument("id")
    change_mark = change_commands.add_parser("mark", help="Mark changes unread, seen, or dismissed")
    change_mark.add_argument("ids", nargs="*", metavar="ID")
    change_mark.add_argument("--as", dest="state", choices=CHANGE_STATES, default="seen")
    change_mark.add_argument("--all", action="store_true", help="Mark every unread change seen")
    decide = commands.add_parser("decide", help="Record why you chose something, with the evidence behind it")
    decide.add_argument("title", help='For example "Use VectorKit over FastIndex"')
    decide.add_argument("--for", dest="chosen", action="append", default=[], metavar="ID", help="Chosen item (repeat)")
    decide.add_argument("--against", dest="rejected", action="append", default=[], metavar="ID",
                        help="Rejected alternative (repeat)")
    decide.add_argument("--evidence", action="append", default=[], metavar="CLAIM",
                        help="Claim ID that supports the choice (repeat); find IDs with: devos decisions claims ID")
    decide.add_argument("--evidence-against", action="append", default=[], metavar="CLAIM",
                        help="Claim ID that argues against the choice (repeat)")
    decide.add_argument("--local", action="append", default=[], metavar="TEXT",
                        help="Your own evidence, such as a benchmark you ran (repeat)")
    decide.add_argument("--context", help="What problem the decision answers")
    decide.add_argument("--outcome", help="What was decided and why")
    decisions = commands.add_parser("decisions", help="Decision records and the ones whose evidence changed")
    decision_commands = decisions.add_subparsers(dest="decision_command")
    decision_list = decision_commands.add_parser("list", help="List decisions (default: needs review, then active)")
    for cmd in (decisions, decision_list):
        cmd.add_argument("--needs-review", action="store_true", default=argparse.SUPPRESS,
                         help="Only decisions whose evidence changed")
        cmd.add_argument("--all", action="store_true", default=argparse.SUPPRESS, help="Include retired decisions")
        cmd.add_argument("--entity", default=argparse.SUPPRESS, metavar="ID", help="Only decisions involving this item")
        cmd.add_argument("--limit", type=int, default=argparse.SUPPRESS)
    for name, text in (("show", "A decision with its options, evidence, and what changed"),
                       ("reaffirm", "Still right: pin the current evidence and clear the flag"),
                       ("retire", "Keep the record but stop flagging it")):
        decision_commands.add_parser(name, help=text).add_argument("id")
    decision_evidence = decision_commands.add_parser("evidence", help="Add or remove evidence on a decision")
    decision_evidence.add_argument("id")
    evidence_action = decision_evidence.add_mutually_exclusive_group(required=True)
    evidence_action.add_argument("--add", metavar="CLAIM", help="Pin a claim as evidence")
    evidence_action.add_argument("--local", metavar="TEXT", help="Add your own evidence text")
    evidence_action.add_argument("--remove", metavar="CLAIM", help="Unpin a claim")
    decision_evidence.add_argument("--against", action="store_true", help="The evidence argues against the choice")
    decision_evidence.add_argument("--note", help="Why this evidence matters")
    decision_option = decision_commands.add_parser("option", help="Mark an item chosen or rejected, or remove it")
    decision_option.add_argument("id")
    decision_option.add_argument("entity")
    option_action = decision_option.add_mutually_exclusive_group(required=True)
    option_action.add_argument("--chosen", action="store_true")
    option_action.add_argument("--rejected", action="store_true")
    option_action.add_argument("--remove", action="store_true")
    decision_claims = decision_commands.add_parser("claims", help="Claims of an item you can pin as evidence")
    decision_claims.add_argument("entity")
    report = commands.add_parser("report", help="Pinned reproducibility reports: items held at exact versions")
    report_commands = report.add_subparsers(dest="report_command")
    report_commands.add_parser("list", help="List reports (default)")
    report_new = report_commands.add_parser("new", help="Start a report")
    report_new.add_argument("title")
    report_new.add_argument("--description")
    report_show = report_commands.add_parser("show", help="Items, pinned versions, and what is missing")
    report_show.add_argument("id")
    report_check = report_commands.add_parser("check", help="List items without a pinned version; exits 1 if any")
    report_check.add_argument("id")
    report_add = report_commands.add_parser("add", help="Add items, pinned to the newest version Devos has seen")
    report_add.add_argument("id")
    report_add.add_argument("items", nargs="+", metavar="ITEM")
    report_pin = report_commands.add_parser("pin", help="Pin an item again, or to a named revision")
    report_pin.add_argument("id")
    report_pin.add_argument("item", nargs="?", help="Item to pin; omit with --all-seen")
    report_pin.add_argument("--all-seen", action="store_true", help="Pin every unpinned item to the newest version seen")
    for cmd in (report_add, report_pin):
        cmd.add_argument("--revision", metavar="REV",
                         help="Commit SHA, tag, or branch (GitHub), revision (Hugging Face), or version such as v2 (arXiv)")
        cmd.add_argument("--offline", action="store_true", help="Check the revision against saved answers only")
    report_remove = report_commands.add_parser("remove", help="Take an item out of a report (history is kept)")
    report_remove.add_argument("id")
    report_remove.add_argument("item")
    report_refresh = report_commands.add_parser("refresh", help="Re-fetch items whose version Devos has not seen yet")
    report_refresh.add_argument("id")
    report_export = report_commands.add_parser("export", help="Write the report as Markdown (stdout by default) and JSON")
    report_export.add_argument("id")
    report_export.add_argument("--markdown", type=Path, metavar="PATH", help="Write Markdown to a new file")
    report_export.add_argument("--json", dest="json_path", type=Path, metavar="PATH", help="Write JSON to a new file")
    bundle = commands.add_parser("bundle", help="Hand a report to another Devos vault as one zip")
    bundle_commands = bundle.add_subparsers(dest="bundle_command", required=True)
    bundle_check = bundle_commands.add_parser("check", help="What a bundle of a report would hold and which versions it lacks")
    bundle_check.add_argument("id", metavar="REPORT")
    bundle_create = bundle_commands.add_parser("create", help="Write a report, its evidence, notes, and decisions to a zip")
    bundle_create.add_argument("id", metavar="REPORT")
    bundle_create.add_argument("-o", "--output", type=Path, required=True, help="New .zip file (never overwritten)")
    bundle_create.add_argument("--include-raw", action="store_true", help="Also carry raw source snapshots")
    bundle_verify = bundle_commands.add_parser("verify", help="Check a bundle's files against its manifest")
    bundle_verify.add_argument("file", type=Path)
    bundle_import = bundle_commands.add_parser("import", help="Import a bundle; items you already have are matched")
    bundle_import.add_argument("file", type=Path)
    bundle_import.add_argument("--dry-run", action="store_true", help="Show what would change and write nothing")
    backup = commands.add_parser("backup", help="Create a consistent SQLite backup")
    backup.add_argument("destination", type=Path)
    return root


def _emit(value: Any, machine: bool) -> None:
    if machine or isinstance(value, (dict, list)):
        if machine:
            print(json.dumps(value, ensure_ascii=False, sort_keys=True))
        elif isinstance(value, dict) and "values" in value:
            fields = value["values"]
            print(f"{value['id']}  [{value['type_key']}] {fields.get('name', '')}")
            for key in ("description", "canonical_url", "body"):
                if fields.get(key):
                    print(f"{key}: {fields[key]}")
            print(f"relations: {len(value.get('relations', []))}")
            if "claims" in value:
                print(json.dumps(value["claims"], ensure_ascii=False, indent=2))
        elif isinstance(value, list) and all(isinstance(item, dict) and "name" in item for item in value):
            for row in value:
                print(f"{row['id']}  [{row['type_key']}] {row['name']}\n  {row['description']}")
        else:
            print(json.dumps(value, ensure_ascii=False, indent=2))
    else:
        print(value)


def _queue_text(result: dict[str, Any]) -> str:
    counts = result["counts"]
    lines = [f"Reading {counts['reading']} · To read {counts['to_read']} · Done {counts['done']}"]
    if not result["items"]:
        lines.append("Nothing here. Add an item with: devos queue set ID to_read")
    for item in result["items"]:
        status = item["status"]
        flag = "" if status["priority"] == "normal" or status["state"] != "to_read" else f" ({status['priority']})"
        lines.append(f"{status['state']:<8} {item['id']}  [{item['type_key']}] {item['name']}{flag}")
    if result["truncated"]:
        lines.append(f"… {result['total'] - len(result['items'])} more; use --limit")
    return "\n".join(lines)


def _import_text(result: dict[str, Any]) -> str:
    lines = [f"Found {result['found']}; {len(result['inputs'])} to fetch, {len(result['added'])} added as manual papers, "
             f"{len(result['existing'])} already saved, {len(result['skipped'])} skipped."]
    if result.get("truncated"):
        lines.append("Stopped at --limit; raise it to import more.")
    for item in result["skipped"]:
        lines.append(f"  skipped {item['input']}: {item['reason']}")
    job = result.get("job")
    if job:
        states: dict[str, int] = {}
        for target in job["targets"]:
            states[target["state"]] = states.get(target["state"], 0) + 1
        summary = ", ".join(f"{count} {state}" for state, count in sorted(states.items()))
        lines.append(f"Job {job['id']}: {job['state']} ({summary})")
        if job["state"] != "complete":
            lines.append(f"Resume later with: devos jobs resume {job['id']}")
    elif result["job_id"]:
        lines.append(f"Job {result['job_id']} created; run it with: devos jobs resume {result['job_id']}")
    return "\n".join(lines)


def _changes_text(result: dict[str, Any]) -> str:
    counts = result["counts"]
    lines = [f"{counts['unread']} unread ({counts['unread_major']} major)"]
    if not result["items"]:
        lines.append("No changes. Watch items with: devos watch ID")
    for item in result["items"]:
        mark = "●" if item["state"] == "unread" else " "
        lines.append(f"{mark} {item['detected_at'][:10]} {item['significance']:<5} {item['id']}  "
                     f"{item['entity']['name']}: {item['summary']}")
    if result["total"] > len(result["items"]):
        lines.append(f"… {result['total'] - len(result['items'])} more; use --limit")
    return "\n".join(lines)


def _change_text(event: dict[str, Any]) -> str:
    lines = [f"{event['entity']['name']}: {event['summary']}",
             f"{event['significance']} · {event['kind']} · detected {event['detected_at']} · {event['id']}"]
    for label in ("old", "new"):
        claim = event.get(label)
        if claim:
            value = claim["value"]
            shown = value if isinstance(value, str) and len(value) <= 200 else json.dumps(value, ensure_ascii=False)[:200]
            lines.append(f"{label}: {shown}")
            lines.append(f"     from {claim['source_url']} observed {claim['observed_at']} (claim {claim['id']})")
    for change in event["detail"].get("keys", []):
        lines.append(f"  {change['key']}: {json.dumps(change['old'])} -> {json.dumps(change['new'])}")
    if event.get("diff"):
        lines.extend(event["diff"])
        if event.get("diff_truncated"):
            lines.append("… diff truncated")
    affected = event["affected"]
    lines.append(f"Affected downstream: {len(affected)}" if affected else "Affected downstream: none saved")
    lines.extend(f"  {node['depth']} step(s): [{node['type_key']}] {node['name']}" for node in affected)
    return "\n".join(lines)


def _value_text(value: Any, limit: int = 80) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, sort_keys=True)
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _claim_text(claim: dict[str, Any] | None) -> str:
    if not claim:
        return "(claim missing)"
    relation = claim.get("relation")
    if relation:
        return f"{relation['key'].replace('_', ' ')} {relation['other_name']}"
    if claim["predicate"] == "local_evidence":
        return _value_text(claim["value"], 120)
    return f"{claim['predicate']}: {_value_text(claim['value'])}"


def _decisions_text(result: dict[str, Any]) -> str:
    counts = result["counts"]
    lines = [f"{counts['needs_review']} need review · {counts['active']} active · {counts['retired']} retired"]
    if not result["items"]:
        lines.append('No decisions. Record one with: devos decide "Title" --for ID')
    for item in result["items"]:
        mark = "!" if item["status"] == "needs_review" else " "
        chosen = f" → {', '.join(item['chosen_names'])}" if item["chosen_names"] else ""
        lines.append(f"{mark} {item['status']:<12} {item['id']}  {item['title']}{chosen}  ({item['evidence_count']} evidence)")
    if result["total"] > len(result["items"]):
        lines.append(f"… {result['total'] - len(result['items'])} more; use --limit")
    return "\n".join(lines)


def _decision_text(item: dict[str, Any]) -> str:
    lines = [item["title"], f"{item['status'].replace('_', ' ')} · {item['id']}"]
    for label in ("context", "outcome"):
        if item[label]:
            lines.append(f"{label.capitalize()}: {item[label]}")
    for label in ("chosen", "rejected"):
        names = ", ".join(f"{entity['name']} ({entity['id']})" for entity in item[label]) or "none"
        lines.append(f"{label.capitalize()}: {names}")
    lines.append(f"\nEvidence ({len(item['evidence'])})")
    if not item["evidence"]:
        lines.append(f"  none yet. Find claims with: devos decisions claims ITEM, then devos decisions evidence {item['id']} --add CLAIM")
    for evidence in item["evidence"]:
        claim = evidence["claim"]
        owner = f"{evidence['entity']['name']}: " if evidence["entity"] and not evidence["local"] else ""
        source = "your own note" if evidence["local"] else (claim or {}).get("source_url") or "manual value"
        date = ((claim or {}).get("observed_at") or "")[:10]
        lines.append(f"  [{evidence['role']}] {owner}{_claim_text(claim)}")
        lines.append(f"      {source} · {date} · claim {evidence['claim_id']}")
        if evidence["note"]:
            lines.append(f"      note: {evidence['note']}")
        if evidence["changed"]:
            now = _claim_text(evidence["current"]) if evidence["current"] else "removed from the source"
            lines.append(f"      CHANGED, now: {now}")
    if item["flags"]:
        lines.append(f"\nWhy it needs review ({len(item['flags'])})")
        for flag in item["flags"]:
            who = flag["entity"]["name"] if flag["entity"] else ""
            lines.append(f"  {flag['detected_at'][:10]} {who}: {flag['summary']}  (change {flag['change_id']})")
        lines.append(f"Still right? devos decisions reaffirm {item['id']}")
    return "\n".join(lines)


def _claims_text(result: dict[str, Any]) -> str:
    lines = [f"Claims of {result['entity']['name']} you can pin as evidence:"]
    for claim in result["items"]:
        mark = "*" if claim["selected"] else " "
        source = claim["source_url"] or "manual"
        lines.append(f" {mark} {claim['claim_id']}  {_claim_text(claim)}")
        lines.append(f"      {source} · {(claim['observed_at'] or '')[:10]}")
    lines.append("* marks the value shown for the item. Pin one with: devos decisions evidence DECISION --add CLAIM")
    return "\n".join(lines)


LABEL_TEXT = {"confirmed": "confirmed", "author_linked": "author linked", "mentioned": "mentioned"}


_REPORT_STATUS = {"pinned": "pinned", "newer": "NEWER SEEN", "missing": "MISSING", "unversioned": "no versions"}
_MISSING_HINT = {"not_pinned": "pin it: devos report pin {report} {item}",
                 "not_seen": "fetch its version: devos report refresh {report}",
                 "not_imported": "import it from its URL first", "manual": "pin by hand: devos report pin {report} {item} --revision REV"}


def _report_counts(counts: dict[str, int]) -> str:
    return (f"{counts['items']} items: {counts['pinned']} pinned, {counts['newer']} newer seen, "
            f"{counts['missing']} missing, {counts['unversioned']} without versions")


def _reports_text(items: list[dict[str, Any]]) -> str:
    if not items:
        return 'No reports. Start one with: devos report new "Title"'
    return "\n".join(f"{item['id']}  {item['title']}\n  {_report_counts(item['counts'])}" for item in items)


def _bundle_check_text(result: dict[str, Any]) -> str:
    size = result["bundle"]
    lines = [f"{result['title']}: {_report_counts(result['counts'])}",
             f"A bundle would carry {size['entities']} items, {size['links']} links, and {size['claims']} facts."]
    for item in result["missing"]:
        lines.append(f"  MISSING {item['entity']['name']} ({item['entity']['id']})")
    if result["missing"]:
        lines.append("The receiver may get different versions of these. Pin them with devos report pin first.")
    return "\n".join(lines)


def _bundle_created_text(result: dict[str, Any]) -> str:
    record = result["bundle"]
    lines = [f"Wrote {result['output']}: {record['item_count']} items, manifest SHA-256 {record['manifest_sha256']}."]
    if result["missing"]:
        lines.append(f"{len(result['missing'])} items have no pinned version: "
                     + ", ".join(item["name"] for item in result["missing"]))
    return "\n".join(lines)


def _bundle_import_text(result: dict[str, Any]) -> str:
    counts = result["counts"]
    verb = "Would import" if result["dry_run"] else "Imported"
    lines = [f"{verb} {result['title']} as report {result['report_id']}.",
             f"  {counts['entities_new']} new items, {counts['entities_matched']} matched to items you already have.",
             f"  {counts['claims_added']} facts added ({counts['claims_as_history']} kept as history because you "
             f"already have a current value), {counts['claims_already_present']} already present.",
             f"  {counts['links_added']} links added."]
    if counts["reviews_opened"]:
        lines.append(f"  {counts['reviews_opened']} identity reviews opened: devos reviews list")
    if result["missing"]:
        lines.append(f"  {len(result['missing'])} items in the bundle have no pinned version.")
    if result["dry_run"]:
        lines.append("Nothing was written (--dry-run).")
    return "\n".join(lines)


def _report_text(report: dict[str, Any]) -> str:
    lines = [f"{report['title']}  ({report['id']})", _report_counts(report["counts"])]
    for item in report["items"]:
        revision = item["revision"]
        version = str(revision["id"])[:12] if revision else "-"
        if revision and not revision.get("verified", True):
            version += " (not checked)"
        line = f"  [{_REPORT_STATUS[item['status']]}] {item['role']:<8} {item['entity']['name']}  {version}"
        if item["status"] == "newer" and item["latest"]:
            line += f"  (newest seen {str(item['latest']['id'])[:12]})"
        lines.append(line)
        if item["missing_reason"]:
            hint = _MISSING_HINT[item["missing_reason"]].format(report=report["id"], item=item["entity"]["id"])
            lines.append(f"      {hint}")
    if not report["items"]:
        lines.append(f"  empty. Add items with: devos report add {report['id']} ITEM")
    return "\n".join(lines)


def _trail_text(result: dict[str, Any]) -> str:
    paper = result["paper"]
    counts = result["counts"]
    lines = [f"{paper['name']}" + (f" (arXiv:{paper['arxiv_id']})" if paper["arxiv_id"] else ""),
             f"{counts['confirmed']} confirmed · {counts['author_linked']} author linked · {counts['mentioned']} mentioned"]
    for key, title in (("implementations", "Implementations"), ("models", "Models"), ("datasets", "Datasets")):
        items = result[key]
        lines.append(f"\n{title} ({len(items)})")
        if not items:
            lines.append("  none saved")
        for item in items:
            tag = LABEL_TEXT[item["label"]] if item["label"] else f"{item['depth']} steps away"
            stub = "" if item["imported"] else ", not imported"
            lines.append(f"  [{tag}{stub}] {item['name']}  {item['id']}")
            lines.append(f"      {item['reason']}")
    if result["missing"]:
        lines.append("\nMissing")
        for gap in result["missing"]:
            hint = f" Import: devos extract {gap['input']}" if gap["kind"] == "not_imported" and gap["input"] else ""
            lines.append(f"  - {gap['message']}{hint}")
    if paper["arxiv_id"]:
        lines.append(f"\nFind more on Hugging Face: devos discover {paper['id']}")
    return "\n".join(lines)


def _discover_text(result: dict[str, Any]) -> str:
    candidates = result["candidates"]
    lines = [f"Hugging Face items tagged arXiv:{result['paper']['arxiv_id']}: {len(candidates)}"]
    for item in candidates:
        state = "saved" if item["imported"] else "referenced" if item["entity_id"] else "new"
        downloads = f", {item['downloads']} downloads" if item["downloads"] is not None else ""
        lines.append(f"  [{item['kind']}, {state}{downloads}] {item['repo_id']}")
    if any(result["truncated"].values()):
        lines.append("More results exist; raise --limit.")
    job = result.get("job")
    if job:
        lines.append(f"Import job {job['id']}: {job['state']}")
    elif result.get("job_id"):
        lines.append(f"Job {result['job_id']} created; run it with: devos jobs resume {result['job_id']}")
    elif any(not item["imported"] for item in candidates):
        lines.append(f"Import the new ones with: devos discover {result['paper']['id']} --import")
    return "\n".join(lines)


def _job_text(job: dict[str, Any]) -> str:
    changes = sum(int((target.get("result") or {}).get("changes", 0)) for target in job["targets"])
    return f"Job {job['id']}: {job['state']}, {changes} change(s) found"


def _remove_vault(path: Path) -> None:
    """Delete a vault this command created, with its WAL files, after a failed restore."""
    path = path.expanduser()
    for suffix in ("", "-wal", "-shm"):
        candidate = path.with_name(path.name + suffix)
        if candidate.exists():
            candidate.unlink()


def _demo(args: argparse.Namespace) -> int:
    from devos import demo

    path = (args.path or demo.DEFAULT_PATH).expanduser().resolve()
    if path == Path(args.vault).expanduser().resolve():
        raise DevosError("invalid_input", "The demo needs its own file; choose a --path that is not your vault.")
    if not args.no_serve:
        try:
            import uvicorn
            from devos.web import create_app
        except ImportError:
            raise DevosError("web_unavailable", "Install the web extra: pip install 'devos-vault[web]'.") from None
        if not 1 <= args.port <= 65535:
            raise DevosError("invalid_input", "Port must be from 1 to 65535.")
    if args.reset and path.exists():
        demo.remove_demo_vault(path)
    if path.exists():
        if not demo.is_demo_vault(path):
            raise DevosError("invalid_input", f"{path} exists and is not a Devos demo vault; choose another --path.")
        result: dict[str, Any] = {"vault": str(path), "status": "existing"}
        message = f"Using the demo vault at {path} (rebuild it with --reset)."
    else:
        if not args.json:
            print("Building a demo vault offline (about 10 seconds; arXiv requests are paced even when simulated)...",
                  flush=True)
        result = {**demo.build(path), "status": "created"}
        message = (f"Built a demo vault at {path}: {result['items']} imported items, "
                   f"{result['changes']} changes in the inbox. This is sample data; your own vault was not touched.")
    if args.no_serve:
        if args.json:
            _emit(result, True)
        else:
            print(message)
        return 0
    print(message)
    print(f"Devos demo: http://127.0.0.1:{args.port}  (Ctrl+C to stop)")
    uvicorn.run(create_app(path, transport=demo.serving_transport()), host="127.0.0.1", port=args.port,
                log_level="warning")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    store = None
    try:
        if args.command == "serve":
            try:
                import uvicorn
                from devos.web import create_app
            except ImportError:
                raise DevosError("web_unavailable", "Install the web extra: pip install '.[web]'.") from None
            if not 1 <= args.port <= 65535:
                raise DevosError("invalid_input", "Port must be from 1 to 65535.")
            print(f"Devos: http://{args.host}:{args.port}")
            uvicorn.run(create_app(args.vault), host=args.host, port=args.port)
            return 0
        if args.command == "demo":
            return _demo(args)
        if args.command == "mcp":
            try:
                import mcp.server.mcpserver  # noqa: F401
            except ImportError:
                raise DevosError("mcp_unavailable", "Install the mcp extra: pip install 'devos-vault[mcp]'.") from None
            from devos.mcp_server import run as run_mcp
            # stdout carries the MCP protocol; nothing else may be printed there.
            run_mcp(args.vault)
            return 0
        restoring = args.command == "import" and args.import_command == "vault"
        created = restoring and not Path(args.vault).expanduser().exists()
        if restoring:
            # Read the export before a vault file exists, so a bad file leaves nothing behind.
            with args.file.open(encoding="utf-8") as handle:
                document = json.load(handle)
        store = SQLiteStore(args.vault, create=args.command == "init" or restoring)
        vault = VaultService(store)
        exit_code = 0
        if args.command == "init":
            result: Any = {"vault": str(store.path), "schema_version": SCHEMA_VERSION, "status": "ready"}
        elif args.command == "add":
            result = vault.add(args.type, args.name, description=args.description, url=args.url, body=args.body)
        elif args.command == "show":
            result = vault.show(args.id, provenance=args.provenance)
        elif args.command == "edit":
            result = vault.edit(args.id, {key: getattr(args, key) for key in ("name", "description", "body", "canonical_url")
                                         if getattr(args, key) is not None})
        elif args.command in {"extract", "reextract"}:
            inputs: list[str] = []
            for value in args.inputs:
                if value == "-":
                    inputs.extend(line.strip() for line in sys.stdin if line.strip())
                else:
                    inputs.append(value)
            snapshots = {}
            if getattr(args, "snapshot", None):
                if len(inputs) != 1:
                    raise DevosError("invalid_input", "Select one input when replaying a historical snapshot.")
                snapshots = vault.snapshot_selection(args.snapshot)
            result = IngestService(store).ingest(inputs, offline=args.offline, replay=args.command == "reextract",
                                                 adapter=args.adapter, snapshots=snapshots)
            exit_code = 0 if result["state"] == "complete" else 2
        elif args.command == "search":
            result = vault.search(args.query, entity_type=args.type, limit=args.limit, offset=args.offset)
        elif args.command == "impact":
            result = vault.impact(args.id, depth=args.depth, limit=args.limit)
        elif args.command == "trail":
            navigator = NavigatorService(store)
            if args.confirm:
                navigator.confirm(args.confirm, args.id)
            result = navigator.trail(args.id, depth=args.depth, limit=args.limit)
            if not args.json:
                print(_trail_text(result))
                return 0
        elif args.command == "discover":
            navigator = NavigatorService(store)
            kinds = ("model", "dataset") if args.kind == "all" else (args.kind,)
            result = navigator.discover(args.id, kinds=kinds, limit=args.limit, offline=args.offline)
            if args.import_found:
                result["job_id"] = navigator.import_found(
                    [item["input"] for item in result["candidates"] if not item["imported"]], offline=args.offline)
                if result["job_id"] and not args.no_run:
                    result["job"] = IngestService(store).resume(result["job_id"])
                    exit_code = 0 if result["job"]["state"] == "complete" else 2
            if not args.json:
                print(_discover_text(result))
                return exit_code
        elif args.command == "link":
            result = vault.link(args.subject, args.relation, args.object, json.loads(args.qualifiers))
        elif args.command == "export":
            result = vault.export(include_raw=args.include_raw)
            if args.output:
                if args.output.resolve() == store.path:
                    raise DevosError("invalid_input", "Export destination must differ from the vault.")
                with args.output.open("x", encoding="utf-8") as output:
                    json.dump(result, output, ensure_ascii=False, indent=2)
                    output.write("\n")
                result = {"output": str(args.output.resolve()), "raw_included": args.include_raw}
            else:
                _emit(result, True)
                return 0
        elif args.command == "jobs":
            if args.job_command == "list":
                result = vault.jobs()
            elif args.job_command == "show":
                result = vault.job(args.id)
            elif args.job_command == "cancel":
                result = vault.cancel_job(args.id)
            else:
                result = IngestService(store).resume(args.id)
                exit_code = 0 if result["state"] == "complete" else 2
        elif args.command == "reviews":
            service = ReviewService(store)
            if args.review_command == "show":
                result = service.show(args.id)
            elif args.review_command == "resolve":
                result = service.resolve(args.id, "keep_separate" if args.keep_separate else "merge",
                                         survivor=args.merge_into, reason=args.reason)
            else:
                result = service.list_reviews(state=getattr(args, "state", "open"))
        elif args.command == "queue":
            reading = ReadingQueue(store)
            if args.queue_command == "set":
                result = reading.set(args.id, args.state, priority=args.priority)
            elif args.queue_command == "remove":
                result = reading.remove(args.id)
            elif args.queue_command == "history":
                result = reading.history(args.id)
            else:
                result = reading.list(states=tuple(getattr(args, "state", None) or ("reading", "to_read")),
                                      entity_type=getattr(args, "type", None), limit=getattr(args, "limit", 20))
                if not args.json:
                    print(_queue_text(result))
                    return 0
        elif args.command == "import" and args.import_command == "vault":
            from devos.transfer import restore_vault

            try:
                result = restore_vault(store, document, origin=args.file.name)
            except DevosError:
                if created:
                    store.close()
                    store = None
                    _remove_vault(Path(args.vault))
                raise
            result["vault"] = str(Path(args.vault).expanduser().resolve())
        elif args.command == "import":
            importer = ImportService(store)
            if args.import_command == "github-stars":
                result = importer.github_stars(args.user, limit=args.limit, offline=args.offline,
                                               queue=args.queue, priority=args.priority)
            else:
                text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text("utf-8")
                result = importer.bibtex(text, offline=args.offline, add_unmatched=not args.skip_unmatched,
                                         queue=args.queue, priority=args.priority)
            if result["job_id"] and not args.no_run:
                result["job"] = IngestService(store).resume(result["job_id"])
                exit_code = 0 if result["job"]["state"] == "complete" else 2
            if not args.json:
                print(_import_text(result))
                return exit_code
        elif args.command == "watch":
            watches = WatchService(store)
            if not args.ids:
                if args.every:
                    raise DevosError("invalid_input", "Name the items to watch.")
                result = watches.list_watches()
                if not args.json:
                    print("\n".join(f"{row['next_due_at']}  every {row['interval_seconds'] // 86400}d  {row['entity_id']}  "
                                    f"[{row['type_key']}] {row['name']}" for row in result) or "Nothing is watched.")
                    return 0
            else:
                interval = parse_interval(args.every) if args.every else None
                result = [watches.watch(entity_id, interval=interval) for entity_id in args.ids]
        elif args.command == "unwatch":
            result = [WatchService(store).unwatch(entity_id) for entity_id in args.ids]
        elif args.command == "refresh":
            if args.due == bool(args.ids):
                raise DevosError("invalid_input", "Name items to refresh, or use --due (not both).")
            job_ids = WatchService(store).enqueue_due() if args.due else WatchService(store).refresh(args.ids)
            result = {"job_ids": job_ids}
            if not args.no_run:
                ingest = IngestService(store)
                result["jobs"] = [ingest.resume(job_id) for job_id in job_ids]
                exit_code = 0 if all(job["state"] == "complete" for job in result["jobs"]) else 2
            if not args.json:
                if not job_ids:
                    print("Nothing is due.")
                for job in result.get("jobs", []):
                    print(_job_text(job))
                if args.no_run:
                    print("\n".join(f"Job {job_id} created; run it with: devos jobs resume {job_id}" for job_id in job_ids))
                return exit_code
        elif args.command == "changes":
            inbox = ChangeService(store)
            if args.change_command == "show":
                result = inbox.show(args.id, mark_seen=True)
                if not args.json:
                    print(_change_text(result))
                    return 0
            elif args.change_command == "mark":
                if args.all == bool(args.ids):
                    raise DevosError("invalid_input", "Name changes to mark, or use --all (not both).")
                result = inbox.mark_all_seen() if args.all else inbox.set_state(args.ids, args.state)
            else:
                states = ("unread",) if getattr(args, "unread", False) else CHANGE_STATES if getattr(args, "all", False) \
                    else ("unread", "seen")
                result = inbox.list_changes(states=states, significance="major" if getattr(args, "major", False) else None,
                                      entity_id=getattr(args, "entity", None), limit=getattr(args, "limit", 50))
                if not args.json:
                    print(_changes_text(result))
                    return 0
        elif args.command == "decide":
            evidence = [{"claim_id": claim, "role": "supports"} for claim in args.evidence]
            evidence += [{"claim_id": claim, "role": "against"} for claim in args.evidence_against]
            result = DecisionService(store).create(
                args.title, context=args.context, outcome=args.outcome, chosen=args.chosen, rejected=args.rejected,
                evidence=evidence, local_evidence=[{"text": text} for text in args.local])
            if not args.json:
                print(_decision_text(result))
                return 0
        elif args.command == "decisions":
            decided = DecisionService(store)
            command = args.decision_command
            if command == "claims":
                result = decided.evidence_options(args.entity)
                if not args.json:
                    print(_claims_text(result))
                    return 0
            elif command in {None, "list"}:
                statuses: tuple[str, ...] = ("needs_review",) if getattr(args, "needs_review", False) else \
                    DECISION_STATUSES if getattr(args, "all", False) else ("needs_review", "active")
                result = decided.list_decisions(statuses=statuses, entity_id=getattr(args, "entity", None),
                                                limit=getattr(args, "limit", 50))
                if not args.json:
                    print(_decisions_text(result))
                    return 0
            else:
                if command == "reaffirm":
                    result = decided.reaffirm(args.id)
                elif command == "retire":
                    result = decided.retire(args.id)
                elif command == "evidence":
                    role = "against" if args.against else "supports"
                    if args.add:
                        result = decided.add_evidence(args.id, args.add, role=role, note=args.note)
                    elif args.local:
                        result = decided.add_local_evidence(args.id, args.local, role=role, note=args.note)
                    else:
                        result = decided.remove_evidence(args.id, args.remove)
                elif command == "option":
                    if args.remove:
                        result = decided.remove_option(args.id, args.entity)
                    else:
                        result = decided.set_option(args.id, args.entity, "chosen" if args.chosen else "rejected")
                else:
                    result = decided.show(args.id)
                if not args.json:
                    print(_decision_text(result))
                    return 0
        elif args.command == "report":
            reports = ReportService(store)
            command = args.report_command
            if command in {None, "list"}:
                result = reports.list_reports()
                if not args.json:
                    print(_reports_text(result))
                    return 0
            elif command == "export":
                exported = reports.export(args.id)
                for target, text in ((args.markdown, exported["markdown"]), (args.json_path, exported["json_text"])):
                    if target is not None:
                        with open(target, "x", encoding="utf-8") as handle:  # never overwrite a file
                            handle.write(text)
                if args.markdown is None and args.json_path is None:
                    print(exported["json_text"] if args.json else exported["markdown"], end="")
                    return 0
                result = {"export": exported["export"], "markdown": str(args.markdown) if args.markdown else None,
                          "json": str(args.json_path) if args.json_path else None}
            elif command == "refresh":
                result = reports.refresh_missing(args.id)
                ingest = IngestService(store)
                result["jobs"] = [ingest.resume(job_id) for job_id in result["job_ids"]]
                exit_code = 0 if all(job["state"] == "complete" for job in result["jobs"]) else 2
                if not args.json:
                    if not result["job_ids"]:
                        print("Nothing to fetch: every item either has a version or has no source to ask.")
                    for job in result["jobs"]:
                        print(_job_text(job))
                    print(_report_text(reports.show(args.id)))
                    return exit_code
            elif command == "check":
                result = reports.check(args.id)
                exit_code = 1 if result["missing"] else 0
                if not args.json:
                    print(f"{result['title']}: {_report_counts(result['counts'])}")
                    for item in result["missing"]:
                        print(f"  MISSING {item['entity']['name']} ({item['entity']['id']})")
                    for item in result["newer"]:
                        print(f"  newer seen: {item['entity']['name']} {str(item['latest']['id'])[:12]}")
                    return exit_code
            else:
                if command == "new":
                    result = reports.create(args.title, description=args.description)
                elif command == "add":
                    result = reports.add(args.id, args.items, revision=args.revision, offline=args.offline)
                elif command == "pin":
                    if args.all_seen == bool(args.item):
                        raise DevosError("invalid_input", "Name one item to pin, or use --all-seen.")
                    if args.all_seen and args.revision:
                        raise DevosError("invalid_input", "--revision pins one item; it cannot go with --all-seen.")
                    result = reports.pin_observed(args.id) if args.all_seen else \
                        reports.pin(args.id, args.item, revision=args.revision, offline=args.offline)
                elif command == "remove":
                    result = reports.remove(args.id, args.item)
                else:
                    result = reports.show(args.id)
                if not args.json:
                    print(_report_text(result))
                    return 0
        elif args.command == "bundle":
            from devos.bundles import BundleService, read_file

            bundles = BundleService(store)
            if args.bundle_command == "check":
                result = bundles.check(args.id)
                exit_code = 1 if result["missing"] else 0
                if not args.json:
                    print(_bundle_check_text(result))
                    return exit_code
            elif args.bundle_command == "create":
                if args.output.resolve() == store.path:
                    raise DevosError("invalid_input", "Bundle destination must differ from the vault.")
                created_bundle = bundles.create(args.id, include_raw=args.include_raw)
                with args.output.open("xb") as handle:  # never overwrite a file
                    handle.write(created_bundle["data"])
                result = {"bundle": created_bundle["bundle"], "output": str(args.output.resolve()),
                          "missing": created_bundle["manifest"]["missing"]}
                if not args.json:
                    print(_bundle_created_text(result))
                    return 0
            elif args.bundle_command == "verify":
                result = bundles.verify(read_file(args.file))
                if not args.json:
                    print(f"OK: {result['report']['title']}, {result['entities']} items, made "
                          f"{str(result['created_at'])[:19]}Z by Devos {result['devos_version']}. "
                          f"Manifest SHA-256 {result['manifest_sha256']}.")
                    return 0
            else:
                result = bundles.import_bundle(read_file(args.file), dry_run=args.dry_run, origin=args.file.name)
                if not args.json:
                    print(_bundle_import_text(result))
                    return 0
        elif args.command == "backup":
            store.backup(args.destination)
            result = {"backup": str(args.destination.resolve())}
        else:
            raise DevosError("invalid_input", "Unknown command.")
        _emit(result, args.json)
        return exit_code
    except DevosError as exc:
        error = {"error": {"code": exc.code, "message": str(exc)}}
        print(json.dumps(error) if args.json else f"{exc.code}: {exc}", file=sys.stderr)
        return 1
    except (OSError, sqlite3.Error, ValueError) as exc:
        if isinstance(exc, FileExistsError):
            message = "Destination already exists; choose a new path."
        elif isinstance(exc, json.JSONDecodeError):
            message = "Invalid JSON input."
        else:
            message = "The operation could not complete; check paths, permissions, and vault availability."
        print(json.dumps({"error": {"code": "operation_failed", "message": message}}) if args.json else message, file=sys.stderr)
        return 1
    finally:
        if store:
            store.close()
