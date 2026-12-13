import { browser } from 'wxt/browser';
import { DEFAULT_SETTINGS, normalizeSettings, type Pending, type Project, type Settings } from './core';

// Everything lives in storage.local. The background script restricts that area to trusted
// extension contexts on every start (see lockStorage), so even a content script added later
// could not read the token.

interface Shape { settings: Settings; token: string; outbox: Pending[]; projects: Project[] }

async function read<K extends keyof Shape>(key: K, fallback: Shape[K]): Promise<Shape[K]> {
  const found = await browser.storage.local.get(key);
  return (found[key] as Shape[K] | undefined) ?? fallback;
}

export async function lockStorage(): Promise<boolean> {
  const area = browser.storage.local as unknown as { setAccessLevel?: (o: { accessLevel: string }) => Promise<void> };
  if (typeof area.setAccessLevel !== 'function') return false; // Older Firefox: there are no content scripts anyway.
  try { await area.setAccessLevel({ accessLevel: 'TRUSTED_CONTEXTS' }); return true; } catch { return false; }
}

export const getSettings = async () => normalizeSettings(await read('settings', DEFAULT_SETTINGS));
export async function setSettings(change: Partial<Settings>): Promise<Settings> {
  const next = normalizeSettings({ ...(await getSettings()), ...change });
  await browser.storage.local.set({ settings: next });
  return next;
}
export const getToken = () => read('token', '');
export const setToken = (token: string) => token ? browser.storage.local.set({ token }) : browser.storage.local.remove('token');
export const getOutbox = () => read('outbox', [] as Pending[]);
export const setOutbox = (outbox: Pending[]) => browser.storage.local.set({ outbox });
export const getProjects = () => read('projects', [] as Project[]);
export const setProjects = (projects: Project[]) => browser.storage.local.set({ projects });
