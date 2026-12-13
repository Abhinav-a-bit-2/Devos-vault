import { browser, type Browser } from 'wxt/browser';
import { defineBackground } from 'wxt/utils/define-background';
import {
  addPending, baseUrl, browserName, savable, type CheckResult, type Failure, type Pending, type Project,
  type SaveRequest, type SaveResult, type Settings,
} from '../lib/core';
import type { Replies, Reply, Request, State } from '../lib/messages';
import {
  getOutbox, getProjects, getSettings, getToken, lockStorage, setOutbox, setProjects, setSettings, setToken,
} from '../lib/store';

const OK = '#2f7a55';
const ATTENTION = '#8a6420';
const FAILED = '#9b4b52';
const TICK_TTL = 60_000;

type Result<T> = Reply<T>;
const fail = <T>(failure: Failure, message: string): Result<T> => ({ ok: false, failure, message });

async function call<T>(path: string, body?: unknown, token?: string): Promise<Result<T>> {
  const settings = await getSettings();
  const auth = token ?? await getToken();
  const headers: Record<string, string> = {};
  if (auth) headers.Authorization = `Bearer ${auth}`;
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  let response: Response;
  try {
    response = await fetch(baseUrl(settings) + path, {
      method: body === undefined ? 'GET' : 'POST', headers, credentials: 'omit', cache: 'no-store',
      body: body === undefined ? undefined : JSON.stringify(body), signal: AbortSignal.timeout(8000),
    });
  } catch {
    return fail('offline', `Devos isn’t running at ${baseUrl(settings)}.`);
  }
  let data: unknown = null;
  try { data = await response.json(); } catch { /* an empty or non-JSON body */ }
  if (response.ok) return { ok: true, value: data as T };
  const detail = (data as { error?: { code?: string; message?: string }; detail?: unknown } | null);
  const text = detail?.error?.message ?? (Array.isArray(detail?.detail) ? 'Devos refused that input.' : `Devos answered ${response.status}.`);
  if (response.status === 401) return fail('unauthorized', text);
  if (response.status === 403 && detail?.error?.code === 'origin_denied') {
    return fail('denied', 'Devos refused this extension. If you set DEVOS_EXTENSION_ORIGINS, add this extension to it.');
  }
  return fail('invalid', text);
}

// Badges: a short sign on the toolbar button for the current tab.

async function badge(tabId: number | undefined, text: string, color = OK, title?: string) {
  if (tabId === undefined) return;
  try {
    await browser.action.setBadgeText({ tabId, text });
    if (text) await browser.action.setBadgeBackgroundColor({ tabId, color });
    await browser.action.setTitle({ tabId, title: title ?? 'Save to Devos' });
  } catch { /* the tab closed */ }
}

// Context menu: "Save highlight to Devos" with one entry per project. The selected text arrives in
// the click event, so no script ever runs inside the page.

async function rebuildMenus() {
  await browser.contextMenus.removeAll();
  const [token, projects, settings] = await Promise.all([getToken(), getProjects(), getSettings()]);
  const contexts: ['selection'] = ['selection'];
  if (!token) {
    browser.contextMenus.create({ id: 'pair', title: 'Save highlight to Devos (pair the extension first)', contexts });
  } else if (!projects.length) {
    browser.contextMenus.create({ id: 'none', title: 'Save highlight to Devos (create a project first)', contexts, enabled: false });
  } else if (projects.length === 1) {
    const [only] = projects as [Project];
    browser.contextMenus.create({ id: `hl:${only.id}`, title: `Save highlight to ${only.name}`, contexts });
  } else {
    browser.contextMenus.create({ id: 'highlight', title: 'Save highlight to Devos', contexts });
    const ordered = [...projects].sort((a, b) => Number(b.id === settings.defaultProject) - Number(a.id === settings.defaultProject));
    for (const project of ordered) {
      browser.contextMenus.create({
        id: `hl:${project.id}`, parentId: 'highlight', contexts,
        title: project.id === settings.defaultProject ? `${project.name} (default)` : project.name,
      });
    }
  }
}

async function applyPopupMode(settings?: Settings) {
  const s = settings ?? await getSettings();
  const direct = s.oneClick && Boolean(s.defaultProject) && Boolean(await getToken());
  await browser.action.setPopup({ popup: direct ? '' : '/popup.html' });
}

// Requests

async function refreshProjects(): Promise<Result<Project[]>> {
  const result = await call<Project[]>('/api/capture/projects');
  if (result.ok) {
    await setProjects(result.value);
    const settings = await getSettings();
    const ids = new Set(result.value.map(p => p.id));
    if (settings.defaultProject && !ids.has(settings.defaultProject)) await setSettings({ defaultProject: '' });
    await rebuildMenus();
  }
  return result;
}

async function state(): Promise<State> {
  const [settings, token, outbox, projects] = await Promise.all([getSettings(), getToken(), getOutbox(), getProjects()]);
  if (!token) return { settings, paired: false, outbox, projects, connection: 'unpaired', version: null };
  const status = await call<{ version: string }>('/api/capture/status');
  if (status.ok) {
    const fresh = await refreshProjects();
    return { settings: await getSettings(), paired: true, outbox, projects: fresh.ok ? fresh.value : projects,
             connection: 'connected', version: status.value.version };
  }
  return { settings, paired: true, outbox, projects, version: null,
           connection: status.failure === 'unauthorized' ? 'unpaired' : status.failure === 'offline' ? 'offline' : 'unknown' };
}

let flushing: Promise<{ sent: number; left: number }> | null = null;

function flush(): Promise<{ sent: number; left: number }> {
  flushing ??= (async () => {
    let sent = 0;
    for (;;) {
      const outbox = await getOutbox();
      const next = outbox[0];
      if (!next) break;
      const { projectName: _name, at: _at, ...request } = next;
      const result = await call<SaveResult>('/api/capture/save', request);
      if (!result.ok && (result.failure === 'offline' || result.failure === 'unauthorized' || result.failure === 'denied')) break;
      // Saved, or refused for good (an archived project, say): either way it leaves the list.
      await setOutbox((await getOutbox()).filter(p => p !== next && !(p.at === next.at && p.url === next.url)));
      if (result.ok) sent += 1;
    }
    return { sent, left: (await getOutbox()).length };
  })().finally(() => { flushing = null; });
  return flushing;
}

async function save(request: SaveRequest, projectName: string): Promise<Result<Replies['save']>> {
  const result = await call<SaveResult>('/api/capture/save', request);
  if (result.ok) {
    await setSettings({ lastProject: request.project });
    ticks.set(result.value.url, { saved: true, at: Date.now() });
    void flush();
    return { ok: true, value: { saved: result.value } };
  }
  if (result.failure !== 'offline') return result;
  const item: Pending = { ...request, projectName, at: new Date().toISOString() };
  const { list, added } = addPending(await getOutbox(), item);
  if (!added) return fail('invalid', 'Devos isn’t running, and 50 saves are already waiting. Start devos serve to send them.');
  await setOutbox(list);
  return { ok: true, value: { waiting: list.length } };
}

async function quickSave(tab: Browser.tabs.Tab | undefined, highlight = '', project = '') {
  const settings = await getSettings();
  const ok = savable(tab?.url, settings);
  if (!tab?.url || !ok.ok) return badge(tab?.id, '!', FAILED, ok.ok ? 'Open a web page first.' : ok.reason);
  if (!await getToken()) { await browser.runtime.openOptionsPage(); return; }
  const target = project || settings.defaultProject || settings.lastProject;
  if (!target) {
    try { await browser.action.openPopup(); } catch { await badge(tab.id, '!', ATTENTION, 'Choose a default project in the Devos options.'); }
    return;
  }
  const projects = await getProjects();
  const name = projects.find(p => p.id === target)?.name ?? 'your project';
  const result = await save({ url: tab.url, title: tab.title ?? '', project: target, highlight }, name);
  if (!result.ok) return badge(tab.id, '!', FAILED, result.message);
  if ('waiting' in result.value) return badge(tab.id, String(result.value.waiting), ATTENTION, `Devos isn’t running. ${result.value.waiting} saved here until it is.`);
  return badge(tab.id, '✓', OK, `${highlight ? 'Highlight saved' : 'Saved'} to ${result.value.saved.project.name}`);
}

// Opt-in saved tick: needs the optional "tabs" permission, which the options page requests.

const ticks = new Map<string, { saved: boolean; at: number }>();

async function tick(tabId: number, url: string | undefined) {
  const settings = await getSettings();
  if (!settings.savedTick || !url || !savable(url, settings).ok || !await getToken()) return;
  const clean = url.split('#')[0] ?? url;
  let known = ticks.get(clean);
  if (!known || Date.now() - known.at > TICK_TTL) {
    const result = await call<CheckResult>('/api/capture/check', { url: clean });
    if (!result.ok) return;
    known = { saved: result.value.saved || result.value.pending, at: Date.now() };
    ticks.set(clean, known);
    if (ticks.size > 500) ticks.delete(ticks.keys().next().value as string);
  }
  await badge(tabId, known.saved ? '✓' : '', OK, known.saved ? 'Saved in Devos' : undefined);
}

async function clearTicks() {
  ticks.clear();
  try {
    for (const tab of await browser.tabs.query({})) if (tab.id !== undefined) await browser.action.setBadgeText({ tabId: tab.id, text: '' });
  } catch { /* no tabs permission any more */ }
}

async function handle(message: Request): Promise<Result<unknown>> {
  switch (message.type) {
    case 'state': return { ok: true, value: await state() };
    case 'projects': return refreshProjects();
    case 'check': return call<CheckResult>('/api/capture/check', { url: message.url });
    case 'save': return save(message.request, message.projectName);
    case 'pair': {
      const result = await call<{ token: string }>('/api/capture/pair',
        { code: message.code, name: `${browserName(navigator.userAgent)} on this computer` }, '');
      if (!result.ok) return result;
      await setToken(result.value.token);
      await applyPopupMode();
      void flush();
      return { ok: true, value: await state() };
    }
    case 'unpair':
      await setToken('');
      await setProjects([]);
      await setSettings({ defaultProject: '', lastProject: '', oneClick: false });
      await Promise.all([rebuildMenus(), applyPopupMode(), clearTicks()]);
      return { ok: true, value: await state() };
    case 'flush': return { ok: true, value: await flush() };
    case 'discard':
      await setOutbox([]);
      return { ok: true, value: await state() };
    case 'settings': {
      const before = await getSettings();
      const settings = await setSettings(message.change);
      await applyPopupMode(settings);
      if (before.defaultProject !== settings.defaultProject) await rebuildMenus();
      if (before.savedTick && !settings.savedTick) await clearTicks();
      return { ok: true, value: await state() };
    }
  }
}

export default defineBackground(() => {
  const start = async () => {
    await lockStorage();
    await Promise.all([rebuildMenus(), applyPopupMode()]);
    void flush();
  };
  browser.runtime.onInstalled.addListener(() => { void start(); });
  browser.runtime.onStartup.addListener(() => { void start(); });
  void lockStorage();

  browser.runtime.onMessage.addListener((message: unknown, sender: Browser.runtime.MessageSender, respond: (reply: unknown) => void) => {
    // Only this extension's own pages may ask. Web pages cannot message it: there is no
    // externally_connectable and no content script.
    if (sender.id !== browser.runtime.id || (sender.tab?.url && !sender.tab.url.startsWith(browser.runtime.getURL('/')))) return false;
    handle(message as Request).then(respond, (error: unknown) => respond(fail('invalid', error instanceof Error ? error.message : 'Something went wrong.')));
    return true; // Answer asynchronously (works in Chrome and Firefox).
  });

  browser.commands.onCommand.addListener(async (command: string, tab?: Browser.tabs.Tab) => {
    if (command !== 'quick-save') return;
    const active = tab ?? (await browser.tabs.query({ active: true, currentWindow: true }))[0];
    await quickSave(active);
  });
  browser.action.onClicked.addListener((tab: Browser.tabs.Tab) => { void quickSave(tab); });

  browser.contextMenus.onClicked.addListener(async (info: Browser.contextMenus.OnClickData, tab?: Browser.tabs.Tab) => {
    const id = String(info.menuItemId);
    if (id === 'pair') { await browser.runtime.openOptionsPage(); return; }
    if (!id.startsWith('hl:') || !info.selectionText?.trim()) return;
    const page = tab?.url ? tab : { ...tab, url: info.pageUrl, title: tab?.title } as Browser.tabs.Tab;
    await quickSave(page, info.selectionText.trim(), id.slice(3));
  });

  browser.tabs.onActivated.addListener(async ({ tabId }: { tabId: number }) => {
    try { const tab = await browser.tabs.get(tabId); await tick(tabId, tab.url); } catch { /* closed */ }
  });
  browser.tabs.onUpdated.addListener((tabId: number, change: { status?: string; url?: string }, tab: Browser.tabs.Tab) => {
    if (change.status === 'complete' || change.url) void tick(tabId, tab.url);
  });
  browser.permissions.onRemoved.addListener(async (removed: Browser.permissions.Permissions) => {
    if (removed.permissions?.includes('tabs')) { await setSettings({ savedTick: false }); await clearTicks(); }
  });
});
