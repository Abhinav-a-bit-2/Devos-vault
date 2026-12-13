// End-to-end: the unpacked Chrome build against a real `devos serve` on a throwaway vault.
//   npm run build && node tests/e2e.mjs [--shots DIR]
// Needs Python with devos installed (pip install -e '.[web]' from the repo root) and Playwright.
// Pages to save are served by Playwright's router, so no network is needed.
import { spawn } from 'node:child_process';
import { mkdtempSync, mkdirSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import { createRequire } from 'node:module';
import assert from 'node:assert/strict';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');
const here = new URL('.', import.meta.url).pathname;
const extension = resolve(here, '../.output/chrome-mv3');
const shotsAt = process.argv.indexOf('--shots');
const shots = shotsAt > 0 ? resolve(process.argv[shotsAt + 1]) : null;
if (shots) mkdirSync(shots, { recursive: true });
const PORT = 8799;
const API = `http://127.0.0.1:${PORT}`;
const HEADERS = { 'X-Devos-Request': '1', 'Content-Type': 'application/json' };
const work = mkdtempSync(join(tmpdir(), 'devos-e2e-'));
const vault = join(work, 'vault.sqlite3');

function serve() {
  const child = spawn('python3', ['-m', 'devos', '--vault', vault, 'serve', '--port', String(PORT)], {
    stdio: ['ignore', 'ignore', 'pipe'], env: { ...process.env, PYTHONPATH: resolve(here, '../../src') },
  });
  child.stderr.on('data', () => {});
  return child;
}

async function waitFor(fn, label, ms = 15000) {
  const end = Date.now() + ms;
  for (;;) {
    try { const v = await fn(); if (v) return v; } catch { /* retry */ }
    if (Date.now() > end) throw new Error(`Timed out: ${label}`);
    await new Promise(r => setTimeout(r, 200));
  }
}

const api = async (path, body) => {
  const r = await fetch(API + path, body ? { method: 'POST', headers: HEADERS, body: JSON.stringify(body) } : undefined);
  return r.json();
};

if (await fetch(`${API}/api/overview`).then(() => true, () => false)) {
  console.error(`Port ${PORT} is already in use; stop whatever is running there first.`);
  process.exit(1);
}
let server = serve();
await waitFor(async () => (await fetch(`${API}/api/overview`)).ok, 'devos serve');
const thesis = await api('/api/projects', { name: 'Thesis: retrieval for code search', color: 'blue' });
await api('/api/projects', { name: 'RAG prototype', color: 'green' });

const context = await chromium.launchPersistentContext(join(work, 'profile'), {
  channel: 'chromium', headless: true, viewport: { width: 1100, height: 900 }, deviceScaleFactor: shots ? 2 : 1,
  args: [`--disable-extensions-except=${extension}`, `--load-extension=${extension}`],
});
let failed = false;
try {
  const worker = context.serviceWorkers()[0] ?? await context.waitForEvent('serviceworker');
  const id = new URL(worker.url()).host;
  const base = `chrome-extension://${id}`;

  // Pages to save, served locally under public-looking addresses.
  await context.route('https://blog.example.org/**', route => route.fulfill({ contentType: 'text/html',
    body: '<title>Chunking strategies for retrieval-augmented generation</title><p>Chunk size matters.</p>' }));

  // A fake active tab for the popup, which is opened in its own tab here rather than from the toolbar.
  const asTab = (url, title) => `
    const fake = { id: 4242, url: ${JSON.stringify(url)}, title: ${JSON.stringify(title)}, active: true };
    const query = chrome.tabs.query.bind(chrome.tabs);
    chrome.tabs.query = async (q) => (q && q.active ? [fake] : query(q));`;
  const popup = async (url, title, name) => {
    const page = await context.newPage();
    await page.setViewportSize({ width: 360, height: 600 });
    await page.addInitScript(asTab(url, title));
    await page.goto(`${base}/popup.html`);
    await page.waitForSelector('.top');
    await page.waitForFunction(() => !document.querySelector('.loading'));
    await page.waitForTimeout(300);
    if (shots && name) await page.locator('.popup').screenshot({ path: join(shots, `${name}.png`) });
    return page;
  };

  // 1. Not paired yet.
  let page = await popup('https://blog.example.org/chunking', 'Chunking strategies for retrieval-augmented generation', 'popup-unpaired');
  assert.match(await page.textContent('body'), /Connect this browser to Devos/);
  await page.close();

  // 2. Pair through the options page with a code from the web app's endpoint.
  const options = await context.newPage();
  await options.goto(`${base}/options.html`);
  await options.waitForSelector('#code');
  if (shots) await options.screenshot({ path: join(shots, 'options-unpaired.png'), fullPage: true });
  await options.fill('#code', '000000');
  await options.fill('#port', String(PORT));
  await options.click('button[type=submit]');
  await options.waitForSelector('#pair-error');
  assert.match(await options.textContent('#pair-error'), /wrong or has expired/);
  if (shots) await options.locator('.card').first().screenshot({ path: join(shots, 'options-pair-error.png') });
  const { code } = await api('/api/extension/pairing-code', {});
  await options.fill('#code', code);
  await options.click('button[type=submit]');
  await options.waitForSelector('.status.ok');
  const tokens = await api('/api/extension/tokens');
  assert.equal(tokens.length, 1);
  assert.match(tokens[0].name, /Chrome/);

  // 3. Save a web page with a note from the popup: a real request from the extension origin.
  page = await popup('https://blog.example.org/chunking', 'Chunking strategies for retrieval-augmented generation', 'popup-ready');
  await page.fill('#note', 'Compare 512 vs 1024 token chunks on our eval set.');
  if (shots) await page.locator('.popup').screenshot({ path: join(shots, 'popup-with-note.png') });
  await page.click('button.save');
  await page.waitForSelector('.result');
  assert.match(await page.textContent('.result h2'), /Saved to Thesis/);
  if (shots) await page.locator('.popup').screenshot({ path: join(shots, 'popup-saved.png') });
  await page.close();
  const found = await api('/api/entities?type=web_page');
  assert.equal(found.total, 1);
  const members = await api(`/api/projects/${thesis.id}/items?scope=project&panel=research`);
  assert.equal(members.total, 2, 'the page and its note are in the project');

  // 4. The popup knows the page is already saved.
  page = await popup('https://blog.example.org/chunking', 'Chunking strategies for retrieval-augmented generation', 'popup-already-saved');
  assert.match(await page.textContent('.saved'), /Already saved in Thesis/);
  await page.close();

  // 5. Options, paired, with a default project.
  await options.reload();
  await options.waitForSelector('#default');
  await options.selectOption('#default', thesis.id);
  await options.waitForTimeout(200);
  if (shots) await options.screenshot({ path: join(shots, 'options-paired.png'), fullPage: true });

  // 6. Devos stops: the save waits in the extension and is sent when Devos is back.
  server.kill();
  await waitFor(async () => { try { await fetch(`${API}/api/overview`); return false; } catch { return true; } }, 'server stop');
  page = await popup('https://blog.example.org/later', 'Evaluating retrievers without labels', 'popup-offline');
  assert.match(await page.textContent('.notice'), /isn’t running/);
  await page.click('button.save');
  await page.waitForSelector('.result');
  assert.match(await page.textContent('.result h2'), /Saved for later/);
  if (shots) await page.locator('.popup').screenshot({ path: join(shots, 'popup-saved-for-later.png') });
  await page.close();
  await options.reload();
  await options.waitForSelector('.waiting');
  if (shots) await options.locator('.card').nth(3).screenshot({ path: join(shots, 'options-waiting.png') });
  server = serve();
  await waitFor(async () => (await fetch(`${API}/api/overview`)).ok, 'devos serve again');
  await options.click('text=Send now');
  await waitFor(async () => (await api('/api/entities?type=web_page')).total === 2, 'outbox sent');

  // 7. A page the extension cannot save.
  page = await popup('chrome://extensions/', 'Extensions', 'popup-not-savable');
  assert.match(await page.textContent('.notice'), /can’t be saved/);
  await page.close();

  // 8. Revoked in Devos: the popup asks to pair again.
  await api(`/api/extension/tokens/${tokens[0].id}/revoke`, {});
  page = await popup('https://blog.example.org/chunking', 'Chunking strategies', null);
  assert.match(await page.textContent('body'), /Connect this browser to Devos/);
  await page.close();
  console.log('e2e: all checks passed');
} catch (error) {
  failed = true;
  console.error(error);
} finally {
  await context.close();
  server.kill();
  rmSync(work, { recursive: true, force: true });
}
process.exit(failed ? 1 : 0);
