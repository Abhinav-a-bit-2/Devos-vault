"""Local FastAPI transport over the same vault and ingestion services as the CLI."""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
from contextlib import asynccontextmanager
from importlib.resources import files
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import urlsplit

from fastapi import FastAPI, Query, Request
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from devos import __version__
from devos.bundles import BundleService
from devos.capture import CaptureService
from devos.changes import ChangeService
from devos.core import ENTITY_TYPES, MANUAL_ADD_TYPES, RELATIONS, DevosError
from devos.decisions import DecisionService
from devos.experiments import ExperimentService
from devos.projects import ProjectService, scope_clause
from devos.reports import ReportService
from devos.jobs import JobRunner
from devos.ports import Transport
from devos.imports import ImportService
from devos.navigator import NavigatorService
from devos.queue import ReadingQueue
from devos.reviews import ReviewService
from devos.services import IngestService, VaultService
from devos.storage import SQLiteStore
from devos.watches import WatchService


class InputModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EntityInput(InputModel):
    type: str
    name: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=100000)
    url: str | None = Field(default=None, max_length=2048)
    body: str | None = Field(default=None, max_length=500000)


class EntityEdit(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=100000)
    body: str | None = Field(default=None, max_length=500000)


class LinkInput(InputModel):
    subject: str
    relation: str
    object: str
    qualifiers: dict[str, Any] = Field(default_factory=dict)


class ReviewResolution(InputModel):
    decision: Literal["merge", "keep_separate"]
    survivor: str | None = Field(default=None, max_length=100)
    reason: str | None = Field(default=None, max_length=2000)


class ReviewEntity(BaseModel):
    id: str
    type_key: str
    name: Any
    canonical_url: Any = None
    identifiers: list[dict[str, Any]]
    relations: int


class Review(BaseModel):
    id: str
    candidate_key: str
    reason: str
    evidence: Any
    state: str
    created_at: str
    decision: str | None = None
    decided_by: str | None = None
    decided_at: str | None = None
    result_entity_id: str | None = None


class ReviewDetail(Review):
    entities: list[ReviewEntity]


QueueState = Literal["to_read", "reading", "done"]
Priority = Literal["high", "normal", "low"]


class QueueStatus(BaseModel):
    state: QueueState
    priority: Priority
    set_at: str
    claim_id: str


class QueueItem(BaseModel):
    id: str
    type_key: str
    name: str
    description: str = ""
    canonical_url: str | None = None
    status: QueueStatus | None = None


class QueuePage(BaseModel):
    items: list[QueueItem]
    total: int
    truncated: bool
    counts: dict[str, int]
    states: list[str]


class QueueInput(InputModel):
    state: QueueState
    priority: Priority | None = None


class StarsImport(InputModel):
    user: str = Field(min_length=1, max_length=40)
    limit: int = Field(default=100, ge=1, le=1000)
    offline: bool = False
    queue: QueueState | None = None
    priority: Priority | None = None
    project: str | None = Field(default=None, max_length=200)


class BibtexImport(InputModel):
    text: str = Field(min_length=1, max_length=900_000)
    add_unmatched: bool = True
    offline: bool = False
    queue: QueueState | None = None
    priority: Priority | None = None
    project: str | None = Field(default=None, max_length=200)


class ImportResult(BaseModel):
    source: str
    job_id: str | None = None
    inputs: list[str]
    found: int
    truncated: bool
    skipped: list[dict[str, str]]
    added: list[dict[str, str]]
    existing: list[dict[str, str]]


ChangeState = Literal["unread", "seen", "dismissed"]


class ChangeEntity(BaseModel):
    id: str
    type_key: str
    name: str
    canonical_url: str | None = None


class DecisionLink(BaseModel):
    id: str
    title: str
    status: str


class ChangeItem(BaseModel):
    id: str
    entity: ChangeEntity
    edge_id: str | None = None
    predicate: str
    kind: Literal["added", "removed", "changed"]
    significance: Literal["major", "minor"]
    state: ChangeState
    detected_at: str
    summary: str
    old_claim_id: str | None = None
    new_claim_id: str | None = None
    detail: dict[str, Any]
    other: ChangeEntity | None = None
    decisions: list[DecisionLink] = Field(default_factory=list)


class ChangeCounts(BaseModel):
    unread: int
    unread_major: int


class ChangePage(BaseModel):
    items: list[ChangeItem]
    total: int
    limit: int
    offset: int
    counts: ChangeCounts


class ChangeClaim(BaseModel):
    id: str
    value: Any = None
    origin: str
    state: str
    source_url: str | None = None
    observed_at: str | None = None
    retrieved_at: str | None = None
    locator: Any = None
    snapshot_id: str | None = None


class AffectedItem(ChangeEntity):
    depth: int


class ChangeDetail(ChangeItem):
    old: ChangeClaim | None = None
    new: ChangeClaim | None = None
    diff: list[str] = Field(default_factory=list)
    diff_truncated: bool = False
    affected: list[AffectedItem]
    affected_truncated: bool


class ChangeStateInput(InputModel):
    state: ChangeState


class ChangesUpdated(BaseModel):
    updated: int
    state: ChangeState
    counts: ChangeCounts


class WatchInput(InputModel):
    watched: bool
    interval_days: int | None = Field(default=None, ge=1, le=365)


class WatchStatus(BaseModel):
    entity_id: str
    watched: bool
    refreshable: bool
    interval_seconds: int
    next_due_at: str | None = None
    last_job_id: str | None = None
    last_job_state: str | None = None
    last_checked_at: str | None = None


class IngestInput(InputModel):
    inputs: list[str] = Field(min_length=1, max_length=100)
    adapter: str | None = None
    offline: bool = False
    replay: bool = False
    project: str | None = Field(default=None, max_length=200)


class EntitySummary(BaseModel):
    id: str
    type_key: str
    name: str
    description: str = ""
    canonical_url: str | None = None
    reference_only: bool = False
    connections: int = 0
    in_project: bool | None = None


class EntityPage(BaseModel):
    items: list[EntitySummary]
    total: int
    limit: int
    offset: int
    outside: int = 0


class Relation(BaseModel):
    id: str
    subject_id: str
    object_id: str
    relation_key: str
    qualifiers_json: str | None = None


class EntityDetail(BaseModel):
    id: str
    type_key: str
    created_at: str
    updated_at: str
    values: dict[str, Any]
    identifiers: list[dict[str, Any]]
    relations: list[Relation]
    relations_truncated: bool
    claims: list[dict[str, Any]] = Field(default_factory=list)


class GraphNode(BaseModel):
    id: str
    type_key: str
    name: str
    canonical_url: str | None = None
    in_project: bool | None = None


class GraphData(BaseModel):
    nodes: list[GraphNode]
    edges: list[Relation]
    truncated: bool


class ImpactNode(GraphNode):
    depth: int


class ImpactData(BaseModel):
    root: str
    nodes: list[ImpactNode]
    edges: list[Relation]
    truncated: bool
    max_depth: int


TrailLabel = Literal["confirmed", "author_linked", "mentioned"]


class TrailEvidence(BaseModel):
    edge_id: str
    relation: str
    side: Literal["from_paper", "to_paper", "lineage"]
    claim_id: str
    origin: str
    source_url: str | None = None
    observed_at: str | None = None
    locator: Any = None


class TrailVia(BaseModel):
    entity_id: str
    relation: str
    edge_id: str


class TrailItem(BaseModel):
    id: str
    type_key: str
    name: str | None = None
    canonical_url: str | None = None
    depth: int
    label: TrailLabel | None = None
    reason: str
    imported: bool
    can_confirm: bool
    via: TrailVia | None = None
    evidence: list[TrailEvidence]


class TrailGap(BaseModel):
    kind: Literal["paper_not_imported", "no_implementation", "not_imported", "no_dataset", "truncated"]
    message: str
    entity_id: str | None = None
    input: str | None = None


class TrailPaper(BaseModel):
    id: str
    name: str | None = None
    canonical_url: str | None = None
    arxiv_id: str | None = None
    imported: bool


class Trail(BaseModel):
    paper: TrailPaper
    implementations: list[TrailItem]
    models: list[TrailItem]
    datasets: list[TrailItem]
    missing: list[TrailGap]
    counts: dict[str, int]
    truncated: bool
    max_depth: int


DiscoverKind = Literal["model", "dataset"]


def _all_kinds() -> list[DiscoverKind]:
    return ["model", "dataset"]


class DiscoverInput(InputModel):
    kinds: list[DiscoverKind] = Field(default_factory=_all_kinds, min_length=1)
    limit: int = Field(default=20, ge=1, le=100)
    offline: bool = False


class DiscoverCandidate(BaseModel):
    kind: DiscoverKind
    repo_id: str
    url: str
    input: str
    downloads: int | None = None
    likes: int | None = None
    pipeline_tag: str | None = None
    entity_id: str | None = None
    imported: bool
    in_trail: bool


class DiscoverResult(BaseModel):
    paper: dict[str, str | None]
    candidates: list[DiscoverCandidate]
    truncated: dict[str, bool]
    source: str


class Overview(BaseModel):
    entities: int
    relations: int
    sources: int
    active_jobs: int
    reviews: int
    queue: int = 0
    changes: int = 0
    watches: int = 0
    decisions_needing_review: int = 0
    projects: int = 0
    by_type: dict[str, int]


DecisionStatus = Literal["active", "needs_review", "retired"]
EvidenceRole = Literal["supports", "against"]


class EvidencePin(InputModel):
    claim_id: str = Field(min_length=1, max_length=100)
    role: EvidenceRole = "supports"
    note: str | None = Field(default=None, max_length=2000)


class LocalEvidence(InputModel):
    text: str = Field(min_length=1, max_length=10000)
    role: EvidenceRole = "supports"
    note: str | None = Field(default=None, max_length=2000)


class DecisionInput(InputModel):
    title: str = Field(min_length=1, max_length=500)
    context: str | None = Field(default=None, max_length=100000)
    outcome: str | None = Field(default=None, max_length=100000)
    chosen: list[str] = Field(default_factory=list, max_length=100)
    rejected: list[str] = Field(default_factory=list, max_length=100)
    evidence: list[EvidencePin] = Field(default_factory=list, max_length=100)
    local_evidence: list[LocalEvidence] = Field(default_factory=list, max_length=100)
    project: str | None = Field(default=None, max_length=200)


class DecisionEdit(InputModel):
    title: str | None = Field(default=None, min_length=1, max_length=500)
    context: str | None = Field(default=None, max_length=100000)
    outcome: str | None = Field(default=None, max_length=100000)


class DecisionOptionInput(InputModel):
    entity_id: str = Field(min_length=1, max_length=100)
    kind: Literal["chosen", "rejected"]


class DecisionStatusInput(InputModel):
    action: Literal["reaffirm", "retire"]


class DecisionCounts(BaseModel):
    active: int
    needs_review: int
    retired: int


class DecisionSummary(BaseModel):
    id: str
    title: str
    status: DecisionStatus
    flagged_by_change_id: str | None = None
    reviewed_at: str | None = None
    created_at: str
    updated_at: str
    chosen_names: list[str]
    evidence_count: int
    chosen_count: int
    rejected_count: int
    open_flags: int
    involvement: list[Literal["chosen", "rejected", "evidence"]] = Field(default_factory=list)


class DecisionPage(BaseModel):
    items: list[DecisionSummary]
    total: int
    limit: int
    offset: int
    counts: DecisionCounts


class ClaimRelation(BaseModel):
    key: str
    direction: str
    other_id: str
    other_name: str
    other_type: str


class ClaimView(BaseModel):
    claim_id: str
    predicate: str
    value: Any = None
    origin: str
    state: str
    source_url: str | None = None
    observed_at: str | None = None
    entity_id: str | None = None
    relation: ClaimRelation | None = None


class EvidenceOption(ClaimView):
    selected: bool


class EvidenceOptions(BaseModel):
    entity: ChangeEntity
    items: list[EvidenceOption]


class DecisionEvidence(BaseModel):
    claim_id: str
    role: EvidenceRole
    note: str
    added_at: str
    replaced_claim_id: str | None = None
    claim: ClaimView | None = None
    local: bool
    entity: ChangeEntity | None = None
    changed: bool
    current: ClaimView | None = None
    change_id: str | None = None


class DecisionFlag(BaseModel):
    change_id: str
    reason: Literal["evidence", "chosen", "rejected"]
    claim_id: str | None = None
    flagged_at: str
    detected_at: str
    summary: str
    significance: str | None = None
    entity: ChangeEntity | None = None


class DecisionDetail(DecisionSummary):
    context: str
    outcome: str
    redirected_from: str | None = None
    chosen: list[ChangeEntity]
    rejected: list[ChangeEntity]
    evidence: list[DecisionEvidence]
    flags: list[DecisionFlag]


class ReportInput(InputModel):
    title: str = Field(min_length=1, max_length=500)
    description: str | None = Field(default=None, max_length=10000)


class ReportItemsInput(InputModel):
    entity_ids: list[str] = Field(min_length=1, max_length=200)
    revision: str | None = Field(default=None, max_length=200)


class ReportPinInput(InputModel):
    revision: str | None = Field(default=None, max_length=200)
    offline: bool = False


ReportStatus = Literal["pinned", "newer", "missing", "unversioned"]


class ReportRevision(BaseModel):
    kind: str
    id: str
    ref: str | None = None
    date: str | None = None
    source: Literal["observed", "explicit"] | None = None
    verified: bool = True
    observed_at: str | None = None


class ReportFetch(BaseModel):
    kind: Literal["command", "link"]
    value: str


class ReportItem(BaseModel):
    entity: ChangeEntity
    role: Literal["paper", "code", "model", "dataset", "note", "decision"]
    status: ReportStatus
    missing_reason: Literal["not_pinned", "not_seen", "not_imported", "manual"] | None = None
    revision: ReportRevision | None = None
    latest: ReportRevision | None = None
    pinned_at: str | None = None
    fetch: ReportFetch | None = None


class ReportCounts(BaseModel):
    items: int
    pinned: int
    newer: int
    missing: int
    unversioned: int


class ReportExportRecord(BaseModel):
    id: str
    collection_id: str
    created_at: str
    json_sha256: str
    markdown_sha256: str
    item_count: int
    missing_count: int


class BundleInput(InputModel):
    include_raw: bool = False


class BundleRecord(BaseModel):
    id: str
    collection_id: str
    created_at: str
    manifest_sha256: str
    item_count: int
    missing_count: int
    raw_included: bool


class BundleMissing(BaseModel):
    id: str
    name: str
    type: str


class BundleCreated(BaseModel):
    bundle: BundleRecord
    filename: str
    data_base64: str
    missing: list[BundleMissing]


class ReportSummary(BaseModel):
    id: str
    title: str
    description: str
    updated_at: str
    counts: ReportCounts
    last_export_at: str | None = None


class ReportDetail(BaseModel):
    id: str
    title: str
    description: str
    redirected_from: str | None = None
    items: list[ReportItem]
    counts: ReportCounts
    exports: list[ReportExportRecord]
    bundles: list[BundleRecord] = []


class ReportExport(BaseModel):
    export: ReportExportRecord
    markdown: str
    json_text: str


class ReportRefresh(BaseModel):
    report_id: str
    entity_ids: list[str]
    job_ids: list[str]


class JobAccepted(BaseModel):
    id: str
    state: str


class JobSummary(BaseModel):
    id: str
    mode: str
    state: str
    created_at: str
    updated_at: str
    target_count: int = 0
    failed_count: int = 0
    first_input: str | None = None


class JobDetail(BaseModel):
    id: str
    state: str
    mode: str
    targets: list[dict[str, Any]]
    events: list[dict[str, Any]] = Field(default_factory=list)


Scope = Literal["project", "related", "vault"]
ProjectRole = Literal["source", "reference", "output"]
ProjectColor = Literal["blue", "green", "amber", "purple", "rose", "teal", "slate"]
ExperimentStatus = Literal["planned", "running", "completed", "failed"]


class ProjectCounts(BaseModel):
    members: int
    research: int
    decisions: int
    experiments: int
    reading: int


class ProjectSummary(BaseModel):
    id: str
    name: str
    goal: str
    status: Literal["active", "archived"]
    color: str
    sort_order: int
    archived_at: str | None = None
    created_at: str
    updated_at: str
    last_activity_at: str | None = None
    counts: ProjectCounts


class ProjectList(BaseModel):
    items: list[ProjectSummary]
    archived_count: int


class ProjectInput(InputModel):
    name: str = Field(min_length=1, max_length=200)
    goal: str | None = Field(default=None, max_length=5000)
    color: ProjectColor | None = None


class ProjectEdit(InputModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    goal: str | None = Field(default=None, max_length=5000)
    color: ProjectColor | None = None


class ProjectArchive(InputModel):
    archived: bool


class Membership(BaseModel):
    entity_id: str
    role: ProjectRole | None = None
    note: str = ""
    tags: list[str] = Field(default_factory=list)
    added_at: str
    added_by: str


class ProjectRef(BaseModel):
    id: str
    name: str
    status: str | None = None
    color: str | None = None


class EntityMembership(Membership):
    project: ProjectRef


class MembersInput(InputModel):
    entity_ids: list[str] = Field(min_length=1, max_length=200)
    role: ProjectRole | None = None
    note: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=20)


class MemberEdit(InputModel):
    role: ProjectRole | None = None
    clear_role: bool = False
    note: str | None = Field(default=None, max_length=5000)
    tags: list[str] | None = Field(default=None, max_length=20)


class MemberRemove(InputModel):
    reason: str | None = Field(default=None, max_length=5000)


class MembersAdded(BaseModel):
    project: ProjectSummary
    added: list[str]
    already: list[str]


class MemberRemoved(BaseModel):
    project: ProjectSummary
    removed: str


class ProjectItem(BaseModel):
    id: str
    type_key: str
    name: str
    description: str = ""
    canonical_url: str | None = None
    in_project: bool
    membership: Membership | None = None
    status: QueueStatus | None = None


class ProjectItems(BaseModel):
    items: list[ProjectItem]
    total: int
    outside: int
    scope: Scope
    panel: Literal["research", "reading"]
    counts: dict[str, int] | None = None
    limit: int
    offset: int


class TimelineEntity(BaseModel):
    id: str
    type_key: str | None = None
    name: str


class TimelineEntry(BaseModel):
    type: Literal["event", "change"]
    seq: int | None = None
    kind: str
    at: str
    actor: str
    entity: TimelineEntity | None = None
    payload: dict[str, Any]


class Timeline(BaseModel):
    items: list[TimelineEntry]
    total: int
    next: int | None = None


class MetricRow(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    value: float | int | str
    unit: str = Field(default="", max_length=40)


class ExperimentSummary(BaseModel):
    id: str
    title: str
    status: ExperimentStatus
    objective: str
    result: str
    metrics: list[MetricRow]
    created_at: str
    updated_at: str


class CodeRefInput(InputModel):
    repository_id: str | None = Field(default=None, max_length=100)
    commit: str | None = Field(default=None, max_length=64)


class ExperimentInput(InputModel):
    title: str = Field(min_length=1, max_length=300)
    project: str | None = Field(default=None, max_length=200)
    objective: str | None = Field(default=None, max_length=20000)
    hypothesis: str | None = Field(default=None, max_length=20000)
    setup: str | None = Field(default=None, max_length=20000)
    environment: str | None = Field(default=None, max_length=20000)
    result: str | None = Field(default=None, max_length=20000)
    conclusion: str | None = Field(default=None, max_length=20000)
    status: ExperimentStatus | None = None
    metrics: list[MetricRow] | None = Field(default=None, max_length=50)
    artifacts: list[str] | None = Field(default=None, max_length=50)
    code_ref: CodeRefInput | None = None
    uses: list[str] = Field(default_factory=list, max_length=50)


class ExperimentEdit(InputModel):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    objective: str | None = Field(default=None, max_length=20000)
    hypothesis: str | None = Field(default=None, max_length=20000)
    setup: str | None = Field(default=None, max_length=20000)
    environment: str | None = Field(default=None, max_length=20000)
    result: str | None = Field(default=None, max_length=20000)
    conclusion: str | None = Field(default=None, max_length=20000)
    status: ExperimentStatus | None = None
    metrics: list[MetricRow] | None = Field(default=None, max_length=50)
    artifacts: list[str] | None = Field(default=None, max_length=50)
    code_ref: CodeRefInput | None = None
    uses: list[str] = Field(default_factory=list, max_length=50)


class Brief(BaseModel):
    id: str
    type_key: str
    name: str
    canonical_url: str | None = None


class CodeRef(BaseModel):
    repository: Brief | None = None
    commit: str | None = None


class ExperimentDetail(ExperimentSummary):
    hypothesis: str
    setup: str
    environment: str
    conclusion: str
    derived_result: bool
    artifacts: list[str]
    code_ref: CodeRef | None = None
    uses: list[Brief]
    projects: list[ProjectRef]


class ExperimentList(BaseModel):
    items: list[ExperimentSummary]
    total: int
    counts: dict[str, int]


class ProjectDecision(DecisionSummary):
    membership: Membership


class ProjectHome(BaseModel):
    project: ProjectSummary
    decisions: list[ProjectDecision]
    experiments: list[ExperimentSummary]
    timeline: Timeline


# Browser extension capture (0.6). Every model here is all the extension can see.

class PairInput(InputModel):
    code: str = Field(min_length=1, max_length=20)
    name: str = Field(default="Browser extension", max_length=80)


class PairResult(BaseModel):
    token: str
    id: str
    name: str


class CaptureStatus(BaseModel):
    ok: bool
    version: str
    extension: str


class CaptureProject(BaseModel):
    id: str
    name: str
    color: str


class CheckInput(InputModel):
    url: str = Field(min_length=1, max_length=2048)


class CheckResult(BaseModel):
    url: str
    type: str
    kind: str
    saved: bool
    entity_id: str | None = None
    name: str | None = None
    projects: list[CaptureProject]
    pending: bool


class SaveInput(InputModel):
    url: str = Field(min_length=1, max_length=2048)
    title: str = Field(default="", max_length=2000)
    project: str = Field(min_length=1, max_length=200)
    note: str = Field(default="", max_length=20000)
    highlight: str = Field(default="", max_length=20000)
    queue: bool | None = None


class SaveProject(BaseModel):
    id: str
    name: str


class SaveResult(BaseModel):
    outcome: Literal["added", "existing", "importing"]
    entity_id: str | None = None
    job_id: str | None = None
    added_to_project: bool
    queued: bool
    url: str
    type: str
    kind: str
    note_ids: list[str]
    project: SaveProject


class PairingCode(BaseModel):
    code: str
    expires_in: int


class ExtensionToken(BaseModel):
    id: str
    name: str
    created_at: str
    last_used_at: str | None = None
    revoked_at: str | None = None


class EmptyInput(InputModel):
    pass


EXTENSION_ORIGIN = re.compile(r"chrome-extension://[a-p]{32}|moz-extension://[0-9a-f-]{36}")


def _extension_origins() -> frozenset[str] | None:
    """DEVOS_EXTENSION_ORIGINS pins the extension origins Devos accepts (comma-separated). Unset, any
    Chrome or Firefox extension origin may call the capture routes, and the paired token is the check."""
    raw = os.environ.get("DEVOS_EXTENSION_ORIGINS", "").strip()
    return frozenset(o.strip().rstrip("/") for o in raw.split(",") if o.strip()) if raw else None


def create_app(vault_path: str | Path, *, transport: Transport | None = None, run_worker: bool = True) -> FastAPI:
    path = Path(vault_path).expanduser().resolve()
    runner = JobRunner(path, transport=transport)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        initial = SQLiteStore(path, create=True)
        initial.close()
        if run_worker:
            runner.start()
        yield
        if run_worker:
            await asyncio.to_thread(runner.stop)

    app = FastAPI(title="Devos local vault", version=__version__, lifespan=lifespan,
                  docs_url=None, redoc_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]"])

    pinned_origins = _extension_origins()

    def extension_origin(origin: str | None) -> bool:
        if not origin or not EXTENSION_ORIGIN.fullmatch(origin):
            return False
        return pinned_origins is None or origin in pinned_origins

    @app.middleware("http")
    async def local_boundary(request: Request, call_next):
        origin = request.headers.get("origin")
        # The extension's narrow door: only /api/capture/* accepts an extension origin, and every
        # capture route except pairing also needs a paired token. Every other route stays same-origin.
        capture = request.url.path.startswith("/api/capture/")
        from_extension = capture and extension_origin(origin)
        if from_extension:
            if request.method == "OPTIONS":
                return Response(status_code=204, headers={
                    "Access-Control-Allow-Origin": origin or "", "Access-Control-Allow-Methods": "GET, POST",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type", "Access-Control-Max-Age": "600",
                    "Vary": "Origin"})
        elif capture and origin is None:
            pass  # Not a browser page: a page's cross-origin fetch always carries Origin. The token still applies.
        elif request.headers.get("sec-fetch-site") == "cross-site" or (origin and urlsplit(origin).netloc != request.headers.get("host")):
            return JSONResponse({"error": {"code": "origin_denied", "message": "Use the local Devos browser tab."}}, status_code=403)
        if request.method in {"POST", "PATCH", "PUT", "DELETE"}:
            json_body = request.headers.get("content-type", "").startswith("application/json")
            if not json_body or (not capture and request.headers.get("x-devos-request") != "1"):
                return JSONResponse({"error": {"code": "invalid_request", "message": "JSON and X-Devos-Request headers are required."}}, status_code=403)
            limit = 100_000 if capture else 1_000_000
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > limit:
                    return JSONResponse({"error": {"code": "too_large", "message": f"Request exceeds {limit // 1000} KB."}}, status_code=413)
            request._body = bytes(body)
        response = await call_next(request)
        if from_extension:
            response.headers["Access-Control-Allow-Origin"] = origin or ""
            response.headers["Vary"] = "Origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(DevosError)
    async def domain_error(request: Request, exc: DevosError):
        status = {"not_found": 404, "unauthorized": 401, "pairing_failed": 403}.get(exc.code, 400)
        return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=status)

    def with_vault(operation: Callable[[VaultService], Any]) -> Any:
        store = SQLiteStore(path)
        try:
            return operation(VaultService(store))
        finally:
            store.close()

    @app.get("/api/overview", response_model=Overview, operation_id="overview")
    def overview():
        return with_vault(lambda service: service.overview())

    @app.get("/api/types", operation_id="types")
    def types() -> dict[str, list[str]]:
        return {"entities": list(ENTITY_TYPES), "manual": list(MANUAL_ADD_TYPES), "relations": list(RELATIONS), "adapters": ["github", "arxiv", "huggingface", "pypi"]}

    @app.get("/api/entities", response_model=EntityPage, operation_id="entities")
    def entities(q: str = Query(default="", max_length=500), type: str | None = None,
                 limit: int = Query(default=30, ge=1, le=100), offset: int = Query(default=0, ge=0),
                 project: str | None = None, scope: Scope = "vault"):
        return with_vault(lambda service: service.browse(query=q, entity_type=type, limit=limit, offset=offset,
                                                         project=project, scope=scope))

    @app.get("/api/entities/{entity_id}", response_model=EntityDetail, operation_id="entity")
    def entity(entity_id: str, provenance: bool = True):
        return with_vault(lambda service: service.show(entity_id, provenance=provenance))

    @app.post("/api/entities", response_model=EntityDetail, status_code=201, operation_id="add_entity")
    def add_entity(body: EntityInput):
        return with_vault(lambda service: service.add(body.type, body.name, description=body.description, url=body.url, body=body.body))

    @app.patch("/api/entities/{entity_id}", response_model=EntityDetail, operation_id="edit_entity")
    def edit_entity(entity_id: str, body: EntityEdit):
        return with_vault(lambda service: service.edit(entity_id, body.model_dump(exclude_unset=True)))

    @app.post("/api/links", response_model=Relation, status_code=201, operation_id="link")
    def link(body: LinkInput):
        return with_vault(lambda service: service.link(body.subject, body.relation, body.object, body.qualifiers))

    @app.get("/api/graph", response_model=GraphData, operation_id="graph")
    def graph(root: str | None = None, limit: int = Query(default=80, ge=1, le=200), project: str | None = None,
              scope: Scope = "related"):
        return with_vault(lambda service: service.graph(root=root, limit=limit, project=project, scope=scope))

    @app.get("/api/impact/{entity_id}", response_model=ImpactData, operation_id="impact")
    def impact(entity_id: str, depth: int = Query(default=3, ge=1, le=6),
               limit: int = Query(default=100, ge=1, le=200)):
        return with_vault(lambda service: service.impact(entity_id, depth=depth, limit=limit))

    @app.get("/api/entities/{entity_id}/trail", response_model=Trail, operation_id="trail")
    def trail(entity_id: str, depth: int = Query(default=3, ge=1, le=6),
              limit: int = Query(default=100, ge=1, le=200)):
        return with_vault(lambda service: NavigatorService(service.store).trail(entity_id, depth=depth, limit=limit))

    @app.post("/api/entities/{entity_id}/discover", response_model=DiscoverResult, operation_id="discover")
    def discover(entity_id: str, body: DiscoverInput):
        return with_vault(lambda service: NavigatorService(service.store, transport=transport).discover(
            entity_id, kinds=tuple(dict.fromkeys(body.kinds)), limit=body.limit, offline=body.offline))

    @app.get("/api/jobs", response_model=list[JobSummary], operation_id="jobs")
    def jobs():
        return with_vault(lambda service: service.jobs())

    @app.post("/api/jobs", response_model=JobAccepted, status_code=202, operation_id="ingest")
    def ingest(body: IngestInput):
        store = SQLiteStore(path)
        try:
            job_id = IngestService(store, transport=transport).enqueue(**body.model_dump())
        finally:
            store.close()
        runner.wake()
        return {"id": job_id, "state": "pending"}

    @app.get("/api/jobs/{job_id}", response_model=JobDetail, operation_id="job")
    def job(job_id: str):
        return with_vault(lambda service: service.job(job_id))

    @app.post("/api/jobs/{job_id}/resume", response_model=JobDetail, operation_id="resume_job")
    def resume_job(job_id: str):
        result = with_vault(lambda service: service.job(job_id))
        runner.wake()
        return result

    @app.post("/api/jobs/{job_id}/cancel", response_model=JobDetail, operation_id="cancel_job")
    def cancel_job(job_id: str):
        return with_vault(lambda service: service.cancel_job(job_id))

    @app.get("/api/jobs/{job_id}/events", operation_id="job_events")
    async def events(job_id: str, request: Request, after: int = Query(default=0, ge=0)):
        with_vault(lambda service: service.job(job_id))
        try:
            cursor = max(after, int(request.headers.get("last-event-id", "0")))
        except ValueError:
            cursor = after

        async def stream():
            nonlocal cursor
            while not await request.is_disconnected():
                current = with_vault(lambda service: service.job(job_id))
                for event in current["events"]:
                    if event["sequence"] > cursor:
                        cursor = event["sequence"]
                        yield f"id: {cursor}\nevent: progress\ndata: {json.dumps(event)}\n\n"
                if current["state"] in {"complete", "partial", "failed", "canceled"}:
                    yield f"event: done\ndata: {json.dumps({'state': current['state']})}\n\n"
                    return
                yield ": keepalive\n\n"
                await asyncio.sleep(1)
        return StreamingResponse(stream(), media_type="text/event-stream", headers={"X-Accel-Buffering": "no"})

    @app.get("/api/export", operation_id="export_vault")
    def export_vault(include_raw: bool = False):
        return JSONResponse(with_vault(lambda service: service.export(include_raw=include_raw)),
                            headers={"Content-Disposition": 'attachment; filename="devos-vault.json"'})

    @app.get("/api/reviews", operation_id="reviews", response_model=list[Review])
    def reviews(state: Literal["open", "resolved", "all"] = "open"):
        return with_vault(lambda service: ReviewService(service.store).list_reviews(state=state))

    @app.get("/api/reviews/{review_id}", operation_id="review", response_model=ReviewDetail)
    def review(review_id: str):
        return with_vault(lambda service: ReviewService(service.store).show(review_id))

    @app.post("/api/reviews/{review_id}/resolve", operation_id="resolve_review", response_model=ReviewDetail)
    def resolve_review(review_id: str, body: ReviewResolution):
        return with_vault(lambda service: ReviewService(service.store).resolve(
            review_id, body.decision, survivor=body.survivor, reason=body.reason))

    @app.get("/api/queue", operation_id="queue", response_model=QueuePage)
    def queue(state: list[QueueState] = Query(default=["reading", "to_read"]), type: str | None = None,
              limit: int = Query(default=50, ge=1, le=200), project: str | None = None, scope: Scope = "project"):
        def listed(service: VaultService) -> dict[str, Any]:
            scoped = None
            if project:
                found = ProjectService(service.store)
                scoped = found.scoped_ids(found.resolve(project), scope)
            return ReadingQueue(service.store).list(states=tuple(dict.fromkeys(state)), entity_type=type, limit=limit,
                                                    entity_ids=scoped)
        return with_vault(listed)

    @app.put("/api/queue/{entity_id}", operation_id="set_queue_status", response_model=QueueItem)
    def set_queue_status(entity_id: str, body: QueueInput):
        return with_vault(lambda service: ReadingQueue(service.store).set(entity_id, body.state, priority=body.priority))

    @app.delete("/api/queue/{entity_id}", operation_id="remove_from_queue", response_model=QueueItem)
    def remove_from_queue(entity_id: str):
        return with_vault(lambda service: ReadingQueue(service.store).remove(entity_id))

    @app.get("/api/changes", operation_id="changes", response_model=ChangePage)
    def changes(state: list[ChangeState] = Query(default=["unread", "seen"]),
                significance: Literal["major", "minor"] | None = None, entity: str | None = None,
                limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0),
                project: str | None = None, scope: Scope = "project"):
        def listed(service: VaultService) -> dict[str, Any]:
            within = None
            if project:
                within = scope_clause(ProjectService(service.store).resolve(project), scope, "c.entity_id")
            return ChangeService(service.store).list_changes(
                states=tuple(dict.fromkeys(state)), significance=significance, entity_id=entity, limit=limit,
                offset=offset, within=within)
        return with_vault(listed)

    @app.get("/api/changes/{change_id}", operation_id="change", response_model=ChangeDetail)
    def change(change_id: str, mark_seen: bool = False):
        return with_vault(lambda service: ChangeService(service.store).show(change_id, mark_seen=mark_seen))

    @app.post("/api/changes/{change_id}/state", operation_id="set_change_state", response_model=ChangesUpdated)
    def set_change_state(change_id: str, body: ChangeStateInput):
        return with_vault(lambda service: ChangeService(service.store).set_state([change_id], body.state))

    @app.post("/api/changes/mark-all-seen", operation_id="mark_all_changes_seen", response_model=ChangesUpdated)
    def mark_all_changes_seen():
        return with_vault(lambda service: ChangeService(service.store).mark_all_seen())

    @app.get("/api/entities/{entity_id}/watch", operation_id="watch_status", response_model=WatchStatus)
    def watch_status(entity_id: str):
        return with_vault(lambda service: WatchService(service.store).get(entity_id))

    @app.put("/api/entities/{entity_id}/watch", operation_id="set_watch", response_model=WatchStatus)
    def set_watch(entity_id: str, body: WatchInput):
        def apply(service: VaultService) -> dict[str, Any]:
            watches = WatchService(service.store)
            if body.watched:
                return watches.watch(entity_id, interval=body.interval_days * 86400 if body.interval_days else None)
            if watches.get(entity_id)["watched"]:
                return watches.unwatch(entity_id)
            return watches.get(entity_id)
        result = with_vault(apply)
        runner.wake()
        return result

    def decisions(operation: Callable[[DecisionService], Any]) -> Any:
        return with_vault(lambda service: operation(DecisionService(service.store)))

    @app.get("/api/decisions", operation_id="decisions", response_model=DecisionPage)
    def list_decisions(status: list[DecisionStatus] = Query(default=["needs_review", "active"]),
                       entity: str | None = None, limit: int = Query(default=50, ge=1, le=200),
                       offset: int = Query(default=0, ge=0)):
        return decisions(lambda service: service.list_decisions(
            statuses=tuple(dict.fromkeys(status)), entity_id=entity, limit=limit, offset=offset))

    @app.post("/api/decisions", operation_id="create_decision", response_model=DecisionDetail, status_code=201)
    def create_decision(body: DecisionInput):
        return decisions(lambda service: service.create(
            body.title, context=body.context, outcome=body.outcome, chosen=body.chosen, rejected=body.rejected,
            evidence=[item.model_dump() for item in body.evidence],
            local_evidence=[item.model_dump() for item in body.local_evidence], project=body.project))

    @app.get("/api/decisions/{decision_id}", operation_id="decision", response_model=DecisionDetail)
    def decision(decision_id: str):
        return decisions(lambda service: service.show(decision_id))

    @app.patch("/api/decisions/{decision_id}", operation_id="edit_decision", response_model=DecisionDetail)
    def edit_decision(decision_id: str, body: DecisionEdit):
        return decisions(lambda service: service.edit(decision_id, title=body.title, context=body.context,
                                                      outcome=body.outcome))

    @app.post("/api/decisions/{decision_id}/status", operation_id="set_decision_status", response_model=DecisionDetail)
    def set_decision_status(decision_id: str, body: DecisionStatusInput):
        return decisions(lambda service: service.reaffirm(decision_id) if body.action == "reaffirm"
                         else service.retire(decision_id))

    @app.put("/api/decisions/{decision_id}/options", operation_id="set_decision_option", response_model=DecisionDetail)
    def set_decision_option(decision_id: str, body: DecisionOptionInput):
        return decisions(lambda service: service.set_option(decision_id, body.entity_id, body.kind))

    @app.delete("/api/decisions/{decision_id}/options/{entity_id}", operation_id="remove_decision_option",
                response_model=DecisionDetail)
    def remove_decision_option(decision_id: str, entity_id: str):
        return decisions(lambda service: service.remove_option(decision_id, entity_id))

    @app.post("/api/decisions/{decision_id}/evidence", operation_id="add_decision_evidence",
              response_model=DecisionDetail)
    def add_decision_evidence(decision_id: str, body: EvidencePin):
        return decisions(lambda service: service.add_evidence(decision_id, body.claim_id, role=body.role, note=body.note))

    @app.post("/api/decisions/{decision_id}/local-evidence", operation_id="add_local_evidence",
              response_model=DecisionDetail)
    def add_local_evidence(decision_id: str, body: LocalEvidence):
        return decisions(lambda service: service.add_local_evidence(decision_id, body.text, role=body.role,
                                                                    note=body.note))

    @app.delete("/api/decisions/{decision_id}/evidence/{claim_id}", operation_id="remove_decision_evidence",
                response_model=DecisionDetail)
    def remove_decision_evidence(decision_id: str, claim_id: str):
        return decisions(lambda service: service.remove_evidence(decision_id, claim_id))

    @app.get("/api/entities/{entity_id}/evidence-options", operation_id="evidence_options",
             response_model=EvidenceOptions)
    def evidence_options(entity_id: str):
        return decisions(lambda service: service.evidence_options(entity_id))

    @app.get("/api/entities/{entity_id}/decisions", operation_id="entity_decisions",
             response_model=list[DecisionSummary])
    def entity_decisions(entity_id: str):
        return decisions(lambda service: service.decisions_for(entity_id))

    def reports(operation: Callable[[ReportService], Any]) -> Any:
        return with_vault(lambda service: operation(ReportService(service.store, transport=transport)))

    @app.get("/api/reports", operation_id="reports", response_model=list[ReportSummary])
    def list_reports():
        return reports(lambda service: service.list_reports())

    @app.post("/api/reports", operation_id="create_report", response_model=ReportDetail, status_code=201)
    def create_report(body: ReportInput):
        return reports(lambda service: service.create(body.title, description=body.description))

    @app.get("/api/reports/{report_id}", operation_id="report", response_model=ReportDetail)
    def report(report_id: str):
        return reports(lambda service: service.show(report_id))

    @app.put("/api/reports/{report_id}/items", operation_id="add_report_items", response_model=ReportDetail)
    def add_report_items(report_id: str, body: ReportItemsInput):
        return reports(lambda service: service.add(report_id, body.entity_ids, revision=body.revision))

    @app.put("/api/reports/{report_id}/items/{entity_id}", operation_id="pin_report_item", response_model=ReportDetail)
    def pin_report_item(report_id: str, entity_id: str, body: ReportPinInput):
        return reports(lambda service: service.pin(report_id, entity_id, revision=body.revision, offline=body.offline))

    @app.delete("/api/reports/{report_id}/items/{entity_id}", operation_id="remove_report_item",
                response_model=ReportDetail)
    def remove_report_item(report_id: str, entity_id: str):
        return reports(lambda service: service.remove(report_id, entity_id))

    @app.post("/api/reports/{report_id}/pin-observed", operation_id="pin_report_observed", response_model=ReportDetail)
    def pin_report_observed(report_id: str):
        return reports(lambda service: service.pin_observed(report_id))

    @app.post("/api/reports/{report_id}/refresh", operation_id="refresh_report", response_model=ReportRefresh)
    def refresh_report(report_id: str):
        result = reports(lambda service: service.refresh_missing(report_id))
        if result["job_ids"]:
            runner.wake()
        return result

    @app.post("/api/reports/{report_id}/export", operation_id="export_report", response_model=ReportExport)
    def export_report(report_id: str):
        return reports(lambda service: service.export(report_id))

    @app.post("/api/reports/{report_id}/bundle", operation_id="create_bundle", response_model=BundleCreated)
    def create_bundle(report_id: str, body: BundleInput):
        def build(service: VaultService) -> dict[str, Any]:
            made = BundleService(service.store).create(report_id, include_raw=body.include_raw)
            return {"bundle": made["bundle"], "filename": made["filename"],
                    "data_base64": base64.b64encode(made["data"]).decode("ascii"),
                    "missing": made["manifest"]["missing"]}
        return with_vault(build)

    def run_import(operation: Callable[[ImportService], dict[str, Any]]) -> dict[str, Any]:
        store = SQLiteStore(path)
        try:
            result = operation(ImportService(store, transport=transport))
        finally:
            store.close()
        if result["job_id"]:
            runner.wake()
        return result

    @app.post("/api/imports/github-stars", operation_id="import_github_stars", response_model=ImportResult,
              status_code=202)
    def import_github_stars(body: StarsImport):
        return run_import(lambda importer: importer.github_stars(
            body.user, limit=body.limit, offline=body.offline, queue=body.queue, priority=body.priority,
            project=body.project))

    @app.post("/api/imports/bibtex", operation_id="import_bibtex", response_model=ImportResult, status_code=202)
    def import_bibtex(body: BibtexImport):
        return run_import(lambda importer: importer.bibtex(
            body.text, offline=body.offline, add_unmatched=body.add_unmatched, queue=body.queue,
            priority=body.priority, project=body.project))

    def projects(operation: Callable[[ProjectService], Any]) -> Any:
        return with_vault(lambda service: operation(ProjectService(service.store)))

    @app.get("/api/projects", operation_id="projects", response_model=ProjectList)
    def list_projects(include_archived: bool = False):
        return projects(lambda service: service.list_projects(include_archived=include_archived))

    @app.post("/api/projects", operation_id="create_project", response_model=ProjectSummary, status_code=201)
    def create_project(body: ProjectInput):
        return projects(lambda service: service.create(body.name, goal=body.goal, color=body.color))

    @app.get("/api/projects/{project_id}", operation_id="project", response_model=ProjectHome)
    def project_home(project_id: str):
        return projects(lambda service: service.home(project_id))

    @app.patch("/api/projects/{project_id}", operation_id="edit_project", response_model=ProjectSummary)
    def edit_project(project_id: str, body: ProjectEdit):
        return projects(lambda service: service.edit(project_id, name=body.name, goal=body.goal, color=body.color))

    @app.post("/api/projects/{project_id}/archive", operation_id="archive_project", response_model=ProjectSummary)
    def archive_project(project_id: str, body: ProjectArchive):
        return projects(lambda service: service.archive(project_id, archived=body.archived))

    @app.get("/api/projects/{project_id}/items", operation_id="project_items", response_model=ProjectItems)
    def project_items(project_id: str, scope: Scope = "project", panel: Literal["research", "reading"] = "research",
                      q: str = Query(default="", max_length=500), type: str | None = None,
                      limit: int = Query(default=50, ge=1, le=200), offset: int = Query(default=0, ge=0)):
        return projects(lambda service: service.items(project_id, scope=scope, panel=panel, query=q,
                                                      entity_type=type, limit=limit, offset=offset))

    @app.put("/api/projects/{project_id}/members", operation_id="add_project_members", response_model=MembersAdded)
    def add_project_members(project_id: str, body: MembersInput):
        return projects(lambda service: service.add(project_id, body.entity_ids, role=body.role, note=body.note,
                                                    tags=body.tags))

    @app.patch("/api/projects/{project_id}/members/{entity_id}", operation_id="edit_project_member",
               response_model=EntityMembership)
    def edit_project_member(project_id: str, entity_id: str, body: MemberEdit):
        return projects(lambda service: service.update_member(project_id, entity_id, role=body.role, note=body.note,
                                                              tags=body.tags, clear_role=body.clear_role))

    @app.delete("/api/projects/{project_id}/members/{entity_id}", operation_id="remove_project_member",
                response_model=MemberRemoved)
    def remove_project_member(project_id: str, entity_id: str, body: MemberRemove):
        return projects(lambda service: service.remove(project_id, entity_id, reason=body.reason))

    @app.get("/api/projects/{project_id}/timeline", operation_id="project_timeline", response_model=Timeline)
    def project_timeline(project_id: str, limit: int = Query(default=50, ge=1, le=200),
                         before: int | None = Query(default=None, ge=0)):
        return projects(lambda service: service.timeline(project_id, limit=limit, before=before))

    @app.get("/api/entities/{entity_id}/projects", operation_id="entity_projects",
             response_model=list[EntityMembership])
    def entity_projects(entity_id: str):
        return projects(lambda service: service.memberships(entity_id))

    def experiments(operation: Callable[[ExperimentService], Any]) -> Any:
        return with_vault(lambda service: operation(ExperimentService(service.store)))

    def experiment_fields(body: ExperimentInput | ExperimentEdit) -> dict[str, Any]:
        fields = body.model_dump(exclude_unset=True, exclude={"title", "project", "uses", "status"})
        if "status" in body.model_fields_set:
            fields["run_status"] = body.status
        if "code_ref" in fields:
            fields["code_ref"] = {k: v for k, v in (fields["code_ref"] or {}).items() if v} or {}
        return fields

    @app.get("/api/experiments", operation_id="experiments", response_model=ExperimentList)
    def list_experiments(project: str | None = None, status: ExperimentStatus | None = None,
                         limit: int = Query(default=50, ge=1, le=200)):
        return experiments(lambda service: service.list_experiments(project=project, status=status, limit=limit))

    @app.post("/api/experiments", operation_id="create_experiment", response_model=ExperimentDetail, status_code=201)
    def create_experiment(body: ExperimentInput):
        return experiments(lambda service: service.create(body.title, project=body.project, uses=body.uses,
                                                          **experiment_fields(body)))

    @app.get("/api/experiments/{experiment_id}", operation_id="experiment", response_model=ExperimentDetail)
    def experiment(experiment_id: str):
        return experiments(lambda service: service.show(experiment_id))

    @app.patch("/api/experiments/{experiment_id}", operation_id="edit_experiment", response_model=ExperimentDetail)
    def edit_experiment(experiment_id: str, body: ExperimentEdit):
        return experiments(lambda service: service.update(experiment_id, title=body.title, uses=body.uses,
                                                          **experiment_fields(body)))

    # Browser extension: the capture routes (token) and the web app's pairing controls (same origin).

    def capture(operation: Callable[[CaptureService], Any], request: Request | None = None) -> Any:
        def run(service: VaultService) -> Any:
            captures = CaptureService(service.store)
            if request is not None:
                header = request.headers.get("authorization", "")
                captures.authenticate(header[7:].strip() if header.lower().startswith("bearer ") else None)
            return operation(captures)
        return with_vault(run)

    @app.post("/api/capture/pair", operation_id="capture_pair", response_model=PairResult)
    def capture_pair(body: PairInput):
        return capture(lambda service: service.pair(body.code, body.name))

    @app.get("/api/capture/status", operation_id="capture_status", response_model=CaptureStatus)
    def capture_status(request: Request):
        return capture(lambda service: {"ok": True, "version": __version__, "extension": "1"}, request)

    @app.get("/api/capture/projects", operation_id="capture_projects", response_model=list[CaptureProject])
    def capture_projects(request: Request):
        return capture(lambda service: service.projects(), request)

    @app.post("/api/capture/check", operation_id="capture_check", response_model=CheckResult)
    def capture_check(body: CheckInput, request: Request):
        return capture(lambda service: service.check(body.url), request)

    @app.post("/api/capture/save", operation_id="capture_save", response_model=SaveResult, status_code=201)
    def capture_save(body: SaveInput, request: Request):
        result = capture(lambda service: service.save(body.url, title=body.title, project=body.project,
                                                      note=body.note, highlight=body.highlight,
                                                      queue=body.queue), request)
        if result["job_id"]:
            runner.wake()
        return result

    @app.post("/api/extension/pairing-code", operation_id="extension_pairing_code", response_model=PairingCode)
    def extension_pairing_code(body: EmptyInput):
        return capture(lambda service: service.create_pairing_code())

    @app.get("/api/extension/tokens", operation_id="extension_tokens", response_model=list[ExtensionToken])
    def extension_tokens():
        return capture(lambda service: service.tokens())

    @app.post("/api/extension/tokens/{token_id}/revoke", operation_id="revoke_extension_token",
              response_model=ExtensionToken)
    def revoke_extension_token(token_id: str, body: EmptyInput):
        return capture(lambda service: service.revoke(token_id))

    static = Path(str(files("devos").joinpath("web_dist")))
    if (static / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    def index():
        if not (static / "index.html").is_file():
            return JSONResponse({"error": "Frontend assets are missing. Run npm ci and npm run build in web/."}, status_code=503)
        return FileResponse(static / "index.html")

    return app
