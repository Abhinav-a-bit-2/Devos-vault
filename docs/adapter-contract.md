# Adapter and pipeline contract

Status: contract version 1 as implemented in 0.3.0 (updated 2026-12-11). The Python definitions are `Adapter`, `Fetcher`, and `Document` in `src/devos/ports.py` and `Descriptor`, `Target`, `Batch`, `Scope`, `Fact`, and `Reference` in `src/devos/core.py`. The original proposal split adapter work into separate fetch, parse, and normalize operations; the built port collapses them into `extract`. [Differences from the version 1 proposal](#differences-from-the-version-1-proposal) lists what changed.

## Ownership

Adapters own provider-specific input recognition, target discovery, the order of fetches, parsing, and mapping to a canonical `Batch`. `IngestService` owns adapter selection, identity resolution, relation creation, persistence, retries, and job state. `SnapshotFetcher` and `HTTPTransport` in `runtime.py` own request execution, snapshot retention, credentials, caching, and rate-limit policy. Adapters have no database handle and cannot write canonical entities directly.

Adapters fetch only through the injected `Fetcher`. Parsing and normalization operate on the returned `Document` bytes. They must not open their own network connections, read credentials, use wall-clock time for semantic results, or assign entity IDs.

## The port

```python
class Adapter(Protocol):
    descriptor: Descriptor
    def match(self, value: str) -> int: ...
    def discover(self, value: str) -> Target: ...
    def extract(self, target: Target, fetcher: Fetcher) -> Batch: ...

class Fetcher(Protocol):
    def fetch(self, resource_key: str, url: str) -> Document: ...
```

| Record/operation | Behavior as built |
| --- | --- |
| `Descriptor` | `key`, `version`, `contract_major` (must be 1), `input_kinds`, `output_types`, `fetch_strategies`, `credential_env`, `quota_resources`, `allowed_hosts`, `min_interval` (seconds between requests to the provider). The registry rejects a loaded adapter whose key or contract major does not match. |
| `match(value) -> int` | Pure and fast. Returns 0 for no match, otherwise a score (GitHub returns 100; arXiv and Hugging Face return 120, so an arXiv ID or a prefixed Hugging Face input wins over a GitHub-shaped slug). No network and no side effects. |
| `discover(value) -> Target` | Pure. Normalizes the input to one `Target(resource_key, url)`. Raises `DevosError("unsupported_input")` or `invalid_input` for input it cannot handle. One input produces exactly one target. |
| `extract(target, fetcher) -> Batch` | Calls `fetcher.fetch(resource_key, url)` once per resource it needs (for GitHub: metadata, README, `requirements.txt`, `package.json`), parses each `Document`, and returns one `Batch`. A failed optional resource becomes a warning and an absent or incomplete scope, not an exception. A failed required resource raises `DevosError`. |
| `Document` | `snapshot_id`, `body` bytes, `freshness` (`fresh`, `revalidated`, `cached`, `replay`), HTTP `status`. Each fetched document is already persisted as a snapshot before the adapter sees it. |
| `Batch` | `entity_type`, `identifiers` as `(namespace, value, authoritative|alias)` tuples, `facts`, `scopes`, `warnings`, `references`. Describes one primary entity. |
| `Scope` | `name` (such as `repository.metadata`, `repository.readme`, `repository.requirements`, `repository.package_json`), `snapshot_id`, `complete`, `freshness`. Facts and references name the scope they came from. |
| `Fact` | `predicate` from `core.PREDICATES`, `value`, `scope`, `locator`. |
| `Reference` | Another entity the source points to: `entity_type`, `identifiers`, `name`, `url`, `relation` from `core.RELATIONS`, `scope`, `locator`, `qualifiers` (for example ecosystem, dependency scope, version specifier). |

Adapters may define their own `parse` and `normalize` helpers (all three built-ins do), but those are internal and not part of the port.

### What the service does with a batch

`IngestService.resume` drives each job target:

1. Select the adapter (`Registry.select`) and claim the target lease.
2. Call `discover`, then build a `SnapshotFetcher` for that adapter and wrap it in `_RecordingFetcher`, which records each fetched snapshot against the attempt before parsing so an interrupted attempt can resume offline.
3. Call `extract`, then `core.validate_batch` (known entity type, at least one identifier, unique scopes, known predicates, facts that name a declared scope).
4. `_persist` runs in one transaction: recheck the lease, resolve identities (`_resolve`), write claims per scope, resolve each reference to an entity and create an evidenced edge, supersede prior claims only for complete scopes from fresh, revalidated, or replayed snapshots, advance scope heads, rebuild entity views, and mark the target committed.

Identity resolution never merges entities whose authoritative identifiers disagree. A conflicting identifier is recorded as a review item and the target still commits.

Evidence for every claim records source, snapshot, attempt, producer key and version, configuration digest, scope, locator, and origin (`manual`, `extracted`, or `inferred`). Reference entities receive `inferred` name and URL claims until their own source is imported.

## Discovery and loading

`Registry` reads entry-point metadata in the `devos.adapters` group without importing it. Built-in adapters (`github`, `arxiv`, `huggingface`) are imported directly and cannot be shadowed: an entry point with a built-in key is ignored. Two entry points with the same key make that key unavailable. Any load, initialization, or contract-version failure becomes `plugin_unavailable` without leaking the exception.

Only built-ins take part in automatic matching. A third-party adapter runs only when selected explicitly (`--adapter KEY` on the CLI, `adapter` in the API), so inspecting an input never imports installed plugin code. Among built-ins the highest score wins; on a tie the first in the order arXiv, Hugging Face, GitHub wins. No built-in inputs currently tie.

No plugin may silently install additional code or execute downloaded repository content. Installed plugins are trusted Python code; initialization guards do not protect against arbitrary process termination or malicious plugins.

## Failures and fallbacks

Failures are `DevosError(code, message, retry_at=None)`. Codes raised on the ingestion path are `unsupported_input`, `invalid_input`, `auth_required`, `access_denied`, `not_found`, `rate_limited`, `transient_network`, `invalid_payload`, `unsupported_schema`, `replay_unavailable`, `identity_conflict`, `plugin_unavailable`, `canceled`, `lease_lost`, and `internal_error` (any non-`DevosError` exception, with its text discarded). A failure is retryable only when it carries `retry_at` (rate limits and transient network errors) and the target has made fewer than 3 attempts; it then moves to `retry_wait` with that time as `next_attempt_at`. Transient failures back off exponentially with jitter, capped at 60 seconds.

Strategies are declared per adapter in `Descriptor.fetch_strategies`; all built-ins use the official API, then retained snapshots in the same credential scope. Manual entry is a separate user action (`devos add`, `edit`, `link`). Scraping and clone-based fetches are future capabilities with their own budgets and extraction scopes. Manual entry is a user action; it is never fabricated as a successful automatic fetch.

An authentication failure does not silently downgrade a private request to unauthenticated public retrieval. A rate limit does not trigger a fresh identity or endpoint to evade the provider's limit. Respect `Retry-After` and provider reset information; distinguish quota/auth/access responses rather than treating every 403 as the same failure. GitHub documents both primary and secondary limits, so a token bucket alone is insufficient. [GitHub rate-limit guidance](https://docs.github.com/en/rest/using-the-rest-api/rate-limits-for-the-rest-api)

A circuit breaker in `SnapshotFetcher` tracks transient failures per provider and credential scope in the `provider_state` table. Three consecutive transient failures open it for 60 seconds; the next successful request resets it. Other failures do not count. During a cooldown, open circuit, or transient failure the fetcher returns a retained snapshot labeled `cached` when one exists. A `cached` scope is never used to supersede earlier claims.

## Replay and retry invariants

- Fetch time and source observation time remain separate from processing time.
- Re-extracting a retained snapshot works offline and records the selected producer version/configuration.
- Re-ingesting the same target does not duplicate identities, edges, or current claims. A new job/attempt/observation may still be recorded.
- Whole-entity atomicity is per fetch target; a batch can end partial.
- Retrying after a committed target returns the recorded result. Retrying before commit resumes from the retained snapshot when available.
- Canceled or expired workers cannot commit after losing lease ownership.
- A failure to persist cannot emit a successful target-completed event.
- Historical replay cannot promote an older source snapshot over a newer one; scope-head generation checks also protect against concurrent jobs for the same source.

Target states are `pending -> running -> committed|failed|canceled`; retryable failures move through `retry_wait -> running` when due, with a new attempt. An expired running attempt becomes interrupted before explicit resume creates its replacement. Parent jobs use `pending`, `running`, `retry_wait`, `complete`, `partial`, `failed`, and `canceled`; terminal summary records counts for each target outcome. Persist transitions with ownership checks and append the corresponding event in the same transaction.

## Required contract verification

Use recorded, sanitized fixtures; default tests make no live API calls. Verify input matching, deterministic parsing, coverage, candidate validation, auth and quota handling, malformed payloads, timeout/cancellation, replay, cache labeling, and plugin initialization failure. Each built-in adapter has its own fixture tests; a shared contract suite for third-party adapters does not exist yet. Integration tests verify deduplication and transaction/lease behavior through the real SQLite implementation.

## Differences from the version 1 proposal

| Proposed | Built |
| --- | --- |
| `discover(input, context)` yields a bounded list of `FetchTarget` records, each with strategy, credential reference, cache scope, quota resource, and limits | `discover(value)` returns one `Target(resource_key, url)`. Additional resources are fetched inside `extract`. Credential, cache scope, quota, and size limits live in `SnapshotFetcher`, `HTTPTransport`, and the `Descriptor`. |
| `fetch(target, context)` is an adapter operation returning a `FetchResult` | Fetching is a service-provided `Fetcher` passed into `extract`. Adapters choose what to fetch, not how. |
| `parse` and `normalize` are separate contract operations producing `ParsedDocument` and `CandidateBatch` with local entity keys | Both happen inside `extract`, which returns a `Batch` for one primary entity. References carry identifiers instead of batch-local keys. |
| `resolve`, `link`, `persist` as separate shared stages | One method, `IngestService._persist`, in a single transaction. |
| Tied automatic matches raise an ambiguity error | First built-in in the registry order wins. Third-party adapters never auto-match. |
| Confidence on proposals | Not implemented; claims have no confidence field. |
| Shared contract test suite run against every adapter | Each built-in has fixture-driven tests in `tests/test_ingest.py` and `tests/test_providers.py`; there is no reusable suite for third-party adapters. |

A version 2 contract, if needed, would most likely reintroduce multiple targets per input (for example, every manifest in a repository) and a reusable contract test suite for plugins.
