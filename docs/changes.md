# Change inbox

Devos can re-check saved items on a schedule and list what changed in the sources behind them, with the old and new evidence side by side and the saved items downstream that may be affected.

## Watching items

Watching is opt-in per item, so provider rate limits are spent only on what you care about. Only items imported from a source (GitHub, arXiv, Hugging Face) can be watched; notes and items known only from links cannot.

```text
devos watch ID [ID...] [--every 7d]   # default weekly; papers monthly; 1d to 365d (h, d, w units)
devos watch                           # list watched items and their next check
devos unwatch ID [ID...]
devos refresh ID [ID...]              # re-fetch now; a watched item's schedule restarts
devos refresh --due                   # refresh every due watch, then exit
```

In the web app, open an item and set **Check for changes** to Daily, Weekly, or Monthly.

**How the schedule runs.** There is no scheduler library. While `devos serve` runs, its background worker checks for due watches on its normal loop and turns them into ordinary import jobs (one per provider), so retries, leases, cancel, and provider pacing work as for any import. If you don't keep the web app running, call `devos refresh --due` from cron, launchd, or Windows Task Scheduler, for example hourly:

```text
0 * * * * devos --vault ~/.devos/vault.sqlite3 refresh --due
```

Due watches are claimed and their jobs written in one transaction, so two processes never refresh the same watch twice, and a watch whose last refresh job is still pending is not queued again.

## What counts as a change

Each refresh compares a source scope's active claims before and after, inside the same transaction that writes them. Rules for this version:

- Only fresh, revalidated, or replayed scopes are compared. Offline or cached reads never produce changes, and a first import is not a change.
- A scope that failed to fetch (for example a README that returned an error) is skipped, so it never produces "removed" events.
- Volatile counters are ignored: `stargazers_count`, `forks_count`, `downloads`, `likes`, `lastModified`.
- New revisions are ignored: a new GitHub commit, the Hugging Face revision `sha`, and the `revision` value. By Abhinav's choice they are not news by themselves; [pinned reports](reports.md) show them as "newer revision observed".
- **Major:** name, description, license, archived, base model, datasets, pipeline tag, arXiv version, any added or removed link, and README or card edits touching at least 20 lines or 10% of the file.
- **Minor:** everything else, such as topics, language, small README edits, and changed link details (for example a new version specifier on the same dependency).

Text diffs are computed when you open a change; both versions stay in the claim history.

## Reading the inbox

```text
devos changes [--unread] [--major] [--all] [--entity ID] [--limit N]
devos changes show CHANGE_ID          # old/new evidence, diff, affected items; marks it seen
devos changes mark CHANGE_ID... [--as seen|unread|dismissed]
devos changes mark --all              # mark every unread change seen
```

The web app's **Inbox** shows the unread count in the sidebar. Opening a change marks it seen; you can mark it unread again or dismiss it.

API: `GET /api/changes`, `GET /api/changes/{id}?mark_seen=true`, `POST /api/changes/{id}/state`, `POST /api/changes/mark-all-seen`, `GET|PUT /api/entities/{id}/watch`.

Agents can read changes through the MCP tool `list_changes` (see [mcp.md](mcp.md)); reading there does not mark anything seen.

Schema 4 adds the `watches` and `change_events` tables. Opening an older vault backs it up and upgrades it.
