import { browser } from 'wxt/browser';
import type { CheckResult, Failure, Pending, Project, SaveRequest, SaveResult, Settings } from './core';

// The popup and options page never call Devos themselves: they ask the background script, which
// owns the token, the outbox, and every request to 127.0.0.1.

export type Request =
  | { type: 'state' }
  | { type: 'projects' }
  | { type: 'check'; url: string }
  | { type: 'save'; request: SaveRequest; projectName: string }
  | { type: 'pair'; code: string }
  | { type: 'unpair' }
  | { type: 'flush' }
  | { type: 'discard' }
  | { type: 'settings'; change: Partial<Settings> };

export interface State {
  settings: Settings; paired: boolean; outbox: Pending[]; projects: Project[];
  connection: 'connected' | 'offline' | 'unpaired' | 'unknown'; version: string | null;
}

export type Reply<T> = { ok: true; value: T } | { ok: false; failure: Failure; message: string };

export interface Replies {
  state: State; projects: Project[]; check: CheckResult; save: { saved: SaveResult } | { waiting: number };
  pair: State; unpair: State; flush: { sent: number; left: number }; discard: State; settings: State;
}

export async function ask<R extends Request>(request: R): Promise<Reply<Replies[R['type']]>> {
  try {
    return await browser.runtime.sendMessage(request) as Reply<Replies[R['type']]>;
  } catch (error) {
    return { ok: false, failure: 'invalid', message: error instanceof Error ? error.message : 'The extension did not answer.' };
  }
}
