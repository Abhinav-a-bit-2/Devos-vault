# Implementation status

Version 0.3 adds direct dependency extraction and downstream traversal to the local web app and public GitHub, arXiv, and Hugging Face ingestion. The source remains a local package, not a published service. Last checked against the code on 2026-12-11.

## Available now

- Schema 2 adds a provider request lease for pacing across processes. Opening a schema 1 vault creates a consistent backup before an atomic migration. The original schema migration remains unchanged.
- GitHub repository metadata and README, arXiv Atom metadata and abstracts, and Hugging Face public model/dataset metadata and cards are retained as snapshots. Fetches are bounded, HTTPS provider hosts are restricted, redirects checked, and tokens isolated by provider.
- Explicit provider references become typed, evidenced edges. arXiv IDs and Hugging Face slugs can point to referenced items, which gain their own source claims when imported. Manual overrides and manual links survive source refresh.
- GitHub root `requirements.txt` and `package.json` declarations create direct package dependencies with source locators, ecosystem, scope, and version specifier. Complete successful manifest refreshes supersede removed links; a failed optional manifest retains its prior scope.
- A bounded reverse traversal follows active `depends_on`, `fine_tuned_from`, and `derived_from` edges, with cycle protection, depth and item limits, and a downstream panel in entity details. The same result is available by CLI and API.
- Library search, entity details, evidence, graph neighborhoods, manual notes and links, imports, and job activity are available in a loopback-only web app. The app is built into the Python wheel and uses the same vault services as the CLI.
- Browser imports enqueue durable jobs. A local worker resumes pending and due retries, with ownership checks and cancel support. CLI imports still run in the foreground. Offline replay, provenance, reviews, export, and backup continue to work.
- Identity reviews can be resolved from the CLI, API, and a Reviews page. Merging two entities of the same type moves identifiers, claims, and links to the surviving entity, folds duplicate links, records a merge event, and redirects the old ID. Merging two entities with different provider IDs is refused. Keeping them separate records the decision so the same conflict does not reopen. Schema 3 adds the decision fields; schema 1 and 2 vaults upgrade with a backup.
- Read-only agent access over MCP (`devos mcp`, optional `mcp` extra, stdio only). Nine tools (`search`, `get_entity`, `get_evidence`, `neighbors`, `downstream_impact`, `list_reviews`, `reading_queue`, `list_changes`, `paper_trail`) and a `devos://entity/{id}` resource return facts with source URL, snapshot dates, locator, open reviews, and known gaps. The vault is opened with SQLite `mode=ro` for each call. See [mcp.md](mcp.md).
- A reading queue (`devos queue`, Reading queue page, MCP `reading_queue`) stores to-read, reading, and done statuses with priority as manual `status` claims, so each change is kept as history. GitHub stars and BibTeX libraries can be imported (`devos import`, "Import a library" in the web app); both enqueue normal ingest jobs and can queue what they import. BibTeX needs the optional `bibtex` extra. See [onboarding.md](onboarding.md).
- A paper-to-implementation navigator (`devos trail`, the "From paper to code" panel, MCP `paper_trail`) lists a paper's implementations, models, fine-tunes, and datasets, labels each link confirmed, author linked, or mentioned at read time, and lists gaps. `devos discover` finds Hugging Face models and datasets tagged with the paper's arXiv ID for import. See [navigator.md](navigator.md).
- Fixture tests cover provider parsing, reference identity, refresh behavior, credential isolation, migration, API security, background completion, and the built web surface. No live network is used by the default suite.

## Code shape

- The package is flat: `core.py`, `ports.py`, `services.py`, `runtime.py`, `jobs.py`, `web.py`, `cli.py`, plus `adapters/` and `storage/` subpackages. [architecture.md](architecture.md#module-layout-as-built) maps each module and lists where it differs from the original package plan.
- Adapters implement `match`, `discover`, and `extract(target, fetcher) -> Batch`. Fetching goes through a service-provided `Fetcher`; parse and normalize are adapter-internal. Resolve, link, and persist run together in `IngestService`. [adapter-contract.md](adapter-contract.md) is the reference.
- `services.py` holds both `VaultService` and `IngestService` and is the largest module. A split into smaller modules is proposed but not done.

## Boundaries and next work

- Text links are conservative: known GitHub and Hugging Face URLs become `mentions`, arXiv IDs become `cites`. Hugging Face `base_model` yields `fine_tuned_from` only when its relation is explicitly `finetune`; otherwise it yields `derived_from`. No fuzzy identity merging or inferred dependency graph is performed.
- Only public repositories, papers, models, and datasets are imported. PDFs, model weights, and dataset files are not downloaded. The arXiv adapter reads an Atom entry, not the full paper bibliography. An arbitrary web URL is not crawled.
- Graph exploration and downstream impact are bounded and local to SQLite; PageRank, community detection, and vulnerability propagation semantics are not implemented. A queued single-process worker is sufficient for this deployment; Kafka, MongoDB, Neo4j, and Redis remain optional future choices at demonstrated scale.
- Dependency extraction covers only direct root requirements and npm manifest fields. It skips includes, VCS/URL/local references, lockfiles, workspace packages, and nested manifests. It does not resolve transitive package versions or assert that a vulnerability affects a downstream item. GitLab and scheduled refresh remain future stages.
- The storage port still exposes SQL to services (`Storage.one`, `all`, `execute`), and `jobs.py` queries job tables directly. A different storage backend would need semantic repository operations and query-equivalence tests.
- Third-party adapters load only when selected explicitly and there is no shared contract test suite for them. Review resolution covers merge and keep separate only; reassigning a single identifier and undoing a merge are not available. JSON import, retention controls, dynamic entity-type plugins, and multi-user hosting remain future work.

Raw snapshots and exports may include sensitive source text. Cache partitions change when token values change; permission changes to an unchanged token cannot be discovered offline. Browser mutation requests require same-origin context and a custom header, and the web server binds only to loopback.
