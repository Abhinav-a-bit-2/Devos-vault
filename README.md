# Devos

Devos is a local knowledge vault for repositories, papers, models, datasets, and notes. It stores source snapshots and evidence in SQLite, connects explicit references across providers, and lets you browse the result in a local web app or CLI. On top of that it keeps a reading queue, tells you when a source you rely on changes, walks from a paper to its code, models, and datasets, records why you chose one thing over another, pins the exact versions behind a result, and gives AI agents read-only access over MCP. Your vault stays on your machine.

![Devos: search the library, follow a paper to its code, see what changed upstream, and check a decision whose evidence moved](https://raw.githubusercontent.com/Abhinav-a-bit-2/Devos-vault/main/docs/images/demo.gif)

## Try it in 2 minutes

You need Python 3.11 or newer. [pipx](https://pipx.pypa.io/) keeps Devos in its own environment; plain `pip` works too.

```bash
pipx install "devos-vault[web]"      # or: python -m pip install "devos-vault[web]"
devos demo
```

`devos demo` builds a sample vault offline in about ten seconds and opens it at `http://127.0.0.1:8765/`. The papers are real arXiv papers; the repositories, models, and datasets are made up. The demo lives in its own file (`~/.devos/demo.sqlite3`), so your own vault is never touched. Things to try:

1. **Library.** Search for `retrieval` and open *Retrieval-Augmented Generation*. Scroll to **From paper to code** to see its implementation, model, and datasets, each labelled confirmed, author linked, or mentioned.
2. **Inbox.** Eight changes are waiting: VectorKit switched license, a README dropped a link, a model card added a dataset. Open one to compare the old and new evidence.
3. **Decisions.** *Use VectorKit over FastIndex* needs review, because something it rests on changed. Reaffirm it or revise it.
4. **Reading queue, Reports, Reviews.** A queue with priorities, a report pinned to exact versions, and a duplicate to merge.

Press Ctrl+C to stop. Run `devos demo --reset` to start the demo over, and `devos serve` to open your own vault.

| Library | Paper to code |
|---|---|
| ![Library](https://raw.githubusercontent.com/Abhinav-a-bit-2/Devos-vault/main/docs/images/library.png) | ![Paper to code](https://raw.githubusercontent.com/Abhinav-a-bit-2/Devos-vault/main/docs/images/paper-trail.png) |
| **Inbox** | **Decisions** |
| ![Inbox](https://raw.githubusercontent.com/Abhinav-a-bit-2/Devos-vault/main/docs/images/inbox.png) | ![Decisions](https://raw.githubusercontent.com/Abhinav-a-bit-2/Devos-vault/main/docs/images/decisions.png) |

## Install

```bash
python -m pip install "devos-vault[web]"
```

| Extra | Adds |
|---|---|
| `web` | The local web app (`devos serve`, `devos demo`) |
| `mcp` | Read-only agent access over MCP (`devos mcp`) |
| `bibtex` | `devos import bibtex` |

Combine extras as `"devos-vault[web,mcp,bibtex]"`. The CLI alone needs no extras and has no dependencies. Built web assets ship in the package, so Node is not needed. Python must have SQLite with JSON and FTS5, which the python.org and common Linux builds do. Release notes are in [CHANGELOG.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/CHANGELOG.md).

## Run the web app

```bash
devos serve                                  # your vault: ~/.devos/vault.sqlite3
devos --vault path/to/vault.sqlite3 serve    # or choose a file
```

Open `http://127.0.0.1:8765/`. The server listens on loopback only. The first run creates a vault. An older vault is backed up next to itself (`vault.sqlite3.vN-....bak`) and upgraded to the current schema, version 7. Set `DEVOS_VAULT` to choose a default path; otherwise Devos uses `~/.devos/vault.sqlite3`. `--vault` goes before `serve` or another command.

The web app has eight pages: Library, Inbox, Reading queue, Knowledge graph, Decisions, Reports, Activity, and Reviews. It provides a searchable library, evidence and claim inspection, a bounded graph explorer, downstream impact lists, manual notes and links, and background imports with durable progress and cancel controls. It ships its own copy of the Inter typeface, so text looks the same on every machine, and it meets WCAG AA contrast. On a phone the sidebar becomes a bottom tab bar with a **More** sheet for the less used pages. Quick actions such as moving a queue item, dismissing a change, or retiring a decision show a short notice with **Undo**. Import a source by pasting its URL or one of these short forms:

```text
https://github.com/owner/repository       (or owner/repository)
https://arxiv.org/abs/1706.03762          (or arxiv:1706.03762)
https://huggingface.co/owner/model         (or hf:owner/model)
https://huggingface.co/datasets/owner/data (or hf:datasets/owner/data)
```

Bare `owner/name` resolves to GitHub; use `hf:` or a Hugging Face URL for a model or dataset. Use `pypi:` or a pypi.org project URL for a Python package: it links to the GitHub repository the package declares as its source, never a guessed one. Inputs and evidence remain provider-specific. A link discovered in a README, abstract, or model card creates a referenced item; import that item to fetch its full source metadata. Devos does not download arXiv PDFs, model weights, or dataset files. It does not interpret an arbitrary web page as a source. Links in text are `mentions` except paper citations, which are `cites`; a Hugging Face card's `base_model` and `datasets` fields create typed derivation and usage links.

GitHub also reads root `requirements.txt` and `package.json` when present. Direct registry package declarations create evidenced `depends_on` links with ecosystem, scope, and version specifier. Open a package, repository, tool, or model to see saved items downstream through dependency and model-lineage links. This is a bounded graph view, not a security vulnerability verdict. Manifests in subdirectories, lockfiles, and recursive dependency resolution are not yet supported.

GitHub accepts `GITHUB_TOKEN` and Hugging Face accepts `HF_TOKEN` from the process environment; public content works without tokens. Tokens and Authorization headers are not saved. Offline imports and replay use retained snapshots in the same credential context. arXiv requests are paced to at least three seconds apart across workers using the vault's provider state.

## CLI

The CLI works with no web extra installed:

```text
devos init
devos add note "Architecture" --body "Keep provenance for every fact"
devos edit ENTITY_ID --name "Better name"   # manual override; source evidence is kept
devos extract arxiv:1706.03762
devos extract hf:owner/model
devos extract owner/repository
devos extract hf:datasets/owner/data --offline
devos reextract hf:owner/model
devos --json show ENTITY_ID --provenance
devos search "vector search" --type paper
devos impact PACKAGE_ID --depth 3
devos link MODEL_ID implements PAPER_ID
devos jobs list
devos jobs show JOB_ID
devos jobs resume JOB_ID
devos jobs cancel JOB_ID
devos reviews list [--state open|resolved|all]
devos reviews show REVIEW_ID
devos reviews resolve REVIEW_ID --merge-into ENTITY_ID
devos reviews resolve REVIEW_ID --keep-separate --reason "Name was reused"
devos export --output vault.json
devos export --include-raw --output vault-with-snapshots.json
devos --vault NEW_PATH import vault vault.json   # restore into a new, empty vault
devos backup vault-backup.sqlite3
devos queue set ID to_read --priority high
devos queue
devos import github-stars USER --queue
devos import bibtex library.bib --queue   # needs the bibtex extra
devos watch ENTITY_ID --every 7d   # opt-in scheduled refresh
devos refresh --due                 # for cron or Task Scheduler
devos unwatch ENTITY_ID
devos changes --unread
devos changes show CHANGE_ID
devos changes mark --all            # mark every unread change seen
devos trail PAPER_ID               # code, models, and datasets for a paper
devos discover PAPER_ID --import   # import Hugging Face items tagged with it
devos decide "Use VectorKit over FastIndex" --for ID --against ID --evidence CLAIM_ID
devos decisions --needs-review     # decisions whose evidence changed
devos decisions claims ITEM_ID     # claims you can pin as evidence
devos decisions reaffirm DECISION_ID
devos report new "December baseline" # a pinned reproducibility report
devos report add REPORT_ID ITEM_ID ...
devos report check REPORT_ID       # exits 1 if an item has no pinned version
devos report export REPORT_ID --markdown report.md --json report.json
devos bundle create REPORT_ID -o handoff.zip   # report, evidence, notes, decisions in one zip
devos bundle verify handoff.zip
devos bundle import handoff.zip --dry-run      # into another vault; items it has are matched
devos mcp --vault ~/.devos/vault.sqlite3   # needs the mcp extra
```

`extract -` reads newline-separated inputs from stdin. CLI ingestion runs in the foreground; web imports run in a background worker. Both use the same storage and services. Manual values take precedence over extracted values, and every claim retains its source and locator. A complete refresh supersedes removed source facts and links; failed optional card/README fetches retain earlier claims for that scope. A raw snapshot can be reprocessed without another provider request. The web app exposes its API schema at `/openapi.json`.

Exports and backups never overwrite a destination. The JSON export is versioned, with raw bodies opt-in. Exported or manually entered data may contain sensitive source content; handle the vault and export accordingly. `devos import vault FILE` restores an export into a new, empty vault with the same IDs; see [docs/bundles.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/bundles.md).

## Reading queue and imports

`devos queue` shows what you are reading and what to read next; `devos queue set ID to_read` adds an item. `devos import github-stars USER` and `devos import bibtex FILE` (needs the `bibtex` extra) bring in an existing library as normal import jobs; add `--queue` to queue what they import. The web app has a Reading queue page and an "Import a library" option. See [docs/onboarding.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/onboarding.md).

## Change inbox

Watch an item (`devos watch ID`, or **Check for changes** on its page) and Devos re-checks it on a schedule while `devos serve` runs, or whenever you call `devos refresh --due` from cron or Task Scheduler. Meaningful changes, such as a new license, an edited README, or a removed paper link, appear in the **Inbox** and in `devos changes` with the old and new evidence and the downstream items they affect. Star and download counts are ignored. See [docs/changes.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/changes.md).

## From paper to code

`devos trail PAPER_ID`, or the **From paper to code** panel on a paper, lists the repositories, models, and datasets linked to a paper. Each link is labelled confirmed, author linked, or mentioned from its evidence, and gaps such as "no implementation found" are listed. `devos discover PAPER_ID` finds Hugging Face models and datasets tagged with the paper's arXiv ID so you can import them. See [docs/navigator.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/navigator.md).

## Projects and experiments

A project groups the papers, code, decisions, and experiments behind one piece of work, without moving or copying anything. Each item gets a role and a note in the project, and every change is kept on an append-only timeline. Lists can show **Project only**, **Related** (project items plus anything linked to them), or the **Whole vault**. Log an experiment with just a title (`devos exp "Batch size 64 vs 128" --project Thesis`) and fill in the setup, metrics, and results later. In the web app, switch projects from the sidebar or the breadcrumb. See [docs/projects.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/projects.md).

## Browser extension

Save the page you're reading into a project in one click, with a note or a highlight, from Chrome or Firefox. arXiv, GitHub, Hugging Face, and PyPI pages are imported with their full record; other pages are saved as web pages. The extension talks only to `devos serve` on your computer. Pair it with **Browser extension** in the web app's sidebar or `devos extension pair`. See [docs/extension.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/extension.md).

## Decision records

`devos decide "Use VectorKit over FastIndex" --for ID --against ID` records what you chose, what you rejected, and why. Pin claims as evidence (find their IDs with `devos decisions claims ID`) or add your own, such as a benchmark you ran. When a pinned claim or a chosen or rejected item changes, the decision is flagged for review in the same step that adds the change to the inbox. `devos decisions reaffirm ID` pins the current evidence and clears the flag; `retire` keeps the record but stops flagging it. The web app has a Decisions page and a **Record why** button on every item. See [docs/decisions.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/decisions.md).

## Pinned reproducibility reports

A report collects the papers, code, models, and datasets behind a result, each pinned to the exact version you used: a commit SHA for GitHub (Devos now records the default branch's head commit on every import), a revision for Hugging Face, and a versioned ID for arXiv. Items without a pinned version are highlighted. `devos report export` writes Markdown anyone can follow and JSON for scripts. The web app has a Reports page. See [docs/reports.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/reports.md).

## Bundles

`devos bundle create REPORT -o out.zip` writes a pinned report together with its items, evidence, notes, and decisions, so another Devos vault can import it with `devos bundle import out.zip`. Every file is checked against the manifest's SHA-256. Items the receiving vault already has are matched by identifier; its current facts stay current and the bundle's are kept as history. The web app has a **Make bundle** button on each report. See [docs/bundles.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/bundles.md).

## Agent access (MCP)

Install the `mcp` extra (`pip install "devos-vault[web,mcp]"`), then point an MCP client at `devos mcp`. Agents can search the vault and read facts with their source URL, snapshot date, locator, open conflicts, and known gaps. Sixteen tools cover search, items and evidence, graph neighbours, downstream impact, reviews, the reading queue, the change inbox, paper trails, decisions, reports, projects, and experiments. Access is read-only and stdio-only. See [docs/mcp.md](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/docs/mcp.md) for client setup and the response shape.

## Develop and verify

Work from a clone to change Devos itself:

```powershell
python -m pip install -e ".[web,dev,bibtex,mcp]"
python -m unittest discover -q
python -m ruff check src tests tools
python -m mypy src
cd web
npm ci
python ../tools/export_openapi.py
npm run api:generate
npm run build
cd ..
python -m pip wheel . --no-deps --wheel-dir dist
```

`npm run build` writes the packaged UI into `src/devos/web_dist`. The default test suite uses fixture transports and makes no live HTTP requests; MCP and BibTeX tests are skipped when their extras are not installed. CI tests Python 3.11–3.14 on Windows and Linux, builds the UI, and tests an installed wheel. The adapter contract is `devos.ports.Adapter`; external packages can register entry points under `devos.adapters` and are loaded only when selected explicitly.

## Release

Releases go to PyPI from GitHub Actions with trusted publishing; no API token is stored anywhere. Bump `__version__` in `src/devos/__init__.py` and `version` in `web/package.json`, add a dated section to `CHANGELOG.md`, rebuild the UI, then push a tag such as `v0.6.0`. The [release workflow](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/.github/workflows/release.yml) checks the tag against the version and the changelog, builds and smoke-tests the wheel, waits for approval in the `pypi` environment, publishes, and creates the GitHub release. Running the workflow by hand builds and smoke-tests the package without publishing it.

## License

[MIT](https://github.com/Abhinav-a-bit-2/Devos-vault/blob/main/LICENSE)
