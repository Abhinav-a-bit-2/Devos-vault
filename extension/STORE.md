# Publishing the extension

Store submission is the owner's step. Everything below is prepared; nothing has been submitted.

## 1. Build the packages

Push a tag that matches `extension/package.json`'s version:

```
git tag ext-v0.6.0 && git push origin ext-v0.6.0
```

The **extension release** workflow builds both browsers, runs the checks, and attaches three files to a draft GitHub release:

- `devos-extension-0.6.0-chrome.zip`: upload to the Chrome Web Store
- `devos-extension-0.6.0-firefox.zip`: upload to Firefox Add-ons
- `devos-extension-0.6.0-sources.zip`: the source zip AMO asks for, because the build is bundled

To build locally instead: `cd extension && npm ci && npm run zip && npm run zip:firefox` (files land in `extension/.output/`).

## 2. Firefox Add-ons (first, because signing is faster)

1. Sign in at <https://addons.mozilla.org/developers/> with a free account.
2. **Submit a New Add-on**, **On this site**, upload the Firefox zip.
3. When asked for source code, upload the sources zip, with these build notes: "Node 24, `npm ci`, `npm run zip:firefox`. Output: `.output/devos-extension-<version>-firefox.zip`."
4. Paste the listing text below. Category: **Productivity**. Privacy policy: the text in [PRIVACY.md](PRIVACY.md), or a link to it on GitHub.
5. Data collection: the manifest declares `data_collection_permissions: { required: ["none"] }`. The add-on collects and transmits nothing to the developer.

## 3. Chrome Web Store

1. Register at <https://chrome.google.com/webstore/devconsole> (one-time registration fee).
2. **New item**, upload the Chrome zip.
3. **Store listing:** the text below, the 128px icon (`public/icon/128.png`), and at least one 1280×800 screenshot (from `node tests/e2e.mjs --shots DIR`, placed on a 1280×800 canvas).
4. **Privacy practices:**
   - Single purpose: "Save the current web page, with an optional note or highlight, into a project in the user's own Devos vault running on their computer."
   - Permission reasons:
     - `activeTab`: read the URL and title of the current tab when the user clicks the button, uses the shortcut, or uses the right-click menu.
     - `contextMenus`: the "Save highlight to Devos" item for selected text.
     - `storage`: keep the pairing token, settings, and saves waiting for Devos.
     - Host permissions `http://127.0.0.1/*`, `http://localhost/*`: send saves to the user's own Devos on their computer. No other host is contacted.
     - Optional `tabs`: only if the user turns on "Show a tick on pages I've saved", to check whether each page is already in their local vault.
   - Data usage: certify that no user data is sold, transferred to third parties, or used for anything except the single purpose. Web history is handled only with the optional `tabs` permission and stays on the user's computer.
   - Remote code: none.
5. Submit for review. Reviews usually take a few days; optional permissions keep the requested set small.
6. After publishing, the extension has a fixed ID. Add it to the docs as the value for `DEVOS_EXTENSION_ORIGINS` (`chrome-extension://<id>`) for people who want to pin it.

## Listing text

**Name:** Devos

**Summary (132 characters max):** Save the page you're reading, with a note or highlight, into a project in your local Devos vault.

**Description:**

Devos is a local-first research vault for developers and researchers: papers, code, models, datasets, notes, and decisions, each with the evidence for where it came from. This extension saves what you're reading straight into one of your Devos projects.

- One click or Alt+Shift+S saves the current page to a project.
- Add a note about why it matters, or select text and right-click to save a highlight.
- arXiv, GitHub, and Hugging Face pages are imported with their full record; other pages are saved with their title and address.
- Papers go to your reading queue.
- The popup tells you when a page is already saved, and where.
- If Devos isn't running, saves wait in the extension and are sent later.

Private by design: the extension talks only to Devos running on your own computer (127.0.0.1). It has no analytics and sends nothing anywhere else. No script runs inside the pages you visit.

Needs Devos 0.6 or later (`pip install devos-vault`, then `devos serve`).
