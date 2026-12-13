import { defineConfig } from 'wxt';
import preact from '@preact/preset-vite';

// One codebase for Chrome (service worker) and Firefox (event page). No content scripts and no
// `scripting` permission: nothing from this extension runs inside web pages (tests/manifest.test.mjs
// fails the build if either appears).
export default defineConfig({
  manifestVersion: 3,
  vite: () => ({ plugins: [preact()] }),
  manifest: ({ browser }) => ({
    name: 'Devos',
    description: 'Save the page you are reading into a Devos project. Talks only to devos serve on this computer.',
    permissions: ['activeTab', 'contextMenus', 'storage'],
    // Asked for only when you turn on "Show a tick on pages you have saved" in the options.
    optional_permissions: ['tabs'],
    host_permissions: ['http://127.0.0.1/*', 'http://localhost/*'],
    action: { default_title: 'Save to Devos' },
    commands: {
      'quick-save': {
        suggested_key: { default: 'Alt+Shift+S' },
        description: 'Save this page to your default project',
      },
    },
    ...(browser === 'firefox' ? {
      browser_specific_settings: {
        gecko: {
          id: 'devos-vault@extension',
          strict_min_version: '140.0',
          data_collection_permissions: { required: ['none'] },
        },
      },
    } : {}),
  }),
});
