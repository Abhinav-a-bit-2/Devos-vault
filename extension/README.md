# Devos browser extension

Saves the page you are reading into a Devos project, sent only to `devos serve` on this computer. Chrome and Firefox, Manifest V3, built with [WXT](https://wxt.dev) and Preact.

- How it works, pairing, permissions, and security: [docs/extension.md](../docs/extension.md)
- Publishing to the stores: [STORE.md](STORE.md)
- Privacy policy: [PRIVACY.md](PRIVACY.md)

```
npm ci
npm run dev            # Chrome with hot reload (npm run dev:firefox for Firefox)
npm run build          # and build:firefox
npm test               # unit tests and the manifest guard
node tests/e2e.mjs     # the Chrome build against a real devos serve
```
