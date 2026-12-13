import React, { useEffect, useState } from 'react';
import { toast } from 'sonner';
import { api, type ExtensionToken } from './api/client';
import { ErrorBox, Icon, Modal, message } from './ui';

const day = (iso: string) => new Date(iso).toLocaleDateString(undefined, { day: 'numeric', month: 'short', year: 'numeric' });

function ago(iso: string): string {
  const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
  if (minutes < 2) return 'just now';
  if (minutes < 60) return `${minutes} minutes ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return hours === 1 ? '1 hour ago' : `${hours} hours ago`;
  return day(iso);
}

function PairingCode() {
  const [code, setCode] = useState<{ code: string; expires: number }>();
  const [left, setLeft] = useState(0);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    if (!code) return;
    const tick = () => setLeft(Math.max(0, Math.round((code.expires - Date.now()) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [code]);
  async function make() {
    setBusy(true); setError('');
    try { const result = await api.pairingCode(); setCode({ code: result.code, expires: Date.now() + result.expires_in * 1000 }); }
    catch (e) { setError(message(e)); }
    finally { setBusy(false); }
  }
  const expired = code && left === 0;
  return <div className="pair-box">
    <ErrorBox error={error}/>
    {code && !expired ? <>
      <p className="pair-label" id="pair-code-label">Pairing code</p>
      <output className="pair-code" aria-labelledby="pair-code-label">{code.code.slice(0, 3)}<span aria-hidden="true"> </span>{code.code.slice(3)}</output>
      <p className="pair-meta" aria-live="polite">Works once. Expires in {Math.floor(left / 60)}:{String(left % 60).padStart(2, '0')}.</p>
      <button className="text-button" onClick={make} disabled={busy}><Icon name="refresh" size={14}/>New code</button>
    </> : <>
      {expired && <p className="pair-meta">That code expired. Make a new one when the extension is ready.</p>}
      <button className="button primary" onClick={make} disabled={busy}><Icon name="link" size={16}/>{busy ? 'Making a code…' : 'Show pairing code'}</button>
    </>}
  </div>;
}

function TokenRow({ token, revoked }: { token: ExtensionToken; revoked: () => void }) {
  const [busy, setBusy] = useState(false);
  async function revoke() {
    setBusy(true);
    try { await api.revokeExtension(token.id); toast(`${token.name} can no longer save to this vault`); revoked(); }
    catch (e) { toast.error(message(e)); setBusy(false); }
  }
  return <li className={`token-row${token.revoked_at ? ' revoked' : ''}`}>
    <span className="token-icon"><Icon name="link" size={16}/></span>
    <span className="token-copy"><strong>{token.name}</strong>
      <small>{token.revoked_at ? `Revoked ${day(token.revoked_at)}` : `Paired ${day(token.created_at)} · ${token.last_used_at ? `last used ${ago(token.last_used_at)}` : 'not used yet'}`}</small></span>
    {token.revoked_at ? <span className="state">Revoked</span>
      : <button className="button secondary small-button danger-text" onClick={revoke} disabled={busy}>{busy ? 'Revoking…' : 'Revoke'}</button>}
  </li>;
}

export function ExtensionSettings({ close }: { close: () => void }) {
  const [tokens, setTokens] = useState<ExtensionToken[]>();
  const [error, setError] = useState('');
  const load = () => api.extensionTokens().then(setTokens).catch(e => setError(message(e)));
  useEffect(() => { load(); }, []);
  const live = tokens?.filter(t => !t.revoked_at) ?? [];
  return <Modal title="Browser extension" close={close}><div className="dialog-content extension-settings">
    <h2 className="extension-title">Save what you read, straight into a project</h2>
    <p className="extension-lede">The Devos extension for Chrome and Firefox saves the page you’re on, with a note or a highlight, into the project you choose. It talks only to Devos on this computer. Nothing goes to a cloud service.</p>
    <h3 className="extension-step">Pair a browser</h3>
    <ol className="pair-steps">
      <li>Install the Devos extension, then open its options page.</li>
      <li>Keep <code>devos serve</code> running, and type the code below into the extension.</li>
    </ol>
    <PairingCode/>
    <h3 className="extension-step">Paired browsers{live.length > 0 && <span className="count">{live.length}</span>}</h3>
    <ErrorBox error={error}/>
    {!tokens ? <p className="muted small">Loading…</p> : tokens.length ? <ul className="token-list">{tokens.map(token => <TokenRow key={token.id} token={token} revoked={load}/>)}</ul>
      : <p className="muted small">No browsers paired yet. A paired browser can list your projects and save pages. It can’t read your vault or delete anything.</p>}
    <p className="extension-foot"><Icon name="info" size={15}/><span>From a terminal: <code>devos extension pair</code>, <code>devos extension tokens</code>, and <code>devos extension revoke ID</code>.</span></p>
  </div></Modal>;
}
