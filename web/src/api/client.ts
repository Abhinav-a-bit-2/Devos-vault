import type { components, paths } from './schema';
export type Entity = components['schemas']['EntityDetail'];
export type Summary = components['schemas']['EntitySummary'];
export type Page = components['schemas']['EntityPage'];
export type Graph = components['schemas']['GraphData'];
export type Impact = components['schemas']['ImpactData'];
export type Stats = components['schemas']['Overview'];
export type Job = components['schemas']['JobDetail'];
export type JobSummary = components['schemas']['JobSummary'];
export type Review = components['schemas']['Review'];
export type ReviewDetail = components['schemas']['ReviewDetail'];
export type QueueItem = components['schemas']['QueueItem'];
export type QueuePage = components['schemas']['QueuePage'];
export type QueueState = components['schemas']['QueueInput']['state'];
export type Priority = NonNullable<components['schemas']['QueueInput']['priority']>;
export type ImportResult = components['schemas']['ImportResult'];
export type ChangeItem = components['schemas']['ChangeItem'];
export type ChangePage = components['schemas']['ChangePage'];
export type ChangeDetail = components['schemas']['ChangeDetail'];
export type ChangeState = components['schemas']['ChangeStateInput']['state'];
export type WatchStatus = components['schemas']['WatchStatus'];
export type Trail = components['schemas']['Trail'];
export type TrailItem = components['schemas']['TrailItem'];
export type TrailLabel = NonNullable<TrailItem['label']>;
export type DiscoverResult = components['schemas']['DiscoverResult'];
export type DecisionSummary = components['schemas']['DecisionSummary'];
export type DecisionPage = components['schemas']['DecisionPage'];
export type DecisionDetail = components['schemas']['DecisionDetail'];
export type DecisionStatus = DecisionSummary['status'];
export type DecisionEvidence = components['schemas']['DecisionEvidence'];
export type EvidenceOptions = components['schemas']['EvidenceOptions'];
export type ClaimView = components['schemas']['ClaimView'];
export type NewDecision = components['schemas']['DecisionInput'];
export type ReportSummary = components['schemas']['ReportSummary'];
export type ReportDetail = components['schemas']['ReportDetail'];
export type ReportItem = components['schemas']['ReportItem'];
export type ReportStatus = ReportItem['status'];
export type ReportExport = components['schemas']['ReportExport'];
export type ReportRefresh = components['schemas']['ReportRefresh'];
export type BundleCreated = components['schemas']['BundleCreated'];
export type ExtensionToken = components['schemas']['ExtensionToken'];
export type Scope = 'project' | 'related' | 'vault';
export type ProjectSummary = components['schemas']['ProjectSummary'];
export type ProjectList = components['schemas']['ProjectList'];
export type ProjectHome = components['schemas']['ProjectHome'];
export type ProjectItem = components['schemas']['ProjectItem'];
export type ProjectItems = components['schemas']['ProjectItems'];
export type ProjectDecision = components['schemas']['ProjectDecision'];
export type Membership = components['schemas']['Membership'];
export type EntityMembership = components['schemas']['EntityMembership'];
export type TimelineEntry = components['schemas']['TimelineEntry'];
export type Timeline = components['schemas']['Timeline'];
export type ExperimentSummary = components['schemas']['ExperimentSummary'];
export type ExperimentDetail = components['schemas']['ExperimentDetail'];
export type ExperimentEdit = components['schemas']['ExperimentEdit'];
export type ProjectColor = NonNullable<components['schemas']['ProjectInput']['color']>;
export type MemberRole = NonNullable<components['schemas']['MemberEdit']['role']>;
export type ExperimentStatus = NonNullable<ExperimentEdit['status']>;
export type MetricRow = components['schemas']['MetricRow'];
export type NewEntity = components['schemas']['EntityInput'];
export type NewJob = Omit<components['schemas']['IngestInput'], 'offline' | 'replay'> & Partial<Pick<components['schemas']['IngestInput'], 'offline' | 'replay'>>;
type ApiPath = keyof paths;

async function request<T>(path: string, method = 'GET', body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, { method, signal, headers: method === 'GET' ? {} : { 'Content-Type': 'application/json', 'X-Devos-Request': '1' }, body: body === undefined ? undefined : JSON.stringify(body) });
  const value = await response.json();
  if (!response.ok) throw new Error(value.error?.message || (Array.isArray(value.detail) ? value.detail.map((item: {msg: string}) => item.msg).join('; ') : 'The request could not be completed.'));
  return value as T;
}
function endpoint(path: ApiPath) { return path; }
const enc = encodeURIComponent;
function inProject(project: string, scope: Scope) { return project ? `&project=${enc(project)}&scope=${scope}` : ''; }
export const api = {
  stats: () => request<Stats>(endpoint('/api/overview')),
  entities: (q = '', type = '', offset = 0, signal?: AbortSignal, project = '', scope: Scope = 'vault') => request<Page>(`${endpoint('/api/entities')}?q=${encodeURIComponent(q)}&limit=30&offset=${offset}${type ? `&type=${encodeURIComponent(type)}` : ''}${inProject(project, scope)}`, 'GET', undefined, signal),
  entity: (id: string) => request<Entity>(`/api/entities/${encodeURIComponent(id)}`),
  add: (body: NewEntity) => request<Entity>(endpoint('/api/entities'), 'POST', body),
  edit: (id: string, body: components['schemas']['EntityEdit']) => request<Entity>(`/api/entities/${encodeURIComponent(id)}`, 'PATCH', body),
  link: (body: components['schemas']['LinkInput']) => request<components['schemas']['Relation']>(endpoint('/api/links'), 'POST', body),
  graph: (root = '', limit = 80, project = '', scope: Scope = 'related') => request<Graph>(`${endpoint('/api/graph')}?limit=${limit}${root ? `&root=${encodeURIComponent(root)}` : ''}${inProject(project, scope)}`),
  impact: (id: string, depth = 3) => request<Impact>(`/api/impact/${encodeURIComponent(id)}?depth=${depth}`),
  jobs: () => request<JobSummary[]>(endpoint('/api/jobs')),
  job: (id: string) => request<Job>(`/api/jobs/${encodeURIComponent(id)}`),
  ingest: (body: NewJob) => request<components['schemas']['JobAccepted']>(endpoint('/api/jobs'), 'POST', {offline:false,replay:false,...body}),
  cancel: (id: string) => request<Job>(`/api/jobs/${encodeURIComponent(id)}/cancel`, 'POST', {}),
  reviews: (state: 'open' | 'resolved' | 'all' = 'open') => request<Review[]>(`${endpoint('/api/reviews')}?state=${state}`),
  review: (id: string) => request<ReviewDetail>(`/api/reviews/${encodeURIComponent(id)}`),
  resolveReview: (id: string, body: components['schemas']['ReviewResolution']) => request<ReviewDetail>(`/api/reviews/${encodeURIComponent(id)}/resolve`, 'POST', body),
  queue: (states: QueueState[], project = '', scope: Scope = 'project') => request<QueuePage>(`${endpoint('/api/queue')}?limit=200&${states.map(state => `state=${state}`).join('&')}${inProject(project, scope)}`),
  setQueue: (id: string, body: components['schemas']['QueueInput']) => request<QueueItem>(`/api/queue/${encodeURIComponent(id)}`, 'PUT', body),
  removeFromQueue: (id: string) => request<QueueItem>(`/api/queue/${encodeURIComponent(id)}`, 'DELETE', {}),
  importStars: (body: components['schemas']['StarsImport']) => request<ImportResult>(endpoint('/api/imports/github-stars'), 'POST', body),
  importBibtex: (body: components['schemas']['BibtexImport']) => request<ImportResult>(endpoint('/api/imports/bibtex'), 'POST', body),
  changes: (states: ChangeState[], major = false) => request<ChangePage>(`${endpoint('/api/changes')}?limit=200&${states.map(state => `state=${state}`).join('&')}${major ? '&significance=major' : ''}`),
  change: (id: string, markSeen = false) => request<ChangeDetail>(`/api/changes/${encodeURIComponent(id)}?mark_seen=${markSeen}`),
  setChangeState: (id: string, state: ChangeState) => request<components['schemas']['ChangesUpdated']>(`/api/changes/${encodeURIComponent(id)}/state`, 'POST', { state }),
  markAllChangesSeen: () => request<components['schemas']['ChangesUpdated']>(endpoint('/api/changes/mark-all-seen'), 'POST', {}),
  watch: (id: string) => request<WatchStatus>(`/api/entities/${encodeURIComponent(id)}/watch`),
  setWatch: (id: string, body: components['schemas']['WatchInput']) => request<WatchStatus>(`/api/entities/${encodeURIComponent(id)}/watch`, 'PUT', body),
  trail: (id: string, depth = 3) => request<Trail>(`/api/entities/${encodeURIComponent(id)}/trail?depth=${depth}`),
  discover: (id: string, body: components['schemas']['DiscoverInput'] = { kinds: ['model', 'dataset'], limit: 20, offline: false }) => request<DiscoverResult>(`/api/entities/${encodeURIComponent(id)}/discover`, 'POST', body),
  decisions: (statuses: DecisionStatus[]) => request<DecisionPage>(`${endpoint('/api/decisions')}?limit=200&${statuses.map(status => `status=${status}`).join('&')}`),
  decision: (id: string) => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}`),
  createDecision: (body: NewDecision) => request<DecisionDetail>(endpoint('/api/decisions'), 'POST', body),
  editDecision: (id: string, body: components['schemas']['DecisionEdit']) => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}`, 'PATCH', body),
  setDecisionStatus: (id: string, action: 'reaffirm' | 'retire') => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}/status`, 'POST', { action }),
  setDecisionOption: (id: string, body: components['schemas']['DecisionOptionInput']) => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}/options`, 'PUT', body),
  removeDecisionOption: (id: string, entityId: string) => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}/options/${encodeURIComponent(entityId)}`, 'DELETE', {}),
  addEvidence: (id: string, body: components['schemas']['EvidencePin']) => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}/evidence`, 'POST', body),
  addLocalEvidence: (id: string, body: components['schemas']['LocalEvidence']) => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}/local-evidence`, 'POST', body),
  removeEvidence: (id: string, claimId: string) => request<DecisionDetail>(`/api/decisions/${encodeURIComponent(id)}/evidence/${encodeURIComponent(claimId)}`, 'DELETE', {}),
  evidenceOptions: (id: string) => request<EvidenceOptions>(`/api/entities/${encodeURIComponent(id)}/evidence-options`),
  entityDecisions: (id: string) => request<DecisionSummary[]>(`/api/entities/${encodeURIComponent(id)}/decisions`),
  pairingCode: () => request<components['schemas']['PairingCode']>('/api/extension/pairing-code', 'POST', {}),
  extensionTokens: () => request<ExtensionToken[]>('/api/extension/tokens'),
  revokeExtension: (id: string) => request<ExtensionToken>(`/api/extension/tokens/${encodeURIComponent(id)}/revoke`, 'POST', {}),
  reports: () => request<ReportSummary[]>(endpoint('/api/reports')),
  report: (id: string) => request<ReportDetail>(`/api/reports/${encodeURIComponent(id)}`),
  createReport: (body: components['schemas']['ReportInput']) => request<ReportDetail>(endpoint('/api/reports'), 'POST', body),
  addReportItems: (id: string, entityIds: string[]) => request<ReportDetail>(`/api/reports/${encodeURIComponent(id)}/items`, 'PUT', { entity_ids: entityIds }),
  pinReportItem: (id: string, entityId: string, revision: string | null = null) => request<ReportDetail>(`/api/reports/${encodeURIComponent(id)}/items/${encodeURIComponent(entityId)}`, 'PUT', { revision }),
  removeReportItem: (id: string, entityId: string) => request<ReportDetail>(`/api/reports/${encodeURIComponent(id)}/items/${encodeURIComponent(entityId)}`, 'DELETE', {}),
  pinReportObserved: (id: string) => request<ReportDetail>(`/api/reports/${encodeURIComponent(id)}/pin-observed`, 'POST', {}),
  refreshReport: (id: string) => request<ReportRefresh>(`/api/reports/${encodeURIComponent(id)}/refresh`, 'POST', {}),
  exportReport: (id: string) => request<ReportExport>(`/api/reports/${encodeURIComponent(id)}/export`, 'POST', {}),
  createBundle: (id: string) => request<BundleCreated>(`/api/reports/${encodeURIComponent(id)}/bundle`, 'POST', { include_raw: false }),
  projects: (includeArchived = false) => request<ProjectList>(`${endpoint('/api/projects')}?include_archived=${includeArchived}`),
  projectHome: (id: string) => request<ProjectHome>(`/api/projects/${enc(id)}`),
  createProject: (body: components['schemas']['ProjectInput']) => request<ProjectSummary>(endpoint('/api/projects'), 'POST', body),
  editProject: (id: string, body: components['schemas']['ProjectEdit']) => request<ProjectSummary>(`/api/projects/${enc(id)}`, 'PATCH', body),
  archiveProject: (id: string, archived: boolean) => request<ProjectSummary>(`/api/projects/${enc(id)}/archive`, 'POST', { archived }),
  projectItems: (id: string, panel: 'research' | 'reading', scope: Scope, q = '', offset = 0, limit = 20) => request<ProjectItems>(`/api/projects/${enc(id)}/items?panel=${panel}&scope=${scope}&q=${enc(q)}&limit=${limit}&offset=${offset}`),
  addMembers: (id: string, entityIds: string[], role: MemberRole | null = null) => request<components['schemas']['MembersAdded']>(`/api/projects/${enc(id)}/members`, 'PUT', { entity_ids: entityIds, role }),
  editMember: (id: string, entityId: string, body: components['schemas']['MemberEdit']) => request<Membership>(`/api/projects/${enc(id)}/members/${enc(entityId)}`, 'PATCH', body),
  removeMember: (id: string, entityId: string, reason = '') => request<components['schemas']['MemberRemoved']>(`/api/projects/${enc(id)}/members/${enc(entityId)}`, 'DELETE', { reason: reason || null }),
  timeline: (id: string, before = 0, limit = 30) => request<Timeline>(`/api/projects/${enc(id)}/timeline?limit=${limit}${before ? `&before=${before}` : ''}`),
  entityProjects: (id: string) => request<EntityMembership[]>(`/api/entities/${enc(id)}/projects`),
  experiment: (id: string) => request<ExperimentDetail>(`/api/experiments/${enc(id)}`),
  createExperiment: (body: components['schemas']['ExperimentInput']) => request<ExperimentDetail>(endpoint('/api/experiments'), 'POST', body),
  editExperiment: (id: string, body: ExperimentEdit) => request<ExperimentDetail>(`/api/experiments/${enc(id)}`, 'PATCH', body),
  resume: (id: string) => request<Job>(`/api/jobs/${encodeURIComponent(id)}/resume`, 'POST', {}),
};
