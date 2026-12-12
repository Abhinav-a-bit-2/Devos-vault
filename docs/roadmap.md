# Devos feature roadmap

Status: **draft for review**. Nothing in this document is built yet. Written 2026-12-11 against v0.3.0 (schema 2) and the doc updates on `claude/project-thread-xx2zl5`.

## Product review (2026-12-12)

Every feature earns its place, but two need reshaping and the order should change. The biggest gap is that a new user starts with an empty vault, and nothing in the plan fixes that early. The judgment is for one main user: a developer or researcher running Devos locally.

| Feature | User problem it solves | How often used | Build cost | Verdict |
|---|---|---|---|---|
| P0a Review resolution | Duplicate or wrongly linked items give wrong answers. | Rare. Conflicts only come from renamed or moved repos and URL aliases. | Medium | **Keep, slimmed.** Merge and keep-separate only; reassign and dismiss later. Simple CLI and a small web list. |
| P0b JSON import | Restoring or moving a vault. | Rare. `devos backup` already copies the whole vault for moves and restores. | Medium | **Defer into F2.** On its own it duplicates backup. Build it when bundles need it. |
| P1 Change inbox | "Did anything I rely on change?" | Weekly. The main reason to come back. | Medium to high | **Keep.** Watch out for noise and provider rate limits; opt-in watches already address both. |
| F6 MCP access | Agents re-research what you already curated, without sources. | Daily, through the agent. | Low | **Keep and move earlier.** Cheapest step with the most daily use. It does not need P1 or P0b. |
| F4 Navigator | "Where is the code, model, or data for this paper?" | Each new paper. | Medium | **Keep, add discovery.** As drafted it only shows items already in the vault, so most trails would be thin. |
| F3 Decision records | Reasons for choices get lost in chats. | Occasional. Strongest for teams; Devos is single-user today. | Medium | **Keep, slimmed, and later.** Let an agent draft a record through MCP to cut the effort of writing one. |
| F2 Repro bundles | Handing research to someone else, reproducibly. | Rare. The receiver must also run Devos to import. | High | **Reshape.** Start with a readable pinned report (Markdown plus JSON) anyone can use. Importable bundles come second. |
| Reading queue (optional) | "What should I read next?" | Daily. | Low | **Promote.** Cheap, and it turns the vault into a daily tool. |
| Import stars, BibTeX, requirements (optional) | An empty vault on day one. | Once, then occasionally. | Low to medium | **Promote.** Every other feature is only as good as what is in the vault. |
| Citation snippets (optional) | Pasting a fact with its source into a doc or PR. | Weekly. | Low | **Keep as optional.** Comes almost free with the F6 response shape. |
| Agent write-back (optional) | Agents adding what they find, with review. | Daily once MCP is in use. | Medium | **Keep after F6.** Reuses P0a's review queue. |

**Why these changes.**

- **F4 needs discovery to be useful.** Most links between papers and code are not in the arXiv abstract, which is all Devos reads. The navigator should offer "find models that cite this paper" through Hugging Face's model search by `arxiv:` tag, and let users import the results. This uses an allowed provider host. The exact API filter still needs to be checked during F4.
- **F2's import half has little value alone.** A reproducibility handoff usually goes to someone without Devos. A pinned report they can read and act on solves the real problem; the importable form can follow when there is demand.
- **F3 risks low adoption.** People rarely write decision records by hand. Agent drafting through MCP, plus a one-step "record why" action on the entity page, keeps it light.
- **Onboarding is missing.** Imports from GitHub stars and BibTeX are cheap with the existing GitHub adapter and job queue, and they make F6, P1, and F4 useful on day one.

**Proposed order.**

1. P0a, slimmed (0.4). Built on branch claude/project-thread-kyip3e, not yet merged.
2. F6 MCP access, read-only (0.5)
3. Onboarding: reading queue, GitHub stars and BibTeX import (0.6)
4. P1 change inbox (0.7)
5. F4 navigator with discovery (0.8)
6. F3 decision records, slimmed (0.9)
7. F2 pinned reports, then P0b and importable bundles (1.0)

Abhinav accepted this order on 2026-12-12. It replaces the release column in the order table below. P0a is built in its slimmed form: merge and keep separate only. F6 is built read-only on branch claude/project-thread-0xe5v4 (see [mcp.md](mcp.md)); `list_changes` waits for P1. Onboarding is built on branch claude/project-thread-nh9y49 (see [onboarding.md](onboarding.md)): reading queue, GitHub stars and BibTeX import; Zotero and requirements import are not included. P1 change inbox is built on branch claude/project-thread-c20vrf (see [changes.md](changes.md)), with MCP `list_changes`. F4 navigator with Hugging Face discovery is built on branch claude/project-thread-vuzet3 (see [navigator.md](navigator.md)), with MCP `paper_trail`. F3 decision records are built on branch claude/project-thread-wreakw (see [decisions.md](decisions.md)), with MCP `get_decision` and `decisions_for`; every change to a chosen or rejected item flags the decision, by Abhinav's choice. F2 pinned reports are built on branch claude/project-thread-749ymw (see [reports.md](reports.md)), with MCP `describe_report`: GitHub head commit, Hugging Face revision, and arXiv version are recorded on every import; new revisions do not create inbox events, by Abhinav's choice. P0b JSON import and importable bundles are built on branch claude/project-thread-jg0zub (see [bundles.md](bundles.md)): export format 2, `devos import vault` into an empty vault, and `devos bundle check|create|verify|import`. A bundle imported into a vault that already has an item matches it by identifier and keeps the receiving vault's facts current, storing the bundle's as history, by Abhinav's choice. This completes the accepted order.

## Goal

Turn Devos from an evidence-backed archive into a developer-friendly research organizer and companion that AI agents can use without losing provenance. The chosen features are:

| # | Feature | Role |
|---|---|---|
| P0a | Identity review resolution | Prerequisite. Unresolved conflicts weaken every later feature. |
| P0b | JSON import (round-trip of export) | Prerequisite for bundles and for safe experimentation. |
| P1 | Minimal evidence change inbox | Prerequisite for decision records ("flag when evidence changes"). |
| F6 | Evidence-aware agent access (MCP) | First user-facing feature. Cheap, strategic. |
| F4 | Paper-to-implementation navigator | Uses the mixed arXiv, GitHub, and Hugging Face graph. |
| F3 | Decision records with live evidence | Built on notes, links, provenance, and P1. |
| F2 | Research reproducibility bundles | Built on P0b and a new pinned-revision model. |

Skipped for now: conflicting evidence review (#5) and comparable benchmark records (#7). See [Skipped features](#skipped-features).

### Order and rationale

```
P0a review resolution ─┬─> P0b JSON import ──────────────────────────────> F2 bundles
                       │                                                    ^
                       └─> P1 change inbox ──> F6 MCP ──> F4 navigator ──> F3 decisions
```

1. **P0a before everything.** Today `review_items` can be listed but not resolved (`VaultService.reviews`, `devos reviews`, `GET /api/reviews`). An agent (F6), a navigator trail (F4), or a decision (F3) that reads two entities for the same real-world item gives contradictory answers. Bundle import (F2) also needs a merge path.
2. **P0b next.** Export already exists (`VaultService.export`). Import closes the loop, gives a safe "try it on a copy" workflow, and is the transport for bundles.
3. **P1 before F3.** "Flag the decision when its evidence changes" needs scheduled refresh and claim diffs. Without them, F3 is a static note.
4. **F6 early.** The query layer exists, so MCP is mostly a wrapper. Every later feature then also ships as an MCP tool.
5. **F4, then F3, then F2.** F4 needs a verification rule only. F3 needs P1. F2 needs the largest schema change (pinned revisions), so it goes last.

Proposed versions: 0.4 (P0a + P0b), 0.5 (P1), 0.6 (F6), 0.7 (F4), 0.8 (F3), 0.9 (F2). Each is its own PR series with its own acceptance tests.

## Constraints from the current code

These hold for every feature below.

- **Core has zero runtime dependencies** (`pyproject.toml` `dependencies = []`). New libraries go into optional extras, like `web` today. The CLI must keep working without them.
- **Provenance is enforced in the schema.** A non-manual claim must have `source_id`, `snapshot_id`, and `attempt_id` (`claims` CHECK in `001_initial.sql`). Derived results (labels, diffs, rankings) are therefore computed or stored in their own tables, not written as fake claims. This matches the architecture rule that analytics are derived and rebuildable.
- **Migrations.** `SQLiteStore._upgrade` handles only 1 → 2, and runs a single statement with `db.execute` to avoid `executescript`'s implicit commit. Schema 3 and later need multi-statement migrations, so P0a starts by adding a small migration runner: split each `NNN_*.sql` file into statements, run them inside one `BEGIN IMMEDIATE`, bump `user_version` per step, and keep the existing pre-upgrade backup.
- **Code placement.** `services.py` is already ~33 KB. Proposal: put each new feature in its own module (`reviews.py`, `transfer.py`, `changes.py`, `navigator.py`, `decisions.py`, `bundles.py`, `mcp_server.py`) instead of growing `services.py`. The broader split of existing code stays a separate decision (see open questions).
- **Storage port.** Services still send SQL through `Storage.one/all/execute`. New features should add semantic methods to the `Storage` protocol (e.g. `open_reviews()`, `record_change()`) so the port gets cleaner, not leakier.
- **Surfaces.** Every feature ships on the CLI (`cli.py`), the FastAPI app (`web.py`, loopback only, same-origin and custom-header checks for mutations), the React UI (`web/src/main.tsx`, types regenerated with `npm run api:generate` from `tools/export_openapi.py`), and, from F6 on, MCP.
- **Tests.** Offline fixtures only, run with `PYTHONPATH=src python3 -m unittest discover -s tests -t .`. Provider responses come from `tests/fixtures` through the fake transport in `tests/helpers.py`.

---

## P0a. Identity review resolution

**What users get.** When an import finds that an identifier already belongs to another entity, they can open the review, see both entities with evidence, and choose: merge them, keep them separate, or move the identifier. The decision is recorded and the vault reads consistently afterwards.

**Today.** `IngestService._resolve` opens `identifier_conflict` items with `{namespace, value, existing_entity, incoming_entity}`. `review_items` has only `state` (always `open`). `entities.merged_into_id` and `merge_events` exist in the schema but nothing writes them. `data-model.md` already specifies the intended merge semantics.

**Tech stack.** Standard library and SQLite only.

**Schema (migration 003).**
- `review_items`: add `decision TEXT` (`merge`, `keep_separate`, `reassign_identifier`, `dismiss`), `decided_by TEXT`, `decided_at TEXT`, `result_entity_id TEXT REFERENCES entities(id)`.
- `merge_events`: use as designed. `mapping_json` records moved identifiers, re-pointed claims, and deduplicated edges.
- Index `entities(merged_into_id)`.

**Surface.**
- CLI: `devos reviews list`, `devos reviews show ID`, `devos reviews resolve ID --merge-into ENTITY | --keep-separate | --reassign-to ENTITY | --dismiss [--reason TEXT]`. Keep bare `devos reviews` as an alias for `list`.
- API: `GET /api/reviews/{id}` (both entities with provenance), `POST /api/reviews/{id}/resolve`.
- Web: a Reviews view with side-by-side entities and the four actions.

**Implementation steps.**
1. Add the migration runner described above, plus migration 003.
2. Add `ReviewService` in `reviews.py` with `resolve(review_id, decision, target, actor, reason)`. All writes happen in one transaction.
3. **Merge**: set `merged_into_id` on the redirected entity; move its identifiers; re-point claims (`entity_id`) and edges (`subject_id` / `object_id`) to the survivor; drop edges that now collide on `UNIQUE(subject_id, relation_key, object_id, qualifier_hash)` after moving their claims to the surviving edge; record a `merge_events` row; delete the redirected FTS row and rebuild the survivor's view.
4. **Keep separate**: mark the review resolved. Because `candidate_key` is unique, the same conflict does not reopen. The identifier stays with its existing entity.
5. **Reassign identifier**: move the identifier row to the incoming entity, then rebuild both views.
6. Make reads follow redirects: `Storage.entity()` returns the survivor (with `redirected_from`) when given a merged ID. `_resolve` skips merged entities and follows the redirect.
7. Show the open-review count in the overview (already there) and link it to the new view.

**Tests.** Merge with overlapping edges; merge of entities with manual overrides (manual claim must still win in `rebuild_view`); redirect on `show`; re-ingesting the same provider item after merge does not create a third entity; keep-separate does not reopen; transaction rollback via the existing `before_commit` fault seam; CLI and API happy paths; same-origin enforcement on the new POST.

**Out of scope.** Merge undo (deferred in `data-model.md`), fuzzy or automatic merges.

**Open questions.** Should a merge be allowed across entity types (e.g. `package` into `repository`)? Recommendation: no, keep the type rule from `data-model.md`.

---

## P0b. JSON import (round-trip of export)

**What users get.** `devos import vault.json` restores an export into a new vault with the same IDs, claims, evidence, and search. This enables "try it on a copy", moving machines, and later, bundles.

**Today.** `export()` writes `format: devos-vault`, `format_version: 1`, all evidence tables, provenance attempts as `extractions`, and optional raw artifacts. Three details block a direct import:
- `attempts.job_target_id` is `NOT NULL`, but export omits jobs.
- `snapshots.cache_scope` is `NOT NULL`, but export strips it.
- `snapshots.artifact_hash` references `artifacts`, which is absent without `--include-raw`.

**Tech stack.** Standard library (`json`, `base64`, `hashlib`).

**Schema.** None required. Imported attempts hang off one synthetic job (`mode='replay'`, `config_json={"imported_from": ...}`) with one job target per original attempt. Imported snapshots get `cache_scope='imported'`. Without raw data, `artifact_hash` is kept in a side note and set to NULL, and `availability='pruned'`.

**Surface.**
- CLI: `devos import FILE [--vault NEW_PATH]`. Version 1 imports into an empty, newly created vault only.
- API: none in v1 (file system operation; the CLI is the right place).

**Implementation steps.**
1. `transfer.py` with `import_vault(path, document)`: validate `format`, `format_version`, `schema_version <= SCHEMA_VERSION`, and required tables.
2. Insert in foreign-key order: entity and relation types, entities, identifiers, sources, artifacts (verify SHA-256 and byte length), snapshots, synthetic job and attempts, edges, claims, observations, scope heads, reviews, merge events.
3. Rebuild every `entity_views` row and the FTS index with `rebuild_view`.
4. Run `PRAGMA foreign_key_check` and `integrity_check` before commit.
5. Later (with F2): merge into a non-empty vault, resolving identity through `_resolve` and opening reviews on conflict. This is why P0a comes first.

**Tests.** Round-trip: build a fixture vault, export, import, export again, and compare (ignoring `exported_at`, synthetic job IDs, and `cache_scope`). With and without raw. Tampered artifact hash rejected. Newer schema rejected. Import into a non-empty vault refused with a clear error. Offline `reextract` works on an import made with `--include-raw`.

**Open questions.** Should export start including `cache_scope` and attempt-to-job linkage (format version 2) to make import exact? Recommendation: yes, and keep accepting version 1.

---

## P1. Minimal evidence change inbox

**What users get.** Devos re-checks saved items on a schedule and shows what changed in a meaningful way, for example "the model card's `datasets` list changed" or "the README no longer links the paper", with old and new evidence side by side and the downstream items affected.

**Why it is in scope.** Decision records (F3) need this. This is the minimal version of suggestion #1: scheduled refresh, claim diffs, and an inbox. Notifications, digests, and semantic diffing stay out.

**Today.** Refresh re-ingests a target; `_persist` supersedes active claims for a scope and writes new ones. Because `claim_key` includes the value, a changed value produces a new claim and the old one becomes `superseded`. That is exactly the before/after pair a diff needs, but nothing records it. `SnapshotFetcher` already sends `If-None-Match` / `If-Modified-Since`, so unchanged items are cheap to re-check. `impact()` already finds downstream items.

**Tech stack.**
- Scheduler: **no new library.** The existing `JobRunner` thread (`jobs.py`) checks for due schedules on its 0.5 s loop and enqueues normal durable jobs. For people who don't keep `devos serve` running, `devos refresh --due` can be called from cron, launchd, or Windows Task Scheduler. APScheduler (3.11) was considered and rejected: it would add a dependency and a second job store next to the durable `jobs` table that already handles retries, leases, and pacing.
- Diffs: `difflib` for README and card text, key-level comparison for the `metadata` dict.

**Schema (migration 004).**
- `watches`: `entity_id PK`, `interval_seconds`, `next_due_at`, `last_job_id`, `enabled`. Default interval: weekly; papers monthly.
- `change_events`: `id`, `entity_id`, `edge_id`, `predicate`, `kind` (`added`, `removed`, `changed`), `old_claim_id`, `new_claim_id`, `source_id`, `attempt_id`, `detected_at`, `significance` (`major`, `minor`), `state` (`unread`, `seen`, `dismissed`).

**Meaningful diffs.** Not every change is news. Rules for v1:
- Ignore volatile metadata keys: `stargazers_count`, `forks_count`, `downloads`, `likes`, `lastModified`.
- `major`: name, description, license, `archived`, `base_model`, `datasets`, `pipeline_tag`, arXiv version, any added or removed edge, README or card change above a size threshold.
- `minor`: everything else that changed.
- Only `fresh`, `revalidated`, and `replay` scopes produce events (the same rule `_persist` uses to reconcile), so a cached read never fabricates a change.

**Surface.**
- CLI: `devos watch ID [--every 7d]`, `devos unwatch ID`, `devos refresh [--due | ID...]`, `devos changes [--unread] [--major]`, `devos changes show EVENT`.
- API: `GET /api/changes`, `GET /api/changes/{id}` (old/new claim with evidence, text diff, affected items), `POST /api/changes/{id}/state`, `PUT /api/entities/{id}/watch`.
- Web: an Inbox view with unread count in the header; a watch toggle on entity details.

**Implementation steps.**
1. Migration 004.
2. In `_persist`, when `reconcile` is true, read the active claims for the scope before the supersede update, and compare with the active set after writing. Emit `change_events` for each predicate or edge whose value differs. This keeps the diff inside the existing transaction.
3. `changes.py`: classification rules, `list`, `show` (loads both claims, computes `difflib` output on demand instead of storing it), and `affected(event)` which calls `impact()` on the entity.
4. Refresh: map an entity to its provider input from `sources` (`adapter_key`, `resource_key`) and enqueue with an explicit adapter. Add `due_watches()` to the storage port and a check in `JobRunner._run`.
5. CLI, API, and web surfaces.

**Tests.** Fixture v1 then v2 of a repository and a model card: correct events and significance. Star count change produces no event. Cached (offline) refresh produces no event. Failed optional scope produces no "removed" events (mirrors the manifest rule). Due watch enqueues exactly one job across two processes (lease). Affected items come from `impact()`.

**Open questions.** Default intervals; whether watching should be on by default for everything imported (recommendation: opt-in per item and per collection, to respect provider rate limits).

---

## F6. Evidence-aware agent access (MCP)

**What users get.** Claude Code, Cursor, or any MCP client can ask the vault questions and receive facts together with their source URL, snapshot date, exact locator, open conflicts, and what is missing. Agents reuse the vault without losing provenance.

**Tech stack.**
- **MCP Python SDK `mcp` 2.x** (2.3.0 at time of writing, Python 3.10+). Note the 2.x API: `FastMCP` was renamed `MCPServer` (`from mcp.server.mcpserver import MCPServer`); `mcp.server.fastmcp` now raises on import. Tools are declared with `@server.tool()`, resources with `@server.resource()`, and the server runs with `server.run("stdio")`.
- New optional extra: `mcp = ["mcp>=2.3,<3"]`. It brings pydantic, starlette, and uvicorn, which overlap with the `web` extra.
- Transport: **stdio only** in v1, launched by the client as `devos mcp`. No network listener.

**Response envelope.** Every tool returns the same shape:

```json
{
  "facts": [{"predicate": "license", "value": "mit", "claim_id": "…", "origin": "extracted",
             "source_url": "https://api.github.com/repos/…", "observed_at": "2026-12-01T…",
             "locator": {"json_pointer": "/license"}}],
  "conflicts": [{"review_id": "…", "reason": "identifier_conflict"}],
  "missing": ["repository.readme: not_found"],
  "as_of": "2026-12-11T…"
}
```

`missing` comes from job warnings and absent scope heads. `conflicts` comes from open reviews touching the entity (and, after P1, unread major changes).

**Tools (read-only v1).** `search`, `get_entity`, `get_evidence(claim_id)`, `neighbors`, `downstream_impact`, `list_changes` (P1), `list_reviews`. Later releases add `paper_trail` (F4), `get_decision` / `decisions_for` (F3), and `describe_bundle` (F2). Resources: `devos://entity/{id}` for clients that prefer resources.

**Schema.** None.

**Implementation steps.**
1. Add a read-only mode to `SQLiteStore` (open with `file:…?mode=ro` and skip migration) so an agent can never write or upgrade the vault.
2. `mcp_server.py`: build `MCPServer("devos")`, wrap `VaultService` methods, and convert results into the envelope. Bound output: truncate README and body text with an offset parameter; cap list sizes the same way the API does.
3. `devos mcp [--vault PATH]` CLI command, with a clear message when the extra isn't installed.
4. Docs: client config snippets for Claude Code and other MCP clients.

**Tests.** Use the SDK's in-process client to call every tool against a fixture vault; check envelope shape, limits, and that a write attempt fails in read-only mode. CI runs these only when the `mcp` extra is installed, in a separate job, so the core matrix stays dependency-free.

**Open questions.** Whether to allow `ingest` from MCP (recommendation: not in v1; network fetches stay an explicit human action). Write-back is listed under optional later items.

---

## F4. Paper-to-implementation navigator

**What users get.** Start from a paper and see a trail: implementations, models built from it, their descendants, and datasets. Each link is labelled with how strong the evidence is, and gaps are listed ("no implementation found", "model mentioned but not imported").

**Today.** The relation `implements` (repository → paper) exists in `core.RELATIONS`, but no adapter writes it. Adapters write `cites` (arXiv IDs, HF `arxiv:` tags) and `mentions` (GitHub and HF URLs in READMEs, cards, and abstracts). HF cards give `fine_tuned_from`, `derived_from`, and `uses_dataset`. Referenced items exist as stub entities with inferred name and URL until imported.

**Verification rule.** This is the key design decision, written down so labels are never guesswork. Labels are computed at query time, not stored as claims.

| Label | Rule |
|---|---|
| `confirmed` | A manual `implements` link exists, **or** the link is mutual: the paper's own abstract or comment links the repository **and** the repository's README links the paper. |
| `author_linked` | The paper's abstract or comment links the repository, but the repository does not link back. Authors usually do this for their own code. |
| `mentioned` | Only the repository or model points at the paper (`cites` or `mentions`). This covers both real implementations and articles that just reference the paper. |

The UI offers "Mark as implementation", which writes a manual `implements` link (`VaultService.link`) and upgrades the label to `confirmed`. Limitation: the arXiv adapter reads only the Atom abstract and comment, so `author_linked` is rare until full-text or HTML parsing exists (out of scope).

**Tech stack.** Standard library. Generalize the bounded traversal in `VaultService.impact` into a helper that takes relation sets and direction, and reuse its depth, item, and cycle limits.

**Schema.** None. Optional index `edges(subject_id, relation_key)` if trails are slow.

**Surface.**
- CLI: `devos trail ID [--depth 3]`.
- API: `GET /api/entities/{id}/trail`.
- Web: a "From paper to code" panel on paper details, grouped by Implementations, Models, Datasets, Missing.
- MCP: `paper_trail` tool.

**Implementation steps.**
1. Extract the traversal helper from `impact()` without changing its results (covered by existing tests).
2. `navigator.py`: hop 1 collects repos and models with `implements`, `cites`, or `mentions` to the paper, plus repos the paper mentions. Hop 2+ follows model lineage in reverse and `uses_dataset` forward.
3. Label each edge using the rule above, from edge claims and their scopes.
4. Missing list: no implementation of any label; stub entities with no provider source claims (offer "Import"); models without datasets.
5. Surfaces.

**Tests.** Fixtures for each label (manual, mutual, author-only, mention-only); stub detection; depth and item limits; manual link upgrades the label.

**Open questions.** Should `mentioned` links from HF model cards count higher than README mentions? Recommendation: keep one rule until real data shows a need.

---

## F3. Decision records with live evidence

**What users get.** Record "Why we chose model A over B", attach the facts that support it and the rejected alternatives, and get flagged when any of that evidence changes. Reasoning stops disappearing into chats.

**Depends on.** P1 for change events, P0a so a decision never points at a duplicate entity.

**Tech stack.** Standard library.

**Schema (migration 005).**
- New entity type `decision` (add to `core.ENTITY_TYPES` and `entity_types`). Title, context, and outcome are manual claims (`name`, `description`, `body`), so edits keep history the same way notes do.
- New relations `decided_for` and `decided_against` (decision → any entity).
- `decision_evidence`: `decision_id`, `claim_id`, `role` (`supports`, `against`), `note`, `added_at`. Pinning by `claim_id` is deliberate: when a value changes, the old claim is superseded but kept, so the decision still shows what it was based on.
- `decision_state`: `decision_id PK`, `status` (`active`, `needs_review`, `retired`), `flagged_by_change_id`, `reviewed_at`.

**Flag rule.** When P1 records a change event whose `old_claim_id` is in a decision's evidence, or which affects an entity the decision chose or rejected, the decision moves to `needs_review` and the event links to it. Re-affirming pins the new claim and returns the decision to `active`.

**Surface.**
- CLI: `devos decide "Title" --for ID --against ID --evidence CLAIM_ID ...`, `devos decisions [--needs-review]`, `devos decisions show ID`, `devos decisions reaffirm ID`.
- API: CRUD under `/api/decisions`, and an evidence picker endpoint that lists claims for an entity.
- Web: a decision page with the evidence list (each item showing value, source, date) and a "pick evidence" flow from entity provenance; flagged decisions surface in the Inbox.
- MCP: `get_decision`, `decisions_for(entity_id)`.

**Implementation steps.** Migration 005; `decisions.py` service; hook into the P1 change writer to evaluate flags in the same transaction; surfaces; export and import include the new tables.

**Tests.** Flag on evidence change, on chosen-entity change, not on ignored metadata; re-affirm; export/import round-trip with decisions; decision on a merged entity follows the redirect.

**Open questions.** Should decisions support free-text evidence (e.g. a benchmark the user ran locally)? Recommendation: yes, as a manual claim on the decision itself, so it is still evidence with an actor and date.

---

## F2. Research reproducibility bundles

**What users get.** Select a paper, a repository at a commit, a model at a revision, a dataset at a revision, notes, and decisions, and export them as one bundle another person can import. Missing versions are highlighted before export.

**Depends on.** P0b (import), P0a (identity conflicts on import become reviews), F3 (decisions included).

**Pinned revisions.** This is the largest change, and it touches identity and review, as noted in the review.
- **Decision**: a revision is a *property of an observation*, not a new entity. A repository stays one entity; "at commit abc123" is recorded as a `revision` claim and as a qualifier on bundle membership. This keeps the identity model unchanged and avoids an entity per commit.
- What is available today: Hugging Face metadata already stores `sha` and `lastModified` (models and datasets). arXiv metadata stores the versioned ID (`version`, e.g. `2401.00001v2`). GitHub stores only `default_branch`, with no commit SHA.
- New: the GitHub adapter fetches `GET /repos/{owner}/{repo}/commits/{default_branch}` (host already allowed) under a new scope `repository.head`, producing a `revision` fact. Users can also pin explicitly with `owner/repo@<sha>` or `hf:owner/name@<revision>`, which validates the revision exists and records it.

**Tech stack.** Standard library (`json`, `zipfile`, `hashlib`). No new dependency.

**Schema (migration 006).**
- `revision` added to `core.PREDICATES`.
- Use the existing `collection` entity type and `part_of` relation for bundle membership, with qualifiers `{"revision": "...", "role": "paper|code|model|dataset|note"}`.
- `bundle_exports`: `id`, `collection_id`, `created_at`, `manifest_sha256`, for traceability.

**Bundle format.** `devos-bundle`, `format_version: 1`, a `.zip` with:
- `manifest.json`: items with identifiers, pinned revision, `observed_at`, and role; `missing` (items without a pinned revision, stubs not imported); SHA-256 of every file.
- `vault.json`: the P0b export format, restricted to the bundle's entities, their claims and observations, notes, and decisions.
- Optional `artifacts/` with raw snapshots when `--include-raw` is set.

**Surface.**
- CLI: `devos bundle create COLLECTION_ID -o out.zip [--include-raw]`, `devos bundle check COLLECTION_ID` (lists missing revisions), `devos bundle import out.zip`.
- API and web: a "Bundle" tab on collections with the missing-versions checklist and an export button. Import stays CLI-only in v1.
- MCP: `describe_bundle(collection_id)`.

**Implementation steps.**
1. GitHub `repository.head` scope and `@revision` input parsing for GitHub and HF.
2. Migration 006 and `revision` predicate.
3. `bundles.py`: membership, check, export using P0b's exporter with an entity filter.
4. Import into a non-empty vault: resolve identity through `_resolve`; conflicts open reviews (P0a) instead of failing.
5. Surfaces.

**Tests.** Revision captured for each provider fixture; missing-revision report; export, import into an empty vault, and import into a vault with an overlapping entity (opens a review, no duplicate); checksum tampering rejected; round-trip equality of the bundle subset.

**Open questions.** Whether bundles should also capture the requirement versions from `depends_on` qualifiers (already stored) as an environment summary. Recommendation: yes, read-only in the manifest.

---

## Skipped features

- **#5 Conflicting evidence review.** Skipped for now, as decided: reliable detection would need parsing free-text descriptions in READMEs and model cards. Two parts still arrive indirectly: identity conflicts are handled by P0a, and changes in structured fields (license, base model, datasets) appear in the P1 inbox. A structured-field-only version could be revisited after F3.
- **#7 Comparable benchmark records.** Needs a new evaluation schema (dataset version, split, metric, conditions) and curated or carefully extracted results. Hugging Face `model-index` card data is a possible future source, but the extraction and comparability rules are a project of their own.

## Optional later items

These fit the "research companion" direction and can slot in after the main sequence.

| Item | What users get | Stack and approach | Depends on |
|---|---|---|---|
| Reading queue and status | Mark papers and repos as to-read, reading, done, with priority; a daily queue view. | Manual claims with a new `status` predicate (history for free), a queue query, CLI `devos queue`, web view, MCP tool. | None |
| Import from where you are | Bring in a BibTeX file, a Zotero library, GitHub stars, or a `requirements.txt`. | `bibtexparser` 2.x (optional extra) for BibTeX, mapping arXiv IDs and DOIs to inputs; Zotero via its local SQLite file or `pyzotero` (needs network access to api.zotero.org); GitHub stars via `GET /users/{user}/starred`; requirements via the existing `adapters/dependencies.requirements` parser. All enqueue normal jobs. | P0a helps with duplicates |
| Citation snippets with evidence | Copy a fact with its source, date, and locator into a doc or PR. | `devos cite CLAIM_ID [--format md]`, a copy button on each evidence row, an MCP tool. | None |
| Agent write-back via MCP | Agents propose facts or links; nothing lands without review. | MCP `propose_claim` / `propose_link` create `review_items` with reason `proposed_claim`; accepting writes a manual claim with actor `agent:<client>`. | P0a, F6 |

## Decisions on the review questions

Abhinav approved the recommended answer for each question on 2026-12-12.

1. **Order.** The draft gave no recommendation here. See the product review at the top, which proposes a revised order.
2. **Code layout.** Add a new module per feature now; split `services.py` as separate work.
3. **Watches.** Opt in per item and per collection.
4. **MCP writes.** v1 is read-only.
5. **Navigator rule.** Use the three labels (confirmed, author_linked, mentioned) as defined in F4.
6. **Revisions.** A revision is a claim and a membership qualifier, not a new entity.
7. **Export format 2.** Add `cache_scope` and attempt-to-job links; keep reading format 1.
