# Architecture baseline

Status: accepted baseline, 2026-10-26; updated 2026-12-11 to describe the code as built in 0.3.0. The decisions below still hold. Where the implementation took a simpler shape than the original plan (module layout, pipeline stages, storage port), the sections below describe what exists and [Divergences from the original plan](#divergences-from-the-original-plan) records the difference.

## Product boundary

The graph, extraction pipeline, and provenance are the product. A single Python package (`devos`) owns business behavior. The CLI and the optional loopback-only FastAPI app (`devos serve`, `web` extra) both call the same services in process; the React/Vite client is prebuilt into `src/devos/web_dist` and shipped in the wheel. Existing vault data remains usable offline. External integrations and optional enrichment add information without becoming prerequisites for opening, searching, editing, or exporting a vault.

```mermaid
flowchart TB
    CLI[cli.py] --> Services
    Web[web_dist SPA] --> API[web.py: FastAPI, loopback only]
    API --> Services
    API --> Jobs[jobs.py: JobRunner background thread]
    Jobs --> Services
    Services[services.py: VaultService, IngestService] --> Core[core.py: records, entity/relation rules, validate_batch]
    Services --> Reviews[reviews.py: ReviewService, merge and keep separate]
    Reviews --> Storage
    Services --> Registry[adapters/__init__.py: Registry]
    Registry --> Adapters[adapters/*: match / discover / extract]
    Adapters --> Fetcher[ports.Fetcher]
    Services --> Fetcher
    Fetcher --> Runtime[runtime.py: SnapshotFetcher + HTTPTransport]
    Runtime --> Storage
    Services --> Storage[ports.Storage]
    Storage --> SQLite[storage/sqlite.py: graph, claims, snapshots, jobs, FTS5]
```
The arrows describe calls. `core.py` imports only the standard library, and `ports.py` imports only `core`; neither imports adapters, SQLite, CLI, or HTTP frameworks. Adapters import `core`, `ports`, and their sibling helper modules, never storage. There is no separate composition root: `IngestService` builds the `HTTPTransport` and `SnapshotFetcher` for each target, and the CLI, `web.py`, and `jobs.py` each open a `SQLiteStore` and construct services directly.

## Decisions

| Area | Initial decision | Reason and consequence |
| --- | --- | --- |
| Deployment | Modular monolith; foreground CLI execution first | Stage independence is a code boundary. Distributed execution can follow a measured need. |
| Storage | SQLite with relational entities/edges, claims, raw snapshots, jobs, and FTS5 | Matches the local-first install and permits atomic graph updates. Verify FTS5 at startup. |
| Raw content | Content-addressed BLOBs inside SQLite initially | Enables offline re-extraction without MongoDB or cross-store consistency. Apply configurable size limits. |
| Identity | Authoritative identifiers and explicit aliases; ambiguous candidates go to review | A repository, package, paper, and model remain separate entities even when they share a project. |
| Resilience | Bounded retries, durable job state, snapshots, per-provider/account throttling | No broker or Redis is required for the initial local workload. |
| Integration | Built-in adapter registry and installed entry-point plugins | Discovery inspects metadata; loading and validation happen only for selected/enabled adapters. |
| Analytics | Derived, rebuildable results on explicit graph projections | Analytics cannot silently rewrite source claims or merge entities. |
| Clients | CLI first; shared services support a later API and SPA | Client code handles presentation and transport validation. Domain decisions remain in services/core. |

SQLite documents local application storage as an intended use. This supports the choice; it does not establish capacity for our workload. Benchmark concurrent writes and representative traversals before changing storage. [SQLite guidance](https://www.sqlite.org/whentouse.html)

## Ingestion and transaction boundaries

1. Create a durable job recording normalized input, configuration fingerprint, and requested mode.
2. Discover a bounded list of targets and fetch snapshots outside graph-write transactions.
3. Persist each received snapshot and its safe response metadata in a short transaction.
4. Parse and normalize deterministically from snapshot bytes. Resolve identities and propose links.
5. In a short transaction for one target, recheck unique identities, upsert entities/edges/claims, reconcile only completely covered extraction scopes, update the search projection, record the result and mark that target committed.
6. Mark the parent job complete, partial, or failed based on its targets. A target failure leaves other committed targets intact.

Use at-least-once attempts with idempotent persistence. Do not promise exactly-once execution. Network calls never hold the SQLite write lock. A crash before graph commit rolls back that target; a crash after commit finds the durable committed-target marker on retry.

The logical stages have explicit input/output records. Initial retries restart deterministic processing from a saved snapshot rather than checkpointing every stage. Re-fetch and re-extract are separate modes: re-fetch obtains new source content; re-extract uses retained content with a selected extractor version.

## Jobs, concurrency, and events

The first runner operates in the invoking CLI process. It records attempts and a lease in SQLite so an interrupted run can be explicitly resumed. Expired leases are reclaimable with a new ownership token; a stale worker cannot commit using an old token. Reclaiming starts a new attempt. Cancellation is cooperative between stages and before commit.

Bound HTTP concurrency separately from parsing concurrency. Persist rate-limit cooldowns by provider, credential reference, and quota resource, coordinating all Devos processes using the same vault. Different vaults and third-party clients cannot be coordinated this way; provider headers remain authoritative. Store no credential values. Honor retry deadlines instead of sleeping while holding a database transaction.

Progress events are job records, not a broker dependency. A later background worker can claim the same jobs. SSE can read ordered durable events. If execution is eventually distributed, add an outbox and consumer deduplication at that point.

## Storage operations

Enable foreign keys on every connection, use short write transactions and bounded busy handling, and evaluate WAL with the initial supported local-filesystem setup. Keep vaults off network shares in the supported baseline. Use the SQLite backup API or a quiesced backup procedure rather than copying a live database file without its transaction state.

Use ordered, versioned SQL migrations. Set an application/schema version; reject unknown newer schemas and back up before upgrading. Repository ports expose operations such as unit-of-work commit, identity lookup, search, and bounded traversal. Another backend would require a new implementation, migrations, and query-equivalence tests; it is not a configuration-only swap.

## Module layout (as built)

The package is flat. Each planned boundary is a module, not a subpackage.

```text
src/devos/
  __init__.py        package version
  __main__.py        `python -m devos` entry
  core.py            ENTITY_TYPES, RELATIONS, PREDICATES; Descriptor, Target, Scope, Fact,
                     Reference, Batch records; validate_batch; DevosError; URL/slug helpers
  ports.py           Protocols: Transport, Fetcher, Adapter, Storage; Response and Document records
  services.py        VaultService (read, browse, search, graph, impact, manual edits, export, jobs)
                     IngestService (enqueue, resume, resolve, persist) and _RecordingFetcher
  runtime.py         HTTPTransport (bounded, host-restricted, safe redirects) and SnapshotFetcher
                     (snapshot cache, credential scoping, provider pacing, rate limits, circuit)
  jobs.py            JobRunner: one background thread that resumes due durable jobs
  traversal.py       bounded breadth-first walk shared by impact and the navigator
  navigator.py       paper trail (labels computed at read time, missing links) and Hugging Face discovery
  web.py             FastAPI app factory, request/response models, loopback and origin checks
  cli.py             argparse commands and output formatting
  adapters/
    __init__.py      Registry: built-ins plus `devos.adapters` entry points
    github.py        repository metadata, README, root manifests
    arxiv.py         Atom entry metadata and abstract
    huggingface.py   model/dataset metadata and card
    references.py    shared arXiv / Hugging Face / URL reference extraction
    dependencies.py  requirements.txt and package.json parsing
  storage/
    __init__.py      exports SQLiteStore
    sqlite.py        connection setup, migrations, snapshots, job/lease state, entity views
    migrations/      001_initial.sql, 002_provider_leases.sql
  web_dist/          built SPA assets (source in /web)
tests/               flat unittest modules; fixtures/ holds sanitized provider payloads
```

Tests are not split into unit and integration directories. Provider tests replay fixtures through the real SQLite store, so most of them are integration tests in practice.

## Divergences from the original plan

| Planned | Built | Consequence |
| --- | --- | --- |
| `core/`, `ports/`, `services/`, `pipeline/`, `runtime/`, `cli/` subpackages | Single modules of the same names; no `pipeline` module | Import boundaries are kept by convention, not enforced by package structure. `services.py` is the largest module (about 500 lines) and mixes query, manual editing, and ingestion. |
| Discover / Fetch / Parse / Normalize / Resolve / Link / Persist as separate stages with records | Adapters expose `match`, `discover`, and `extract`; `extract` fetches through an injected `Fetcher` and does its own parse and normalize, returning a `Batch`. Resolve, link, and persist happen together in `IngestService._persist` | There are no intermediate stage records. Replay works because every fetch is recorded as a snapshot before parsing, not because stages are checkpointed. See [adapter-contract.md](adapter-contract.md). |
| Repository ports with semantic operations (unit of work, identity lookup, search, traversal) | `Storage` protocol exposes `one`, `all`, and `execute` with SQL strings alongside a few semantic methods | Services contain SQL (over 50 call sites in `services.py`), and `jobs.py` queries tables directly. Another backend would need the services rewritten, not just a new port implementation. |
| Separate composition root wiring implementations to ports | Construction happens at each entry point and inside `IngestService.resume` | Tests inject a fake `Transport` through the service constructor. There is no shared config object. |
| Entry-point plugins discovered alongside built-ins and auto-matched | Entry-point plugins load only when selected with `--adapter`; only built-ins auto-match. Installed plugins cannot shadow the `github`, `arxiv`, or `huggingface` keys, and duplicate keys become unavailable | Inspecting an input never imports third-party code. |
| CLI first, HTTP API and SPA later | Both exist; browser imports enqueue jobs for the background `JobRunner`, CLI imports run in the foreground | The durable-job design is exercised by both paths. |
| `tests/unit` and `tests/integration` | Flat `tests/` | No functional consequence. |

## Content and plugin boundaries

Store tokens only through environment variables or an OS credential provider. Redact authorization headers, credential-bearing URLs, logs, and fixtures before persistence. Untrusted README/HTML is data; never execute it. Future rendering sanitizes it. Fetching has response-size, redirect, scheme, host, and timeout limits. Fetching a repository never installs its dependencies or runs hooks.

Installed Python plugins execute with the user's privileges. Entry points provide discovery, not isolation. Treat plugins as trusted installed code; isolate untrusted implementations in separate processes only when that becomes a supported product feature.

## Conditions for revisiting the baseline

- Add a background executor when foreground ingestion no longer meets the workflow; reuse durable job contracts.
- Consider multiple machines and a broker only when measured backlog/availability needs justify independent deployment and operational ownership exists.
- Reconsider SQLite when measured writer contention or required graph-query latency remains unacceptable after indexing, bounded queries, and projection tuning.
- Move large raw artifacts behind the snapshot port if vault size or backup cost becomes a problem; define atomic references, backup, export, retention, and garbage collection together.
- Add graph analytics after reliable source relations and a representative dataset exist. Require relevance or precision evaluation before letting scores affect default behavior.

## Later product stages

Delivered: web search/detail/graph views, Hugging Face and arXiv cross-linking (0.2.0), and direct dependency extraction with bounded downstream traversal (0.3.0). Remaining: GitLab and scheduled refresh; nested manifests and lockfiles; JSON import with round-trip validation; reassigning single identifiers and merge undo (merge and keep-separate review resolution shipped after 0.3.0); semantic storage operations in place of SQL in services; optional semantic search and graph analytics. Each stage gets its own acceptance criteria. See [implementation-status.md](implementation-status.md) for current boundaries.
