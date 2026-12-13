"""Opt-in scheduled refresh. A watch re-imports one saved item on an interval.

There is no scheduler library: the web app's background worker (``JobRunner``) calls
``WatchService.enqueue_due`` on its loop, and people who don't keep ``devos serve`` running can call
``devos refresh --due`` from cron, launchd, or Windows Task Scheduler. Due watches become ordinary
durable jobs, so retries, leases, and provider pacing work as for any import. Claiming due watches
and writing their jobs happen in one ``BEGIN IMMEDIATE`` transaction, so two processes never
enqueue the same watch twice.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from devos.core import DevosError, utcnow
from devos.ports import Storage

DAY = 86400
DEFAULT_INTERVAL = 7 * DAY
TYPE_INTERVALS = {"paper": 30 * DAY}  # Paper metadata rarely changes after the last version.
MIN_INTERVAL, MAX_INTERVAL = DAY, 365 * DAY
_UNITS = {"h": 3600, "d": DAY, "w": 7 * DAY}


def parse_interval(text: str) -> int:
    """'12h', '7d', '2w' or a bare number of days, as seconds."""
    match = re.fullmatch(r"\s*(\d{1,4})\s*([hdw]?)\s*", text.lower())
    if not match:
        raise DevosError("invalid_input", "Write the interval as hours, days, or weeks, such as 7d or 2w.")
    seconds = int(match.group(1)) * _UNITS[match.group(2) or "d"]
    check_interval(seconds)
    return seconds


def check_interval(seconds: int) -> None:
    if not MIN_INTERVAL <= seconds <= MAX_INTERVAL:
        raise DevosError("invalid_input", "Check for changes at most once a day and at least once a year.")


def refresh_input(adapter: str, resource_key: str) -> str | None:
    """The import input that re-fetches a saved metadata resource, or None if unknown."""
    if not resource_key.endswith("/metadata"):
        return None
    key = resource_key.removesuffix("/metadata")
    if adapter == "github":
        return key
    if adapter == "arxiv":
        return f"arxiv:{key}"
    if adapter == "huggingface":
        kind, _, repo = key.partition("/")
        if kind in {"model", "dataset"} and repo:
            return f"hf:{'datasets/' if kind == 'dataset' else ''}{repo}"
    if adapter == "pypi" and key:
        return f"pypi:{key}"
    return None


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class WatchService:
    def __init__(self, store: Storage):
        self.store = store

    def plan(self, entity_id: str) -> dict[str, str]:
        """Map an item to one provider input per adapter. Fails for notes and reference-only items."""
        ids = self.store.merged_ids(entity_id)
        inputs: dict[str, str] = {}
        for row in self.store.refresh_sources(ids):
            value = refresh_input(row["adapter_key"], row["resource_key"])
            if value and row["adapter_key"] not in inputs:
                inputs[row["adapter_key"]] = value
        if not inputs:
            raise DevosError("not_refreshable", "This item was not imported from a source, so there is nothing to "
                             "re-check. Import it from its URL first.")
        return inputs

    def watch(self, entity_id: str, *, interval: int | None = None) -> dict[str, Any]:
        if interval is not None:
            check_interval(interval)
        with self.store.transaction():
            entity = self.store.entity(entity_id)
            self.plan(entity["id"])
            seconds = interval or TYPE_INTERVALS.get(entity["type_key"], DEFAULT_INTERVAL)
            now = self.store.clock()
            existing = self.store.one("SELECT * FROM watches WHERE entity_id=?", (entity["id"],))
            if existing:
                # Changing the interval keeps the last check as the anchor.
                anchor = existing["next_due_at"] - existing["interval_seconds"] if existing["enabled"] else now
                self.store.execute("UPDATE watches SET interval_seconds=?,next_due_at=?,enabled=1 WHERE entity_id=?",
                                   (seconds, max(anchor + seconds, now), entity["id"]))
            else:
                self.store.execute("INSERT INTO watches (entity_id,interval_seconds,next_due_at,enabled,created_at) "
                                   "VALUES (?,?,?,1,?)", (entity["id"], seconds, now + seconds, utcnow()))
        return self.get(entity["id"])

    def unwatch(self, entity_id: str) -> dict[str, Any]:
        with self.store.transaction():
            entity_id = self.store.entity(entity_id)["id"]
            cursor = self.store.execute("UPDATE watches SET enabled=0 WHERE entity_id=? AND enabled=1", (entity_id,))
            if not cursor.rowcount:
                raise DevosError("not_found", "This item is not being watched.")
        return self.get(entity_id)

    def get(self, entity_id: str) -> dict[str, Any]:
        entity = self.store.entity(entity_id)
        row = self.store.one("SELECT w.*,j.state AS last_job_state,j.updated_at AS last_checked_at FROM watches w "
                             "LEFT JOIN jobs j ON j.id=w.last_job_id WHERE w.entity_id=?", (entity["id"],))
        try:
            self.plan(entity["id"])
            refreshable = True
        except DevosError:
            refreshable = False
        default = TYPE_INTERVALS.get(entity["type_key"], DEFAULT_INTERVAL)
        if not row:
            return {"entity_id": entity["id"], "watched": False, "refreshable": refreshable,
                    "interval_seconds": default, "next_due_at": None, "last_job_id": None,
                    "last_job_state": None, "last_checked_at": None}
        return {"entity_id": entity["id"], "watched": bool(row["enabled"]), "refreshable": refreshable,
                "interval_seconds": row["interval_seconds"], "next_due_at": _iso(row["next_due_at"]) if row["enabled"] else None,
                "last_job_id": row["last_job_id"], "last_job_state": row["last_job_state"],
                "last_checked_at": row["last_checked_at"]}

    def list_watches(self) -> list[dict[str, Any]]:
        rows = self.store.all("SELECT w.entity_id,w.interval_seconds,w.next_due_at,w.last_job_id,j.state AS last_job_state,"
                              "e.type_key,v.name FROM watches w JOIN entities e ON e.id=w.entity_id "
                              "JOIN entity_views v ON v.entity_id=e.id LEFT JOIN jobs j ON j.id=w.last_job_id "
                              "WHERE w.enabled=1 AND e.merged_into_id IS NULL ORDER BY w.next_due_at,v.name LIMIT 1000")
        for row in rows:
            row["next_due_at"] = _iso(row["next_due_at"])
        return rows

    def refresh(self, entity_ids: list[str]) -> list[str]:
        """Enqueue a refresh now. A watched item's schedule restarts from this check."""
        if not entity_ids:
            raise DevosError("invalid_input", "Name at least one item to refresh.")
        with self.store.transaction():
            plans: dict[str, list[str]] = {}
            owners: dict[str, str] = {}
            for entity_id in entity_ids:
                entity_id = self.store.entity(entity_id)["id"]
                for adapter, value in self.plan(entity_id).items():
                    plans.setdefault(adapter, []).append(value)
                    owners[entity_id] = adapter
            jobs = self._enqueue(plans, origin="manual")
            now = self.store.clock()
            for entity_id, adapter in owners.items():
                self.store.execute("UPDATE watches SET next_due_at=?+interval_seconds,last_job_id=? "
                                   "WHERE entity_id=? AND enabled=1", (now, jobs[adapter], entity_id))
        return list(jobs.values())

    def enqueue_due(self, *, limit: int = 100) -> list[str]:
        """Turn due watches into refresh jobs (one per provider). Safe to call from many processes."""
        now = self.store.clock()
        if not self.store.one("SELECT 1 AS due FROM watches WHERE enabled=1 AND next_due_at<=? LIMIT 1", (now,)):
            return []  # Read-only check first, so the worker loop does not take a write lock every tick.
        with self.store.transaction():
            due = self.store.due_watches(now, limit=limit)
            plans: dict[str, list[str]] = {}
            owners: dict[str, list[str]] = {}
            for watch in due:
                try:
                    plan = self.plan(watch["entity_id"])
                except DevosError:
                    plan = {}
                for adapter, value in plan.items():
                    plans.setdefault(adapter, []).append(value)
                    owners.setdefault(adapter, []).append(watch["entity_id"])
                # Advance even when nothing can be fetched, so a broken watch does not spin.
                self.store.execute("UPDATE watches SET next_due_at=? WHERE entity_id=?",
                                   (now + watch["interval_seconds"], watch["entity_id"]))
            jobs = self._enqueue(plans, origin="watch")
            for adapter, job_id in jobs.items():
                for entity_id in owners[adapter]:
                    self.store.execute("UPDATE watches SET last_job_id=? WHERE entity_id=?", (job_id, entity_id))
        return list(jobs.values())

    def _enqueue(self, plans: dict[str, list[str]], *, origin: str) -> dict[str, str]:
        return {adapter: self.store.insert_job(inputs, mode="fetch", config={
            "offline": False, "adapter": adapter, "snapshots": {}, "refresh": origin})
            for adapter, inputs in sorted(plans.items())}
