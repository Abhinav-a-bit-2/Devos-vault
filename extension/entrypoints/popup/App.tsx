import { useEffect, useRef, useState } from 'preact/hooks';
import { browser, type Browser } from 'wxt/browser';
import { guessKind, hostOf, joinNames, projectLabel, savable, type CheckResult, type SaveResult } from '../../lib/core';
import { Icon } from '../../lib/icons';
import { ask, type State } from '../../lib/messages';

type Done = { saved: SaveResult } | { waiting: number };

const START = 'devos serve';

function Header({ state }: { state?: State }) {
  const connection = state?.connection;
  const chip = connection === 'connected' ? <span class="chip ok"><span class="dot"/>Connected</span>
    : connection === 'offline' ? <span class="chip warn"><span class="dot"/>Not running</span>
    : connection === 'unpaired' ? <span class="chip"><span class="dot"/>Not paired</span> : null;
  return <header class="top">
    <span class="mark" aria-hidden="true">d</span>
    <h1>Save to Devos</h1>
    {chip}
    <button class="icon" onClick={() => browser.runtime.openOptionsPage()} aria-label="Extension settings" title="Settings"><Icon name="settings" size={17}/></button>
  </header>;
}

function Offline({ waiting }: { waiting: number }) {
  const [copied, setCopied] = useState(false);
  async function copy() {
    try { await navigator.clipboard.writeText(START); setCopied(true); setTimeout(() => setCopied(false), 1600); } catch { /* clipboard blocked */ }
  }
  return <div class="notice warn" role="status">
    <Icon name="alert"/>
    <div>
      <p><strong>Devos isn’t running.</strong> Start it in a terminal:</p>
      <p class="command"><code>{START}</code><button class="button quiet" onClick={copy}><Icon name={copied ? 'check' : 'copy'} size={14}/>{copied ? 'Copied' : 'Copy'}</button></p>
      <p>Saves wait here until it’s back{waiting ? ` (${waiting} waiting)` : ''}.</p>
    </div>
  </div>;
}

function Result({ done, close }: { done: Done; close: () => void }) {
  const devos = `http://127.0.0.1`;
  if ('waiting' in done) {
    return <section class="result" aria-live="polite">
      <span class="result-icon warn"><Icon name="clock" size={22}/></span>
      <h2>Saved for later</h2>
      <p>Devos isn’t running, so this page waits in the extension. It’s sent as soon as Devos is back ({done.waiting} waiting).</p>
      <button class="button secondary wide" onClick={close}>Close</button>
    </section>;
  }
  const r = done.saved;
  const what = r.outcome === 'importing' ? `Devos is importing it from ${r.kind.replace(/^(arXiv|GitHub|Hugging Face).*/, '$1')}, with its full record.`
    : r.outcome === 'existing' ? (r.added_to_project ? 'It was already in your vault, so it was added to the project.' : 'It was already in this project.')
    : `Added as a new ${r.kind.toLowerCase()}.`;
  const extras = [r.note_ids.length ? 'your note' : '', r.queued ? 'a place in your reading queue' : ''].filter(Boolean);
  return <section class="result" aria-live="polite">
    <span class="result-icon ok"><Icon name="check" size={22}/></span>
    <h2>Saved to {r.project.name}</h2>
    <p>{what}{extras.length ? ` It has ${joinNames(extras)}.` : ''}</p>
    <div class="result-actions">
      <button class="button primary" onClick={close}>Done</button>
      <a class="button secondary" href={devos} onClick={e => { e.preventDefault(); void openDevos(); }}>Open Devos<Icon name="external" size={13}/></a>
    </div>
  </section>;
}

async function openDevos() {
  const reply = await ask({ type: 'state' });
  const s = reply.ok ? reply.value.settings : { host: '127.0.0.1', port: 8765 };
  await browser.tabs.create({ url: `http://${s.host}:${s.port}/` });
  window.close();
}

export function App() {
  const [state, setState] = useState<State>();
  const [tab, setTab] = useState<Browser.tabs.Tab>();
  const [check, setCheck] = useState<CheckResult>();
  const [project, setProject] = useState('');
  const [note, setNote] = useState('');
  const [queue, setQueue] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [done, setDone] = useState<Done>();
  const noteRef = useRef<HTMLTextAreaElement>(null);

  useEffect(() => {
    (async () => {
      const [active] = await browser.tabs.query({ active: true, currentWindow: true });
      setTab(active);
      if (active?.url) setQueue(guessKind(active.url) === 'paper');
      void ask({ type: 'flush' });
      const reply = await ask({ type: 'state' });
      if (!reply.ok) { setError(reply.message); return; }
      const s = reply.value;
      setState(s);
      const ids = s.projects.map(p => p.id);
      setProject([s.settings.lastProject, s.settings.defaultProject].find(id => id && ids.includes(id)) ?? ids[0] ?? '');
      if (s.connection === 'connected' && active?.url && savable(active.url, s.settings).ok) {
        const found = await ask({ type: 'check', url: active.url });
        if (found.ok) { setCheck(found.value); setQueue(found.value.type === 'paper'); }
      }
    })();
  }, []);

  async function submit(event?: Event) {
    event?.preventDefault();
    if (!tab?.url || !project || busy) return;
    setBusy(true); setError('');
    const reply = await ask({ type: 'save', projectName: projectLabel(state?.projects ?? [], project),
      request: { url: tab.url, title: tab.title ?? '', project, note, queue } });
    setBusy(false);
    if (reply.ok) setDone(reply.value);
    else setError(reply.failure === 'unauthorized' ? 'This browser isn’t paired with Devos any more. Pair it again in Settings.' : reply.message);
  }

  if (!state) {
    return <main class="popup"><Header/>{error ? <div class="body"><div class="notice bad" role="alert"><Icon name="alert"/><p>{error}</p></div></div>
      : <div class="body loading" aria-busy="true">Checking this page…</div>}</main>;
  }
  if (done) return <main class="popup"><Header state={state}/><div class="body"><Result done={done} close={() => window.close()}/></div></main>;

  if (!state.paired || state.connection === 'unpaired') {
    return <main class="popup"><Header state={state}/><div class="body"><div class="empty">
      <h2>Connect this browser to Devos</h2>
      <p>Pairing takes a minute. In Devos, open <strong>Browser extension</strong> in the sidebar (or run <code>devos extension pair</code>) and type the code in the extension’s settings.</p>
      <button class="button primary wide" onClick={() => browser.runtime.openOptionsPage()}>Pair with Devos</button>
    </div></div></main>;
  }

  const ok = savable(tab?.url, state.settings);
  const offline = state.connection === 'offline' || state.connection === 'unknown';
  const savedIn = check?.projects ?? [];
  const inThis = savedIn.some(p => p.id === project);
  const name = projectLabel(state.projects, project);
  const kind = check?.kind ?? ({ paper: 'arXiv paper', repository: 'GitHub', hf: 'Hugging Face', web_page: 'Web page' } as const)[guessKind(tab?.url ?? '')];

  return <main class="popup"><Header state={state}/>
    <form class="body" onSubmit={submit} onKeyDown={e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) void submit(e); }}>
      {offline && <Offline waiting={state.outbox.length}/>}
      <section class="page" aria-label="This page">
        <p class="page-title">{tab?.title || tab?.url || 'This tab'}</p>
        <p class="page-meta">{tab?.url && <span class="host">{hostOf(tab.url)}</span>}{ok.ok && <span class="chip">{kind}</span>}</p>
        {savedIn.length > 0 && <p class="saved"><Icon name="check" size={14}/>Already saved in {joinNames(savedIn.map(p => p.name))}</p>}
        {check?.pending && !savedIn.length && <p class="saved pending"><Icon name="clock" size={14}/>Importing into Devos now</p>}
      </section>

      {!ok.ok ? <div class="notice bad" role="status"><Icon name="info"/><p>{ok.reason}</p></div>
        : !state.projects.length ? <div class="empty">
          <h2>Create a project first</h2>
          <p>Pages are saved into a project. Create one in Devos, then come back.</p>
          {!offline && <button type="button" class="button secondary wide" onClick={openDevos}>Open Devos<Icon name="external" size={13}/></button>}
        </div>
        : <>
          <div class="field">
            <label for="project">Project</label>
            <select id="project" value={project} onChange={e => setProject((e.target as HTMLSelectElement).value)}>
              {state.projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
            </select>
          </div>
          <div class="field">
            <label for="note">Note <span class="optional">(optional)</span></label>
            <textarea id="note" ref={noteRef} rows={3} maxLength={20000} value={note} placeholder="What’s useful here, or why you saved it"
              onInput={e => setNote((e.target as HTMLTextAreaElement).value)}/>
          </div>
          <label class="check"><input type="checkbox" checked={queue} onChange={e => setQueue((e.target as HTMLInputElement).checked)}/>Add to reading queue</label>
          {error && <div class="notice bad" role="alert"><Icon name="alert"/><p>{error}</p></div>}
          <button type="submit" class="button primary wide save" disabled={busy || !project}>
            {busy ? 'Saving…' : offline ? 'Save for later' : inThis ? (note.trim() ? `Add note in ${name}` : `Save to ${name} again`) : `Save to ${name}`}
          </button>
          <p class="hint shortcut">Shortcut <kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>. For a highlight, select text and right-click.</p>
        </>}
    </form>
  </main>;
}
