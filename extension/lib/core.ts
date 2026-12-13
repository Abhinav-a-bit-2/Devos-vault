// Pure helpers shared by the background script, popup, and options page. No browser APIs here,
// so tests/core.test.mjs can run them under plain Node.

export const DEFAULT_PORT = 8765;
export const MAX_OUTBOX = 50;

export interface Settings {
  port: number;
  host: '127.0.0.1' | 'localhost';
  defaultProject: string;
  lastProject: string;
  oneClick: boolean;
  savedTick: boolean;
}

export const DEFAULT_SETTINGS: Settings = {
  port: DEFAULT_PORT, host: '127.0.0.1', defaultProject: '', lastProject: '', oneClick: false, savedTick: false,
};

export interface Project { id: string; name: string; color: string }

export interface CheckResult {
  url: string; type: string; kind: string; saved: boolean; entity_id: string | null; name: string | null;
  projects: Project[]; pending: boolean;
}

export interface SaveRequest {
  url: string; title: string; project: string; note?: string; highlight?: string; queue?: boolean | null;
}

export interface SaveResult {
  outcome: 'added' | 'existing' | 'importing'; entity_id: string | null; job_id: string | null;
  added_to_project: boolean; queued: boolean; url: string; type: string; kind: string;
  note_ids: string[]; project: { id: string; name: string };
}

export interface Pending extends SaveRequest { projectName: string; at: string }

export type Failure = 'offline' | 'unauthorized' | 'invalid' | 'denied';

export function normalizeSettings(value: unknown): Settings {
  const raw = (value && typeof value === 'object' ? value : {}) as Partial<Settings>;
  const port = Number(raw.port);
  return {
    port: Number.isInteger(port) && port >= 1 && port <= 65535 ? port : DEFAULT_PORT,
    host: raw.host === 'localhost' ? 'localhost' : '127.0.0.1',
    defaultProject: typeof raw.defaultProject === 'string' ? raw.defaultProject : '',
    lastProject: typeof raw.lastProject === 'string' ? raw.lastProject : '',
    oneClick: raw.oneClick === true,
    savedTick: raw.savedTick === true,
  };
}

export const baseUrl = (s: Pick<Settings, 'host' | 'port'>) => `http://${s.host}:${s.port}`;
export const originPattern = (s: Pick<Settings, 'host'>) => `http://${s.host}/*`;

/** Pages Devos can save: public http(s) pages. Not browser pages, files, or Devos itself. */
export function savable(url: string | undefined, s: Pick<Settings, 'host' | 'port'>): { ok: true } | { ok: false; reason: string } {
  if (!url) return { ok: false, reason: 'Open a web page first.' };
  let parsed: URL;
  try { parsed = new URL(url); } catch { return { ok: false, reason: 'This page has no web address to save.' }; }
  if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') {
    return { ok: false, reason: 'Browser pages, files, and extension pages can’t be saved. Open a web page first.' };
  }
  if (parsed.username || parsed.password) return { ok: false, reason: 'Addresses with a password in them can’t be saved.' };
  if (['127.0.0.1', 'localhost', '[::1]'].includes(parsed.hostname)) {
    return { ok: false, reason: parsed.port === String(s.port) ? 'This is Devos itself.' : 'Pages on this computer can’t be saved.' };
  }
  if (parsed.port && parsed.port !== '80' && parsed.port !== '443') {
    return { ok: false, reason: 'Pages on a custom port can’t be saved yet.' };
  }
  return { ok: true };
}

/** What the page probably is, before Devos answers, so the popup can preset "Add to reading queue". */
export function guessKind(url: string): 'paper' | 'repository' | 'hf' | 'web_page' {
  try {
    const host = new URL(url).hostname.replace(/^www\./, '');
    if (host === 'arxiv.org' || host === 'export.arxiv.org') return 'paper';
    if (host === 'github.com') return 'repository';
    if (host === 'huggingface.co') return 'hf';
  } catch { /* fall through */ }
  return 'web_page';
}

/** Add a save to the waiting list. A page already waiting for the same project is replaced, not doubled. */
export function addPending(list: Pending[], item: Pending): { list: Pending[]; added: boolean } {
  const rest = list.filter(p => !(p.url === item.url && p.project === item.project && !p.highlight && !item.highlight));
  if (rest.length >= MAX_OUTBOX) return { list, added: false };
  return { list: [...rest, item], added: true };
}

export function projectLabel(projects: Project[], id: string): string {
  return projects.find(p => p.id === id)?.name ?? 'your project';
}

export function joinNames(names: string[]): string {
  if (names.length <= 1) return names.join('');
  return `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
}

export function hostOf(url: string): string {
  try { return new URL(url).hostname.replace(/^www\./, ''); } catch { return url; }
}

export function cleanCode(value: string): string {
  return value.replace(/\D/g, '').slice(0, 6);
}

export function browserName(userAgent: string): string {
  if (/Firefox\//.test(userAgent)) return 'Firefox';
  if (/Edg\//.test(userAgent)) return 'Edge';
  if (/OPR\//.test(userAgent)) return 'Opera';
  if (/Chrome\//.test(userAgent)) return 'Chrome';
  return 'Browser';
}
