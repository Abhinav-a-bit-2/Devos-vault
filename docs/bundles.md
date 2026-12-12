# Restoring a vault and handing over a report as a bundle

Two ways to move data between vaults. **Restore** copies a whole vault into a new, empty one. **Bundles** carry one pinned report, with its evidence, notes, and decisions, into a vault that may already hold some of the same items.

This is P0b and the second half of F2 in the [roadmap](roadmap.md). The first half, pinned reports, is in [reports.md](reports.md).

## Export format 2

`devos export` now writes `format_version: 2`. Compared with format 1 it also keeps:

- each snapshot's `cache_scope`, so a restored vault answers conditional requests and offline fetches the same way;
- `jobs`, `job_targets`, and `attempt_snapshots` for every attempt that produced exported evidence (only those, not the whole job history), so attempts keep their link to the import that made them;
- every attempt that any exported row points at (claims, observations, scope heads, change events), not only those with observations;
- the new `bundle_exports` and `bundle_imports` tables.

Format 1 files still import.

## Restore into an empty vault

```text
devos --vault NEW_PATH import vault export.json
```

`--vault` goes before the command, as always. The restore:

- keeps every ID, claim, link, review, decision, watch, and report export, and rebuilds search;
- checks each raw snapshot against its SHA-256 and byte length (`checksum_mismatch` if one was changed);
- refuses an export from a newer Devos (`newer_schema`), columns it does not know, and a vault that already holds items (`vault_not_empty`);
- runs `PRAGMA foreign_key_check` and `integrity_check` before it commits, so a broken file writes nothing. If the command created the vault file, it removes it again on failure.

Without `--include-raw` on the export, snapshots are restored as `pruned`: the evidence and its provenance are there, but `reextract` needs the raw bodies. With raw bodies, offline `reextract` works in the restored vault.

A format 1 export has no jobs. Its attempts are restored under one synthetic replay job (`config_json.imported_from` names the file), with `cache_scope = "imported"`.

## Bundles

A bundle is made from a report:

```text
devos bundle check REPORT                    # what it would carry, and missing versions (exit 1 if any)
devos bundle create REPORT -o out.zip        # never overwrites; --include-raw adds raw snapshots
devos bundle verify out.zip                  # checks every file against the manifest
devos bundle import out.zip [--dry-run]      # into this vault; --dry-run writes nothing
```

The zip holds exactly four files:

| File | What it is |
|---|---|
| `manifest.json` | `format: devos-bundle`, `format_version: 1`, a `bundle_id`, the report, each item with identifiers, role, status, pinned and newest revision, and fetch hint, the missing versions, the environment, and the SHA-256 and size of the other three files. |
| `vault.json` | A format 2 export of only what the bundle carries (below). |
| `report.md`, `report.json` | The pinned report, for anyone without Devos. |

**What a bundle carries:** the report, its members, the chosen and rejected options of member decisions and the items their evidence sits on, and the packages member repositories depend on. Links between those items come along, with all their claims (history included), observations, sources, snapshots, and attempts. Decision evidence and status come along; inbox changes, flags, watches, reviews, and report exports do not, because they belong to the sender's vault.

Each bundle made is recorded in `bundle_exports` (schema 7) with its manifest SHA-256.

## Importing into a vault that already has some items

Abhinav chose this rule on 2026-12-12: **match the item and keep the receiver's facts current.**

- **Matching.** An item is the same if it has the same ID (a bundle made from this vault, or imported before), or shares an authoritative identifier such as a GitHub repository ID or arXiv ID. A shared alias such as a URL counts only when no authoritative identifier of the same kind disagrees, the same rule as normal imports.
- **Facts.** A bundle fact that is already present just adds nothing. A bundle fact for something the receiver has no current value for comes in as current. A bundle fact that would replace a current value is stored as `historical`, so the receiver's value stays and the bundle's is still visible in history with its source.
- **Conflicts.** An identifier that already belongs to a different item opens an identity review (`devos reviews list`) instead of moving it.
- **Pins travel.** The report is recreated with the sender's pinned versions. If the receiver has seen a newer revision, the item shows "newer version seen".
- **Caches stay separate.** Bundle snapshots get `cache_scope = "bundle:<bundle_id>"`, so they never answer the receiver's own fetches.
- **Provenance.** Bundle attempts hang off one replay job per import. `bundle_imports` records the bundle ID, the report, that job, the manifest SHA-256, and the counts.

Importing the same bundle twice changes nothing the second time.

**Checks.** The zip must contain exactly the four files; each must match its SHA-256 in the manifest (`checksum_mismatch` otherwise). Files over 256 MB are refused. Nothing is extracted to disk. The import runs in one transaction with a foreign key and integrity check before commit.

## Web

On a report, **Make bundle** builds the zip and offers **Download bundle**, with the import command, the manifest checksum, and a warning when items have no pinned version. The report notes when it was last bundled. Raw snapshots and importing stay on the CLI.

API: `POST /api/reports/{id}/bundle` (body `{"include_raw": false}`) returns the bundle record, file name, missing items, and the zip as base64. `GET /api/reports/{id}` lists the last bundles under `bundles`.

## Not yet

- Importing a bundle from the web app.
- An MCP tool for bundles; `describe_report` covers the same items.
- Dependency versions at the pinned commit (they are read from the default branch, as in reports).
