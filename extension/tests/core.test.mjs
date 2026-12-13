import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  addPending, browserName, cleanCode, guessKind, joinNames, MAX_OUTBOX, normalizeSettings, savable,
} from '../lib/core.ts';

const s = normalizeSettings({});

test('settings fall back to safe defaults', () => {
  assert.deepEqual(normalizeSettings({ port: 'x', host: 'evil.test', oneClick: 'yes' }),
    { port: 8765, host: '127.0.0.1', defaultProject: '', lastProject: '', oneClick: false, savedTick: false });
  assert.equal(normalizeSettings({ port: 9000, host: 'localhost' }).port, 9000);
});

test('only public web pages are savable', () => {
  assert.ok(savable('https://arxiv.org/abs/1706.03762', s).ok);
  for (const url of ['chrome://extensions', 'about:blank', 'file:///tmp/a.pdf', 'http://127.0.0.1:8765/',
                     'http://localhost:3000/', 'https://user:pw@example.com/', 'https://example.com:8443/', undefined]) {
    assert.equal(savable(url, s).ok, false, String(url));
  }
  assert.match(savable('http://127.0.0.1:8765/', s).reason, /Devos itself/);
});

test('kinds, names, and codes', () => {
  assert.equal(guessKind('https://www.arxiv.org/pdf/1706.03762'), 'paper');
  assert.equal(guessKind('https://github.com/a/b'), 'repository');
  assert.equal(guessKind('https://example.com/'), 'web_page');
  assert.equal(joinNames(['Thesis']), 'Thesis');
  assert.equal(joinNames(['Thesis', 'RAG', 'Notes']), 'Thesis, RAG and Notes');
  assert.equal(cleanCode(' 482 913x7'), '482913');
  assert.equal(browserName('Mozilla/5.0 Firefox/140.0'), 'Firefox');
});

test('the outbox keeps at most 50 saves and does not double a page', () => {
  const item = (n) => ({ url: `https://e.com/${n}`, title: '', project: 'p', projectName: 'P', at: String(n) });
  let list = [];
  for (let n = 0; n < MAX_OUTBOX; n++) list = addPending(list, item(n)).list;
  assert.equal(list.length, 50);
  assert.equal(addPending(list, item(99)).added, false);
  assert.equal(addPending(list, { ...item(3), at: 'later' }).list.length, 50);
  assert.equal(addPending([item(1)], { ...item(1), highlight: 'text' }).list.length, 2);
});
