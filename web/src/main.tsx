import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { Toaster, toast } from 'sonner';
import { api, type DiscoverResult, type Entity, type Trail, type TrailItem, type TrailLabel, type Graph, type ChangeDetail, type ChangeItem, type ChangePage, type ChangeState, type ImportResult, type Impact, type Job, type JobSummary, type Page, type Priority, type QueueItem, type QueuePage, type QueueState, type Review, type ReviewDetail, type Stats, type WatchStatus, type ClaimView, type DecisionDetail, type DecisionEvidence, type DecisionPage, type DecisionStatus, type DecisionSummary, type EvidenceOptions, type BundleCreated, type ReportDetail, type ReportExport, type ReportItem, type ReportStatus, type ReportSummary } from './api/client';
import './fonts.css';
import './style.css';

const labels: Record<string, string> = { repository: 'Repository', paper: 'Paper', hf_model: 'Model', hf_dataset: 'Dataset', note: 'Note', package: 'Package', tool: 'Tool', collection: 'Collection', topic: 'Topic', decision: 'Decision' };
const glyphs: Record<string, string> = {
  library:'M4 4h5v16H4zM11 4h5v16h-5zM18 5l3-1 3 15-3 1z',
  graph:'M12 9v6M9 7L5 5m10 2 4-2M9 17l-4 2m10-2 4 2M9 12a3 3 0 1 0 6 0 3 3 0 0 0-6 0M2 3h4v4H2zM18 3h4v4h-4zM2 17h4v4H2zM18 17h4v4h-4z',
  clock:'M12 8v5l3 2M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0',
  plus:'M12 5v14M5 12h14', search:'M21 21l-5-5M3 10a7 7 0 1 0 14 0 7 7 0 0 0-14 0',
  close:'M6 6l12 12M6 18L18 6', arrow:'M5 12h14M13 6l6 6-6 6', external:'M14 3h7v7M21 3L10 14M10 3H3v18h18v-7',
  repository:'M5 3h13v18H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2M3 17h15M8 7h6',
  paper:'M6 3h9l4 4v14H6zM14 3v5h5M9 12h7M9 16h7',
  hf_model:'M12 3l9 5v9l-9 5-9-5V8zM3 8l9 5 9-5M12 13v9',
  hf_dataset:'M4 6c0-4 16-4 16 0s-16 4-16 0v12c0 4 16 4 16 0V6M4 12c0 4 16 4 16 0',
  note:'M5 3h14v18H5zM8 8h8M8 12h8M8 16h5', package:'M3 4h18v4H3zM5 8h14v12H5zM10 12h4', topic:'M5 9h14M5 15h14M10 4L8 20M16 4l-2 16', tool:'M14.5 5.5a4 4 0 0 0 4 4l-9 9-2.5-2.5 9-9a4 4 0 0 1-1.5-1.5z', collection:'M3 6h7l2 2h9v12H3zM3 6V4h7l2 2h9v2',
  decision:'M12 3v18M6 5h10l3 3-3 3H6zM18 13H8l-3 3 3 3h10z',
  check:'M5 12l4 4L19 6', more:'M5 12h.01M12 12h.01M19 12h.01', undo:'M9 14L4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3', pin:'M12 16v6M7 16h10l-2-5V4h1V2H8v2h1v7z', inbox:'M3 13h5l2 3h4l2-3h5M5 4h14l2 9v7H3v-7z', bookmark:'M6 3h12v18l-6-4-6 4z', upload:'M12 15V3M7 8l5-5 5 5M4 17v4h16v-4', merge:'M6 3v6a6 6 0 0 0 6 6h6M6 21v-6M15 12l3 3-3 3', download:'M12 3v12M7 10l5 5 5-5M4 17v4h16v-4', back:'M19 12H5m6-6-6 6 6 6', refresh:'M20 7v5h-5M4 17v-5h5M5 7a8 8 0 0 1 13-2l2 3M4 16l2 3a8 8 0 0 0 13-2', info:'M12 11v6m0-10v1M3 12a9 9 0 1 0 18 0 9 9 0 0 0-18 0', link:'M10 13a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-3 3M14 11a4 4 0 0 0-6 0l-4 4a4 4 0 0 0 6 6l3-3',
};
function Icon({ name, size = 19 }: { name: string; size?: number }) { return <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true"><path d={glyphs[name] || glyphs.note}/></svg>; }
const typeName = (type: string) => labels[type] || type;
const human = (value: string) => value.replaceAll('_', ' ');
function relationNote(value: string | null | undefined): string {
  if (!value) return '';
  try {
    const details = JSON.parse(value) as Record<string, unknown>;
    return [details.ecosystem, details.scope, details.specifier].filter(item => typeof item === 'string' && item).join(' · ');
  } catch { return ''; }
}
const safeHref = (value: unknown) => typeof value === 'string' && /^https?:\/\//.test(value) ? value : undefined;
const message = (error: unknown) => error instanceof Error ? error.message : 'Something went wrong.';
const active = (state: string) => ['pending', 'running', 'retry_wait'].includes(state);
function Badge({ type }: { type: string }) { return <span className={`badge type-${type}`}><Icon name={type} size={13}/>{typeName(type)}</span>; }
function ErrorBox({ error }: { error: string }) { return error ? <div className="error" role="alert"><Icon name="info"/>{error}</div> : null; }
function Modal({ title, children, close, drawer = false }: { title: string; children: React.ReactNode; close: () => void; drawer?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); return () => ref.current?.close(); }, []);
  return <dialog ref={ref} className={drawer ? 'dialog drawer' : 'dialog'} onCancel={close} onClick={e => { if (e.target === e.currentTarget) close(); }} aria-label={title}><header className="dialog-head"><span>{title}</span><button className="icon-button" onClick={close} aria-label="Close dialog"><Icon name="close"/></button></header>{children}</dialog>;
}

/** Bottom sheet for phones: a modal dialog anchored to the bottom edge, dismissed by tapping outside or Escape. */
function Sheet({ title, children, close }: { title: string; children: React.ReactNode; close: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); return () => ref.current?.close(); }, []);
  return <dialog ref={ref} className="dialog sheet" onCancel={close} onClick={e => { if (e.target === e.currentTarget) close(); }} aria-label={title}><span className="sheet-grip" aria-hidden="true"/>{children}</dialog>;
}

const statusLabels: Record<QueueState, string> = { to_read: 'To read', reading: 'Reading', done: 'Done' };
const priorities: Priority[] = ['high', 'normal', 'low'];
const queueable = ['repository', 'paper', 'hf_model', 'hf_dataset', 'package', 'tool'];
const capital = (value: string) => value.charAt(0).toUpperCase() + value.slice(1);
const nextStep: Partial<Record<QueueState, [QueueState, string]>> = { to_read: ['reading', 'Start reading'], reading: ['done', 'Mark done'] };
function shortDate(value: string | number | Date) { const d = new Date(value); return d.toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: d.getFullYear() === new Date().getFullYear() ? undefined : 'numeric' }); }
/** Relative for the last week ("today, 09:43", "3 days ago"), then an absolute date (ui-cheatsheet). */
function when(value: string | number | Date | null | undefined) {
  if (value == null || value === '') return '';
  const d = new Date(value); if (Number.isNaN(d.getTime())) return String(value);
  const seconds = (Date.now() - d.getTime()) / 1000; const time = d.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
  if (seconds >= 0 && seconds < 60) return 'just now';
  if (seconds >= 0 && seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  const days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86400000);
  if (days === 0) return `today, ${time}`;
  if (days === -1) return `yesterday, ${time}`;
  if (days > -7 && days < 0) return `${-days} days ago`;
  return shortDate(d);
}
function since(value: string) {
  const days = Math.floor((Date.now() - new Date(value).getTime()) / 86400000);
  return days <= 0 ? 'today' : days === 1 ? 'yesterday' : days < 7 ? `${days} days ago` : shortDate(value);
}

function ImportSummary({ result, close, imported }: { result: ImportResult; close: () => void; imported: (id: string) => void }) {
  const parts = [`${result.inputs.length} to fetch`, result.added.length ? `${result.added.length} added as papers` : '', result.existing.length ? `${result.existing.length} already saved` : '', result.skipped.length ? `${result.skipped.length} skipped` : ''].filter(Boolean);
  return <div className="dialog-content" role="status"><h2>{result.found ? `Found ${result.found} ${result.source === 'bibtex' ? (result.found === 1 ? 'entry' : 'entries') : (result.found === 1 ? 'star' : 'stars')}.` : 'Nothing to import.'}</h2><p className="muted">{parts.join(' · ')}{result.truncated ? '. Stopped at your limit.' : '.'}</p>{result.inputs.length > 0 && <p className="muted small">Papers, repositories, and models are fetched in the background with their evidence. You can follow the progress in Activity.</p>}{result.skipped.length > 0 && <details className="metadata"><summary>Skipped entries</summary><ul className="skip-list">{result.skipped.map((item, i) => <li key={i}><strong>{item.input}</strong> {item.reason}</li>)}</ul></details>}<footer className="form-footer"><button type="button" className="button secondary" onClick={close}>Done</button>{result.job_id && <button type="button" className="button primary" onClick={() => imported(result.job_id!)}>View import progress<Icon name="arrow" size={16}/></button>}</footer></div>;
}

function LibraryImport({ close, imported }: { close: () => void; imported: (id: string) => void }) {
  const [source, setSource] = useState<'stars'|'bibtex'>('stars');
  const [user, setUser] = useState(''); const [limit, setLimit] = useState(100); const [text, setText] = useState(''); const [fileName, setFileName] = useState('');
  const [queue, setQueue] = useState(true); const [addUnmatched, setAddUnmatched] = useState(true);
  const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const [result, setResult] = useState<ImportResult>();
  async function readFile(file: File | undefined) { if (!file) return; setError(''); if (file.size > 900_000) { setError('This file is larger than 900 KB. Import it from the command line with devos import bibtex.'); return; } setFileName(file.name); setText(await file.text()); }
  async function submit(e: React.FormEvent) { e.preventDefault(); setBusy(true); setError(''); try {
    const intent = { queue: queue ? 'to_read' as QueueState : null, priority: null, offline: false };
    setResult(source === 'stars' ? await api.importStars({ user, limit, ...intent }) : await api.importBibtex({ text, add_unmatched: addUnmatched, ...intent }));
  } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  if (result) return <ImportSummary result={result} close={close} imported={imported}/>;
  return <form onSubmit={submit} className="dialog-content library-import"><h2>Start from what you already follow.</h2><p className="muted">Bring in the repositories you starred on GitHub or the papers in your reference manager. Each item is fetched with its evidence, like any other import.</p>
    <fieldset className="choice-row"><legend>Import from</legend><label className={`choice ${source === 'stars' ? 'selected' : ''}`}><input type="radio" name="library-source" checked={source === 'stars'} onChange={() => setSource('stars')}/><Icon name="repository" size={17}/><span><strong>GitHub stars</strong><small>Public starred repositories</small></span></label><label className={`choice ${source === 'bibtex' ? 'selected' : ''}`}><input type="radio" name="library-source" checked={source === 'bibtex'} onChange={() => setSource('bibtex')}/><Icon name="paper" size={17}/><span><strong>BibTeX file</strong><small>From Zotero, Mendeley, or a .bib</small></span></label></fieldset>
    {source === 'stars' ? <div className="field-pair"><label>GitHub username<input autoFocus required value={user} onChange={e => setUser(e.target.value)} placeholder="octocat" autoComplete="off" spellCheck={false}/></label><label>Most recent stars<input type="number" min={1} max={1000} required value={limit} onChange={e => setLimit(Number(e.target.value))}/></label></div>
      : <><label className="file-drop">BibTeX file<span className="file-button"><Icon name="upload" size={16}/>{fileName || 'Choose a .bib file'}</span><input type="file" accept=".bib,.bibtex,.txt,text/plain" onChange={e => readFile(e.target.files?.[0])}/></label><label>Or paste entries<textarea rows={5} value={text} onChange={e => { setText(e.target.value); setFileName(''); }} placeholder={'@article{vaswani2017,\n  title = {Attention Is All You Need},\n  eprint = {1706.03762}, archivePrefix = {arXiv}\n}'} spellCheck={false}/></label><label className="checkbox"><input type="checkbox" checked={addUnmatched} onChange={e => setAddUnmatched(e.target.checked)}/>Add entries without an arXiv ID or supported link as papers</label></>}
    <label className="checkbox"><input type="checkbox" checked={queue} onChange={e => setQueue(e.target.checked)}/>Add imported items to my reading queue</label>
    {source === 'stars' && <p className="muted small">Without a GitHub token, GitHub allows about 60 requests an hour, so large imports pause and resume on their own. Devos uses GITHUB_TOKEN if it is set.</p>}
    <ErrorBox error={error}/><footer className="form-footer"><button type="button" className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={busy || (source === 'stars' ? !user.trim() : !text.trim())}>{busy ? 'Reading your library…' : 'Import library'}<Icon name="arrow" size={16}/></button></footer></form>;
}

function QueueControl({ id, status, changed }: { id: string; status?: QueueItem['status']; changed: () => void }) {
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function update(state: string, priority: Priority | null = null) { setBusy(true); setError(''); try { if (state) await api.setQueue(id, { state: state as QueueState, priority }); else await api.removeFromQueue(id); changed(); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  return <section className="queue-control" aria-busy={busy}><label>Reading status<select value={status?.state || ''} disabled={busy} onChange={e => update(e.target.value)}><option value="">Not in my queue</option>{Object.entries(statusLabels).map(([key, label]) => <option key={key} value={key}>{label}</option>)}</select></label>{status && <label>Priority<select value={status.priority} disabled={busy} onChange={e => update(status.state, e.target.value as Priority)}>{priorities.map(p => <option key={p} value={p}>{capital(p)}</option>)}</select></label>}{status && <small className="muted">Since {since(status.set_at)}</small>}<ErrorBox error={error}/></section>;
}

function ReadingQueue({ openEntity, refresh, revision, startImport }: { openEntity: (id: string) => void; refresh: () => void; revision: number; startImport: () => void }) {
  const [tab, setTab] = useState<'next'|'done'>('next'); const [page, setPage] = useState<QueuePage>(); const [error, setError] = useState(''); const [busy, setBusy] = useState('');
  const load = () => api.queue(tab === 'next' ? ['reading', 'to_read'] : ['done']).then(setPage).catch(e => setError(message(e)));
  useEffect(() => { setPage(undefined); load(); }, [tab, revision]);
  async function update(item: QueueItem, state: string, undo = true) { const previous = item.status; setBusy(item.id); setError(''); try { if (state) await api.setQueue(item.id, { state: state as QueueState, priority: null }); else await api.removeFromQueue(item.id); await load(); refresh(); if (undo && previous) toast(state === 'done' ? `Finished ${item.name}` : state === 'reading' ? `Reading ${item.name}` : state ? `Moved ${item.name} to ${statusLabels[state as QueueState].toLowerCase()}` : `Removed ${item.name} from your queue`, { action: { label: 'Undo', onClick: () => { api.setQueue(item.id, { state: previous.state, priority: previous.priority }).then(() => { load(); refresh(); }).catch(e => setError(message(e))); } } }); } catch (e) { setError(message(e)); } finally { setBusy(''); } }
  const counts = page?.counts || {};
  const groups: [QueueState, string][] = tab === 'next' ? [['reading', 'Reading now'], ['to_read', 'Up next']] : [['done', 'Finished']];
  return <div className="library-panel queue-panel"><div className="library-toolbar"><div className="segmented queue-filter" role="tablist" aria-label="Queue view"><button role="tab" aria-selected={tab === 'next'} className={tab === 'next' ? 'selected' : ''} onClick={() => setTab('next')}>Up next <span>{(counts.reading || 0) + (counts.to_read || 0)}</span></button><button role="tab" aria-selected={tab === 'done'} className={tab === 'done' ? 'selected' : ''} onClick={() => setTab('done')}>Done <span>{counts.done || 0}</span></button></div><button className="button secondary small-button" onClick={startImport}><Icon name="upload" size={15}/>Import a library</button></div><ErrorBox error={error}/>
    {!page ? <div className="loading">Loading your queue…</div> : page.items.length ? groups.map(([state, label]) => { const items = page.items.filter(item => item.status?.state === state); return items.length > 0 && <section key={state} aria-label={label}><h3 aria-level={2} className="queue-group">{label}<span className="count">{items.length}</span></h3>{items.map(item => { const status = item.status!; const step = nextStep[status.state]; return <div className="queue-row" key={item.id} aria-busy={busy === item.id}><button className="queue-open" onClick={() => openEntity(item.id)}><span className={`entity-icon type-${item.type_key}`}><Icon name={item.type_key}/></span><span className="entity-copy"><strong>{item.name}</strong><span>{item.description || String(item.canonical_url || '').replace('https://', '') || typeName(item.type_key)}</span></span></button><span className="queue-meta">{status.state === 'to_read' && status.priority !== 'normal' && <span className={`priority priority-${status.priority}`}>{capital(status.priority)} priority</span>}<small>{status.state === 'done' ? 'Finished' : status.state === 'reading' ? 'Started' : 'Added'} {since(status.set_at)}</small></span><span className="queue-actions">{step && <button className="button secondary small-button" disabled={busy === item.id} onClick={() => update(item, step[0])}>{step[1]}</button>}<select className="quiet-select" aria-label={`More actions for ${item.name}`} value="more" disabled={busy === item.id} onChange={e => update(item, e.target.value)}><option value="more" disabled hidden>More</option>{Object.entries(statusLabels).filter(([key]) => key !== status.state).map(([key, label]) => <option key={key} value={key}>Move to {label.toLowerCase()}</option>)}<option value="">Remove from queue</option></select></span></div>; })}</section>; })
      : <div className="blank-panel"><Icon name="bookmark" size={30}/><h3 aria-level={2}>{tab === 'next' ? 'Your queue is clear' : 'Nothing finished yet'}</h3><p>{tab === 'next' ? 'Open any paper or repository and set its reading status, or import your GitHub stars or a BibTeX file straight into the queue.' : 'Items you mark as done are listed here, most recent first.'}</p>{tab === 'next' && <button className="button primary" onClick={startImport}><Icon name="upload" size={16}/>Import a library</button>}</div>}
    {page?.truncated && <p className="muted small queue-note">Showing the first {page.items.length} of {page.total}. Use devos queue on the command line for the full list.</p>}
  </div>;
}

/** Client-side guess of what a pasted line is, mirroring the adapters, so people see it before importing. */
function recognize(line: string): [string, string] {
  const v = line.trim();
  if (/^(hf:|huggingface:)?(https?:\/\/(www\.)?huggingface\.co\/)?datasets\//i.test(v)) return ['hf_dataset', 'Hugging Face dataset'];
  if (/^(hf:|huggingface:)|^https?:\/\/(www\.)?huggingface\.co\//i.test(v)) return ['hf_model', 'Hugging Face model'];
  if (/^arxiv:|^https?:\/\/(www\.|export\.)?arxiv\.org\/(abs|pdf)\/|^\d{4}\.\d{4,5}(v\d+)?$|^[a-z-]+(\.[A-Z]{2})?\/\d{7}$/i.test(v)) return ['paper', 'arXiv paper'];
  if (/^https?:\/\/(www\.)?github\.com\/[\w.-]+\/[\w.-]+|^[\w.-]+\/[\w.-]+$/i.test(v)) return ['repository', 'GitHub repository'];
  return ['', 'Not recognised'];
}
function AddSource({ close, imported, added, initial = 'source' }: { close: () => void; imported: (id: string) => void; added: (id: string) => void; initial?: 'source'|'note'|'library' }) {
  const [mode, setMode] = useState<'source'|'note'|'library'>(initial);
  const [input, setInput] = useState(''); const [title, setTitle] = useState(''); const [offline, setOffline] = useState(false);
  const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const lines = mode === 'source' ? input.split('\n').map(line => line.trim()).filter(Boolean) : [];
  async function submit(e: React.FormEvent) { e.preventDefault(); setBusy(true); setError(''); try {
    if (mode === 'source') { const inputs = input.split('\n').map(s => s.trim()).filter(Boolean); const job = await api.ingest({ inputs, offline }); toast(`Importing ${inputs.length === 1 ? inputs[0].replace(/^https?:\/\//, '') : `${inputs.length} sources`}`, { description: 'Follow its progress in Activity.' }); imported(job.id); }
    else { const note = await api.add({ type: 'note', name: title, body: input }); toast.success('Note saved'); added(note.id); }
  } catch(e) { setError(message(e)); } finally { setBusy(false); } }
  const tabs = <div className="segmented"><button type="button" className={mode === 'source' ? 'selected' : ''} onClick={() => setMode('source')}>Import a source</button><button type="button" className={mode === 'library' ? 'selected' : ''} onClick={() => setMode('library')}>Import a library</button><button type="button" className={mode === 'note' ? 'selected' : ''} onClick={() => setMode('note')}>Write a note</button></div>;
  if (mode === 'library') return <Modal title="Add to your vault" close={close}><div className="dialog-tabs">{tabs}</div><LibraryImport close={close} imported={imported}/></Modal>;
  return <Modal title="Add to your vault" close={close}><form onSubmit={submit} className="dialog-content">{tabs}<h2>{mode === 'source' ? 'Bring your research together.' : 'Keep a thought worth finding.'}</h2><p className="muted">{mode === 'source' ? 'Paste a GitHub repository, arXiv paper, or Hugging Face model or dataset. We’ll save its content and connect its references.' : 'Notes stay in your vault and can be linked to any saved item.'}</p>{mode === 'note' && <label>Title<input autoFocus required value={title} onChange={e => setTitle(e.target.value)} placeholder="A thought, an idea, a connection…"/></label>}<label>{mode === 'source' ? 'Source URLs · one per line' : 'Your note'}<textarea autoFocus={mode === 'source'} required rows={5} value={input} onChange={e => setInput(e.target.value)} placeholder={mode === 'source' ? 'https://arxiv.org/abs/1706.03762\nhttps://huggingface.co/google-bert/bert-base-uncased' : 'What would you like to remember?'}/></label>{mode === 'source' && <>{lines.length ? <ul className="recognized" aria-live="polite">{lines.slice(0, 8).map((line, i) => { const [type, label] = recognize(line); return <li key={i} className={type ? '' : 'unknown'}>{type ? <Icon name={type} size={14}/> : <Icon name="info" size={14}/>}<span>{line.replace(/^https?:\/\//, '')}</span><small>{label}</small></li>; })}{lines.length > 8 && <li className="more">and {lines.length - 8} more</li>}</ul> : <div className="source-hints"><span><Icon name="repository" size={15}/>GitHub</span><span><Icon name="paper" size={15}/>arXiv</span><span><Icon name="hf_model" size={15}/>Hugging Face</span></div>}<label className="checkbox"><input type="checkbox" checked={offline} onChange={e => setOffline(e.target.checked)}/>Use saved snapshots only</label></>}<ErrorBox error={error}/><footer className="form-footer"><button type="button" className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={busy || !input.trim()}>{busy ? 'Saving…' : mode === 'source' ? (lines.length > 1 ? `Import ${lines.length} sources` : 'Import source') : 'Save note'}<Icon name="arrow" size={16}/></button></footer></form></Modal>;
}

function ImpactPreview({ id, openEntity }: { id: string; openEntity: (id: string) => void }) {
  const [impact, setImpact] = useState<Impact>();
  const [error, setError] = useState('');
  useEffect(() => {
    let live = true;
    api.impact(id).then(value => { if (live) setImpact(value); }).catch(reason => { if (live) setError(message(reason)); });
    return () => { live = false; };
  }, [id]);
  const downstream = impact?.nodes.filter(node => node.depth > 0) || [];
  return <section className="impact-preview">
    <div className="section-heading"><h3 aria-level={2}>Downstream impact <span className="count">{downstream.length}</span></h3></div>
    <p className="muted small">Saved items that directly or indirectly declare this dependency or model lineage.</p>
    <ErrorBox error={error}/>
    {impact && (downstream.length ? <div className="impact-list">{downstream.map(node =>
      <button key={node.id} onClick={() => openEntity(node.id)}>
        <Badge type={node.type_key}/><span>{node.name}</span><small>{node.depth} {node.depth === 1 ? 'step' : 'steps'} away</small>
      </button>)}</div> : <p className="muted small">No saved downstream items found.</p>)}
    {impact?.truncated && <p className="muted small">Showing the first 100 items within three steps.</p>}
  </section>;
}

const trailLabels: Record<TrailLabel, [string, string]> = {
  confirmed: ['Confirmed', 'You marked it, or the paper and the item link each other.'],
  author_linked: ['Author linked', 'The paper links it; it does not link back.'],
  mentioned: ['Mentioned', 'Only the item points at the paper.'],
};
const trailGroups: [keyof Pick<Trail, 'implementations' | 'models' | 'datasets'>, string, string][] = [
  ['implementations', 'Implementations', 'No saved repository links this paper yet.'],
  ['models', 'Models', 'No saved model cites this paper.'],
  ['datasets', 'Datasets', 'No datasets found through these models.'],
];
const sideText: Record<string, string> = { from_paper: 'Paper links it', to_paper: 'Links the paper', lineage: 'Declared link' };

function TrailRow({ item, openEntity, startImport, busy, confirm }: { item: TrailItem; openEntity: (id: string) => void; startImport: (inputs: string[]) => void; busy: boolean; confirm: (id: string) => void }) {
  const url = safeHref(item.canonical_url);
  const tag = item.label ? trailLabels[item.label][0] : `${item.depth} steps away`;
  return <li className="trail-row">
    <div className="trail-row-main">
      <button className="trail-name" onClick={() => openEntity(item.id)}><Icon name={item.type_key} size={15}/><span>{item.name || item.id}</span></button>
      {item.label ? <span className={`trail-label label-${item.label}`}>{item.label === 'confirmed' && <Icon name="check" size={12}/>}{tag}</span> : <span className="trail-depth">{tag}</span>}
    </div>
    <p className="trail-reason">{item.reason}{!item.imported && <em> Not imported.</em>}</p>
    <div className="trail-actions">
      {!item.imported && url && <button className="text-button" disabled={busy} onClick={() => startImport([url])}><Icon name="download" size={13}/>Import</button>}
      {item.can_confirm && <button className="text-button" disabled={busy} onClick={() => confirm(item.id)}><Icon name="check" size={13}/>Mark as implementation</button>}
      {item.evidence.length > 0 && <details className="trail-evidence"><summary>Evidence <span className="count">{item.evidence.length}</span></summary><ul>{item.evidence.map(e => <li key={e.claim_id}><span>{sideText[e.side]} · {human(e.relation)} · {e.origin === 'manual' ? 'your link' : e.origin}</span>{safeHref(e.source_url) ? <a href={safeHref(e.source_url)} target="_blank" rel="noreferrer">Source{e.observed_at ? `, ${when(e.observed_at)}` : ''}<Icon name="external" size={11}/></a> : null}</li>)}</ul></details>}
    </div>
  </li>;
}

function Discovery({ paper, startImport, close }: { paper: string; startImport: (inputs: string[]) => void; close: () => void }) {
  const [result, setResult] = useState<DiscoverResult>(); const [error, setError] = useState(''); const [chosen, setChosen] = useState<Set<string>>(new Set());
  useEffect(() => { let live = true; api.discover(paper).then(value => { if (!live) return; setResult(value); setChosen(new Set(value.candidates.filter(c => !c.imported).map(c => c.input))); }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [paper]);
  const toggle = (input: string) => setChosen(current => { const next = new Set(current); if (next.has(input)) next.delete(input); else next.add(input); return next; });
  return <section className="trail-discovery" aria-live="polite">
    <div className="section-heading"><h4 aria-level={3}>On Hugging Face</h4><button className="icon-button" onClick={close} aria-label="Close Hugging Face results"><Icon name="close" size={15}/></button></div>
    <ErrorBox error={error}/>
    {!result && !error && <p className="muted small">Searching for models and datasets tagged with this paper…</p>}
    {result && (result.candidates.length ? <>
      <p className="muted small">Items tagged arXiv:{String(result.paper.arxiv_id)}, most downloaded first. Imported items join the trail as mentioned.</p>
      <ul className="discovery-list">{result.candidates.map(c => <li key={c.input}><label className="checkbox"><input type="checkbox" disabled={c.imported} checked={c.imported || chosen.has(c.input)} onChange={() => toggle(c.input)}/><Icon name={c.kind === 'model' ? 'hf_model' : 'hf_dataset'} size={14}/><span className="discovery-name">{c.repo_id}</span><small>{c.imported ? 'Saved' : c.entity_id ? 'Referenced' : 'New'}{c.downloads != null ? ` · ${c.downloads.toLocaleString()} downloads` : ''}</small></label></li>)}</ul>
      {Object.values(result.truncated).some(Boolean) && <p className="muted small">More results exist. Use devos discover with --limit for the full list.</p>}
      <button className="button primary small-button" disabled={!chosen.size} onClick={() => startImport([...chosen])}><Icon name="download" size={14}/>Import {chosen.size || ''} selected</button>
    </> : <p className="muted small">Nothing on Hugging Face is tagged with this paper yet.</p>)}
  </section>;
}

function PaperTrail({ id, openEntity, imported, changed }: { id: string; openEntity: (id: string) => void; imported: (id: string) => void; changed: () => void }) {
  const [trail, setTrail] = useState<Trail>(); const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const [discovering, setDiscovering] = useState(false);
  const load = () => api.trail(id).then(setTrail).catch(e => setError(message(e)));
  useEffect(() => { setTrail(undefined); setError(''); load(); }, [id]);
  async function startImport(inputs: string[]) { setBusy(true); setError(''); try { const job = await api.ingest({ inputs }); imported(job.id); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  async function confirm(repository: string) { setBusy(true); setError(''); try { await api.link({ subject: repository, relation: 'implements', object: id }); await load(); changed(); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  const total = trail ? trail.implementations.length + trail.models.length + trail.datasets.length : 0;
  const gaps = trail?.missing.filter(gap => gap.kind !== 'not_imported') || [];
  const stubs = trail?.missing.filter(gap => gap.kind === 'not_imported' && gap.input).map(gap => String(gap.input)) || [];
  return <section className="paper-trail" aria-labelledby="trail-heading" aria-busy={busy}>
    <div className="section-heading"><h3 aria-level={2} id="trail-heading">From paper to code <span className="count">{total}</span></h3>{trail?.paper.arxiv_id && !discovering && <button className="text-button" onClick={() => setDiscovering(true)}><Icon name="search" size={13}/>Find on Hugging Face</button>}</div>
    {trail && <p className="trail-summary">{(Object.keys(trailLabels) as TrailLabel[]).map(label => <span key={label} title={trailLabels[label][1]} className={`trail-label label-${(trail.counts[label] ?? 0) ? label : 'zero'}`}>{trail.counts[label] ?? 0} {trailLabels[label][0].toLowerCase()}</span>)}</p>}
    <ErrorBox error={error}/>
    {!trail && !error && <div className="loading">Following the trail…</div>}
    {discovering && <Discovery paper={id} startImport={startImport} close={() => setDiscovering(false)}/>}
    {trail && trailGroups.map(([key, title, empty]) => <div className="trail-group" key={key}>
      <h4 aria-level={3}>{title} <span className="count">{trail[key].length}</span></h4>
      {trail[key].length ? <ul>{trail[key].map(item => <TrailRow key={item.id} item={item} openEntity={openEntity} startImport={startImport} busy={busy} confirm={confirm}/>)}</ul> : <p className="muted small">{empty}</p>}
    </div>)}
    {trail && (gaps.length > 0 || stubs.length > 0) && <div className="trail-group trail-missing"><h4 aria-level={3}>Missing</h4><ul>
      {gaps.map(gap => <li key={gap.kind + (gap.entity_id || '')}><Icon name="info" size={14}/><span>{gap.message}</span>{gap.kind === 'paper_not_imported' && safeHref(gap.input) && <button className="text-button" disabled={busy} onClick={() => startImport([String(gap.input)])}>Import paper</button>}{gap.kind === 'no_implementation' && trail.paper.arxiv_id && !discovering && <button className="text-button" onClick={() => setDiscovering(true)}>Look for models</button>}</li>)}
      {stubs.length > 0 && <li><Icon name="download" size={14}/><span>{stubs.length} {stubs.length === 1 ? 'item is' : 'items are'} referenced but not imported.</span><button className="text-button" disabled={busy} onClick={() => startImport(stubs.slice(0, 100))}>Import {stubs.length === 1 ? 'it' : 'all'}</button></li>}
    </ul></div>}
    {trail && <details className="trail-legend"><summary>How links are labelled</summary><dl>{(Object.keys(trailLabels) as TrailLabel[]).map(label => <div key={label}><dt>{trailLabels[label][0]}</dt><dd>{trailLabels[label][1]}</dd></div>)}</dl></details>}
  </section>;
}

/** Short facts worth seeing before anything else: licence, language, task, stars. */
function factChips(metadata: unknown): [string, string][] {
  if (!metadata || typeof metadata !== 'object' || Array.isArray(metadata)) return [];
  const m = { ...(metadata as Record<string, unknown>), ...(((metadata as Record<string, unknown>).card_data as Record<string, unknown>) || {}) };
  const license = typeof m.license === 'object' && m.license ? (m.license as Record<string, unknown>).spdx_id : m.license;
  const out: [string, string][] = [];
  if (license) out.push(['Licence', String(license)]);
  if (m.language && typeof m.language === 'string') out.push(['Language', m.language]);
  if (m.pipeline_tag) out.push(['Task', human(String(m.pipeline_tag))]);
  if (typeof m.stargazers_count === 'number') out.push(['Stars', m.stargazers_count.toLocaleString()]);
  if (typeof m.downloads === 'number') out.push(['Downloads', m.downloads.toLocaleString()]);
  if (m.archived === true) out.push(['Status', 'Archived']);
  return out.slice(0, 5);
}
function EntityPanel({ id, close, openEntity, imported, explore, changed, openDecision, record }: { id: string; close: () => void; openEntity: (id: string) => void; imported: (id: string) => void; explore: (id: string) => void; changed: () => void; openDecision: (id: string) => void; record: (chosen: { id: string; name: string; type_key: string }[]) => void }) {
  const [entity, setEntity] = useState<Entity>(); const [graph, setGraph] = useState<Graph>(); const [tab, setTab] = useState('overview');
  const [error, setError] = useState(''); const [editing, setEditing] = useState(false); const [description, setDescription] = useState(''); const [busy, setBusy] = useState(false);
  const [linking, setLinking] = useState(false); const [targets, setTargets] = useState<Page>(); const [target, setTarget] = useState(''); const [relation, setRelation] = useState('mentions'); const [targetSearch, setTargetSearch] = useState('');
  useEffect(() => { let live = true; setEntity(undefined); setError(''); Promise.all([api.entity(id), api.graph(id, 100)]).then(([entity, graph]) => { if(live) { setEntity(entity); setGraph(graph); setDescription(String(entity.values.description || '')); } }).catch(e => {if(live) setError(message(e));}); return () => {live = false;}; }, [id]);
  useEffect(() => { if(linking) api.entities(targetSearch).then(setTargets).catch(e => setError(message(e))); }, [linking, targetSearch]);
  async function refresh(replay = false) { if(!entity) return; setBusy(true); try { const url = safeHref(entity.values.canonical_url); if(!url) throw new Error('This item has no importable source URL.'); const result = await api.ingest({inputs:[url], replay}); imported(result.id); } catch(e) {setError(message(e));} finally {setBusy(false);} }
  async function save() {setBusy(true); try {setEntity(await api.edit(id,{description})); setEditing(false); changed(); toast.success('Description saved');} catch(e){setError(message(e));} finally {setBusy(false);} }
  async function link(e: React.FormEvent) {e.preventDefault(); setBusy(true); try { await api.link({subject:id, relation, object:target}); setEntity(await api.entity(id)); setGraph(await api.graph(id,100)); setLinking(false); changed(); } catch(e){setError(message(e));} finally{setBusy(false);} }
  return <Modal title="Inside your vault" close={close} drawer><div className="detail-content"><ErrorBox error={error}/>{!entity ? <div className="loading">Loading item…</div> : <><div className="detail-type"><Badge type={entity.type_key}/><span className="muted small">Saved {when(entity.created_at)}</span></div><h1 className="detail-title">{String(entity.values.name || entity.id)}</h1>{safeHref(entity.values.canonical_url) && <a className="source-link" href={safeHref(entity.values.canonical_url)} target="_blank" rel="noreferrer">{String(entity.values.canonical_url).replace('https://','')}<Icon name="external" size={14}/></a>}<div className="detail-summary">{editing ? <div className="description-edit"><textarea aria-label="Manual description" rows={4} value={description} onChange={e=>setDescription(e.target.value)} autoFocus/><div className="detail-actions"><button className="button primary small-button" disabled={busy} onClick={save}>Save description</button><button className="button secondary small-button" onClick={()=>setEditing(false)}>Cancel</button></div></div> : <p className="description-lead">{String(entity.values.description || (entity.type_key==='package' ? 'Recorded from a repository dependency manifest.' : 'No description yet. Add your own, or import this referenced source to fetch its details.'))} <button className="text-button inline-edit" onClick={()=>setEditing(true)}>Edit</button></p>}{factChips(entity.values.metadata).length>0&&<ul className="fact-chips" aria-label="Key facts">{factChips(entity.values.metadata).map(([label,value])=><li key={label}><span>{label}</span>{value}</li>)}</ul>}</div><div className="detail-actions"><button className="button secondary small-button" onClick={() => explore(id)}><Icon name="graph" size={15}/>Explore connections</button>{safeHref(entity.values.canonical_url) && entity.type_key!=="package" && <button className="button secondary small-button" disabled={busy} onClick={() => refresh()}><Icon name="refresh" size={15}/>Refresh source</button>}</div><div className="track-grid">{queueable.includes(entity.type_key) && <QueueControl id={id} status={entity.values.status as QueueItem['status']} changed={async () => { try { setEntity(await api.entity(id)); } catch (e) { setError(message(e)); } changed(); }}/>}{!['note','decision'].includes(entity.type_key)&&<WatchControl id={id}/>}</div>{entity.type_key==='decision'?<section className="entity-decisions"><p className="muted small">This is a decision record. Its options, evidence, and review status live on the Decisions page.</p><button className="button primary small-button" onClick={()=>openDecision(id)}><Icon name="decision" size={15}/>Open decision record</button></section>:<EntityDecisions key={id} id={id} name={String(entity.values.name || id)} type={entity.type_key} openDecision={openDecision} record={record}/>}{entity.type_key==='paper'&&<PaperTrail id={id} openEntity={openEntity} imported={imported} changed={changed}/>}{["package","repository","tool","hf_model"].includes(entity.type_key)&&<ImpactPreview id={id} openEntity={openEntity}/>}<div className="tabs"><button className={tab==='overview'?'selected':''} onClick={()=>setTab('overview')}>Connections <span>{entity.relations.length}</span></button><button className={tab==='evidence'?'selected':''} onClick={()=>setTab('evidence')}>Evidence <span>{entity.claims?.length || 0}</span></button></div>{tab==='overview' ? <><div className="section-heading"><h3 aria-level={2}>Connections <span className="count">{entity.relations.length}</span></h3><button className="text-button" onClick={()=>setLinking(!linking)}><Icon name="plus" size={14}/>Link item</button></div>{linking && <form className="link-form" onSubmit={link}><label>Relationship<select value={relation} onChange={e=>setRelation(e.target.value)}>{['mentions','cites','implements','source_repository','depends_on','fine_tuned_from','derived_from','uses_dataset','part_of','tagged_with','similar_to'].map(r=><option key={r} value={r}>{human(r)}</option>)}</select></label><label>Find an item<input value={targetSearch} onChange={e=>setTargetSearch(e.target.value)} placeholder="Search your vault…"/></label><select required aria-label="Target item" value={target} onChange={e=>setTarget(e.target.value)}><option value="">Choose an item</option>{targets?.items.filter(item=>item.id!==id).map(item=><option key={item.id} value={item.id}>{item.name}</option>)}</select><button className="button primary small-button" disabled={busy || !target}>Create link</button></form>}{entity.relations.length ? <div className="connection-list">{entity.relations.map(edge=>{const other=edge.subject_id===id?edge.object_id:edge.subject_id; const node=graph?.nodes.find(n=>n.id===other);return <button key={edge.id} onClick={()=>openEntity(other)}><span className="connection-label">{edge.subject_id===id?human(edge.relation_key):`← ${human(edge.relation_key)}`}{relationNote(edge.qualifiers_json)&&<small>{relationNote(edge.qualifiers_json)}</small>}</span><span><Icon name={node?.type_key || 'link'} size={15}/>{node?.name || other.slice(0,8)}</span><Icon name="arrow" size={14}/></button>;})}</div>:<p className="muted">No connections yet. Add a link to another item in your vault.</p>}{entity.relations_truncated&&<p className="muted">More connections are available in the graph.</p>}{entity.values.body && <><h3 aria-level={2}>Note</h3><pre className="document-text" tabIndex={0} aria-label="Note text">{String(entity.values.body)}</pre></>}{entity.values.readme && <><h3 aria-level={2}>Source document</h3><pre className="document-text" tabIndex={0} aria-label="Source document">{String(entity.values.readme)}</pre></>}{entity.values.metadata && <details className="metadata"><summary>Source metadata</summary><pre>{JSON.stringify(entity.values.metadata,null,2)}</pre></details>}</> : <div className="evidence-list"><p className="muted">Every claim keeps its source. Your manual edits take priority; previous evidence remains inspectable.</p>{entity.claims?.map((claim: Record<string,unknown>)=><article key={String(claim.id)}><div><strong>{human(String(claim.predicate))}</strong><span className={`state state-${claim.state}`}>{String(claim.origin)} · {String(claim.state)}</span></div><pre>{typeof claim.value==='string'?claim.value:JSON.stringify(claim.value,null,2)}</pre>{safeHref(claim.source_url)&&<a href={safeHref(claim.source_url)} target="_blank" rel="noreferrer">View evidence source <Icon name="external" size={12}/></a>}<small>{String(claim.producer_key)} {String(claim.producer_version)} · {when(String(claim.last_seen_at))}</small>{claim.state==='active'&&entity.type_key!=='decision'&&<CiteInDecision claimId={String(claim.id)} changed={changed}/>}<details><summary>Provenance details</summary><pre>{JSON.stringify({snapshot:claim.snapshot_id,hash:claim.artifact_hash,observations:claim.observations},null,2)}</pre></details></article>)}</div>}</>}</div></Modal>;
}

/** Deterministic force layout: starts from type clusters, then springs pull linked items together. */
function layoutGraph(graph: Graph, groups: string[]): Map<string, { x: number; y: number }> {
  const present = groups.filter(type => graph.nodes.some(node => node.type_key === type));
  const pos = new Map<string, { x: number; y: number }>();
  present.forEach((type, group) => { const nodes = graph.nodes.filter(node => node.type_key === type); const angle = (group / Math.max(present.length, 1)) * Math.PI * 2 - Math.PI / 2; const cx = 500 + (present.length === 1 ? 0 : Math.cos(angle) * 250); const cy = 300 + (present.length === 1 ? 0 : Math.sin(angle) * 170); nodes.forEach((node, i) => { const a = i / nodes.length * Math.PI * 2; const r = nodes.length === 1 ? 0 : Math.min(90, 30 + nodes.length * 7); pos.set(node.id, { x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r }); }); });
  const ids = graph.nodes.map(n => n.id); const n = ids.length; if (n < 2 || n > 400) return pos;
  const edges = graph.edges.filter(e => pos.has(e.subject_id) && pos.has(e.object_id));
  const k = Math.sqrt((900 * 520) / n) * 0.62;
  for (let iter = 0; iter < 260; iter++) {
    const t = 18 * (1 - iter / 260) + 0.5; const disp = new Map(ids.map(id => [id, { x: 0, y: 0 }]));
    for (let i = 0; i < n; i++) for (let j = i + 1; j < n; j++) { const a = pos.get(ids[i])!, b = pos.get(ids[j])!; let dx = a.x - b.x, dy = a.y - b.y; let d = Math.hypot(dx, dy) || 0.01; const f = (k * k) / d; dx /= d; dy /= d; const da = disp.get(ids[i])!, db = disp.get(ids[j])!; da.x += dx * f; da.y += dy * f; db.x -= dx * f; db.y -= dy * f; }
    for (const e of edges) { const a = pos.get(e.subject_id)!, b = pos.get(e.object_id)!; let dx = a.x - b.x, dy = a.y - b.y; const d = Math.hypot(dx, dy) || 0.01; const f = (d * d) / k; dx /= d; dy /= d; const da = disp.get(e.subject_id)!, db = disp.get(e.object_id)!; da.x -= dx * f; da.y -= dy * f; db.x += dx * f; db.y += dy * f; }
    for (const id of ids) { const p = pos.get(id)!, d = disp.get(id)!; const len = Math.hypot(d.x, d.y) || 1; p.x += (d.x / len) * Math.min(len, t) + (500 - p.x) * 0.01; p.y += (d.y / len) * Math.min(len, t) + (300 - p.y) * 0.012; p.x = Math.max(60, Math.min(940, p.x)); p.y = Math.max(40, Math.min(555, p.y)); }
  }
  return pos;
}
function GraphView({ graph, open, root, clear }: { graph: Graph; open: (id: string) => void; root: string; clear: () => void }) {
  const phone = typeof window !== 'undefined' && window.matchMedia('(max-width: 600px)').matches;
  const touch = typeof window !== 'undefined' && window.matchMedia('(hover: none)').matches;
  const [zoom, setZoom] = useState(phone ? 1.3 : 1); const [hover, setHover] = useState('');
  const groups = ['paper','repository','hf_model','hf_dataset','note','package','tool','collection','topic','decision'];
  const positions = React.useMemo(() => layoutGraph(graph, groups), [graph]);
  const present = groups.filter(type=>graph.nodes.some(node=>node.type_key===type));
  const degree = new Map<string, number>(); graph.edges.forEach(e => { degree.set(e.subject_id, (degree.get(e.subject_id) || 0) + 1); degree.set(e.object_id, (degree.get(e.object_id) || 0) + 1); });
  const hubs = new Set([...degree.entries()].sort((a, b) => b[1] - a[1]).slice(0, phone ? 4 : 8).map(([id]) => id));
  const neighbors=new Set([hover,...graph.edges.filter(edge=>edge.subject_id===hover||edge.object_id===hover).flatMap(edge=>[edge.subject_id,edge.object_id])]);
  const showLabel = (id: string) => hover ? neighbors.has(id) : graph.nodes.length <= 12 || zoom >= 1.5 || id === root || hubs.has(id);
  const radius = (id: string) => (id === root ? 22 : 14 + Math.min(degree.get(id) || 0, 8) * 1.1);
  return <div className="graph-panel"><div className="graph-toolbar"><div><strong>{root?'Connected neighborhood':'Your knowledge graph'}</strong><span>{graph.nodes.length} items · {graph.edges.length} connections</span></div><div className="graph-controls">{root&&<button className="button secondary small-button" onClick={clear}>Show all</button>}<label>Zoom<input aria-label="Graph zoom" type="range" min="0.6" max="2.2" step="0.1" value={zoom} onChange={e=>setZoom(Number(e.target.value))}/></label></div></div>{graph.nodes.length ? <svg className="graph-canvas" viewBox="0 0 1000 600" aria-label="Interactive knowledge graph"><defs><marker id="arrowhead" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6" fill="#a7b4ca"/></marker><marker id="arrowhead-on" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto"><path d="M0 0L6 3L0 6" fill="#526edb"/></marker><pattern id="dots" x="0" y="0" width="20" height="20" patternUnits="userSpaceOnUse"><circle cx="1" cy="1" r="1" fill="#e6eaf2"/></pattern></defs><rect width="1000" height="600" fill="url(#dots)"/><g transform={`translate(500 300) scale(${zoom}) translate(-500 -300)`}>
    <g className="graph-edges">{graph.edges.map(edge=>{const a=positions.get(edge.subject_id),b=positions.get(edge.object_id);if(!a||!b)return null;const on=hover&&(edge.subject_id===hover||edge.object_id===hover);const dx=b.x-a.x,dy=b.y-a.y,d=Math.hypot(dx,dy)||1;const rb=radius(edge.object_id)+3;return <line key={edge.id} x1={a.x} y1={a.y} x2={b.x-dx/d*rb} y2={b.y-dy/d*rb} stroke={on?'#526edb':'#c3cddd'} strokeWidth={on?1.8:1.2} opacity={hover?(on?1:0.12):0.55} markerEnd={on?'url(#arrowhead-on)':'url(#arrowhead)'}><title>{human(edge.relation_key)}</title></line>;})}</g>
    {graph.nodes.map(node=>{const p=positions.get(node.id)!;const r=radius(node.id);return <g key={node.id} transform={`translate(${p.x} ${p.y})`} role="button" tabIndex={0} aria-label={`${node.name}, ${typeName(node.type_key)}`} onClick={()=>open(node.id)} onKeyDown={e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();open(node.id);}}} onMouseEnter={()=>setHover(node.id)} onMouseLeave={()=>setHover('')} onFocus={()=>setHover(node.id)} onBlur={()=>setHover('')} className={`graph-node type-${node.type_key}${node.id===root?' root':''}`} opacity={hover&&!neighbors.has(node.id)?0.25:1}><circle r={r}/><path d={glyphs[node.type_key]||glyphs.note} transform={`translate(${-r*0.5} ${-r*0.5}) scale(${r/24})`} fill="none" stroke="currentColor" strokeWidth={1.6*24/r} strokeLinecap="round" strokeLinejoin="round"/><title>{node.name}</title></g>;})}
    <g className="graph-labels" aria-hidden="true">{graph.nodes.filter(node=>showLabel(node.id)).map(node=>{const p=positions.get(node.id)!;const label=node.name.length>30?node.name.slice(0,28)+'…':node.name;return <text key={node.id} x={p.x} y={p.y+radius(node.id)+15} textAnchor="middle" className={`node-label${hover===node.id?' on':''}`}>{label}</text>;})}</g>
  </g></svg> : <Empty onAdd={clear} graph/>}{graph.nodes.length > 0 && <div className="graph-hubs"><h3 aria-level={2}>Most connected</h3><ul>{[...graph.nodes].sort((a, b) => (degree.get(b.id) || 0) - (degree.get(a.id) || 0)).slice(0, 6).map(node => <li key={node.id}><button onClick={() => open(node.id)}><span className={`entity-icon type-${node.type_key}`}><Icon name={node.type_key} size={16}/></span><span>{node.name}</span><small>{degree.get(node.id) || 0} links</small></button></li>)}</ul></div>}<div className="graph-legend">{present.map(type=><Badge key={type} type={type}/>)}<span>{touch?'Tap an item to open it':'Hover to trace links · click to open'}</span></div>{graph.truncated&&<div className="notice">Showing a bounded view of your graph. Open an item’s connections to explore its neighborhood.</div>}</div>;
}

function Empty({onAdd, graph=false}:{onAdd:()=>void;graph?:boolean}) {return <div className="empty"><div className="empty-art"><span className="type-paper"><Icon name="paper" size={27}/></span><i/><span className="type-hf_model"><Icon name="hf_model" size={32}/></span><i/><span className="type-repository"><Icon name="repository" size={27}/></span></div><h2>{graph?'A graph starts with a connection.':'A home for your next discovery.'}</h2><p>Save a paper, model, or repository. Keep the evidence.<br/>See how your ideas connect.</p><button className="button primary" onClick={onAdd}><Icon name="plus" size={17}/>Add your first source</button><small>Stored on your device. Ready to explore offline.</small></div>;}

function jobTitle(job: JobSummary): string {
  const n = job.target_count || 0; const what = job.mode === 'replay' ? 'Re-extracted' : 'Imported';
  if (active(job.state)) return `${job.mode === 'replay' ? 'Re-extracting' : 'Importing'} ${n === 1 ? String(job.first_input || '1 source').replace(/^https?:\/\//, '') : `${n} sources`}`;
  if (n === 1) return `${what} ${String(job.first_input || 'a source').replace(/^https?:\/\//, '')}`;
  return `${what} ${n || 'no'} sources${job.failed_count ? `, ${job.failed_count} failed` : ''}`;
}
const targetOutcome: Record<string, string> = { committed: 'Saved', complete: 'Saved', failed: 'Failed', pending: 'Waiting', running: 'Fetching', retry_wait: 'Will retry', canceled: 'Canceled' };
function Activity({ jobs, selected, select, imported, refresh }: { jobs: JobSummary[]; selected: string; select: (id:string)=>void; imported: (id:string)=>void; refresh:()=>void }) {
  const [detail,setDetail]=useState<Job>();const [error,setError]=useState('');
  // Desktop opens the newest import so the detail pane is never blank.
  useEffect(()=>{if(!selected&&jobs[0]&&window.matchMedia('(min-width: 851px)').matches)select(jobs[0].id);},[jobs,selected]);
  useEffect(()=>{if(!selected){setDetail(undefined);return;}let live=true;setError('');const load=()=>api.job(selected).then(job=>{if(live)setDetail(job);}).catch(e=>{if(live)setError(message(e));});load();const stream=new EventSource(`/api/jobs/${encodeURIComponent(selected)}/events`);stream.addEventListener('progress',load);stream.addEventListener('done',()=>{load();refresh();stream.close();});stream.onerror=()=>{stream.close();load();};return()=>{live=false;stream.close();};},[selected]);
  async function retry(){if(!detail)return;try{const job=await api.ingest({inputs:detail.targets.map(t=>String(t.input))});imported(job.id);}catch(e){setError(message(e));}}
  async function cancel(){try{setDetail(await api.cancel(selected));refresh();}catch(e){setError(message(e));}}
  return <div className="activity-layout"><div className="job-list">{jobs.length?jobs.map(job=><button key={job.id} className={`job-row ${selected===job.id?'selected':''}`} onClick={()=>select(job.id)}><span className={`job-state-dot ${job.state}`}/><span><strong>{jobTitle(job)}</strong><small>{job.first_input&&job.target_count===1?'':job.first_input?`${String(job.first_input).replace(/^https?:\/\//,'')}${job.target_count>1?` and ${job.target_count-1} more`:''} · `:''}{when(job.created_at)}</small></span><span className={`state state-${job.state}`}>{human(job.state)}</span></button>):<div className="blank-panel"><Icon name="clock" size={30}/><h3 aria-level={2}>No imports yet</h3><p>Your source imports and their progress will appear here.</p></div>}</div><div className="job-detail"><ErrorBox error={error}/>{detail?<><div className="section-heading"><h3 aria-level={2}>{detail.mode==='replay'?'Re-extraction':'Import'} of {detail.targets.length} {detail.targets.length===1?'source':'sources'}</h3><span className={`state state-${detail.state}`}>{human(detail.state)}</span></div>{detail.targets.map(target=><div className="target-result" key={String(target.id)}><div className="target-head"><strong>{String(target.input).replace(/^https?:\/\//,'')}</strong><span className={`state state-${target.state}`}>{targetOutcome[String(target.state)]||human(String(target.state))}</span></div>{Boolean(target.error)&&<p className="target-error">{String((target.error as Record<string,unknown>).message)}</p>}{Boolean(target.next_attempt_at)&&<p className="muted small">Next attempt after {new Date(Number(target.next_attempt_at)*1000).toLocaleTimeString()}</p>}{Boolean(target.result)&&<div className="muted small">{((target.result as Record<string,unknown>).warnings as string[] || []).map((warning,i)=><p key={i}>{warning}</p>)}{((target.result as Record<string,unknown>).scopes as Record<string,unknown>[] || []).length>0&&<details className="target-steps"><summary>What was fetched</summary>{((target.result as Record<string,unknown>).scopes as Record<string,unknown>[]).map(scope=><p key={String(scope.name)}>{human(String(scope.name)).replace(/^repository\./,'').replace(/^hf (model|dataset)\./,'')} · {String(scope.freshness)==='fresh'?'fetched now':String(scope.freshness)}</p>)}</details>}</div>}</div>)}<div className="detail-actions">{active(detail.state)?<button className="button secondary" onClick={cancel}>Cancel import</button>:<button className="button secondary" onClick={retry}><Icon name="refresh" size={15}/>Import again</button>}</div><p className="muted small">Progress is saved in your vault. Cached or unavailable sources are identified above.</p></>:<div className="blank-panel"><Icon name="info" size={28}/><p>Pick an import to see the result for each source.</p></div>}</div></div>;
}

function reviewSummary(review: Review): string {
  const evidence = (review.evidence || {}) as Record<string, unknown>;
  return typeof evidence.value === 'string' ? `${human(String(evidence.namespace || 'identifier'))}: ${evidence.value}` : human(review.reason);
}

function Reviews({ refresh, openEntity }: { refresh: () => void; openEntity: (id: string) => void }) {
  const [state, setState] = useState<'open' | 'resolved'>('open');
  const [items, setItems] = useState<Review[]>([]); const [selected, setSelected] = useState(''); const [detail, setDetail] = useState<ReviewDetail>();
  const [survivor, setSurvivor] = useState(''); const [reason, setReason] = useState(''); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  const load = () => api.reviews(state).then(list => { setItems(list); if (!list.some(item => item.id === selected)) setSelected(list[0]?.id || ''); }).catch(e => setError(message(e)));
  useEffect(() => { load(); }, [state]);
  useEffect(() => { if (!selected) { setDetail(undefined); return; } let live = true; setError(''); api.review(selected).then(value => { if (live) { setDetail(value); setSurvivor([...value.entities].sort((a, b) => b.relations - a.relations)[0]?.id || ''); setReason(''); } }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [selected]);
  async function resolve(decision: 'merge' | 'keep_separate') { if (!detail) return; setBusy(true); setError(''); try { const resolved = await api.resolveReview(detail.id, { decision, survivor: decision === 'merge' ? survivor : null, reason: reason || null }); setDetail(resolved); toast.success(decision === 'merge' ? 'Merged into one item' : 'Kept as separate items'); setSelected(resolved.id); if (state === 'resolved') await load(); else setState('resolved'); refresh(); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  const mergeable = detail?.state === 'open' && detail.entities.length === 2 && detail.entities[0].type_key === detail.entities[1].type_key;
  return <div className="activity-layout"><div className="job-list"><div className="segmented review-filter"><button className={state === 'open' ? 'selected' : ''} onClick={() => setState('open')}>Needs review</button><button className={state === 'resolved' ? 'selected' : ''} onClick={() => setState('resolved')}>Resolved</button></div>{items.length ? items.map(item => <button key={item.id} className={`job-row ${selected === item.id ? 'selected' : ''}`} onClick={() => setSelected(item.id)}><span className={`job-state-dot ${item.state === 'open' ? 'pending' : 'complete'}`}/><span><strong>{item.state === 'open' ? 'Possible duplicate' : item.decision === 'merge' ? 'Merged duplicate' : 'Kept separate'}</strong><small className="change-summary">{reviewSummary(item)}</small><small>{when(item.created_at)}</small></span><span className={`state state-${item.state === 'open' ? 'open' : 'complete'}`}>{item.decision ? human(item.decision) : 'Needs review'}</span></button>) : <div className="blank-panel"><Icon name="check" size={30}/><h3 aria-level={2}>{state === 'open' ? 'Nothing to review' : 'No resolved reviews'}</h3><p>{state === 'open' ? 'When an import finds an identifier that already belongs to another item, it will appear here.' : 'Decisions you make will be listed here.'}</p></div>}</div>
    <div className="job-detail"><ErrorBox error={error}/>{detail ? <><div className="section-heading"><h3 aria-level={2}>Possible duplicate</h3><span className={`state state-${detail.state === 'open' ? 'open' : 'complete'}`}>{detail.decision ? human(detail.decision) : 'Needs review'}</span></div><p className="muted small">{detail.state === 'open' ? `${reviewSummary(detail)} is claimed by more than one item. Merge them if they are the same thing, or keep them separate if they are different.` : detail.decision === 'merge' ? `${reviewSummary(detail)} was claimed by two items, which were merged into the one below.` : `${reviewSummary(detail)} is claimed by more than one item, and you recorded that they are different things.`}</p>
      <div className="review-compare">{detail.entities.map(entity => <label key={entity.id} className={`review-entity ${mergeable && survivor === entity.id ? 'chosen' : ''}`}>{mergeable && <input type="radio" name="survivor" checked={survivor === entity.id} onChange={() => setSurvivor(entity.id)}/>}<span><span className="review-entity-head"><Badge type={entity.type_key}/><button type="button" className="text-button" onClick={() => openEntity(entity.id)}>{String(entity.name)}</button></span>{safeHref(entity.canonical_url) && <small>{String(entity.canonical_url)}</small>}<small>{entity.identifiers.map(i => `${i.namespace}: ${i.normalized_value}`).join(' · ')}</small><small>{entity.relations} connections</small>{mergeable && survivor === entity.id && <small className="keep-note">Kept</small>}</span></label>)}</div>
      {detail.state === 'open' ? <><label>Reason (optional)<input value={reason} maxLength={2000} onChange={e => setReason(e.target.value)} placeholder="Why you decided this"/></label>{mergeable && <p className="muted small">The selected item is kept. The other item’s identifiers, evidence, and connections move to it, and its old link redirects there.</p>}<div className="detail-actions">{mergeable && <button className="button primary" disabled={busy || !survivor} onClick={() => resolve('merge')}><Icon name="merge" size={15}/>Merge into selected</button>}<button className="button secondary" disabled={busy} onClick={() => resolve('keep_separate')}>Keep separate</button></div></> : <p className="muted small">Resolved {detail.decided_at ? when(detail.decided_at) : ''}.</p>}
    </> : <div className="blank-panel"><Icon name="info" size={28}/><p>Select a review to compare the items.</p></div>}</div></div>;
}

const watchChoices: [number, string][] = [[0, 'Off'], [1, 'Daily'], [7, 'Weekly'], [30, 'Monthly']];
function WatchControl({ id }: { id: string }) {
  const [status, setStatus] = useState<WatchStatus>(); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  useEffect(() => { let live = true; api.watch(id).then(value => { if (live) setStatus(value); }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [id]);
  if (!status?.refreshable) return error ? <ErrorBox error={error}/> : null;
  const days = Math.round(status.interval_seconds / 86400);
  const value = status.watched ? (watchChoices.some(([d]) => d === days) ? days : -1) : 0;
  async function update(next: number) { setBusy(true); setError(''); try { setStatus(await api.setWatch(id, next ? { watched: true, interval_days: next } : { watched: false })); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  return <section className="queue-control watch-control" aria-busy={busy}><label>Check for changes<select value={value} disabled={busy} onChange={e => update(Number(e.target.value))}>{value === -1 && <option value={-1}>Every {days} days</option>}{watchChoices.map(([d, label]) => <option key={d} value={d}>{label}</option>)}</select></label><small className="muted">{status.watched && status.next_due_at ? `Next check ${shortDate(status.next_due_at)}${status.last_checked_at ? ` · last ${since(status.last_checked_at)}` : ''}` : 'Off: Devos only updates this item when you refresh it.'}</small><ErrorBox error={error}/></section>;
}

const changeLabel = (item: ChangeItem) => item.edge_id ? 'Link' : item.predicate === 'readme' ? 'README' : item.predicate === 'metadata' ? 'Metadata' : capital(human(item.predicate));
function show(value: unknown): string {
  if (value === null || value === undefined) return '—';
  if (typeof value === 'string') return value;
  if (Array.isArray(value) && value.every(item => typeof item === 'string')) return value.join(', ') || '—';
  if (typeof value === 'object') { const named = (value as Record<string, unknown>).spdx_id ?? (value as Record<string, unknown>).name; if (typeof named === 'string') return named; }
  return JSON.stringify(value);
}
function ClaimSource({ label, claim }: { label: string; claim?: ChangeDetail['old'] }) {
  return <div className="evidence-side"><span className="eyebrow-small">{label}</span>{claim ? <>{safeHref(claim.source_url) ? <a href={safeHref(claim.source_url)} target="_blank" rel="noreferrer">{String(claim.source_url).replace('https://', '')}<Icon name="external" size={12}/></a> : <span className="muted small">{claim.origin}</span>}<small className="muted">Observed {claim.observed_at ? when(claim.observed_at) : 'unknown'}</small></> : <small className="muted">{label === 'Before' ? 'Not present before' : 'No longer present'}</small>}</div>;
}
function ChangeBody({ detail, openEntity }: { detail: ChangeDetail; openEntity: (id: string) => void }) {
  const keys = (detail.detail.keys || []) as { key: string; old: unknown; new: unknown }[];
  if (detail.edge_id) {
    const quals = [detail.detail.old_qualifiers, detail.detail.qualifiers].map(q => relationNote(q ? JSON.stringify(q) : null));
    return <div className="change-link">{detail.other ? <button className="text-button" onClick={() => openEntity(detail.other!.id)}><Badge type={detail.other.type_key}/>{detail.other.name}</button> : <span className="muted">An item no longer in your vault</span>}<p className="muted small">{detail.kind === 'added' ? `The source now says it ${human(detail.predicate)} this item.` : detail.kind === 'removed' ? `The source no longer says it ${human(detail.predicate)} this item.` : `Link details changed${quals[0] || quals[1] ? `: ${quals[0] || 'none'} → ${quals[1] || 'none'}` : '.'}`}</p></div>;
  }
  if (keys.length) return <table className="change-table"><thead><tr><th scope="col">Field</th><th scope="col">Before</th><th scope="col">After</th></tr></thead><tbody>{keys.map(change => <tr key={change.key}><th scope="row">{human(change.key.replace('card_data.', ''))}</th><td><del>{show(change.old)}</del></td><td><ins>{show(change.new)}</ins></td></tr>)}</tbody></table>;
  if (detail.diff?.length) return <><pre className="diff" aria-label="Text changes">{(detail.diff || []).slice(2).map((line, index) => <span key={index} className={line.startsWith('+') ? 'add' : line.startsWith('-') ? 'del' : line.startsWith('@@') ? 'hunk' : ''}>{line || ' '}{'\n'}</span>)}</pre>{detail.diff_truncated && <p className="muted small">The diff is long; only the start is shown.</p>}</>;
  return <div className="change-values"><div><span className="eyebrow-small">Before</span><p><del>{show(detail.old?.value)}</del></p></div><div><span className="eyebrow-small">After</span><p><ins>{show(detail.new?.value)}</ins></p></div></div>;
}

function Inbox({ openEntity, revision, counts, openDecision }: { openEntity: (id: string) => void; revision: number; counts: (unread: number) => void; openDecision: (id: string) => void }) {
  const [tab, setTab] = useState<'unread' | 'all'>('unread'); const [major, setMajor] = useState(false);
  const [page, setPage] = useState<ChangePage>(); const [selected, setSelected] = useState(''); const [detail, setDetail] = useState<ChangeDetail>();
  const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const [unread, setUnread] = useState(0); const detailRef = useRef<HTMLDivElement>(null);
  const report = (n: number) => { setUnread(n); counts(n); };
  const load = () => api.changes(tab === 'unread' ? ['unread'] : ['unread', 'seen'], major).then(value => { setPage(value); report(value.counts.unread); }).catch(e => setError(message(e)));
  function open(id: string) { setSelected(id); if (window.matchMedia('(max-width: 850px)').matches) setTimeout(() => detailRef.current?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }), 50); }
  useEffect(() => { setPage(undefined); load(); }, [tab, major, revision]);
  useEffect(() => { if (!selected) { setDetail(undefined); return; } let live = true; setError(''); api.change(selected, true).then(value => { if (!live) return; setDetail(value); setPage(current => current && { ...current, items: current.items.map(item => item.id === value.id ? { ...item, state: value.state } : item) }); api.changes(['unread']).then(p => report(p.counts.unread)).catch(() => undefined); }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [selected]);
  async function setState(state: ChangeState) { if (!detail) return; setBusy(true); setError(''); try { const result = await api.setChangeState(detail.id, state); report(result.counts.unread); setDetail({ ...detail, state }); setPage(current => current && { ...current, items: state === 'dismissed' ? current.items.filter(item => item.id !== detail.id) : current.items.map(item => item.id === detail.id ? { ...item, state } : item) }); if (state === 'dismissed') { const id = detail.id; setSelected(''); toast('Change dismissed', { action: { label: 'Undo', onClick: () => { api.setChangeState(id, 'unread').then(result => { report(result.counts.unread); load(); }).catch(e => setError(message(e))); } } }); } } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  async function markAll() { setBusy(true); setError(''); try { const before = unread; const result = await api.markAllChangesSeen(); report(result.counts.unread); await load(); toast.success(`Marked ${before} ${before === 1 ? 'change' : 'changes'} as read`); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  return <div className="activity-layout inbox-layout"><div className="job-list"><div className="inbox-toolbar"><div className="segmented" role="tablist" aria-label="Inbox view"><button role="tab" aria-selected={tab === 'unread'} className={tab === 'unread' ? 'selected' : ''} onClick={() => setTab('unread')}>Unread <span>{unread}</span></button><button role="tab" aria-selected={tab === 'all'} className={tab === 'all' ? 'selected' : ''} onClick={() => setTab('all')}>All</button></div><div className="inbox-filters"><label className="checkbox"><input type="checkbox" checked={major} onChange={e => setMajor(e.target.checked)}/>Major only</label><button className="text-button" disabled={busy || !unread} onClick={markAll}><Icon name="check" size={14}/>Mark all read</button></div></div>
    {!page ? <div className="loading">Loading changes…</div> : page.items.length ? page.items.map((item, index) => <React.Fragment key={item.id}>{(index === 0 || page.items[index - 1].entity.id !== item.entity.id) && <h3 aria-level={2} className="change-group"><Badge type={item.entity.type_key}/><span>{item.entity.name}</span>{(() => { let n = 0; for (let j = index; j < page.items.length && page.items[j].entity.id === item.entity.id; j++) n++; return n > 1 ? <span className="count">{n} changes</span> : null; })()}</h3>}<button className={`job-row change-row ${selected === item.id ? 'selected' : ''} ${item.state === 'unread' ? 'unread' : ''}`} onClick={() => open(item.id)}><span className={`job-state-dot ${item.state === 'unread' ? 'pending' : ''}`} aria-hidden="true"/><span><strong>{item.state === 'unread' && <span className="sr-only">Unread: </span>}{item.summary}</strong><small>{changeLabel(item)} · {since(item.detected_at)}{item.significance === 'major' && <span className="major-mark"> · Major</span>}</small></span></button></React.Fragment>)
      : <div className="blank-panel"><Icon name={tab === 'unread' ? 'check' : 'inbox'} size={30}/><h3 aria-level={2}>{tab === 'unread' ? 'You are up to date' : 'No changes yet'}</h3><p>{tab === 'unread' ? 'Nothing you rely on has changed since you last looked.' : 'Open an imported repository, paper, or model and turn on Check for changes. Devos re-checks it on that schedule and lists what changed here.'}</p></div>}
    {page && page.total > page.items.length && <p className="muted small queue-note">Showing the newest {page.items.length} of {page.total}. Use devos changes for the full list.</p>}</div>
    <div className="job-detail" ref={detailRef}><ErrorBox error={error}/>{detail ? <><div className="section-heading"><h3 aria-level={2}>{detail.summary}</h3><span className={`state ${detail.significance === 'major' ? 'state-major' : ''}`}>{detail.significance}</span></div><p className="muted small change-meta"><button className="text-button" onClick={() => openEntity(detail.entity.id)}><Badge type={detail.entity.type_key}/>{detail.entity.name}</button><span>Detected {when(detail.detected_at)}</span></p>
      {(detail.decisions?.length ?? 0) > 0 && <section className="decision-flags inbox-decisions" aria-labelledby="inbox-decisions-heading"><h4 aria-level={3} id="inbox-decisions-heading"><Icon name="decision" size={16}/>{detail.decisions!.length === 1 ? 'A decision relies on this' : `${detail.decisions!.length} decisions rely on this`}</h4><ul className="decision-links">{detail.decisions!.map(item => <li key={item.id}><button onClick={() => openDecision(item.id)}><span><strong>{item.title}</strong></span><DecisionChip status={item.status as DecisionStatus}/><Icon name="arrow" size={14}/></button></li>)}</ul></section>}
      <ChangeBody detail={detail} openEntity={openEntity}/>
      <div className="evidence-pair"><ClaimSource label="Before" claim={detail.old}/><ClaimSource label="After" claim={detail.new}/></div>
      <section className="impact-preview"><div className="section-heading"><h3 aria-level={2}>Affected downstream <span className="count">{detail.affected.length}</span></h3></div><p className="muted small">Saved items that depend on, derive from, or are fine-tuned from this one.</p>{detail.affected.length ? <div className="impact-list">{detail.affected.map(node => <button key={node.id} onClick={() => openEntity(node.id)}><Badge type={node.type_key}/><span>{node.name}</span><small>{node.depth} {node.depth === 1 ? 'step' : 'steps'} away</small></button>)}</div> : <p className="muted small">No saved items depend on it.</p>}</section>
      <div className="detail-actions">{detail.state === 'dismissed' ? <button className="button secondary" disabled={busy} onClick={() => setState('seen')}>Restore</button> : <><button className="button secondary" disabled={busy} onClick={() => setState('unread')}>Mark unread</button><button className="button secondary" disabled={busy} onClick={() => setState('dismissed')}>Dismiss</button></>}</div>
    </> : <div className="blank-panel"><Icon name="inbox" size={28}/><h3 aria-level={2}>{unread ? `${unread} unread ${unread === 1 ? 'change' : 'changes'}` : 'Nothing new'}</h3><p>Pick a change on the left to compare the old and new evidence, and see what depends on it.</p></div>}</div></div>;
}

const decisionStatus: Record<DecisionStatus, string> = { needs_review: 'Needs review', active: 'Active', retired: 'Retired' };
const flagReason: Record<string, string> = { evidence: 'Pinned evidence', chosen: 'Chosen item', rejected: 'Rejected item' };
function flagGroups(flags: DecisionDetail['flags']) {
  const groups = new Map<string, DecisionDetail['flags'][number] & { reasons: string[] }>();
  for (const flag of flags) { const group = groups.get(flag.change_id); if (group) group.reasons.push(flag.reason); else groups.set(flag.change_id, { ...flag, reasons: [flag.reason] }); }
  return [...groups.values()];
}
function DecisionChip({ status }: { status: DecisionStatus }) { return <span className={`state decision-${status}`}>{decisionStatus[status]}</span>; }
const metaKeys: [string, string][] = [['license', 'License'], ['archived', 'Archived'], ['language', 'Language'], ['topics', 'Topics'], ['pipeline_tag', 'Task'], ['version', 'Version'], ['base_model', 'Base model'], ['datasets', 'Datasets'], ['default_branch', 'Branch']];
function metadataText(value: unknown): string {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return show(value);
  const flat: Record<string, unknown> = { ...(value as Record<string, unknown>), ...((value as Record<string, unknown>).card_data as Record<string, unknown> || {}) };
  const parts = metaKeys.filter(([key]) => flat[key] !== undefined && flat[key] !== null && flat[key] !== '').map(([key, label]) => `${label}: ${show(flat[key])}`);
  return parts.length ? parts.join(' · ') : 'Source metadata';
}
function claimText(claim?: ClaimView | null): string {
  if (!claim) return 'This evidence is no longer in your vault.';
  if (claim.relation) return `${capital(human(claim.relation.key))} ${claim.relation.other_name}`;
  const text = claim.predicate === 'metadata' ? metadataText(claim.value) : show(claim.value);
  return text.length > 320 ? text.slice(0, 319) + '…' : text;
}
const claimField = (claim: ClaimView) => claim.relation ? 'Link' : claim.predicate === 'local_evidence' ? 'Your evidence' : claim.predicate === 'readme' ? 'README' : capital(human(claim.predicate));
function ClaimMeta({ claim }: { claim: ClaimView }) {
  const date = claim.observed_at ? when(claim.observed_at) : '';
  return <small className="claim-meta">{safeHref(claim.source_url) ? <a href={safeHref(claim.source_url)} target="_blank" rel="noreferrer">{String(claim.source_url).replace('https://', '').replace('api.github.com/repos/', 'github.com/')}<Icon name="external" size={11}/></a> : <span>{claim.origin === 'manual' ? 'Entered by you' : claim.origin}</span>}{date && <span>{claim.origin === 'manual' ? 'Added' : 'Observed'} {date}</span>}</small>;
}

function ItemSearch({ label, exclude, choose, busy, allow = type => type !== 'decision' }: { label: string; exclude: string[]; choose: (id: string) => void; busy?: boolean; allow?: (type: string) => boolean }) {
  const [q, setQ] = useState(''); const [page, setPage] = useState<Page>(); const [error, setError] = useState('');
  useEffect(() => { const controller = new AbortController(); const timer = setTimeout(() => api.entities(q, '', 0, controller.signal).then(setPage).catch(e => { if (e.name !== 'AbortError') setError(message(e)); }), q ? 250 : 0); return () => { clearTimeout(timer); controller.abort(); }; }, [q]);
  const items = (page?.items || []).filter(item => allow(item.type_key) && !exclude.includes(item.id)).slice(0, 8);
  return <div className="item-search"><label>{label}<input value={q} onChange={e => setQ(e.target.value)} placeholder="Search your vault…" autoComplete="off"/></label><ErrorBox error={error}/>{items.length ? <ul className="item-results">{items.map(item => <li key={item.id}><button type="button" disabled={busy} onClick={() => choose(item.id)}><Icon name={item.type_key} size={15}/><span>{item.name}</span><small>{typeName(item.type_key)}</small></button></li>)}</ul> : page && <p className="muted small">No matching items.</p>}</div>;
}

function NewDecision({ close, created, chosen: initialChosen = [] }: { close: () => void; created: (id: string) => void; chosen?: { id: string; name: string; type_key: string }[] }) {
  const [title, setTitle] = useState(''); const [context, setContext] = useState(''); const [outcome, setOutcome] = useState('');
  const [chosen, setChosen] = useState(initialChosen); const [rejected, setRejected] = useState<{ id: string; name: string; type_key: string }[]>([]);
  const [picking, setPicking] = useState<'' | 'chosen' | 'rejected'>(''); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function add(kind: 'chosen' | 'rejected', id: string) { try { const item = await api.entity(id); const brief = { id: item.id, name: String(item.values.name || item.id), type_key: item.type_key }; if (kind === 'chosen') { setChosen(list => [...list, brief]); setRejected(list => list.filter(x => x.id !== id)); } else { setRejected(list => [...list, brief]); setChosen(list => list.filter(x => x.id !== id)); } setPicking(''); } catch (e) { setError(message(e)); } }
  async function submit(e: React.FormEvent) { e.preventDefault(); setBusy(true); setError(''); try { const decision = await api.createDecision({ title, context: context || null, outcome: outcome || null, chosen: chosen.map(x => x.id), rejected: rejected.map(x => x.id), evidence: [], local_evidence: [] }); created(decision.id); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  const optionList = (kind: 'chosen' | 'rejected', list: typeof chosen) => <div className="option-group"><div className="section-heading"><h3 aria-level={3}>{kind === 'chosen' ? 'Chosen' : 'Rejected alternatives'} <span className="count">{list.length}</span></h3><button type="button" className="text-button" onClick={() => setPicking(picking === kind ? '' : kind)}><Icon name={picking === kind ? 'check' : 'plus'} size={14}/>{picking === kind ? 'Done' : 'Add item'}</button></div>{list.length > 0 && <ul className="option-chips">{list.map(item => <li key={item.id}><Icon name={item.type_key} size={14}/><span>{item.name}</span><button type="button" className="icon-button" aria-label={`Remove ${item.name}`} onClick={() => (kind === 'chosen' ? setChosen : setRejected)(l => l.filter(x => x.id !== item.id))}><Icon name="close" size={14}/></button></li>)}</ul>}{picking === kind && <ItemSearch label={kind === 'chosen' ? 'Find the item you chose' : 'Find an alternative you rejected'} exclude={[...chosen, ...rejected].map(x => x.id)} choose={id => add(kind, id)}/>}</div>;
  return <Modal title="Record a decision" close={close}><form className="dialog-content decision-form" onSubmit={submit}><h2>Write down why, while you still remember.</h2><p className="muted">Name what you chose and what you passed on. Next, pin the facts it rests on. Devos flags the decision when any of them change.</p>
    <label>Decision<input autoFocus required maxLength={500} value={title} onChange={e => setTitle(e.target.value)} placeholder="Use VectorKit instead of FastIndex"/></label>
    <label>Context <span className="optional">optional</span><textarea rows={2} value={context} onChange={e => setContext(e.target.value)} placeholder="What problem were you solving?"/></label>
    <label>Why <span className="optional">optional</span><textarea rows={3} value={outcome} onChange={e => setOutcome(e.target.value)} placeholder="The reasons that tipped it"/></label>
    {optionList('chosen', chosen)}{optionList('rejected', rejected)}
    <ErrorBox error={error}/><footer className="form-footer"><button type="button" className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={busy || !title.trim()}>{busy ? 'Saving…' : 'Save and add evidence'}<Icon name="arrow" size={16}/></button></footer></form></Modal>;
}

function EvidencePicker({ decision, changed, close }: { decision: DecisionDetail; changed: (d: DecisionDetail) => void; close: () => void }) {
  const options = [...decision.chosen, ...decision.rejected];
  const [source, setSource] = useState(options[0]?.id || ''); const [found, setFound] = useState<EvidenceOptions>(); const [role, setRole] = useState<'supports' | 'against'>('supports');
  const [local, setLocal] = useState(''); const [busy, setBusy] = useState(false); const [error, setError] = useState(''); const [searching, setSearching] = useState(!options.length);
  useEffect(() => { if (!source) { setFound(undefined); return; } let live = true; setFound(undefined); api.evidenceOptions(source).then(value => { if (live) setFound(value); }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [source]);
  const pinned = new Set(decision.evidence.map(e => e.claim_id));
  async function pin(claimId: string) { setBusy(true); setError(''); try { changed(await api.addEvidence(decision.id, { claim_id: claimId, role, note: null })); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  async function addLocal(e: React.FormEvent) { e.preventDefault(); setBusy(true); setError(''); try { changed(await api.addLocalEvidence(decision.id, { text: local, role, note: null })); setLocal(''); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  const claims = (found?.items || []).filter(item => item.predicate !== 'metadata' || item.selected);
  return <section className="evidence-picker" aria-label="Pick evidence" aria-busy={busy}>
    <div className="section-heading"><h4 aria-level={3}>Pick evidence</h4><button className="icon-button" onClick={close} aria-label="Close evidence picker"><Icon name="close" size={15}/></button></div>
    <fieldset className="role-choice"><legend>This evidence</legend><label className={role === 'supports' ? 'selected' : ''}><input type="radio" name="evidence-role" checked={role === 'supports'} onChange={() => setRole('supports')}/>Supports the choice</label><label className={role === 'against' ? 'selected' : ''}><input type="radio" name="evidence-role" checked={role === 'against'} onChange={() => setRole('against')}/>Argues against it</label></fieldset>
    <div className="picker-source">{options.length > 0 && <label>From<select value={searching ? '' : source} onChange={e => { if (e.target.value) { setSource(e.target.value); setSearching(false); } else setSearching(true); }}>{options.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}<option value="">Another item…</option></select></label>}{searching && <ItemSearch label="Find an item" exclude={[]} choose={id => { setSource(id); setSearching(false); }}/>}</div>
    <ErrorBox error={error}/>
    {source && !found && !error && <p className="muted small">Loading its evidence…</p>}
    {found && (claims.length ? <ul className="claim-options">{claims.map(claim => <li key={claim.claim_id}><div><span className="eyebrow-small">{claimField(claim)}</span><p className="claim-value">{claimText(claim)}</p><ClaimMeta claim={claim}/></div><button className="button secondary small-button" disabled={busy || pinned.has(claim.claim_id)} onClick={() => pin(claim.claim_id)}>{pinned.has(claim.claim_id) ? <><Icon name="check" size={14}/>Pinned</> : 'Pin'}</button></li>)}</ul> : <p className="muted small">{found.entity.name} has no evidence yet. Import it to fetch its details.</p>)}
    <form className="local-evidence" onSubmit={addLocal}><label>Or add your own evidence<textarea rows={2} maxLength={10000} value={local} onChange={e => setLocal(e.target.value)} placeholder="A benchmark you ran, a conversation, a constraint"/></label><button className="button secondary small-button" disabled={busy || !local.trim()}>Add</button></form>
  </section>;
}

function EvidenceRow({ item, remove, busy, openEntity }: { item: DecisionEvidence; remove: () => void; busy: boolean; openEntity: (id: string) => void }) {
  const claim = item.claim;
  return <li className={`evidence-row ${item.changed ? 'changed' : ''}`}>
    <div className="evidence-row-head"><span className={`role role-${item.role}`}>{item.role === 'supports' ? 'Supports' : 'Against'}</span>{item.entity && !item.local && <button className="text-button" onClick={() => openEntity(item.entity!.id)}><Icon name={item.entity.type_key} size={14}/>{item.entity.name}</button>}{claim && <span className="muted small">{claimField(claim)}</span>}<button className="icon-button evidence-remove" disabled={busy} onClick={remove} aria-label="Remove this evidence"><Icon name="close" size={14}/></button></div>
    <p className="claim-value">{item.changed && item.current ? <del>{claimText(claim)}</del> : claimText(claim)}</p>
    {claim && <ClaimMeta claim={claim}/>}
    {item.note && <p className="evidence-note">{item.note}</p>}
    {item.changed && <div className="evidence-change"><Icon name="info" size={14}/><div><strong>{item.current ? 'Changed since you decided' : 'No longer in the source'}</strong>{item.current && <><p className="claim-value"><ins>{claimText(item.current)}</ins></p><ClaimMeta claim={item.current}/></>}</div></div>}
  </li>;
}

function DecisionView({ id, openEntity, changed }: { id: string; openEntity: (id: string) => void; changed: () => void }) {
  const [decision, setDecision] = useState<DecisionDetail>(); const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  const [editing, setEditing] = useState(false); const [draft, setDraft] = useState({ title: '', context: '', outcome: '' }); const [picking, setPicking] = useState(false); const [adding, setAdding] = useState<'' | 'chosen' | 'rejected'>('');
  useEffect(() => { let live = true; setDecision(undefined); setError(''); setEditing(false); setPicking(false); api.decision(id).then(value => { if (live) setDecision(value); }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [id]);
  async function run(action: () => Promise<DecisionDetail>) { setBusy(true); setError(''); try { setDecision(await action()); changed(); return true; } catch (e) { setError(message(e)); return false; } finally { setBusy(false); } }
  if (!decision) return error ? <ErrorBox error={error}/> : <div className="loading">Loading decision…</div>;
  const update = (d: DecisionDetail) => { setDecision(d); changed(); };
  const options = (kind: 'chosen' | 'rejected') => { const list = decision[kind]; return <div className="option-group"><div className="section-heading"><h4 aria-level={3}>{kind === 'chosen' ? 'Chosen' : 'Rejected'} <span className="count">{list.length}</span></h4><button className="text-button" onClick={() => setAdding(adding === kind ? '' : kind)}><Icon name={adding === kind ? 'check' : 'plus'} size={14}/>{adding === kind ? 'Done' : 'Add'}</button></div>{list.length ? <ul className="option-chips">{list.map(item => <li key={item.id}><button className="option-open" onClick={() => openEntity(item.id)}><Icon name={item.type_key} size={14}/><span>{item.name}</span></button><button className="icon-button" disabled={busy} aria-label={`Remove ${item.name}`} onClick={() => run(() => api.removeDecisionOption(decision.id, item.id))}><Icon name="close" size={14}/></button></li>)}</ul> : <p className="muted small">{kind === 'chosen' ? 'Nothing marked as chosen.' : 'No alternatives recorded.'}</p>}{adding === kind && <ItemSearch label={kind === 'chosen' ? 'Find the chosen item' : 'Find a rejected alternative'} busy={busy} exclude={[...decision.chosen, ...decision.rejected].map(x => x.id)} choose={entityId => run(() => api.setDecisionOption(decision.id, { entity_id: entityId, kind }))}/>}</div>; };
  const supports = decision.evidence.filter(e => e.role === 'supports'); const against = decision.evidence.filter(e => e.role === 'against');
  return <div className="decision-view" aria-busy={busy}>
    <div className="section-heading decision-head"><DecisionChip status={decision.status}/><span className="muted small">{decision.reviewed_at ? `Reviewed ${since(decision.reviewed_at)}` : `Recorded ${since(decision.created_at)}`}</span><button className="text-button" onClick={() => { setDraft({ title: decision.title, context: decision.context, outcome: decision.outcome }); setEditing(!editing); }}>{editing ? 'Cancel' : 'Edit'}</button></div>
    <ErrorBox error={error}/>
    {editing ? <form className="decision-edit" onSubmit={async e => { e.preventDefault(); if (await run(() => api.editDecision(decision.id, draft))) setEditing(false); }}><label>Decision<input required maxLength={500} value={draft.title} onChange={e => setDraft({ ...draft, title: e.target.value })}/></label><label>Context<textarea rows={2} value={draft.context} onChange={e => setDraft({ ...draft, context: e.target.value })}/></label><label>Why<textarea rows={4} value={draft.outcome} onChange={e => setDraft({ ...draft, outcome: e.target.value })}/></label><button className="button primary small-button" disabled={busy || !draft.title.trim()}>Save changes</button></form>
      : <><h3 aria-level={2} className="decision-title">{decision.title}</h3>{decision.context && <div className="decision-text"><span className="eyebrow-small">Context</span><p>{decision.context}</p></div>}{decision.outcome && <div className="decision-text"><span className="eyebrow-small">Why</span><p>{decision.outcome}</p></div>}{!decision.context && !decision.outcome && <p className="muted small">No reasoning written yet. Use Edit to add the context and why.</p>}</>}
    {decision.status === 'needs_review' && <section className="decision-flags" aria-labelledby="flags-heading"><h4 aria-level={3} id="flags-heading"><Icon name="info" size={16}/>Something it rests on has changed</h4><ul>{flagGroups(decision.flags).map(group => <li key={group.change_id}><span>{group.entity ? <strong>{group.entity.name}: </strong> : null}{group.summary}</span><small className="flag-reason">{group.reasons.map(r => flagReason[r]).join(' · ')} · {since(group.detected_at)}</small></li>)}</ul><p className="muted small">If the decision still holds, reaffirm it. The changed evidence is replaced with today’s version, and the flag clears.</p><div className="detail-actions"><button className="button primary" disabled={busy} onClick={async () => { if (await run(() => api.setDecisionStatus(decision.id, 'reaffirm'))) toast.success('Decision reaffirmed'); }}><Icon name="check" size={15}/>Still right, reaffirm</button><button className="button secondary" disabled={busy} onClick={() => { setDraft({ title: decision.title, context: decision.context, outcome: decision.outcome }); setEditing(true); }}>Revise reasoning</button></div></section>}
    <div className="decision-options">{options('chosen')}{options('rejected')}</div>
    <section className="decision-evidence" aria-labelledby="evidence-heading"><div className="section-heading"><h4 aria-level={3} id="evidence-heading">Evidence <span className="count">{decision.evidence.length}</span></h4>{!picking && <button className="text-button" onClick={() => setPicking(true)}><Icon name="plus" size={14}/>Pick evidence</button>}</div>
      {picking && <EvidencePicker decision={decision} changed={update} close={() => setPicking(false)}/>}
      {decision.evidence.length ? <>{[['Supports', supports], ['Against', against]].map(([label, list]) => (list as DecisionEvidence[]).length > 0 && <div key={label as string}><p className="evidence-group-label">{label as string}</p><ul className="evidence-rows">{(list as DecisionEvidence[]).map(item => <EvidenceRow key={item.claim_id} item={item} busy={busy} openEntity={openEntity} remove={() => run(() => api.removeEvidence(decision.id, item.claim_id))}/>)}</ul></div>)}</>
        : !picking && <div className="blank-panel compact"><p>No evidence pinned yet. Pick the facts this decision rests on, such as a license, a README section, or a benchmark you ran. Devos flags the decision when they change.</p><button className="button secondary small-button" onClick={() => setPicking(true)}><Icon name="plus" size={14}/>Pick evidence</button></div>}
    </section>
    <div className="detail-actions decision-footer">{decision.status === 'retired' ? <button className="button secondary" disabled={busy} onClick={async () => { if (await run(() => api.setDecisionStatus(decision.id, 'reaffirm'))) toast.success('Decision reaffirmed'); }}>Make active again</button> : <>{decision.status === 'active' && <button className="button secondary" disabled={busy} onClick={async () => { if (await run(() => api.setDecisionStatus(decision.id, 'reaffirm'))) toast.success('Decision reaffirmed'); }}><Icon name="check" size={15}/>Mark reviewed</button>}<button className="button secondary" disabled={busy} onClick={async () => { const id = decision.id; if (await run(() => api.setDecisionStatus(id, 'retire'))) toast('Decision retired', { action: { label: 'Undo', onClick: () => { run(() => api.setDecisionStatus(id, 'reaffirm')); } } }); }}>Retire</button></>}<small className="muted">{decision.status === 'retired' ? 'Retired decisions are kept but never flagged.' : 'Retire a decision you no longer follow. It stays searchable.'}</small></div>
  </div>;
}

function Decisions({ openEntity, revision, refresh, selected, select, record }: { openEntity: (id: string) => void; revision: number; refresh: () => void; selected: string; select: (id: string) => void; record: () => void }) {
  const [tab, setTab] = useState<'open' | 'retired'>('open'); const [page, setPage] = useState<DecisionPage>(); const [error, setError] = useState(''); const detailRef = useRef<HTMLDivElement>(null);
  useEffect(() => { setPage(undefined); api.decisions(tab === 'open' ? ['needs_review', 'active'] : ['retired']).then(value => { setPage(value); if (!selected && value.items[0] && !window.matchMedia('(max-width: 850px)').matches) select(value.items[0].id); }).catch(e => setError(message(e))); }, [tab, revision]);
  function open(id: string) { select(id); if (window.matchMedia('(max-width: 850px)').matches) setTimeout(() => detailRef.current?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }), 50); }
  const counts = page?.counts;
  return <div className="activity-layout decisions-layout"><div className="job-list"><div className="decisions-toolbar"><div className="segmented" role="tablist" aria-label="Decisions view"><button role="tab" aria-selected={tab === 'open'} className={tab === 'open' ? 'selected' : ''} onClick={() => setTab('open')}>Current <span>{counts ? counts.active + counts.needs_review : 0}</span></button><button role="tab" aria-selected={tab === 'retired'} className={tab === 'retired' ? 'selected' : ''} onClick={() => setTab('retired')}>Retired <span>{counts?.retired ?? 0}</span></button></div><button className="button primary small-button" onClick={record}><Icon name="plus" size={15}/>Record a decision</button></div><ErrorBox error={error}/>
    {!page ? <div className="loading">Loading decisions…</div> : page.items.length ? page.items.map(item => <button key={item.id} className={`job-row decision-row ${selected === item.id ? 'selected' : ''}`} onClick={() => open(item.id)}><span><strong>{item.title}</strong><small>{item.chosen_names.length ? `Chose ${item.chosen_names.join(', ')}` : 'No chosen item yet'}</small><small>{item.evidence_count} {item.evidence_count === 1 ? 'piece' : 'pieces'} of evidence · {since(item.updated_at)}</small></span>{item.status !== 'active' && <DecisionChip status={item.status}/>}</button>)
      : <div className="blank-panel"><Icon name="decision" size={30}/><h3 aria-level={2}>{tab === 'open' ? 'No decisions yet' : 'Nothing retired'}</h3><p>{tab === 'open' ? 'Record why you picked a model, library, or paper over the alternatives, and pin the facts behind it. When those facts change, the decision lands back here for review.' : 'Decisions you retire are kept here.'}</p>{tab === 'open' && <button className="button primary" onClick={record}><Icon name="plus" size={16}/>Record a decision</button>}</div>}</div>
    <div className="job-detail" ref={detailRef}>{selected ? <DecisionView key={selected} id={selected} openEntity={openEntity} changed={() => { refresh(); }}/> : <div className="blank-panel"><Icon name="decision" size={28}/><p>Select a decision to see its reasoning and evidence.</p></div>}</div></div>;
}

function EntityDecisions({ id, name, type, openDecision, record }: { id: string; name: string; type: string; openDecision: (id: string) => void; record: (chosen: { id: string; name: string; type_key: string }[]) => void }) {
  const [items, setItems] = useState<DecisionSummary[]>(); const [error, setError] = useState('');
  useEffect(() => { let live = true; api.entityDecisions(id).then(value => { if (live) setItems(value); }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [id]);
  const role: Record<string, string> = { chosen: 'Chosen', rejected: 'Rejected', evidence: 'Cited as evidence' };
  return <section className="entity-decisions"><div className="section-heading"><h3 aria-level={2}>Decisions <span className="count">{items?.length ?? 0}</span></h3><button className="text-button" onClick={() => record([{ id, name, type_key: type }])}><Icon name="plus" size={14}/>Record why</button></div><ErrorBox error={error}/>
    {items && (items.length ? <ul className="decision-links">{items.map(item => <li key={item.id}><button onClick={() => openDecision(item.id)}><span><strong>{item.title}</strong><small>{(item.involvement || []).map(r => role[r]).join(' · ')}</small></span>{item.status !== 'active' && <DecisionChip status={item.status}/>}<Icon name="arrow" size={14}/></button></li>)}</ul> : <p className="muted small">No decision mentions this item. Chose it over something else? Record why, so the reasoning is here when you need it.</p>)}</section>;
}

function CiteInDecision({ claimId, changed }: { claimId: string; changed: () => void }) {
  const [open, setOpen] = useState(false); const [list, setList] = useState<DecisionSummary[]>(); const [target, setTarget] = useState(''); const [role, setRole] = useState<'supports' | 'against'>('supports'); const [state, setState] = useState(''); const [error, setError] = useState('');
  useEffect(() => { if (open && !list) api.decisions(['needs_review', 'active']).then(page => { setList(page.items); setTarget(page.items[0]?.id || ''); }).catch(e => setError(message(e))); }, [open]);
  async function cite() { setState('busy'); setError(''); try { await api.addEvidence(target, { claim_id: claimId, role, note: null }); setState('done'); changed(); } catch (e) { setError(message(e)); setState(''); } }
  if (!open) return <button className="text-button" onClick={() => setOpen(true)}><Icon name="decision" size={13}/>Cite in a decision</button>;
  return <div className="cite-form">{list && !list.length ? <p className="muted small">No current decisions. Record one first from the Decisions section above.</p> : <><label>Decision<select value={target} onChange={e => { setTarget(e.target.value); setState(''); }}>{list?.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}</select></label><label>Role<select value={role} onChange={e => { setRole(e.target.value as 'supports' | 'against'); setState(''); }}><option value="supports">Supports</option><option value="against">Argues against</option></select></label><button className="button secondary small-button" disabled={!target || state === 'busy' || state === 'done'} onClick={cite}>{state === 'done' ? <><Icon name="check" size={14}/>Cited</> : 'Cite'}</button></>}<button className="text-button" onClick={() => setOpen(false)}>Close</button><ErrorBox error={error}/></div>;
}

const reportStatus: Record<ReportStatus, string> = { pinned: 'Pinned', newer: 'Newer version seen', missing: 'No version', unversioned: 'No versions' };
const missingHint: Record<string, string> = { not_pinned: 'Devos has seen a version but it is not pinned yet.', not_seen: 'Saved before Devos kept versions. Fetch it again to read its current version.', not_imported: 'Only referenced by another item. Import it to read its version.', manual: 'Added by hand, so there is no source to ask. Enter the version you used.' };
const roleLabels: Record<string, string> = { paper: 'Papers', code: 'Code', model: 'Models', dataset: 'Datasets', note: 'Notes', decision: 'Decisions' };
const reportable = (type: string) => !['collection', 'topic'].includes(type);
const shortRevision = (value?: string | null) => value ? (/^[0-9a-f]{40}$/.test(value) ? value.slice(0, 12) : value) : '';
function ReportChip({ status }: { status: ReportStatus }) { return <span className={`state report-${status}`}>{reportStatus[status]}</span>; }
const blobUrl = (text: string, type: string) => URL.createObjectURL(new Blob([text], { type: `${type};charset=utf-8` }));

function NewReport({ close, created }: { close: () => void; created: (id: string) => void }) {
  const [title, setTitle] = useState(''); const [description, setDescription] = useState(''); const [busy, setBusy] = useState(false); const [error, setError] = useState('');
  async function submit(e: React.FormEvent) { e.preventDefault(); setBusy(true); setError(''); try { created((await api.createReport({ title, description: description || null })).id); } catch (err) { setError(message(err)); setBusy(false); } }
  return <Modal title="New report" close={close}><form className="dialog-content" onSubmit={submit}><h2>Start a reproducibility report</h2><p className="muted">Name the result you want someone else to reproduce. Next, add the papers, code, models, and datasets behind it. Each one is pinned to the version Devos last saw.</p><ErrorBox error={error}/><label>Title<input required maxLength={500} value={title} onChange={e => setTitle(e.target.value)} placeholder="For example: Attention baseline, December run" autoFocus/></label><label>What it is for <span className="optional">(optional)</span><textarea rows={3} maxLength={10000} value={description} onChange={e => setDescription(e.target.value)} placeholder="Who will use it, and what they should be able to rerun"/></label><div className="form-footer"><button type="button" className="button secondary" onClick={close}>Cancel</button><button className="button primary" disabled={busy || !title.trim()}>Create report</button></div></form></Modal>;
}

function RevisionForm({ item, busy, pin, close }: { item: ReportItem; busy: boolean; pin: (revision: string | null) => void; close: () => void }) {
  const [value, setValue] = useState('');
  const placeholder = item.entity.type_key === 'paper' ? 'For example v2' : item.entity.type_key === 'repository' ? 'Commit SHA, tag, or branch' : 'Revision, tag, or branch';
  return <form className="revision-form" onSubmit={e => { e.preventDefault(); if (value.trim()) pin(value.trim()); }}><label>Version you used<input value={value} maxLength={200} onChange={e => setValue(e.target.value)} placeholder={placeholder} autoComplete="off" spellCheck={false}/></label><div className="revision-actions"><button className="button primary small-button" disabled={busy || !value.trim()}>Pin this version</button>{item.latest && <button type="button" className="button secondary small-button" disabled={busy} onClick={() => pin(null)}>Use newest seen ({shortRevision(item.latest.id)})</button>}<button type="button" className="text-button" onClick={close}>Cancel</button></div><small className="muted">{item.entity.type_key === 'paper' ? 'Checked against the newest version Devos saw.' : item.missing_reason === 'manual' ? 'Saved as you type it. Devos cannot check items added by hand.' : 'Devos checks it with the source and saves the full commit.'}</small></form>;
}

function ReportRow({ item, busy, openEntity, pin, remove }: { item: ReportItem; busy: boolean; openEntity: (id: string) => void; pin: (revision: string | null) => Promise<boolean>; remove: () => void }) {
  const [editing, setEditing] = useState(false);
  const versioned = item.status !== 'unversioned';
  return <li className={`report-row status-${item.status}`}>
    <div className="report-row-main"><button className="report-open" onClick={() => openEntity(item.entity.id)}><span className={`entity-icon type-${item.entity.type_key}`}><Icon name={item.entity.type_key} size={17}/></span><span className="report-name"><strong>{item.entity.name}</strong><span className="report-meta"><small>{typeName(item.entity.type_key)}</small>{versioned && <ReportChip status={item.status}/>}{item.revision && <span className="report-version"><code title={item.revision.id}>{shortRevision(item.revision.id)}</code>{!item.revision.verified && <small className="muted">not checked</small>}</span>}</span></span></button>
      <span className="report-side">{versioned && !editing && <button className="text-button" onClick={() => setEditing(true)}>{item.revision ? 'Change' : 'Set version'}</button>}<button className="icon-button" disabled={busy} aria-label={`Remove ${item.entity.name} from the report`} onClick={remove}><Icon name="close" size={14}/></button></span></div>
    {item.status === 'newer' && item.latest && !editing && <p className="report-note">Newest seen: <code title={item.latest.id}>{shortRevision(item.latest.id)}</code>{item.latest.observed_at ? `, ${since(item.latest.observed_at)}` : ''}. The report keeps the version you pinned. <button className="text-button" disabled={busy} onClick={() => pin(null)}>Use newest</button></p>}
    {editing && <RevisionForm item={item} busy={busy} pin={async revision => { if (await pin(revision)) setEditing(false); }} close={() => setEditing(false)}/>}
  </li>;
}

function ExportPanel({ result, title, close }: { result: ReportExport; title: string; close: () => void }) {
  const base = (title.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'report').slice(0, 60);
  const [urls] = useState(() => ({ md: blobUrl(result.markdown, 'text/markdown'), json: blobUrl(result.json_text, 'application/json') }));
  useEffect(() => () => { URL.revokeObjectURL(urls.md); URL.revokeObjectURL(urls.json); }, [urls]);
  return <section className="export-panel" aria-labelledby="export-heading" role="status"><div className="section-heading"><h4 aria-level={3} id="export-heading"><Icon name="check" size={16}/>Report ready</h4><button className="text-button" onClick={close}>Done</button></div><p className="muted small">{result.export.missing_count ? `${result.export.missing_count} of ${result.export.item_count} items have no version. The report lists them under Missing versions.` : `All ${result.export.item_count} items are in the report.`} Anyone can follow the Markdown. The JSON holds the same items for scripts.</p><div className="detail-actions"><a className="button primary" href={urls.md} download={`${base}.md`}><Icon name="download" size={15}/>Download Markdown</a><a className="button secondary" href={urls.json} download={`${base}.json`}><Icon name="download" size={15}/>Download JSON</a></div><details className="checksums"><summary>Checksums</summary><dl><div><dt>Markdown SHA-256</dt><dd><code>{result.export.markdown_sha256}</code></dd></div><div><dt>JSON SHA-256</dt><dd><code>{result.export.json_sha256}</code></dd></div></dl></details></section>;
}

function BundlePanel({ result, close }: { result: BundleCreated; close: () => void }) {
  const [url] = useState(() => { const bytes = Uint8Array.from(atob(result.data_base64), ch => ch.charCodeAt(0)); return URL.createObjectURL(new Blob([bytes], { type: 'application/zip' })); });
  useEffect(() => () => URL.revokeObjectURL(url), [url]);
  const b = result.bundle; const missing = result.missing;
  return <section className="export-panel" aria-labelledby="bundle-heading" role="status"><div className="section-heading"><h4 aria-level={3} id="bundle-heading"><Icon name="check" size={16}/>Bundle ready</h4><button className="text-button" onClick={close}>Done</button></div>
    <p className="muted small">{missing.length ? `${missing.length} of ${b.item_count} items ${missing.length === 1 ? 'has' : 'have'} no pinned version, so whoever imports it may get a different version of ${missing.length === 1 ? 'that item' : 'those'}.` : `All ${b.item_count} items are in the bundle with their versions, evidence, notes, and decisions.`} It also holds the readable report for anyone without Devos. Someone with Devos imports it with:</p>
    <p className="bundle-command"><code>devos bundle import {result.filename}</code></p>
    <div className="detail-actions"><a className="button primary" href={url} download={result.filename}><Icon name="download" size={15}/>Download bundle</a></div>
    <details className="checksums"><summary>Checksum</summary><dl><div><dt>Manifest SHA-256</dt><dd><code>{b.manifest_sha256}</code></dd></div></dl></details></section>;
}

function ReportView({ id, openEntity, changed, revision }: { id: string; openEntity: (id: string) => void; changed: () => void; revision: number }) {
  const [report, setReport] = useState<ReportDetail>(); const [error, setError] = useState(''); const [busy, setBusy] = useState(false); const [adding, setAdding] = useState(false); const [exported, setExported] = useState<ReportExport>(); const [bundled, setBundled] = useState<BundleCreated>(); const [notice, setNotice] = useState('');
  useEffect(() => { let live = true; setReport(undefined); setError(''); setExported(undefined); setBundled(undefined); setNotice(''); api.report(id).then(value => { if (live) setReport(value); }).catch(e => { if (live) setError(message(e)); }); return () => { live = false; }; }, [id]);
  // Background imports (Fetch versions) finish while the page is open; pick up their versions quietly.
  useEffect(() => { let live = true; if (report) api.report(id).then(value => { if (live) setReport(value); }).catch(() => undefined); return () => { live = false; }; }, [revision]);
  async function run(action: () => Promise<ReportDetail>) { setBusy(true); setError(''); setNotice(''); try { setReport(await action()); setExported(undefined); setBundled(undefined); changed(); return true; } catch (e) { setError(message(e)); return false; } finally { setBusy(false); } }
  if (!report) return error ? <ErrorBox error={error}/> : <div className="loading">Loading report…</div>;
  const missing = report.items.filter(item => item.status === 'missing');
  const pinnable = missing.filter(item => item.missing_reason === 'not_pinned').length; const fetchable = missing.filter(item => item.missing_reason === 'not_seen').length;
  const groups = Object.keys(roleLabels).map(role => [role, report.items.filter(item => item.role === role)] as const).filter(([, list]) => list.length);
  async function fetchVersions() { setBusy(true); setError(''); try { const result = await api.refreshReport(report!.id); if (result.job_ids[0]) { setNotice(`Fetching ${result.entity_ids.length} ${result.entity_ids.length === 1 ? 'item' : 'items'} in the background. When ${result.entity_ids.length === 1 ? 'it finishes' : 'they finish'}, pin the versions here.`); changed(); } } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  async function exportNow() { setBusy(true); setError(''); try { setExported(await api.exportReport(report!.id)); changed(); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  async function bundleNow() { setBusy(true); setError(''); try { const made = await api.createBundle(report!.id); setBundled(made); setReport(await api.report(report!.id)); } catch (e) { setError(message(e)); } finally { setBusy(false); } }
  const c = report.counts;
  return <div className="report-view" aria-busy={busy}>
    <div className="report-head"><div><h3 aria-level={2} className="decision-title">{report.title}</h3>{report.description && <p className="report-description">{report.description}</p>}<p className="muted small">{c.items ? `${c.items} ${c.items === 1 ? 'item' : 'items'} · ${c.pinned + c.newer} pinned${c.missing ? ` · ${c.missing} without a version` : ''}` : 'No items yet'}</p></div><div className="report-actions"><button className="button primary" disabled={busy || !c.items} onClick={exportNow}><Icon name="download" size={15}/>Export report</button><button className="button secondary" disabled={busy || !c.items} onClick={bundleNow}><Icon name="collection" size={15}/>Make bundle</button></div></div>
    <ErrorBox error={error}/>{notice && <p className="report-notice" role="status"><Icon name="info" size={15}/>{notice}</p>}
    {exported && <ExportPanel key={exported.export.id} result={exported} title={report.title} close={() => setExported(undefined)}/>}
    {bundled && <BundlePanel key={bundled.bundle.id} result={bundled} close={() => setBundled(undefined)}/>}
    {missing.length > 0 && <section className="missing-panel" aria-labelledby="missing-heading"><h4 aria-level={3} id="missing-heading"><Icon name="info" size={16}/>{missing.length === 1 ? '1 item has no pinned version' : `${missing.length} items have no pinned version`}</h4><p>A reader could get a different version of {missing.length === 1 ? 'it' : 'these'} than you used. You can still export; the report lists them as missing.</p><ul>{missing.map(item => <li key={item.entity.id}><strong>{item.entity.name}</strong><span>{missingHint[item.missing_reason || 'manual']}</span></li>)}</ul>{(pinnable > 0 || fetchable > 0) && <div className="detail-actions">{pinnable > 0 && <button className="button primary small-button" disabled={busy} onClick={() => run(() => api.pinReportObserved(report.id))}><Icon name="pin" size={14}/>Pin {pinnable === 1 ? 'the seen version' : `all ${pinnable} seen versions`}</button>}{fetchable > 0 && <button className="button secondary small-button" disabled={busy} onClick={fetchVersions}><Icon name="refresh" size={14}/>Fetch {fetchable === 1 ? 'its version' : `${fetchable} versions`}</button>}</div>}</section>}
    <section className="report-items" aria-labelledby="items-heading"><div className="section-heading"><h4 aria-level={3} id="items-heading">Items <span className="count">{c.items}</span></h4><button className="text-button" onClick={() => setAdding(!adding)}><Icon name={adding ? 'check' : 'plus'} size={14}/>{adding ? 'Done' : 'Add items'}</button></div>
      {adding && <ItemSearch label="Find a paper, repository, model, dataset, note, or decision" busy={busy} allow={reportable} exclude={report.items.map(item => item.entity.id)} choose={entityId => run(() => api.addReportItems(report.id, [entityId]))}/>}
      {groups.length ? groups.map(([role, list]) => <div key={role} className="report-group"><p className="evidence-group-label">{roleLabels[role]}</p><ul className="report-rows">{list.map(item => <ReportRow key={item.entity.id} item={item} busy={busy} openEntity={openEntity} pin={revision => run(() => api.pinReportItem(report.id, item.entity.id, revision))} remove={() => run(() => api.removeReportItem(report.id, item.entity.id))}/>)}</ul></div>)
        : !adding && <div className="blank-panel compact"><p>Add the items behind your result. Repositories are pinned to a commit, models and datasets to a revision, and papers to an arXiv version. Notes and decisions go in as written.</p><button className="button secondary small-button" onClick={() => setAdding(true)}><Icon name="plus" size={14}/>Add items</button></div>}
    </section>
    {(report.exports.length > 0 || (report.bundles ?? []).length > 0) && <p className="muted small report-history">{report.exports.length ? `Last exported ${since(report.exports[0].created_at)}${report.bundles?.length ? `, last bundled ${since(report.bundles[0].created_at)}` : ''}` : `Last bundled ${since(report.bundles![0].created_at)}`}.</p>}
  </div>;
}

function Reports({ openEntity, revision, refresh, selected, select }: { openEntity: (id: string) => void; revision: number; refresh: () => void; selected: string; select: (id: string) => void }) {
  const [items, setItems] = useState<ReportSummary[]>(); const [error, setError] = useState(''); const [creating, setCreating] = useState(false); const detailRef = useRef<HTMLDivElement>(null);
  useEffect(() => { api.reports().then(value => { setItems(value); if (!selected && value[0] && !window.matchMedia('(max-width: 850px)').matches) select(value[0].id); }).catch(e => setError(message(e))); }, [revision]);
  function open(id: string) { select(id); if (window.matchMedia('(max-width: 850px)').matches) setTimeout(() => detailRef.current?.scrollIntoView({ behavior: window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start' }), 50); }
  return <div className="activity-layout decisions-layout"><div className="job-list"><div className="decisions-toolbar"><span className="muted small">{items ? `${items.length} ${items.length === 1 ? 'report' : 'reports'}` : ''}</span><button className="button primary small-button" onClick={() => setCreating(true)}><Icon name="plus" size={15}/>New report</button></div><ErrorBox error={error}/>
    {!items ? <div className="loading">Loading reports…</div> : items.length ? items.map(item => <button key={item.id} className={`job-row decision-row ${selected === item.id ? 'selected' : ''}`} onClick={() => open(item.id)}><span><strong>{item.title}</strong><small>{item.counts.items} {item.counts.items === 1 ? 'item' : 'items'} · {item.counts.pinned + item.counts.newer} pinned</small><small>{item.last_export_at ? `Exported ${since(item.last_export_at)}` : 'Not exported yet'}</small></span>{item.counts.missing > 0 && <span className="state report-missing">{item.counts.missing} without version</span>}</button>)
      : <div className="blank-panel"><Icon name="pin" size={30}/><h3 aria-level={2}>No reports yet</h3><p>A report lists the papers, code, models, and datasets behind a result, each at the exact version you used, so someone else can get the same setup.</p><button className="button primary" onClick={() => setCreating(true)}><Icon name="plus" size={16}/>New report</button></div>}</div>
    <div className="job-detail" ref={detailRef}>{selected ? <ReportView key={selected} id={selected} openEntity={openEntity} changed={refresh} revision={revision}/> : <div className="blank-panel"><Icon name="pin" size={28}/><p>Select a report to see its items and versions.</p></div>}</div>
    {creating && <NewReport close={() => setCreating(false)} created={id => { setCreating(false); select(id); refresh(); }}/>}</div>;
}

function App() {
  const [view,setView]=useState('library');const [filter,setFilter]=useState('');const [q,setQ]=useState('');const [offset,setOffset]=useState(0);
  const [stats,setStats]=useState<Stats>();const [page,setPage]=useState<Page>();const [graph,setGraph]=useState<Graph>();const [jobs,setJobs]=useState<JobSummary[]>([]);
  const [error,setError]=useState('');const [loading,setLoading]=useState(true);const [adding,setAdding]=useState(false);const [entityId,setEntityId]=useState('');const [root,setRoot]=useState('');const [selectedJob,setSelectedJob]=useState('');const [revision,setRevision]=useState(0);const [addMode,setAddMode]=useState<'source'|'library'>('source');const [decisionId,setDecisionId]=useState('');const [recording,setRecording]=useState<{ id: string; name: string; type_key: string }[]|null>(null);const [reportId,setReportId]=useState('');
  const refresh=()=>setRevision(n=>n+1);
  useEffect(()=>{api.stats().then(setStats).catch(e=>setError(message(e)));api.jobs().then(setJobs).catch(e=>setError(message(e)));},[revision]);
  useEffect(()=>{if(!jobs.some(job=>active(job.state)))return;const timer=setInterval(refresh,2500);return()=>clearInterval(timer);},[jobs]);
  useEffect(()=>{const controller=new AbortController();setLoading(true);setError('');const timer=setTimeout(()=>{api.entities(q,filter,offset,controller.signal).then(setPage).catch(e=>{if(e.name!=='AbortError')setError(message(e));}).finally(()=>{if(!controller.signal.aborted)setLoading(false);});},q?250:0);return()=>{clearTimeout(timer);controller.abort();};},[q,filter,offset,revision]);
  useEffect(()=>{if(view==='graph')api.graph(root).then(setGraph).catch(e=>setError(message(e)));},[view,root,revision]);
  function imported(id:string){setAdding(false);setEntityId('');setSelectedJob(id);setView('activity');refresh();}
  function openDecision(id:string){setEntityId('');setDecisionId(id);setView('decisions');}
  function navigate(next:string,type=''){setView(next);setFilter(type);setOffset(0);setQ('');}
  const [moreOpen,setMoreOpen]=useState(false);
  const searchRef=useRef<HTMLInputElement>(null);
  // "/" focuses the library search, as in most developer tools. Ignored while typing in a field.
  useEffect(()=>{const onKey=(e:KeyboardEvent)=>{const t=e.target as HTMLElement;if(e.key!=='/'||e.metaKey||e.ctrlKey||e.altKey||/^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName)||t.isContentEditable||document.querySelector('dialog[open]'))return;e.preventDefault();if(view!=='library')navigate('library');setTimeout(()=>searchRef.current?.focus(),0);};window.addEventListener('keydown',onKey);return()=>window.removeEventListener('keydown',onKey);},[view]);
  const baseTabs:[string,string][]=[['','All items'],['repository','Repositories'],['paper','Papers'],['hf_model','Models'],['hf_dataset','Datasets'],['note','Notes']];
  const extraTabs:[string,string][]=([['package','Packages'],['tool','Tools'],['collection','Reports'],['decision','Decisions'],['topic','Topics']] as [string,string][]).filter(([type])=>(stats?.by_type[type]??0)>0);
  const tabs=[...baseTabs,...extraTabs];
  const sections:[string,string,string,string][]=[['library','library','Library','Library'],['inbox','inbox','Inbox','Inbox'],['queue','bookmark','Reading queue','Queue'],['graph','graph','Knowledge graph','Graph'],['decisions','decision','Decisions','Decisions'],['reports','pin','Reports','Reports'],['activity','clock','Activity','Activity'],['reviews','merge','Reviews','Reviews']];
  const count=(key:string):number=>key==='inbox'?stats?.changes??0:key==='queue'?stats?.queue??0:key==='decisions'?stats?.decisions_needing_review??0:key==='reviews'?stats?.reviews??0:key==='activity'?stats?.active_jobs??0:0;
  const needsYou=(key:string)=>['inbox','decisions','reviews'].includes(key);
  const current=sections.find(([key])=>key===view)!;
  const headings:Record<string,[string,string]>={
    library:['Your knowledge, connected.','The code, papers, models, and datasets behind your work, each with the evidence for where it came from.'],
    inbox:['What changed.','Watched items are re-checked on a schedule. Meaningful changes land here with the old and new evidence.'],
    queue:['What to read next.','What you are reading, what comes next, and what you have finished.'],
    graph:['See the bigger picture.','How your repositories, papers, models, and datasets connect.'],
    decisions:['Why you chose it.','The reasoning behind your choices, next to its evidence. When that evidence changes, the decision comes back for review.'],
    reports:['The exact versions behind a result.','Pin the papers, code, models, and datasets you used to exact versions, then export a report anyone can follow.'],
    activity:['From source to knowledge.','Your imports and refreshes, with the result for each source.'],
    reviews:['One item, one record.','Decide whether items that share an identifier are the same thing.'],
  };
  const plural=(n:number,one:string,many=one+'s')=>`${n.toLocaleString()} ${n===1?one:many}`;
  function statusLine():React.ReactNode[]{
    if(!stats)return [];
    const pill=(key:string,text:string,tone='',go?:()=>void)=>go?<button key={key} className={`status-pill ${tone}`} onClick={go}>{tone&&<i/>}{text}</button>:<span key={key} className={`status-pill ${tone}`}>{tone&&<i/>}{text}</span>;
    const out:React.ReactNode[]=[];
    if(view==='library'||view==='graph'){out.push(pill('items',plural(stats.entities,'item')),pill('links',plural(stats.relations,'connection')));if(stats.active_jobs)out.push(pill('jobs',`Importing ${stats.active_jobs}`,'',()=>navigate('activity')));}
    if(view==='inbox')out.push(stats.changes?pill('u',`${stats.changes} unread`,'attention'):pill('u','All caught up','good'));
    if(view==='queue')out.push(pill('q',stats.queue?`${plural(stats.queue,'item')} to read`:'Queue is clear',stats.queue?'':'good'));
    if(view==='decisions')out.push(stats.decisions_needing_review?pill('d',`${stats.decisions_needing_review} ${stats.decisions_needing_review===1?'needs':'need'} review`,'attention'):pill('d','Every decision is current','good'));
    if(view==='activity')out.push(stats.active_jobs?pill('a',`${stats.active_jobs} running`):pill('a','Nothing running','good'));
    if(view==='reviews')out.push(stats.reviews?pill('r',`${plural(stats.reviews,'possible duplicate')} to review`,'attention'):pill('r','No duplicates to review','good'));
    return out;
  }
  const cards:[string,string,string,number,string,string][]=[['inbox','inbox','Unread changes',stats?.changes??0,'Go to inbox','amber'],['queue','bookmark','In your queue',stats?.queue??0,'Pick up reading','blue'],['decisions','decision','Decisions to review',stats?.decisions_needing_review??0,'Check decisions','purple']];
  const navCount=(key:string)=>{const n=count(key);if(key==='library')return <b>{stats?.entities ?? 0}</b>;if(!n)return null;return <b className={key==='inbox'?'unread-count':key==='decisions'?'attention-count':undefined} aria-label={needsYou(key)?`${n} ${key==='inbox'?'unread':'need review'}`:undefined}>{n}</b>;};
  const phoneTabs=['library','inbox','queue','decisions'];
  const moreHasAttention=sections.some(([key])=>!phoneTabs.includes(key)&&needsYou(key)&&count(key)>0);
  return <div className="app-shell">
    <aside className="sidebar">
      <a className="brand" href="#" onClick={e=>{e.preventDefault();navigate('library');}}><span className="brand-symbol">d<span/></span><strong>devos<span className="brand-dot">.</span></strong></a>
      <div className="workspace-switch"><span className="workspace-avatar">P</span><div><strong>Personal workspace</strong><small>Local knowledge vault</small></div></div>
      <p className="nav-label">WORKSPACE</p>
      <nav aria-label="Workspace">{sections.map(([key,icon,label])=><button key={key} className={view===key?'active':''} aria-current={view===key?'page':undefined} onClick={()=>navigate(key)}><Icon name={icon}/><span>{label}</span>{navCount(key)}</button>)}</nav>
      <p className="nav-label source-nav-label">YOUR SOURCES</p>
      <nav className="source-nav" aria-label="Your sources">{[['repository','GitHub'],['paper','arXiv'],['hf_model','Hugging Face models'],['hf_dataset','Hugging Face datasets']].map(([type,label])=><button key={type} className={view==='library'&&filter===type?'source-active':''} onClick={()=>navigate('library',type)}><span className={`source-dot type-${type}`}/><span>{label}</span><b className="source-count">{stats?.by_type[type] ?? 0}</b></button>)}</nav>
      <div className="sidebar-bottom"><div className="local-badge"><span/><div><strong>Yours, by default</strong><small>Stored locally on this device</small></div></div><a className="export-link" href="/api/export" download><Icon name="download" size={17}/><span>Export vault</span></a><span className="version">DEVOS / {__DEVOS_VERSION__}</span></div>
    </aside>
    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb">Workspace <span aria-hidden="true">/</span><strong>{current[2]}</strong></div><div className="topbar-actions"><span className="local-status"><i/>Local vault</span><button className="button primary" aria-label="Add source" onClick={()=>{setAddMode('source');setAdding(true);}}><Icon name="plus" size={17}/><span className="add-label" aria-hidden="true">Add source</span></button></div></header>
      <main>
        <section className="page-heading"><h1>{headings[view][0]}</h1><p>{headings[view][1]}</p><div className="page-status">{statusLine()}</div></section>
        <ErrorBox error={error}/>
        {view==='library'&&<>
          <section className="stats-grid">{cards.map(([key,icon,label,n,hint,tone])=><button key={key} className={needsYou(key)&&n>0?'attention':''} onClick={()=>navigate(key)}><span className={`stat-icon ${tone}`}><Icon name={icon}/></span><div><span>{label}</span><strong>{stats?n.toLocaleString():'—'}</strong><small>{n?hint:key==='queue'?'Nothing queued':'All clear'}</small></div></button>)}</section>
          <section className="library-panel">
            <div className="library-toolbar"><div className="search-field"><Icon name="search" size={18}/><input ref={searchRef} aria-label="Search your vault" placeholder="Search your vault…" value={q} onChange={e=>{setQ(e.target.value);setOffset(0);}} onKeyDown={e=>{if(e.key==='Escape'){setQ('');(e.target as HTMLInputElement).blur();}}}/>{loading&&q?<span className="search-spinner" aria-label="Searching"/>:<kbd aria-label="Press slash to search">/</kbd>}</div><span className="results-count">{plural(page?.total ?? 0,'item')}</span></div>
            <div className="filter-tabs" role="tablist" aria-label="Filter by type">{tabs.map(([type,label])=><button key={type} role="tab" aria-selected={filter===type} className={filter===type?'selected':''} onClick={()=>{setFilter(type);setOffset(0);}}>{label}{type&&<span>{stats?.by_type[type] ?? 0}</span>}</button>)}</div>
            {loading&&!page?<div className="loading">Finding your knowledge…</div>:page?.items.length?<>
              <div className="table-heading"><span>NAME & DESCRIPTION</span><span>TYPE</span><span>CONNECTIONS</span></div>
              <div className="entity-list" aria-busy={loading}>{page.items.map(item=><button className={`entity-row${item.reference_only?' reference':''}`} key={item.id} onClick={()=>setEntityId(item.id)}><span className={`entity-icon type-${item.type_key}`}><Icon name={item.type_key} size={item.reference_only?17:20}/></span><span className="entity-copy"><strong>{item.name}</strong>{item.reference_only?<em>Referenced, not imported · {String(item.canonical_url||'').replace(/^https?:\/\//,'')}</em>:<span>{item.description||String(item.canonical_url||'').replace(/^https?:\/\//,'')||(item.type_key==='note'?'A note from your workspace':'Added by you')}</span>}</span><Badge type={item.type_key}/><span className="connections-count" aria-label={plural(item.connections,'connection')}><Icon name="link" size={14}/>{item.connections}</span><Icon name="arrow" size={16}/></button>)}</div>
              <div className="pagination"><span>Showing {offset+1}–{Math.min(offset+30,page.total)} of {page.total}</span><div><button className="button secondary small-button" disabled={!offset} onClick={()=>setOffset(Math.max(0,offset-30))}>Previous</button><button className="button secondary small-button" disabled={offset+30>=page.total} onClick={()=>setOffset(offset+30)}>Next</button></div></div>
            </>:q||filter?<div className="blank-panel"><Icon name="search" size={30}/><h3 aria-level={2}>No matching items</h3><p>{q?<>Nothing matches “{q}”. </>:null}Try a different search or add a source.</p><button className="text-button" onClick={()=>{setQ('');setFilter('');}}>Clear filters</button></div>:<Empty onAdd={()=>setAdding(true)}/>}
          </section>
          <div className="library-footnote"><Icon name="info" size={15}/><span>Every connection has a source. Every saved item stays yours.</span><a href="/api/export" download>Export your data <Icon name="external" size={12}/></a></div>
        </>}
        {view==='graph'&&(graph?<GraphView graph={graph} open={setEntityId} root={root} clear={()=>{if(graph.nodes.length)setRoot('');else setAdding(true);}}/>:<div className="loading">Connecting the dots…</div>)}
        {view==='activity'&&<Activity jobs={jobs} selected={selectedJob} select={setSelectedJob} imported={imported} refresh={refresh}/>}
        {view==='reviews'&&<Reviews refresh={refresh} openEntity={setEntityId}/>}
        {view==='inbox'&&<Inbox openEntity={setEntityId} openDecision={openDecision} revision={revision} counts={n=>setStats(current=>current&&{...current,changes:n})}/>}
        {view==='decisions'&&<Decisions openEntity={setEntityId} revision={revision} refresh={refresh} selected={decisionId} select={setDecisionId} record={()=>setRecording([])}/>}
        {view==='reports'&&<Reports openEntity={setEntityId} revision={revision} refresh={refresh} selected={reportId} select={setReportId}/>}
        {view==='queue'&&<ReadingQueue openEntity={setEntityId} refresh={refresh} revision={revision} startImport={()=>{setAddMode('library');setAdding(true);}}/>}
      </main>
    </div>
    <nav className="tab-bar" aria-label="Sections">{phoneTabs.map(key=>{const [,icon,,short]=sections.find(s=>s[0]===key)!;const n=count(key);return <button key={key} className={view===key?'active':''} aria-current={view===key?'page':undefined} onClick={()=>navigate(key)}><span className="tab-icon"><Icon name={icon} size={22}/>{n>0&&<b aria-label={`${n} ${key==='queue'?'queued':key==='inbox'?'unread':'need review'}`}>{n>99?'99+':n}</b>}</span><span>{short}</span></button>;})}<button className={!phoneTabs.includes(view)?'active':''} aria-haspopup="dialog" aria-expanded={moreOpen} onClick={()=>setMoreOpen(true)}><span className="tab-icon"><Icon name="more" size={22}/>{moreHasAttention&&<i aria-label="Something needs review"/>}</span><span>{phoneTabs.includes(view)?'More':current[3]}</span></button></nav>
    {moreOpen&&<Sheet title="More sections" close={()=>setMoreOpen(false)}><div className="sheet-list">{sections.filter(([key])=>!phoneTabs.includes(key)).map(([key,icon,label])=><button key={key} className={view===key?'active':''} aria-current={view===key?'page':undefined} onClick={()=>{setMoreOpen(false);navigate(key);}}><Icon name={icon}/><span>{label}</span>{count(key)>0&&<b className={needsYou(key)?'attention-count':undefined}>{count(key)}</b>}</button>)}<a className="sheet-export" href="/api/export" download><Icon name="download"/><span>Export vault</span></a></div></Sheet>}
    {adding&&<AddSource initial={addMode} close={()=>setAdding(false)} imported={imported} added={id=>{setAdding(false);setEntityId(id);refresh();}}/>}
    {entityId&&<EntityPanel key={entityId} id={entityId} close={()=>setEntityId('')} openEntity={setEntityId} imported={imported} changed={refresh} explore={id=>{setRoot(id);setEntityId('');setView('graph');}} openDecision={openDecision} record={chosen=>setRecording(chosen)}/>}
    {recording&&<NewDecision chosen={recording} close={()=>setRecording(null)} created={id=>{setRecording(null);openDecision(id);refresh();}}/>}
    <Toaster position="bottom-right" offset={20} mobileOffset={{bottom:88}} toastOptions={{className:'toast'}} visibleToasts={3}/>
  </div>;
}

createRoot(document.getElementById('root')!).render(<React.StrictMode><App/></React.StrictMode>);
