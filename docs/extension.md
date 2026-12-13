# Browser extension

The Devos extension for Chrome and Firefox saves the page you are reading into a project, with an optional note or highlight. It talks only to `devos serve` on your own computer (127.0.0.1). Nothing goes to a cloud service.

## Set up

1. Install the extension: from the Chrome Web Store or Firefox Add-ons once it is listed, or load the build from a GitHub release (see [Install a build by hand](#install-a-build-by-hand)).
2. Start Devos: `devos serve` (port 8765 by default).
3. In Devos, open **Browser extension** at the bottom of the sidebar (in **More** on a phone) and choose **Show pairing code**. Or run `devos extension pair` in a terminal.
4. The extension's settings page opens when you click the toolbar button for the first time. Type the six-digit code and choose **Pair**. Firefox asks once for permission to reach 127.0.0.1.

A code works once and lives ten minutes. Five wrong guesses in a row cancel every live code.

## Save

| What | How | Saves |
|---|---|---|
| Save with note | Click the toolbar button, pick a project, add a note if you like, and choose **Save** | URL, title, and your note |
| Quick save | Press <kbd>Alt</kbd>+<kbd>Shift</kbd>+<kbd>S</kbd> (change it in your browser's extension shortcuts) | URL and title, to the default project, or the last one you used |
| Save highlight | Select text, right-click, **Save highlight to Devos**, pick the project | The selected text, with the page's URL and title |

With **One click saves** turned on in the settings, the toolbar button saves straight to the default project, with no popup. A ✓ on the button confirms each quick save; a number means saves are waiting for Devos (below); ! means the page could not be saved, and the button's tooltip says why.

What a save becomes in the vault:

- **arXiv, GitHub, Hugging Face, and PyPI project pages** go through the normal import job, so the item has the same provenance as if you had added the URL in the app. If the item is already in your vault, it is just added to the project.
- **Any other page** becomes a new **Web page** item with its title and URL.
- **A note or highlight** becomes a **Note** item linked to the page (`mentions`). Its text is a manual claim with an actor and a time, so it is evidence like anything else. The note joins the project too.
- **Papers go to the reading queue** by default (a checkbox in the popup; web pages can be queued too).

The popup tells you when the page is already saved and in which projects ("Already saved in Thesis and RAG prototype").

## When Devos is not running

The popup says so, with the command to start it. Saves wait in the extension (up to 50) and are sent the next time the popup opens, the browser starts, or you choose **Send now** in the settings. Waiting saves are listed there and can be discarded.

## Saved tick (opt-in)

By default the extension only learns a page's address when you click its button or use its shortcut or menu (the `activeTab` permission). So the "already saved" check happens in the popup.

**Show a tick on pages I've saved** in the settings puts a ✓ on the toolbar button on every page that is already in Devos. Turning it on asks for the browser's `tabs` permission at that moment (Chrome shows it as "Read your browsing history"): the extension then sees the address of each page you visit and asks your local Devos whether it is saved. Addresses go only to Devos on this computer. Turning it off removes the permission again.

## What the extension can and cannot do

The extension holds one long random token. Devos stores only its SHA-256 hash, with a name and its created and last-used times. The token works only on these routes:

| Route | Does |
|---|---|
| `POST /api/capture/pair` | Exchange a pairing code for a token (no token needed) |
| `GET /api/capture/status` | Check the token and the Devos version |
| `GET /api/capture/projects` | List active projects (ID, name, colour) |
| `POST /api/capture/check` | Is this URL saved, and in which projects? |
| `POST /api/capture/save` | Save a URL, with an optional note or highlight |

It cannot read item content, search, export, delete anything, or reach any other route: those keep the web app's same-origin rule and refuse requests from an extension origin.

Revoke a paired browser in Devos (**Browser extension**, **Revoke**) or with `devos extension tokens` and `devos extension revoke ID`. Unpair in the extension's settings forgets the token on that side.

### Security notes

- **No content scripts.** Nothing from the extension runs inside web pages. Highlights use the right-click menu's selected text, which the browser hands to the extension directly. A test fails the build if `content_scripts`, `scripting`, `externally_connectable`, or `web_accessible_resources` appear in the manifest.
- **Storage is locked to the extension.** On every start the background script calls `storage.local.setAccessLevel({ accessLevel: "TRUSTED_CONTEXTS" })`, so even a content script added later could not read the token. Where a browser lacks `setAccessLevel`, the extension carries on, relying on having no content scripts.
- **Requests come from the background script**, never from a page. Only the extension's own pages can message it.
- **CORS.** On `/api/capture/*` only, Devos accepts `chrome-extension://` and `moz-extension://` origins (Firefox gives each install a random ID). Any other origin, such as a website calling `127.0.0.1`, is refused before the route runs. To pin the exact extension origins Devos accepts, set `DEVOS_EXTENSION_ORIGINS` (comma-separated) before `devos serve`, for example `DEVOS_EXTENSION_ORIGINS=chrome-extension://<published id>`. The token remains the real check.
- **Chrome's Local Network Access prompt.** Chrome is rolling out a permission prompt for sites that call `127.0.0.1`. The Chrome team has said extensions with the right host permissions are not affected; an early bug that blocked service-worker requests was fixed for Chrome 144 ([chromium-extensions thread](https://groups.google.com/a/chromium.org/g/chromium-extensions/c/pUDh8RiTjJk)). The extension lists `http://127.0.0.1/*` and `http://localhost/*` as host permissions, so no prompt is expected. If you manage Chrome by policy, `LocalNetworkAccessRestrictionsTemporaryOptOut` is the escape hatch.
- **Firefox host permissions** are optional in Manifest V3, so pairing asks for 127.0.0.1 access when you choose **Pair**.

## Install a build by hand

Each extension release on GitHub has `devos-extension-<version>-chrome.zip` and `devos-extension-<version>-firefox.zip`.

- **Chrome:** unzip, open `chrome://extensions`, turn on **Developer mode**, choose **Load unpacked**, and pick the folder.
- **Firefox:** open `about:debugging#/runtime/this-firefox`, choose **Load Temporary Add-on**, and pick the zip (it stays until Firefox restarts; signed builds come from Firefox Add-ons).

## Build and test

```
cd extension
npm ci
npm run build            # .output/chrome-mv3
npm run build:firefox    # .output/firefox-mv3
npm test                 # unit tests and the manifest guard
node tests/e2e.mjs       # loads the Chrome build in Chromium against a real devos serve
npm run dev              # a browser with the extension and hot reload
```

`tests/e2e.mjs` needs Python with Devos installed (`pip install -e '.[web]'`) and Playwright. It pairs through the settings page, saves a page with a note, checks the "already saved" line, stops Devos to check that a save waits and is sent later, and checks that a revoked token sends the popup back to pairing. `--shots DIR` saves screenshots.

The stack is TypeScript, [WXT](https://wxt.dev) (one codebase, a service worker for Chrome and an event page for Firefox), and Preact for the popup and settings (about 70 KB in all). The server side is `src/devos/capture.py`, the capture routes in `web.py`, and schema 9 (`extension_tokens`, `pairing_codes`, and the `web_page` item type).
