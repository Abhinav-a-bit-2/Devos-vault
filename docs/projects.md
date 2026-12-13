# Projects and experiments

A project gathers the papers, code, models, datasets, notes, decisions, and experiments behind one piece of work, such as a course, a thesis chapter, or an app you're building. Projects never move or copy items. They point to items that stay in your vault, and an item can belong to more than one project.

## What a project keeps

Devos keeps two kinds of facts apart:

- **Facts about an item** belong to the item and are the same in every project: its name, source, README, license, versions, and evidence.
- **Facts about an item in a project** belong to the project: why the item is there (its **role**: source, reference, or output), a short **note**, and project **tags**. The same paper can be a source in one project and background reading in another.

Every change to a project is written to an append-only log (`project_events`): created, renamed, archived, item added or removed (with a reason), role or note changed, decision state changed, experiment logged or updated. The current members (`project_members`) are rebuilt from that log, so the history can't drift from what you see. SQLite triggers refuse edits and deletes on the log.

A project is never deleted, only archived. An archived project stays readable; restore it to change anything.

## Visibility modes

Every list that a project filters has three modes:

| Mode | Shows |
|---|---|
| **Project only** | Items you added to this project. |
| **Related** | Project items plus anything linked to them in one step, such as the repository that implements a project paper. Good for spotting what to add next. |
| **Whole vault** | Everything, with project items marked “In project”. |

Defaults: the project's Research panel and the Graph use Related (Project only while a project is empty); Reading and the Reading queue use Project only; the Library uses Whole vault. When a narrower mode hides matches, the page says how many and offers to show them.

## Experiments

An experiment is a short record of something you tried. Only a title is required; every other field is optional and can be filled in later:

objective, hypothesis, setup, environment, code reference (a saved repository and a commit), metrics (name, value, unit), status (planned, running, completed, failed), result, files and links, and conclusion.

An experiment logged inside a project joins it as an output. Edits keep their history like any other claim, and each edit is noted on the project timeline. Files are referenced by path or URL, not copied.

## Web app

- **Switch project** from the sidebar, the breadcrumb at the top of every page, or the More sheet on phones. Choosing **Whole vault** turns the filter off. The choice is remembered on this device.
- **Projects** in the navigation lists your projects, or opens the project home when one is active: goal, status, Research, Reading, Decisions, Experiments with a one-line quick log, and a Timeline that also shows changes from the sources of project items.
- Library rows have an **Add** button and an **Add all on this page** link while a project is active. New sources, notes, and decisions are saved into the active project.
- The item drawer has a **Projects** section: which projects hold the item, with its role, note, and tags in each, and an **Add to project** control.

## Command line

```
devos project new "Thesis: efficient attention" --goal "Compare linear attention variants"
devos project list
devos project add "Thesis" ID [ID ...] --role source --note "Main baseline"
devos project show "Thesis" --scope related
devos project note "Thesis" ID --role reference --tag chapter-2
devos project remove "Thesis" ID --reason "Out of scope"
devos project timeline "Thesis"
devos project archive "Thesis"          # --undo to restore

devos exp "Batch size 64 vs 128" --project "Thesis"
devos exp set ID --status completed --metric "accuracy=0.91" --metric "latency=35ms" --capture-env
devos exp list --project "Thesis"
devos exp show ID
```

Projects are named by ID or by exact name (case does not matter). `--project` also works on `queue list|set`, `search` (with `--scope`), `decide`, `import github-stars|bibtex`, and `extract`. `--capture-env` records Python, OS, CPU, GPU, and package versions; `--code REPO --commit SHA` (or the current commit) records the code reference.

## Agents (MCP)

Agents can read projects but never change them. `list_projects`, `get_project(project, scope)`, `project_timeline`, and `get_experiment` are read-only, and `search`, `reading_queue`, and `list_changes` accept `project` and `scope`. See [mcp.md](mcp.md).

## Not in this release

- Reading status is per item, not per project, and there is no per-project priority.
- Experiments are not part of reports or bundles, and bundles don't carry project context.
- “Use in a decision” from an experiment, and the decision canvas, come in 0.7.
