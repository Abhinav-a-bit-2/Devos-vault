// Fails the build if the extension could ever run code inside web pages or ask for broad access.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';

for (const target of ['chrome-mv3', 'firefox-mv3']) {
  const path = new URL(`../.output/${target}/manifest.json`, import.meta.url);
  test(`${target} manifest stays narrow`, { skip: !existsSync(path) && 'build it first' }, () => {
    const manifest = JSON.parse(readFileSync(path, 'utf8'));
    assert.equal(manifest.content_scripts, undefined, 'no content scripts');
    assert.equal(manifest.externally_connectable, undefined, 'web pages cannot message the extension');
    assert.equal(manifest.web_accessible_resources, undefined);
    assert.deepEqual([...manifest.permissions].sort(), ['activeTab', 'contextMenus', 'storage']);
    assert.ok(!manifest.permissions.includes('scripting') && !manifest.permissions.includes('tabs'));
    assert.deepEqual(manifest.optional_permissions, ['tabs']);
    assert.deepEqual(manifest.host_permissions, ['http://127.0.0.1/*', 'http://localhost/*']);
    assert.equal(manifest.manifest_version, 3);
  });
}
