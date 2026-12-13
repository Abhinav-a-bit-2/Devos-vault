import { useEffect, useState } from 'preact/hooks';
import { browser } from 'wxt/browser';
import { baseUrl, cleanCode, DEFAULT_PORT, hostOf, originPattern, type Settings } from '../../lib/core';
import { Icon } from '../../lib/icons';
import { ask, type State } from '../../lib/messages';

function Status({ state }: { state: State }) {
  if (state.connection === 'connected') return <p class="status ok"><span class="dot"/>Connected to Devos {state.version} at {hostOf(baseUrl(state.settings))}:{state.settings.port}</p>;
  if (state.connection === 'offline') return <p class="status warn"><span class="dot"/>Paired, but Devos isn’t running at {baseUrl(state.settings)}. Start it with <code>devos serve</code>.</p>;
  if (state.connection === 'unknown') return <p class="status warn"><span class="dot"/>Paired, but Devos didn’t answer as expected.</p>;
  return <p class="status"><span class="dot"/>Not paired yet</p>;
}

function Pairing({ state, update }: { state: State; update: (s: State) => void }) {
  const [code, setCode] = useState('');
  const [port, setPort] = useState(String(state.settings.port));
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const portValue = Number(port);
  const portOk = Number.isInteger(portValue) && portValue >= 1 && portValue <= 65535;

  async function pair(event: Event) {
    event.preventDefault();
    if (!portOk) { setError('Use the port devos serve prints, a number from 1 to 65535.'); return; }
    if (cleanCode(code).length !== 6) { setError('Type the six-digit code that Devos shows.'); return; }
    setBusy(true); setError('');
    // Firefox grants host access only when asked; Chrome already has it, so this resolves at once.
    // It must run inside the click, before any other await.
    const granted = await browser.permissions.request({ origins: [originPattern(state.settings)] }).catch(() => false);
    if (!granted) { setBusy(false); setError('Devos needs permission to reach 127.0.0.1 on this computer. Allow it to pair.'); return; }
    if (portValue !== state.settings.port) await ask({ type: 'settings', change: { port: portValue } });
    const reply = await ask({ type: 'pair', code: cleanCode(code) });
    setBusy(false);
    if (!reply.ok) {
      setError(reply.failure === 'offline' ? `Devos isn’t running at ${baseUrl({ ...state.settings, port: portValue })}. Start it with devos serve, then try again.` : reply.message);
      return;
    }
    setCode('');
    update(reply.value);
  }

  async function unpair() {
    const reply = await ask({ type: 'unpair' });
    if (reply.ok) update(reply.value);
  }

  if (state.paired && state.connection !== 'unpaired') {
    return <div class="row-between">
      <p class="hint">To stop this browser from saving, unpair it here or revoke it in Devos under Browser extension.</p>
      <button class="button secondary danger" onClick={unpair}>Unpair</button>
    </div>;
  }
  return <form class="pair" onSubmit={pair} noValidate>
    <ol class="steps">
      <li>Start Devos with <code>devos serve</code>.</li>
      <li>In Devos, open <strong>Browser extension</strong> in the sidebar and choose <strong>Show pairing code</strong>. Or run <code>devos extension pair</code>.</li>
      <li>Type the code here.</li>
    </ol>
    <div class="pair-fields">
      <div class="field code-field">
        <label for="code">Pairing code</label>
        <input id="code" type="text" inputMode="numeric" autoComplete="one-time-code" maxLength={7} placeholder="123456"
          value={code} aria-invalid={Boolean(error)} aria-describedby={error ? 'pair-error' : undefined}
          onInput={e => setCode(cleanCode((e.target as HTMLInputElement).value))}/>
      </div>
      <div class="field port-field">
        <label for="port">Port</label>
        <input id="port" type="number" min={1} max={65535} value={port} onInput={e => setPort((e.target as HTMLInputElement).value)}
          aria-describedby="port-hint"/>
      </div>
      <button class="button primary" type="submit" disabled={busy}>{busy ? 'Pairing…' : 'Pair'}</button>
    </div>
    {error && <p class="field-error" id="pair-error" role="alert">{error}</p>}
    <p class="hint" id="port-hint">Port {DEFAULT_PORT} unless you started Devos with <code>--port</code>.</p>
  </form>;
}

function Saving({ state, change }: { state: State; change: (c: Partial<Settings>) => void }) {
  const s = state.settings;
  if (!state.paired) return <p class="hint">Pair with Devos to choose where pages are saved.</p>;
  if (!state.projects.length) return <p class="hint">Create a project in Devos, then choose it here.</p>;
  return <>
    <div class="field narrow">
      <label for="default">Default project</label>
      <select id="default" value={s.defaultProject} onChange={e => change({ defaultProject: (e.target as HTMLSelectElement).value })} aria-describedby="default-hint">
        <option value="">The last project I saved to</option>
        {state.projects.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
      <p class="hint" id="default-hint">Used by the keyboard shortcut (<kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd>) and listed first when you save a highlight.</p>
    </div>
    <label class="check">
      <input type="checkbox" checked={s.oneClick} disabled={!s.defaultProject} onChange={e => change({ oneClick: (e.target as HTMLInputElement).checked })}/>
      <span><strong>One click saves.</strong> The toolbar button saves straight to the default project, with no popup. A tick on the button confirms it.{!s.defaultProject && ' Choose a default project first.'}</span>
    </label>
  </>;
}

function Tick({ state, change }: { state: State; change: (c: Partial<Settings>) => void }) {
  const [error, setError] = useState('');
  async function toggle(on: boolean) {
    setError('');
    if (on) {
      // Asked only here, at the moment you turn it on.
      const granted = await browser.permissions.request({ permissions: ['tabs'] }).catch(() => false);
      if (!granted) { setError('The tick needs the “Read your browsing history” permission. Nothing was changed.'); return; }
      change({ savedTick: true });
    } else {
      change({ savedTick: false });
      await browser.permissions.remove({ permissions: ['tabs'] }).catch(() => false);
    }
  }
  return <div class="check-block">
    <label class="check">
      <input type="checkbox" checked={state.settings.savedTick} disabled={!state.paired} onChange={e => toggle((e.target as HTMLInputElement).checked)}/>
      <span><strong>Show a tick on pages I’ve saved.</strong> The toolbar button shows ✓ on any page that’s already in Devos.</span>
    </label>
    <p class="hint indent">This needs an extra browser permission: the extension then sees the address of each page you visit and asks your local Devos whether it’s saved. Addresses go only to Devos on this computer. Turning this off removes the permission. Without it, the popup still tells you when a page is already saved.</p>
    {error && <p class="field-error indent" role="alert">{error}</p>}
  </div>;
}

function Waiting({ state, update }: { state: State; update: (s: State) => void }) {
  const [note, setNote] = useState('');
  const list = state.outbox;
  async function send() {
    const reply = await ask({ type: 'flush' });
    if (reply.ok) setNote(reply.value.left ? `Sent ${reply.value.sent}. ${reply.value.left} still waiting: is Devos running?` : `Sent ${reply.value.sent}.`);
    const fresh = await ask({ type: 'state' });
    if (fresh.ok) update(fresh.value);
  }
  async function discard() {
    const reply = await ask({ type: 'discard' });
    if (reply.ok) { update(reply.value); setNote('Discarded.'); }
  }
  if (!list.length) return <p class="hint">Nothing waiting. When Devos isn’t running, up to 50 saves wait here and are sent when it’s back.</p>;
  return <>
    <ul class="waiting">{list.map(p => <li key={p.at + p.url}><span class="waiting-title">{p.title || hostOf(p.url)}</span><span class="hint">{hostOf(p.url)} · {p.projectName}{p.highlight ? ' · highlight' : p.note ? ' · with note' : ''}</span></li>)}</ul>
    <div class="actions"><button class="button primary" onClick={send}>Send now</button><button class="button secondary danger" onClick={discard}>Discard all</button></div>
    {note && <p class="hint" role="status">{note}</p>}
  </>;
}

export function App() {
  const [state, setState] = useState<State>();
  const [error, setError] = useState('');
  useEffect(() => { ask({ type: 'state' }).then(r => r.ok ? setState(r.value) : setError(r.message)); }, []);
  async function change(c: Partial<Settings>) {
    const reply = await ask({ type: 'settings', change: c });
    if (reply.ok) setState(reply.value); else setError(reply.message);
  }
  return <main class="options">
    <header class="head"><span class="mark" aria-hidden="true">d</span><div><h1>Devos extension</h1><p>Save what you read into a project in your own Devos vault.</p></div></header>
    {error && <div class="notice bad" role="alert"><Icon name="alert"/><p>{error}</p></div>}
    {!state ? <p class="hint">Loading…</p> : <>
      <section class="card" aria-labelledby="connection">
        <div class="card-head"><h2 id="connection">Connection</h2><Status state={state}/></div>
        <Pairing state={state} update={setState}/>
      </section>
      {state.paired && <>
      <section class="card" aria-labelledby="saving">
        <div class="card-head"><h2 id="saving">Saving</h2></div>
        <Saving state={state} change={change}/>
      </section>
      <section class="card" aria-labelledby="privacy">
        <div class="card-head"><h2 id="privacy">Saved pages</h2></div>
        <Tick state={state} change={change}/>
      </section>
      <section class="card" aria-labelledby="waiting">
        <div class="card-head"><h2 id="waiting">Waiting to send{state.outbox.length > 0 && <span class="chip warn">{state.outbox.length}</span>}</h2></div>
        <Waiting state={state} update={setState}/>
      </section>
      </>}
      <p class="foot"><Icon name="info" size={15}/><span>The extension talks only to Devos on this computer ({baseUrl(state.settings)}). It has no analytics and sends nothing anywhere else. It can list your projects and save pages; it can’t read or delete anything in your vault.</span></p>
    </>}
  </main>;
}
