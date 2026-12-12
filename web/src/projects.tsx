import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { api, type EntityMembership, type ExperimentDetail, type ExperimentEdit, type MetricRow, type MemberRole, type ProjectColor, type ExperimentStatus, type ProjectHome as Home, type ProjectItem, type ProjectItems, type ProjectSummary, type Scope, type TimelineEntry } from './api/client';
import { ErrorBox, Icon, Modal, message, typeName, when } from './ui';

/* Projects (0.5): picker, project home, visibility switch, per-item project notes and experiments.
   Labels are plain words for people new to research tools; the design tokens come from DESIGN.md. */

export const scopeLabels: Record<Scope, string> = { project: 'Project only', related: 'Related', vault: 'Whole vault' };
export const scopeHints: Record<Scope, string> = {
  project: 'Only items you added to this project.',
  related: 'Project items, plus anything directly linked to them.',
  vault: 'Everything you’ve saved. Items in this project are marked.',
};
export const projectColors = ['blue', 'green', 'amber', 'purple', 'rose', 'teal', 'slate'];
const colorNames: Record<string, string> = { blue: 'Blue', green: 'Green', amber: 'Amber', purple: 'Purple', rose: 'Rose', teal: 'Teal', slate: 'Slate' };
const roleLabels: Record<string, string> = { source: 'Source', reference: 'Reference', output: 'Output' };
const roleHints: Record<string, string> = { source: 'the work builds on it', reference: 'useful background', output: 'something this project made' };
const experimentStatus: Record<string, string> = { planned: 'Planned', running: 'Running', completed: 'Completed', failed: 'Failed' };
const decisionText: Record<string, string> = { needs_review: 'Needs review', active: 'Active', retired: 'Retired' };
const readingText: Record<string, string> = { to_read: 'To read', reading: 'Reading', done: 'Done' };
const plural = (n: number, one: string, many = one + 's') => `${n.toLocaleString()} ${n === 1 ? one : many}`;
const tagsOf = (m: { tags?: string[] }) => m.tags ?? [];
const initial = (name: string) => (name.trim().charAt(0) || 'P').toUpperCase();

export function ProjectMark({ name, color, size = 'md' }: { name: string; color: string; size?: 'sm' | 'md' | 'lg' }) {
  return <span className={`project-mark pc-${color} mark-${size}`} aria-hidden="true">{initial(name)}</span>;
}

/** Three-way visibility switch. Radio semantics: one choice, arrow keys move between options. */
export function ScopeSwitch({ value, change, label = 'Show' }: { value: Scope; change: (scope: Scope) => void; label?: string }) {
  const scopes: Scope[] = ['project', 'related', 'vault'];
  function key(e: React.KeyboardEvent) {
    const step = e.key === 'ArrowRight' || e.key === 'ArrowDown' ? 1 : e.key === 'ArrowLeft' || e.key === 'ArrowUp' ? -1 : 0;
    if (!step) return; e.preventDefault();
    const next = scopes[(scopes.indexOf(value) + step + scopes.length) % scopes.length]; change(next);
    (e.currentTarget.querySelector(`[data-scope=${next}]`) as HTMLButtonElement | null)?.focus();
  }
  return <div className="scope-switch" role="radiogroup" aria-label={label} onKeyDown={key}>
    {scopes.map(scope => <button key={scope} type="button" role="radio" data-scope={scope} aria-checked={value === scope} tabIndex={value === scope ? 0 : -1} className={value === scope ? 'selected' : ''} title={scopeHints[scope]} onClick={() => change(scope)}>{scopeLabels[scope]}</button>)}
  </div>;
}

export function InProject() { return <span className="in-project"><Icon name="check" size={13}/>In project</span>; }

/** Choose the active project, or the whole vault. Reachable from the sidebar, the breadcrumb, and the phone “More” sheet. */
export function ProjectPicker({ current, choose, close, create }: { current: string; choose: (id: string) => void; close: () => void; create: () => void }) {
  const [list, setList] = useState<ProjectSummary[]>(); const [archived, setArchived] = useState(0); const [showArchived, setShowArchived] = useState(false); const [error, setError] = useState('');
  useEffect(() => { api.projects(showArchived).then(r => { setList(r.items); setArchived(r.archived_count); }).catch(e => setError(message(e))); }, [showArchived]);
  const pick = (id: string) => { choose(id); close(); };
  return <Modal title="Switch project" close={close}><div className="dialog-content picker">
    <p className="muted">A project gathers the papers, code, decisions, and experiments behind one piece of work. Pick one to focus on it, or see everything.</p>
    <ErrorBox error={error}/>
    <div className="picker-list" role="list">
      <button role="listitem" className={`picker-row${!current ? ' selected' : ''}`} aria-current={!current ? 'true' : undefined} onClick={() => pick('')}><span className="project-mark mark-md pc-vault" aria-hidden="true"><Icon name="library" size={16}/></span><span className="picker-copy"><strong>Whole vault</strong><small>Everything you’ve saved, no project filter</small></span>{!current && <Icon name="check" size={17}/>}</button>
      {!list ? <div className="loading">Loading projects…</div> : list.map(p => <button key={p.id} role="listitem" className={`picker-row${current === p.id ? ' selected' : ''}`} aria-current={current === p.id ? 'true' : undefined} onClick={() => pick(p.id)}><ProjectMark name={p.name} color={p.color}/><span className="picker-copy"><strong>{p.name}{p.status === 'archived' && <span className="state">Archived</span>}</strong><small>{plural(p.counts.research, 'item')}{p.last_activity_at ? ` · active ${when(p.last_activity_at)}` : ''}</small></span>{current === p.id && <Icon name="check" size={17}/>}</button>)}
    </div>
    {list && list.length === 0 && <p className="muted small picker-empty">No projects yet. Start one for a course, a paper you’re writing, or anything you’re building.</p>}
    <footer className="form-footer picker-footer">{archived > 0 ? <button className="text-button" onClick={() => setShowArchived(!showArchived)}>{showArchived ? 'Hide archived' : `Show archived (${archived})`}</button> : <span/>}<button className="button primary" onClick={() => { close(); create(); }}><Icon name="plus" size={16}/>New project</button></footer>
  </div></Modal>;
}

/** Create or edit a project: a name is all it needs. */
export function ProjectForm({ project, close, saved }: { project?: ProjectSummary; close: () => void; saved: (p: ProjectSummary) => void }) {
  const [name, setName] = useState(project?.name || ''); const [goal, setGoal] = useState(project?.goal || ''); const [color, setColor] = useState(project?.color || 'blue');
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function submit(e: React.FormEvent) {
    e.preventDefault(); setBusy(true); setError('');
    try {
      const result = project ? await api.editProject(project.id, { name: name.trim(), goal: goal.trim(), color: color as ProjectColor }) : await api.createProject({ name: name.trim(), goal: goal.trim() || null, color: color as ProjectColor });
      toast.success(project ? 'Project saved' : `Started “${result.name}”`); saved(result);
    } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  return <Modal title={project ? 'Edit project' : 'New project'} close={close}><form className="dialog-content" onSubmit={submit}>
    {!project && <><h2>Start a project.</h2><p className="muted">Give it a name now. You can add papers, code, decisions, and experiments as you go.</p></>}
    <label>Name<input autoFocus required maxLength={120} value={name} onChange={e => setName(e.target.value)} placeholder="Thesis: efficient attention"/></label>
    <label>Goal <span className="optional">optional</span><textarea rows={3} value={goal} onChange={e => setGoal(e.target.value)} placeholder="One or two sentences on what you want to find out or build."/></label>
    <fieldset className="color-field"><legend>Colour</legend><div className="color-choices">{projectColors.map(c => <label key={c} className={`color-choice pc-${c}`} title={colorNames[c]}><input type="radio" name="project-color" value={c} checked={color === c} onChange={() => setColor(c)}/><span aria-hidden="true"/><span className="sr-only">{colorNames[c]}</span></label>)}</div></fieldset>
    <ErrorBox error={error}/>
    <footer className="form-footer"><button type="button" className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={busy || !name.trim()}>{busy ? 'Saving…' : project ? 'Save project' : 'Start project'}</button></footer>
  </form></Modal>;
}

/** The project list shown under “Projects” when no project is active. */
export function ProjectList({ revision, choose, create }: { revision: number; choose: (id: string) => void; create: () => void }) {
  const [list, setList] = useState<ProjectSummary[]>(); const [error, setError] = useState('');
  useEffect(() => { api.projects().then(r => setList(r.items)).catch(e => setError(message(e))); }, [revision]);
  if (error) return <ErrorBox error={error}/>;
  if (!list) return <div className="loading">Loading projects…</div>;
  if (!list.length) return <div className="library-panel"><div className="empty project-empty"><span className="project-mark mark-lg pc-blue" aria-hidden="true"><Icon name="project" size={26}/></span><h2>Group your work into projects.</h2><p>A project keeps the papers, code, decisions, and experiments for one piece of work together, like a course, a paper you’re writing, or an app you’re building. An item can belong to more than one project.</p><button className="button primary" onClick={create}><Icon name="plus" size={17}/>Start your first project</button><small>Projects never move or copy your items. They only point to them.</small></div></div>;
  return <div className="project-cards">{list.map(p => <button key={p.id} className="project-card" onClick={() => choose(p.id)}>
    <span className="project-card-head"><ProjectMark name={p.name} color={p.color}/><strong>{p.name}</strong></span>
    {p.goal ? <p>{p.goal}</p> : <p className="muted">No goal written yet.</p>}
    <span className="project-card-counts"><span>{plural(p.counts.research, 'item')}</span><span>{plural(p.counts.decisions, 'decision')}</span><span>{plural(p.counts.experiments, 'experiment')}</span></span>
    <small>{p.last_activity_at ? `Last activity ${when(p.last_activity_at)}` : `Started ${when(p.created_at)}`}</small>
  </button>)}<button className="project-card project-card-new" onClick={create}><Icon name="plus" size={20}/><strong>New project</strong><small>A name is all it needs</small></button></div>;
}

/* ---------- Project home ---------- */

type HomeProps = {
  id: string; revision: number; refresh: () => void; openEntity: (id: string) => void; openDecision: (id: string) => void;
  openExperiment: (id: string) => void; recordDecision: () => void; addSource: () => void; edit: (p: ProjectSummary) => void; leave: () => void;
};

export function ProjectHomeView({ id, revision, refresh, openEntity, openDecision, openExperiment, recordDecision, addSource, edit, leave }: HomeProps) {
  const [home, setHome] = useState<Home>(); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  useEffect(() => { let live = true; api.projectHome(id).then(h => { if (live) { setHome(h); setError(''); } }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [id, revision]);
  if (error && !home) return <><ErrorBox error={error}/><button className="text-button" onClick={leave}>Back to the whole vault</button></>;
  if (!home) return <div className="loading">Opening project…</div>;
  const p = home.project; const writable = p.status === 'active';
  const review = home.decisions.filter(d => d.status === 'needs_review').length;
  const running = home.experiments.filter(x => x.status === 'running').length;
  async function archive(archived: boolean) {
    setBusy(true); try { await api.archiveProject(p.id, archived); refresh(); toast(archived ? `Archived “${p.name}”` : `Restored “${p.name}”`, archived ? { description: 'Its items stay in your vault.', action: { label: 'Undo', onClick: () => { api.archiveProject(p.id, false).then(refresh).catch(e => setError(message(e))); } } } : undefined); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  return <div className="project-home">
    <section className={`page-heading project-heading pc-${p.color}`}>
      <ProjectMark name={p.name} color={p.color} size="lg"/>
      <div className="project-title">
        <h1>{p.name}</h1>
        {p.goal ? <p>{p.goal}</p> : writable ? <button className="text-button" onClick={() => edit(p)}><Icon name="plus" size={14}/>Add a goal</button> : null}
        <div className="page-status">
          <span className="status-pill">{plural(p.counts.research, 'item')}</span>
          {review > 0 && <span className="status-pill attention"><i/>{review} {review === 1 ? 'decision needs' : 'decisions need'} review</span>}
          {running > 0 && <span className="status-pill"><i className="dot-running"/>{running} {running === 1 ? 'experiment' : 'experiments'} running</span>}
          {p.last_activity_at && <span className="status-pill">Last activity {when(p.last_activity_at)}</span>}
        </div>
      </div>
      <div className="project-actions">
        {writable && <button className="button secondary small-button" onClick={() => edit(p)}>Edit</button>}
        <button className="button secondary small-button" disabled={busy} onClick={() => archive(writable)}>{writable ? 'Archive' : 'Restore'}</button>
      </div>
    </section>
    <ErrorBox error={error}/>
    {!writable && <p className="notice project-notice"><Icon name="info" size={15}/>This project is archived. You can still read everything; restore it to add or change items.</p>}
    <div className="project-grid">
      <div className="project-column">
        <ItemsPanel key={`research-${p.id}`} project={p} panel="research" initialScope={p.counts.research ? 'related' : 'project'} writable={writable} revision={revision} refresh={refresh} openEntity={openEntity} addSource={addSource}/>
        <ItemsPanel key={`reading-${p.id}`} project={p} panel="reading" initialScope="project" writable={writable} revision={revision} refresh={refresh} openEntity={openEntity} addSource={addSource}/>
      </div>
      <div className="project-column">
        <section className="project-panel" aria-labelledby="p-decisions">
          <div className="panel-head"><h2 id="p-decisions">Decisions <span className="count">{home.decisions.length}</span></h2>{writable && <button className="button secondary small-button" onClick={recordDecision}><Icon name="plus" size={14}/>Record</button>}</div>
          {home.decisions.length ? <ul className="panel-list">{home.decisions.map(d => <li key={d.id}><button className="panel-row" onClick={() => openDecision(d.id)}><span className="panel-copy"><strong title={d.title}>{d.title}</strong><small>{d.chosen_names.length ? `Chose ${d.chosen_names.join(', ')}` : 'Nothing chosen yet'}</small></span><span className={`state decision-${d.status}`}>{decisionText[d.status] || d.status}</span></button></li>)}</ul>
            : <div className="panel-empty"><p>Write down why you picked one library, model, or dataset over another. If its evidence changes later, the decision comes back for review.</p>{writable && <button className="text-button" onClick={recordDecision}><Icon name="plus" size={14}/>Record your first decision</button>}</div>}
        </section>
        <ExperimentsPanel project={p} items={home.experiments} writable={writable} refresh={refresh} openExperiment={openExperiment}/>
        <TimelinePanel project={p} first={home.timeline} openEntity={openEntity}/>
      </div>
    </div>
  </div>;
}

function ItemsPanel({ project, panel, initialScope, writable, revision, refresh, openEntity, addSource }: { project: ProjectSummary; panel: 'research' | 'reading'; initialScope: Scope; writable: boolean; revision: number; refresh: () => void; openEntity: (id: string) => void; addSource: () => void }) {
  const [scope, setScope] = useState<Scope>(initialScope); const [q, setQ] = useState(''); const [limit, setLimit] = useState(8);
  const [data, setData] = useState<ProjectItems>(); const [error, setError] = useState(''); const [busy, setBusy] = useState('');
  const load = () => api.projectItems(project.id, panel, scope, q, 0, limit).then(r => { setData(r); setError(''); }).catch(e => setError(message(e)));
  useEffect(() => { const t = setTimeout(load, q ? 250 : 0); return () => clearTimeout(t); }, [scope, q, limit, revision, project.id]);
  async function add(item: ProjectItem) {
    setBusy(item.id);
    try {
      await api.addMembers(project.id, [item.id]); refresh();
      toast(`Added ${item.name} to ${project.name}`, { action: { label: 'Undo', onClick: () => { api.removeMember(project.id, item.id, 'Undo').then(refresh).catch(e => setError(message(e))); } } });
    } catch (e) { setError(message(e)); } finally { setBusy(''); }
  }
  const title = panel === 'research' ? 'Research' : 'Reading';
  const headingId = `p-${panel}`;
  const items = data?.items || [];
  const empty = panel === 'research'
    ? (scope === 'project' ? <><p>Nothing in this project yet. Add papers, repositories, models, or datasets you already saved, or import new ones.</p><span className="panel-empty-actions"><button className="button secondary small-button" onClick={() => setScope('vault')}><Icon name="search" size={14}/>Find in your vault</button>{writable && <button className="button secondary small-button" onClick={addSource}><Icon name="plus" size={14}/>Add a source</button>}</span></>
      : scope === 'related' ? <><p>Nothing here yet. Once this project has items, anything directly linked to them shows up too, so you can spot what to add next.</p><button className="text-button" onClick={() => setScope('vault')}>Look in your whole vault</button></>
      : <p>{q ? `Nothing matches “${q}”.` : 'Your vault is empty. Add a source to get started.'}</p>)
    : (scope === 'project' ? <p>Nothing queued for this project. Open a paper or repository in this project and set it to “To read”; it shows up here.</p> : <p>Nothing queued{scope === 'related' ? ' among related items' : ''}.</p>);
  return <section className="project-panel" aria-labelledby={headingId}>
    <div className="panel-head"><h2 id={headingId}>{title} <span className="count">{data?.total ?? '…'}</span></h2><ScopeSwitch value={scope} change={s => { setScope(s); setLimit(8); }} label={`${title}: show`}/></div>
    <p className="panel-hint">{panel === 'research' ? scopeHints[scope] : scope === 'project' ? 'Your reading queue, limited to this project.' : scopeHints[scope]}</p>
    {panel === 'research' && <div className="search-field panel-search"><Icon name="search" size={16}/><input aria-label="Search research" placeholder={scope === 'vault' ? 'Search your vault…' : 'Search this list…'} value={q} onChange={e => { setQ(e.target.value); setLimit(8); }} onKeyDown={e => { if (e.key === 'Escape') setQ(''); }}/></div>}
    <ErrorBox error={error}/>
    {!data ? <div className="loading">Loading…</div> : items.length ? <ul className="panel-list" aria-busy={!!busy}>{items.map(item => <li key={item.id} className="item-line">
      <button className="panel-row" onClick={() => openEntity(item.id)}><span className={`entity-icon type-${item.type_key}`}><Icon name={item.type_key} size={17}/></span><span className="panel-copy"><strong title={item.name}>{item.name}</strong><small>{[typeName(item.type_key), item.membership?.role ? roleLabels[item.membership.role] : '', item.membership?.note || ''].filter(Boolean).join(' · ')}</small></span>{panel === 'reading' && item.status && <span className={`state reading-${item.status.state}`}>{readingText[item.status.state]}</span>}</button>
      {item.in_project ? (scope !== 'project' && <InProject/>) : writable && <button className="button secondary small-button add-button" disabled={busy === item.id} onClick={() => add(item)} aria-label={`Add ${item.name} to this project`}><Icon name="plus" size={14}/>Add</button>}
    </li>)}</ul> : <div className="panel-empty">{empty}</div>}
    <div className="panel-foot">
      {data && items.length > 0 && scope !== 'vault' && data.outside > 0 && <button className="text-button" onClick={() => setScope('vault')}>{plural(data.outside, 'more match', 'more matches')} in your whole vault</button>}
      {data && items.length < data.total && <button className="text-button" onClick={() => setLimit(limit + 20)}>Show more</button>}
    </div>
  </section>;
}

function metricText(m: MetricRow) { return `${m.name} ${m.value}${m.unit ? (/^[%°]/.test(m.unit) ? m.unit : ` ${m.unit}`) : ''}`; }

function ExperimentsPanel({ project, items, writable, refresh, openExperiment }: { project: ProjectSummary; items: Home['experiments']; writable: boolean; refresh: () => void; openExperiment: (id: string) => void }) {
  const [title, setTitle] = useState(''); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function log(e: React.FormEvent) {
    e.preventDefault(); if (!title.trim()) return; setBusy(true); setError('');
    try { const x = await api.createExperiment({ title: title.trim(), project: project.id, uses: [] }); setTitle(''); refresh(); toast.success(`Logged “${x.title}”`, { action: { label: 'Add details', onClick: () => openExperiment(x.id) } }); }
    catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  return <section className="project-panel" aria-labelledby="p-experiments">
    <div className="panel-head"><h2 id="p-experiments">Experiments <span className="count">{items.length}</span></h2></div>
    {writable && <form className="quick-add" onSubmit={log}><label className="sr-only" htmlFor="experiment-title">Experiment title</label><input id="experiment-title" value={title} maxLength={200} onChange={e => setTitle(e.target.value)} placeholder="What are you trying? e.g. Batch size 64 vs 128"/><button className="button primary small-button" disabled={busy || !title.trim()}>{busy ? 'Logging…' : 'Log'}</button></form>}
    {writable && <p className="panel-hint">Only a title is needed. Add the setup, results, and what you learned whenever you’re ready.</p>}
    <ErrorBox error={error}/>
    {items.length ? <ul className="panel-list">{items.map(x => <li key={x.id}><button className="panel-row" onClick={() => openExperiment(x.id)}><span className="entity-icon type-experiment"><Icon name="experiment" size={17}/></span><span className="panel-copy"><strong title={x.title}>{x.title}</strong><small>{x.metrics.length ? x.metrics.slice(0, 2).map(metricText).join(' · ') : x.result || x.objective || `Updated ${when(x.updated_at)}`}</small></span><span className={`state experiment-${x.status}`}>{experimentStatus[x.status] || x.status}</span></button></li>)}</ul>
      : <div className="panel-empty"><p>Keep a short record of what you tried and what happened, so you never rerun the same thing by accident.</p></div>}
  </section>;
}

function timelineText(entry: TimelineEntry, openEntity: (id: string) => void): React.ReactNode {
  const p = entry.payload as Record<string, unknown>; const e = entry.entity;
  const name = e ? <a className="inline-link" href="#" onClick={ev => { ev.preventDefault(); openEntity(e.id); }}>{e.name}</a> : 'an item';
  const quoted = e ? <>“{name}”</> : name;
  switch (entry.kind) {
    case 'project_created': return <>Started the project</>;
    case 'project_renamed': return p.field === 'name' ? <>Renamed the project to “{String(p.to || '')}”</> : <>Changed the goal</>;
    case 'project_archived': return <>Archived the project</>;
    case 'project_unarchived': return <>Restored the project</>;
    case 'member_added': return <>Added {name}{p.role ? ` as ${String(roleLabels[String(p.role)] || p.role).toLowerCase()}` : ''}</>;
    case 'member_removed': return <>Removed {name}{p.reason ? `: ${String(p.reason)}` : ''}</>;
    case 'role_changed': return <>{name} is now {p.role ? `a ${String(roleLabels[String(p.role)] || p.role).toLowerCase()}` : 'without a role'}</>;
    case 'note_changed': return <>Updated the project note on {name}</>;
    case 'member_merged': return <>{name} was merged with a duplicate</>;
    case 'decision_state_changed': return p.status === 'needs_review' ? <>Decision {quoted} needs review: its evidence changed</> : p.status === 'retired' ? <>Retired the decision {quoted}</> : p.from === 'active' ? <>Reviewed the decision {quoted}</> : <>Reviewed the decision {quoted} and kept it</>;
    case 'experiment_logged': return <>Logged the experiment {quoted}</>;
    case 'experiment_updated': return p.status ? <>Experiment {quoted} is now {String(experimentStatus[String(p.status)] || p.status).toLowerCase()}</> : <>Updated the experiment {quoted}</>;
    case 'source_updated': return <>{name} changed at the source{p.summary ? `: ${String(p.summary)}` : ''}</>;
    default: return entry.kind.replaceAll('_', ' ');
  }
}

function TimelinePanel({ project, first, openEntity }: { project: ProjectSummary; first: Home['timeline']; openEntity: (id: string) => void }) {
  const [items, setItems] = useState(first.items); const [total, setTotal] = useState(first.total); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  useEffect(() => { setItems(first.items); setTotal(first.total); }, [first]);
  async function older() { setBusy(true); try { const r = await api.timeline(project.id, items.length, 30); setItems([...items, ...r.items]); setTotal(r.total); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  return <section className="project-panel" aria-labelledby="p-timeline">
    <div className="panel-head"><h2 id="p-timeline">Timeline</h2></div>
    <ErrorBox error={error}/>
    {items.length ? <ol className="timeline">{items.map((entry, i) => <li key={entry.seq ?? `${entry.kind}-${entry.at}-${i}`} className={`tl-${entry.type}`}><span className="tl-dot" aria-hidden="true"/><div><p>{timelineText(entry, openEntity)}</p><small><time dateTime={entry.at}>{when(entry.at)}</time>{entry.type === 'change' ? ' · from the source' : ''}</small></div></li>)}</ol> : <div className="panel-empty"><p>What happens in this project shows up here.</p></div>}
    {items.length < total && <div className="panel-foot"><button className="text-button" disabled={busy} onClick={older}>{busy ? 'Loading…' : 'Show older'}</button></div>}
  </section>;
}

/* ---------- Experiment record ---------- */

const textFields: [keyof ExperimentEdit & string, string, string][] = [
  ['objective', 'Objective', 'What are you trying to find out?'],
  ['hypothesis', 'Hypothesis', 'What do you expect to happen, and why?'],
  ['setup', 'Setup', 'Data, settings, and steps, so someone could run it again.'],
  ['environment', 'Environment', 'Python 3.12, Ubuntu 24.04, one RTX 4090, torch 2.5'],
  ['result', 'Result', 'What happened? Numbers go in Metrics below.'],
  ['conclusion', 'Conclusion', 'What did you learn, and what will you do next?'],
];
type Draft = { title: string; status: string; metrics: MetricRow[]; artifacts: string } & Record<string, string | MetricRow[]>;

export function ExperimentDialog({ id, close, changed, openEntity }: { id: string; close: () => void; changed: () => void; openEntity: (id: string) => void }) {
  const [x, setX] = useState<ExperimentDetail>(); const [draft, setDraft] = useState<Draft>(); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  function fill(d: ExperimentDetail) { setX(d); setDraft({ title: d.title, status: d.status, metrics: d.metrics.map(m => ({ ...m })), artifacts: d.artifacts.join('\n'), ...Object.fromEntries(textFields.map(([k]) => [k, String((d as Record<string, unknown>)[k] || '')])) }); }
  useEffect(() => { api.experiment(id).then(fill).catch(e => setError(message(e))); }, [id]);
  const set = (key: string, value: string | MetricRow[]) => setDraft(d => d && { ...d, [key]: value });
  async function save(e: React.FormEvent) {
    e.preventDefault(); if (!x || !draft) return; setBusy(true); setError('');
    const body: ExperimentEdit = { uses: [] };
    if (draft.title.trim() !== x.title) body.title = draft.title.trim();
    if (draft.status !== x.status) body.status = draft.status as ExperimentStatus;
    for (const [k] of textFields) { const v = String(draft[k]).trim(); if (v !== String((x as Record<string, unknown>)[k] || '')) (body as Record<string, unknown>)[k] = v; }
    const metrics = draft.metrics.filter(m => m.name.trim() && String(m.value).trim()).map(m => { const n = Number(m.value); return { name: m.name.trim(), value: String(m.value).trim() !== '' && Number.isFinite(n) ? n : String(m.value).trim(), unit: (m.unit || '').trim() }; });
    if (JSON.stringify(metrics) !== JSON.stringify(x.metrics.map(m => ({ name: m.name, value: m.value, unit: m.unit || '' })))) body.metrics = metrics;
    const artifacts = draft.artifacts.split('\n').map(s => s.trim()).filter(Boolean);
    if (JSON.stringify(artifacts) !== JSON.stringify(x.artifacts)) body.artifacts = artifacts;
    try { const d = await api.editExperiment(x.id, body); fill(d); changed(); toast.success('Experiment saved'); close(); } catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  const filled = x ? textFields.some(([k]) => (x as Record<string, unknown>)[k]) || x.metrics.length > 0 || x.artifacts.length > 0 : false;
  return <Modal title="Experiment" close={close} drawer><form className="detail-content experiment-form" onSubmit={save}>
    <ErrorBox error={error}/>
    {!x || !draft ? <div className="loading">Loading experiment…</div> : <>
      <div className="detail-type"><span className="badge type-experiment"><Icon name="experiment" size={13}/>Experiment</span><span className="muted small">Logged {when(x.created_at)}</span></div>
      <label>Title<input required value={draft.title} maxLength={200} onChange={e => set('title', e.target.value)}/></label>
      <fieldset className="status-field"><legend>Status</legend><div className="segmented status-choices">{Object.entries(experimentStatus).map(([key, label]) => <label key={key} className={draft.status === key ? `selected experiment-${key}` : ''}><input type="radio" name="experiment-status" value={key} checked={draft.status === key} onChange={() => set('status', key)}/>{label}</label>)}</div></fieldset>
      {x.projects.length > 0 && <p className="muted small">In {x.projects.map(p => p.name).join(', ')}</p>}
      <details className="more-details" open={filled}><summary>More details <span className="muted">all optional</span></summary>
        {textFields.map(([k, label, hint]) => <label key={k}>{label}<textarea rows={k === 'environment' ? 3 : 2} className={k === 'environment' ? 'mono' : undefined} value={String(draft[k])} onChange={e => set(k, e.target.value)} placeholder={hint}/></label>)}
        <fieldset className="metrics-field"><legend>Metrics</legend>
          {draft.metrics.map((m, i) => <div className="metric-row" key={i}><input aria-label={`Metric ${i + 1} name`} placeholder="accuracy" value={m.name} onChange={e => set('metrics', draft.metrics.map((r, j) => j === i ? { ...r, name: e.target.value } : r))}/><input aria-label={`Metric ${i + 1} value`} placeholder="0.91" value={String(m.value)} onChange={e => set('metrics', draft.metrics.map((r, j) => j === i ? { ...r, value: e.target.value } : r))}/><input aria-label={`Metric ${i + 1} unit`} placeholder="unit" value={m.unit || ''} onChange={e => set('metrics', draft.metrics.map((r, j) => j === i ? { ...r, unit: e.target.value } : r))}/><button type="button" className="icon-button" aria-label={`Remove metric ${i + 1}`} onClick={() => set('metrics', draft.metrics.filter((_, j) => j !== i))}><Icon name="close" size={16}/></button></div>)}
          <button type="button" className="text-button" onClick={() => set('metrics', [...draft.metrics, { name: '', value: '', unit: '' }])}><Icon name="plus" size={14}/>Add a metric</button>
        </fieldset>
        <label>Files and links <span className="optional">one per line</span><textarea rows={2} value={draft.artifacts} onChange={e => set('artifacts', e.target.value)} placeholder="runs/2026-12-12/plot.png"/></label>
        {x.code_ref && (x.code_ref.repository || x.code_ref.commit) && <p className="small code-ref">Code: {x.code_ref.repository ? <button type="button" className="inline-link" onClick={() => openEntity(x.code_ref!.repository!.id)}>{x.code_ref.repository.name}</button> : 'a repository'}{x.code_ref.commit && <> at <code>{x.code_ref.commit.slice(0, 12)}</code></>}</p>}
        {x.uses.length > 0 && <div className="small uses"><span className="eyebrow-small">Uses</span><ul>{x.uses.map(u => <li key={u.id}><button type="button" className="inline-link" onClick={() => openEntity(u.id)}>{u.name}</button> <span className="muted">{typeName(u.type_key)}</span></li>)}</ul></div>}
      </details>
      <footer className="form-footer"><button type="button" className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={busy || !draft.title.trim()}>{busy ? 'Saving…' : 'Save experiment'}</button></footer>
    </>}
  </form></Modal>;
}

/* ---------- Projects section in the item drawer ---------- */

export function EntityProjects({ id, name, active, changed }: { id: string; name: string; active?: ProjectSummary; changed: () => void }) {
  const [items, setItems] = useState<EntityMembership[]>(); const [all, setAll] = useState<ProjectSummary[]>(); const [error, setError] = useState('');
  const [editing, setEditing] = useState(''); const [draft, setDraft] = useState({ role: '', note: '', tags: '' }); const [busy, setBusy] = useState(false); const [target, setTarget] = useState('');
  const load = () => Promise.all([api.entityProjects(id), api.projects()]).then(([m, p]) => { setItems(m); setAll(p.items); }).catch(e => setError(message(e)));
  useEffect(() => { load(); }, [id]);
  const inIds = new Set(items?.map(m => m.project.id));
  const choices = (all || []).filter(p => !inIds.has(p.id));
  async function add(projectId: string) {
    if (!projectId) return; setBusy(true); setError('');
    try { const r = await api.addMembers(projectId, [id]); await load(); setTarget(''); changed(); toast(`Added ${name} to ${r.project.name}`, { action: { label: 'Undo', onClick: () => { api.removeMember(projectId, id, 'Undo').then(() => { load(); changed(); }).catch(e => setError(message(e))); } } }); }
    catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  async function save(m: EntityMembership) {
    setBusy(true); setError('');
    try { await api.editMember(m.project.id, id, { role: (draft.role || null) as MemberRole | null, clear_role: !draft.role, note: draft.note.trim(), tags: draft.tags.split(',').map(t => t.trim()).filter(Boolean) }); await load(); setEditing(''); changed(); toast.success('Project note saved'); }
    catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  async function remove(m: EntityMembership) {
    setBusy(true); setError('');
    try { await api.removeMember(m.project.id, id); await load(); setEditing(''); changed(); toast(`Removed ${name} from ${m.project.name}`, { description: 'The item stays in your vault.', action: { label: 'Undo', onClick: () => { api.addMembers(m.project.id, [id], m.role ?? null).then(() => m.note || tagsOf(m).length ? api.editMember(m.project.id, id, { note: m.note, tags: tagsOf(m), clear_role: false }) : null).then(() => { load(); changed(); }).catch(e => setError(message(e))); } } }); }
    catch (e) { setError(message(e)); } finally { setBusy(false); }
  }
  return <section className="entity-projects" aria-labelledby={`projects-${id}`}>
    <div className="section-heading"><h3 id={`projects-${id}`} aria-level={2}>Projects {items && items.length > 0 && <span className="count">{items.length}</span>}</h3></div>
    <ErrorBox error={error}/>
    {!items ? <p className="muted small">Loading…</p> : <>
      {items.length > 0 ? <ul className="membership-list">{items.map(m => <li key={m.project.id} className="membership">
        <div className="membership-main"><ProjectMark name={m.project.name} color={m.project.color || 'blue'} size="sm"/><span className="panel-copy"><strong>{m.project.name}{m.project.status === 'archived' && <span className="state">Archived</span>}</strong><small>{[m.role ? roleLabels[m.role] : 'No role', tagsOf(m).length ? tagsOf(m).join(', ') : ''].filter(Boolean).join(' · ')}</small>{m.note && editing !== m.project.id && <span className="membership-note">{m.note}</span>}</span>{editing !== m.project.id && m.project.status !== 'archived' && <button className="text-button" onClick={() => { setEditing(m.project.id); setDraft({ role: m.role || '', note: m.note || '', tags: tagsOf(m).join(', ') }); }} aria-label={`Edit project note for ${m.project.name}`}>Edit</button>}</div>
        {editing === m.project.id && <div className="membership-edit">
          <label>Role in this project<select value={draft.role} onChange={e => setDraft({ ...draft, role: e.target.value })}><option value="">No role</option>{Object.entries(roleLabels).map(([k, v]) => <option key={k} value={k}>{v} ({roleHints[k]})</option>)}</select></label>
          <label>Note <span className="optional">only in this project</span><textarea rows={2} value={draft.note} onChange={e => setDraft({ ...draft, note: e.target.value })} placeholder="Why it matters here"/></label>
          <label>Tags <span className="optional">comma separated</span><input value={draft.tags} onChange={e => setDraft({ ...draft, tags: e.target.value })} placeholder="baseline, chapter 2"/></label>
          <div className="detail-actions"><button className="button primary small-button" disabled={busy} onClick={() => save(m)}>Save</button><button className="button secondary small-button" onClick={() => setEditing('')}>Cancel</button><button className="text-button danger-text" disabled={busy} onClick={() => remove(m)}>Remove from project</button></div>
        </div>}
      </li>)}</ul> : <p className="muted small">Not in any project yet.</p>}
      {active && active.status === 'active' && !inIds.has(active.id) ? <button className="button secondary small-button" disabled={busy} onClick={() => add(active.id)}><Icon name="plus" size={14}/>Add to {active.name}</button>
        : choices.length > 0 && <div className="add-to-project"><select aria-label="Choose a project" value={target} onChange={e => setTarget(e.target.value)}><option value="">Add to a project…</option>{choices.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}</select><button className="button secondary small-button" disabled={busy || !target} onClick={() => add(target)}>Add</button></div>}
    </>}
  </section>;
}
