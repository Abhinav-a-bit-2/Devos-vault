# Agent access over MCP

`devos mcp` lets Claude Code, Cursor, or any MCP client read your vault. Agents get each fact with its source URL, snapshot date, exact locator, any open identity review, and what the vault knows is missing. Access is read-only: the vault is opened with SQLite `mode=ro` and `query_only` for every call, so an agent cannot write to it, import, or upgrade its schema.

## Install

```text
pip install "devos-vault[mcp]"
```

The `mcp` extra adds the MCP Python SDK 2.x. The core CLI and web app work without it. The server speaks stdio only and opens no network port.

## Connect a client

Claude Code:

```text
claude mcp add devos -- devos mcp --vault ~/.devos/vault.sqlite3
```

Add `--scope project` to write the entry to the repository's `.mcp.json` instead of your user settings.

Cursor, Claude Desktop, and other clients that use a JSON config:

```json
{
  "mcpServers": {
    "devos": {
      "command": "devos",
      "args": ["mcp", "--vault", "/home/you/.devos/vault.sqlite3"]
    }
  }
}
```

If the client does not inherit your shell's `PATH`, use the full path to the `devos` executable, or `"command": "python", "args": ["-m", "devos", "mcp", ...]`. `DEVOS_VAULT` works in place of `--vault`.

A vault from an older Devos version must be upgraded first. Run any normal command once, such as `devos jobs list`; the server then opens it.

## Response shape

Every tool returns the same envelope, plus tool-specific keys:

```json
{
  "facts": [{"predicate": "name", "value": "Example/VectorKit", "claim_id": "…",
             "origin": "extracted", "state": "active", "selected": true,
             "source_url": "https://api.github.com/repos/example/vectorkit",
             "observed_at": "2026-12-01T…", "retrieved_at": "2026-12-01T…",
             "locator": {"json_pointer": "/full_name"}, "producer": "github", "snapshot_id": "…"}],
  "conflicts": [{"review_id": "…", "reason": "identifier_conflict", "entities": [ … ]}],
  "missing": ["repository.readme: not_found"],
  "as_of": "2026-12-11T…"
}
```

- `origin` is `manual` (your own edit, with `actor` and `recorded_at`), `extracted` (read from a source), or `inferred` (named by a link in another item). `selected` marks the value the vault shows when several exist, for example a manual override over an extracted value.
- `conflicts` lists open identity reviews that touch an entity in the answer.
- `missing` comes from the latest import's warnings and incomplete scopes, plus items known only from links in other items.
- `as_of` is when the answer was read.
- Long text (`readme`, `body`) is paged. `text.<predicate>.next_offset` gives the `text_offset` for the next call. Other strings are capped at 2,000 characters.

## Tools

| Tool | Answers |
|---|---|
| `search(query, entity_type?, limit=10, offset=0)` | Full-text search over names, descriptions, READMEs, and notes. |
| `get_entity(entity_id, text_offset=0, text_limit=4000)` | All active values for one item, its relations, conflicts, and gaps. Follows merge redirects. |
| `get_evidence(claim_id, text_offset=0, text_limit=4000)` | Every observation of a claim (snapshot dates, HTTP status, ETag, locator), its subject, and other values for the same predicate, such as superseded ones. |
| `neighbors(entity_id, relation?, direction="both", limit=50)` | Directly linked items with the evidence for each link. |
| `downstream_impact(entity_id, depth=3, limit=50)` | Items that depend on, are fine-tuned from, or derive from this one, with link evidence. |
| `list_reviews(state="open", limit=50)` | Identity reviews; resolving stays a human action in `devos reviews`. |
| `list_changes(state="unread", significance?, entity_id?, limit=20)` | What changed in the sources behind saved items, newest first. Each change has a summary and significance; its old and new claims are facts with `role` old or new. `state` is unread, seen, dismissed, active, or all. Does not mark anything seen. |
| `paper_trail(paper_id, depth=3, limit=50)` | From a paper to its implementations, models, and datasets. Hop-1 items carry `label` (confirmed, author_linked, mentioned) and `reason`; later hops carry `via`. Link claims are facts; `missing` lists gaps. See [navigator.md](navigator.md). |
| `get_decision(decision_id)` | A decision record: title, context, why, chosen and rejected items, and its evidence. Each evidence claim is a fact with `evidence_role` (supports or against) and `pin` (pinned, or current when the source changed since). `flags` say why it needs review. See [decisions.md](decisions.md). |
| `decisions_for(entity_id, include_retired=false)` | Decisions that chose, rejected, or cite evidence about an item (`involvement`), needing review first. |
| `describe_report(report_id)` | A pinned reproducibility report: each item with its role, `status` (pinned, newer, missing, unversioned), pinned revision, newest revision seen, and how to fetch that exact version. Revision claims are facts with provenance; items without a pinned version are listed under `missing`. See [reports.md](reports.md). |
| `list_projects(include_archived=false)` | The user's projects with their goal and counts. |
| `get_project(project, scope="project", limit=50)` | One project's home: goal, research items, reading, decisions, and experiments. `scope` is project, related (one link away), or vault; each item says whether it is in the project, with its role and note. |
| `project_timeline(project, limit=30)` | What happened in a project, newest first, including changes in the sources of its items. |
| `get_experiment(experiment_id)` | An experiment: objective, hypothesis, setup, environment, code reference, metrics, status, result, and conclusion, each as a fact. |
| `reading_queue(state="active", limit=20)` | The reading queue: reading, then to read by priority and age, with when each status was set. `state` is active, to_read, reading, done, or all. Each item's status claim is a fact. |

The resource `devos://entity/{id}` returns the same JSON as `get_entity`.

`search`, `reading_queue`, and `list_changes` also take `project` and `scope`. Projects are read-only here like everything else: agents never add, remove, or annotate project items. See [projects.md](projects.md).

## Not in this version

- No writes. Agent proposals that go through the review queue (`propose_claim`, `propose_link`) are a later optional step.
- No `ingest`. Network fetches stay an explicit human action.
