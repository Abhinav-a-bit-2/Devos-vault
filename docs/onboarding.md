# Reading queue and onboarding imports

Two ways to make the vault useful on day one: bring in what you already follow, and keep a queue
of what to read next. Both reuse the existing ingest jobs, claims, and provenance.

## Reading queue

Papers, repositories, models, datasets, packages, and tools can have a reading status:
`to_read`, `reading`, or `done`, with a priority of `high`, `normal` (default), or `low`.

```sh
devos queue                                  # reading, then to read by priority (oldest first)
devos queue set ID to_read --priority high
devos queue set ID reading                   # keeps the current priority
devos queue list --state done --type paper
devos queue remove ID                        # off the queue; history is kept
devos queue history ID
```

The web app has a **Reading queue** page (Up next and Done) and a status and priority control in
each item's panel. Agents read it with the MCP tool `reading_queue` (read-only).

**How it is stored.** A status is a manual claim with predicate `status` and value
`{"state", "priority", "set_at"}`. A new status supersedes the active one; `remove` retracts it.
Every change is its own claim, so the full history stays in the vault, in exports, and in the
item's evidence. No schema change was needed. After a merge the survivor may briefly carry two
active statuses; the newest one is shown and the next change supersedes both.

API: `GET /api/queue?state=reading&state=to_read`, `PUT /api/queue/{id}` with `{state, priority}`,
`DELETE /api/queue/{id}`.

## Import GitHub stars

```sh
devos import github-stars octocat [--limit 100] [--queue] [--priority high] [--no-run]
```

Lists the user's public starred repositories (`GET /users/{user}/starred`, 100 per page, most
recent first, up to `--limit`, max 1000) and enqueues one GitHub job for them. No new credential:
the listing uses the same fetcher and optional `GITHUB_TOKEN` as the GitHub adapter, so pages are
retained as snapshots, revalidated with ETags, and paced with the adapter's rate-limit state.
`--offline` reuses retained pages. Private repositories are skipped.

Without a token GitHub allows about 60 requests an hour and each repository takes up to four, so a
large import pauses on rate limits. The job records the retry time; run `devos jobs resume ID`
later, or leave `devos serve` running and the worker resumes it.

## Import BibTeX

```sh
pip install "devos-vault[bibtex]"          # bibtexparser 2.x
devos import bibtex library.bib [--queue] [--skip-unmatched] [--no-run]
devos import bibtex - < library.bib
```

Each entry is mapped to an adapter input, in this order:

1. arXiv: `eprint` (with `archivePrefix`/`eprinttype` arXiv or none), a `10.48550/arXiv.` DOI,
   or `arXiv:ID` in `journal`, `note`, or `howpublished`.
2. `url` pointing at arxiv.org, github.com, or huggingface.co.

Matched entries become one ingest job, so they are fetched with full evidence. Entries with a
title but no fetchable source (for example a journal article with only a DOI) are added as manual
`paper` items with the title, a short citation as the description, the `https://doi.org/` URL,
and a `doi` identifier. Re-importing finds them by DOI or URL instead of duplicating them.
`--skip-unmatched` reports them instead. Entries with no title and no source are skipped.

Limits: 5 MB and 5000 entries per import from the CLI; the web form accepts up to 900 KB.

## Queue on import

`--queue [STATUS]` (web: "Add imported items to my reading queue") queues each imported item that
has no status yet. Fetched items are queued inside the same transaction that commits them; an item
you already marked (say, `done`) keeps its status. The job target's result has `queued: true|false`.

API: `POST /api/imports/github-stars` `{user, limit, queue, priority, offline}` and
`POST /api/imports/bibtex` `{text, add_unmatched, queue, priority, offline}`. Both return the inputs,
added, existing, and skipped entries and the job ID, and wake the background worker.

## Not included

Zotero (local SQLite or API) and `requirements.txt` import from the roadmap's optional list are not
built. A requirements file can already be ingested through its repository.
