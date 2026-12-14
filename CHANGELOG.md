# Changelog

Notable changes to Devos. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow [Semantic Versioning](https://semver.org/). Before 1.0, a minor version may change the vault schema; Devos backs up an older vault and upgrades it on first open.

## [Unreleased]

## [0.6.0] - 2026-12-14

Projects (planned as 0.5) and the browser extension ship together, so there is no 0.5.0 release. The vault schema goes from version 7 to version 9.

### Added

- **Browser extension for Chrome and Firefox** (`extension/`). Save the current page into a project with one click, the Alt+Shift+S shortcut, or a note; select text and right-click to save a highlight. arXiv, GitHub, and Hugging Face pages run the normal import; other pages become **Web page** items; notes and highlights become Note items linked to the page. Saves wait in the extension when Devos is not running. An opt-in ✓ on pages already saved. The extension talks only to `devos serve` on 127.0.0.1 and can only reach the new `/api/capture/*` routes, with a token from a one-time pairing code: `devos extension pair|tokens|revoke` and **Browser extension** in the web app. See [docs/extension.md](docs/extension.md).

- **Projects.** Group the papers, code, notes, decisions, and experiments behind one piece of work, without moving or copying items. Each item has a role, note, and tags per project; every change goes to an append-only project log, and the timeline also shows source changes to project items. Lists switch between **Project only**, **Related** (one link away), and **Whole vault**. `devos project`, `--project` on queue, search, decide, imports, and extract, the `/api/projects` endpoints, and a project picker, project home, and item Projects section in the web app. See [docs/projects.md](docs/projects.md).
- **Experiments.** Log what you tried with only a title, then add objective, hypothesis, setup, environment (`--capture-env`), code reference, metrics, status, result, files, and conclusion: `devos exp`, `/api/experiments`, and quick log on the project home.
- **Read-only MCP tools for projects:** `list_projects`, `get_project`, `project_timeline`, and `get_experiment`; `search`, `reading_queue`, and `list_changes` accept `project` and `scope`.
- The demo vault has two projects with decisions and experiments.
- **PyPI packages as a source.** Import `pypi:<name>` or a `pypi.org/project/<name>/` URL, or save a PyPI page with the extension. The package gets a `source_repository` link to the GitHub repository it declares under a source-like label in its project URLs (none when it declares no repository, or several), `depends_on` links to its runtime requirements, and `mentions` links from its description, so a wrapper such as opencv-python sits next to the project it wraps (opencv/opencv). A package recorded from a repository's `requirements.txt` becomes the imported package.

### Changed

- The Library no longer lists projects themselves as items.

### Fixed

- Switching from a project's home to **Whole vault** now opens the Library, instead of leaving you on the project list until you reload the page.

## [0.4.0] - 2026-12-12

First release published to PyPI. The vault schema goes from version 2 to version 7.

### Added

- **Try it in two minutes.** `devos demo` builds a sample vault offline from fictional repositories, models, and datasets, then serves it.
- **Identity reviews you can resolve.** Merge two items that are the same thing, or keep them separate with a reason: `devos reviews show|resolve`, the Reviews page with a side-by-side comparison, and `/api/reviews/{id}/resolve`. A merge moves identifiers, claims, and links, and redirects the old ID. Merges across different provider IDs are refused.
- **Agent access over MCP.** `devos mcp` serves twelve read-only tools over stdio (optional `mcp` extra). Every answer carries its source URL, snapshot date, locator, open conflicts, and known gaps. See [docs/mcp.md](docs/mcp.md).
- **Reading queue.** Mark items to read, reading, or done, with a priority, and keep the history: `devos queue`, the Reading queue page, and the MCP `reading_queue` tool.
- **Library imports.** `devos import github-stars USER` and `devos import bibtex FILE` (optional `bibtex` extra) bring in an existing library as normal import jobs, with `--queue` to queue what they import. The web app has an "Import a library" option.
- **Change inbox.** Watch an item and Devos re-checks it on a schedule while `devos serve` runs, or when you call `devos refresh --due`. Meaningful changes, such as a new license, an edited README, or a removed paper link, reach the Inbox and `devos changes` with the old and new evidence and the items they affect.
- **From paper to code.** `devos trail` and the paper panel list a paper's implementations, models, and datasets, labelled confirmed, author linked, or mentioned. `devos discover` finds Hugging Face models and datasets tagged with the paper's arXiv ID.
- **Decision records.** `devos decide` records what you chose, what you rejected, and the evidence. A decision is flagged for review when its evidence changes upstream: `devos decisions`, the Decisions page, and the MCP `get_decision` and `decisions_for` tools.
- **Pinned reproducibility reports.** Imports record the exact revision (GitHub head commit, Hugging Face sha, arXiv version). `devos report` holds a set of items at those versions, lists what is missing, and exports Markdown and JSON.
- **Bundles.** `devos bundle create|verify|import` hands a report, its evidence, notes, and decisions to another vault as one checksummed zip. Items the receiver already has are matched, not duplicated.
- **Vault restore.** `devos import vault` restores a JSON export into a new, empty vault with the same IDs, checking checksums before it commits. Export format 2 keeps cache scopes and the jobs behind exported evidence.
- `LICENSE` (MIT) and this changelog.

### Changed

- **Refreshed web app.** Design tokens, a 13 px and 14 px type scale with bundled Inter, per-page headings and status pills, a phone tab bar with a More sheet, undo notices for quick actions, a readable knowledge graph layout, and a richer item drawer. The app meets WCAG AA contrast, with 11 px minimum text and 44 px touch targets on phones. Rules live in [DESIGN.md](DESIGN.md).
- Add source recognises each pasted line before import.
- The bounded graph walk behind `impact` is shared with the paper trail; `impact` results are unchanged.
- The HTTP User-Agent follows the package version.

### Fixed

- The sidebar showed version 0.3 whatever was installed; it now reads the package version at build time.
- Sidebar clipping on short and tablet-width screens.
- Windows test runs no longer fail on vault files that are still open during cleanup.

## [0.3.0] - 2026-10-30

### Added

- Direct dependency extraction from root `requirements.txt` and `package.json`, with evidenced `depends_on` links.
- `devos impact`, a bounded downstream traversal through dependency and model-lineage links.

Earlier releases (0.1 and 0.2) delivered the local vault, the web app, and GitHub, arXiv, and Hugging Face import with cross-linking. They predate this changelog.

[Unreleased]: https://github.com/Abhinav-a-bit-2/Devos-vault/compare/v0.6.0...HEAD
[0.6.0]: https://github.com/Abhinav-a-bit-2/Devos-vault/compare/v0.4.0...v0.6.0
[0.4.0]: https://github.com/Abhinav-a-bit-2/Devos-vault/compare/c9ada7d...v0.4.0
[0.3.0]: https://github.com/Abhinav-a-bit-2/Devos-vault/commit/c9ada7d
