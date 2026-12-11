# Pinned reproducibility reports

Collect the papers, code, models, and datasets behind a result, each held at the exact version you used, and export a report that anyone can follow, with or without Devos. Notes and decisions go in as written.

This is the first half of F2 in the [roadmap](roadmap.md). Importable bundles (a zip that another Devos vault can import, built on P0b JSON import) come next and will reuse the same report membership.

## Versions Devos records

Every import now records a `revision` claim with its source and date:

| Source | Revision | How |
|---|---|---|
| GitHub repository | Head commit SHA of the default branch | One extra request per import: `GET /repos/{owner}/{repo}/commits?sha={default_branch}&per_page=1`. The list form returns the head commit without its file patches. Scope `repository.head`. |
| Hugging Face model or dataset | Repository revision `sha` | Already in the metadata response. |
| arXiv paper | Versioned ID, such as `1706.03762v7` | Already in the metadata response. |

If the head request fails, the import still completes with a `repository.head` warning, and the previous revision stays.

**New revisions are not inbox news.** A new commit, or a new Hugging Face `sha`, does not create a change event and does not flag decisions (Abhinav's choice, 2026-12-11). A report shows them instead, as "newer version seen".

## Making a report

A report is a `collection`. Each item is a `part_of` link from the item to the collection, with qualifiers `{"role": ..., "revision": {...}}`. A revision is a property of an observation, not an entity: the repository stays one entity, and "at commit abc123" lives on its membership.

```text
devos report new "Attention baseline, December run" [--description TEXT]
devos report add REPORT ITEM [ITEM ...]          # pins each to the newest version Devos has seen
devos report add REPORT ITEM --revision v1.0     # or a version you name (one item)
devos report pin REPORT ITEM [--revision REV]    # pin again: newest seen, or a named version
devos report pin REPORT --all-seen               # pin every unpinned item that has a version seen
devos report remove REPORT ITEM                  # retracts the link; earlier pins stay in history
devos report refresh REPORT                      # re-fetch items saved before Devos kept versions
devos report list | show REPORT
```

**Named versions are checked.** A GitHub tag, branch, or short SHA is resolved with the same list request and saved as the full commit SHA, with the name you gave as `ref`. A Hugging Face revision is checked with `GET /api/{models|datasets}/{id}/revision/{rev}` and saved as its `sha`. An arXiv version must exist as of the last check (`v1` up to the newest version seen). `--offline` checks against saved answers only. Items you added by hand have no source to ask, so their revision is kept as typed and marked "not checked".

Roles come from the item type: paper, code (repository, package, tool), model, dataset, note, decision.

## Missing versions

`devos report check REPORT` lists items a reader could not get at an exact version, and items where a newer version has been seen since pinning. It exits with status 1 when anything is missing, so it can run in CI. Each missing item says why:

| Reason | Meaning | Fix |
|---|---|---|
| `not_pinned` | A version was seen but is not pinned (for example, an item linked with `devos link ... part_of` before reports existed). | `devos report pin REPORT ITEM` or `--all-seen` |
| `not_seen` | Imported before Devos kept versions. | `devos report refresh REPORT`, then pin |
| `not_imported` | Only referenced by another item. | Import it from its URL |
| `manual` | Added by hand. | `devos report pin REPORT ITEM --revision REV` |

Packages, tools, notes, and decisions have no versions and are listed as such.

## Exporting

```text
devos report export REPORT                        # Markdown to stdout
devos report export REPORT --markdown report.md --json report.json   # new files only, never overwritten
```

The Markdown has a missing-versions checklist, a table of items with their pinned versions, how to get each version (`git clone ... && git -C ... checkout SHA`, `hf download NAME [--repo-type dataset] --revision SHA`, or the versioned arXiv link), an environment section, the decisions, and the notes. Fetch commands are built only from provider identifiers and checked revisions, never from names you typed.

The JSON (`format: devos-pinned-report`, `format_version: 1`) holds the same items with identifiers, role, status, pinned revision, newest revision seen, pin time, and fetch hint, plus `missing`, `environment`, `notes`, and `decisions`.

**Environment** lists each repository's declared dependencies (from `requirements.txt` and `package.json`) with their specifiers. These are read from the default branch when Devos last fetched the repository. `matches_pin` says whether that is the pinned commit; when it is not, the report says so.

Each export is recorded in `report_exports` (schema 6) with the SHA-256 of both files, the item count, and the missing count, so a report someone sends back can be checked against the one you made. `devos export` includes this table.

## Web and agents

The **Reports** page lists reports with how many items lack a version. A report shows the missing-versions panel first, with **Pin all seen versions** and **Fetch versions** where they apply, then the items grouped by role with their pinned version, a **Change** or **Set version** form, and **Use newest** when a newer version has been seen. **Export report** produces both files to download, with their checksums.

API: `GET/POST /api/reports`, `GET /api/reports/{id}`, `PUT /api/reports/{id}/items` (add), `PUT` and `DELETE /api/reports/{id}/items/{entity_id}` (pin, remove), `POST /api/reports/{id}/pin-observed`, `POST /api/reports/{id}/refresh`, `POST /api/reports/{id}/export`.

MCP: `describe_report(report_id)` returns the items with role, status, pinned and newest revision, fetch hints, and the revision claims as facts with provenance. Missing versions are listed under `missing`.

## Not yet

- Importable bundles (`devos bundle create/import`, zip with manifest and checksums) and JSON import (P0b).
- Pinning from an import input such as `owner/repo@sha` or `hf:owner/name@rev`. Use `devos report add ... --revision` instead.
- Dependency versions at the pinned commit (they are read from the default branch).
