# Devos extension privacy policy

Last updated: 13 December 2026

The Devos browser extension saves web pages into Devos, a program that runs on your own computer. This policy covers the extension.

## What the extension sends, and where

- When you save a page, the extension sends its address (URL), its title, and any note or highlighted text you add to Devos at `http://127.0.0.1` (or `localhost`) on your own computer.
- When you open the popup, it asks your local Devos whether the current page is already saved, and lists your projects.
- If you turn on **Show a tick on pages I've saved**, it asks your local Devos about the address of each page you visit, to show the tick. This is off by default and uses a permission you grant at that moment; turning it off removes the permission.

The extension sends nothing to the developer or to any other server. It has no analytics, no tracking, and no advertising.

## What it stores in your browser

- A token that lets it save to your Devos, created when you pair it. Devos keeps only a hash of it.
- Your settings (port, default project, and the options you turn on), and a cached list of your project names.
- Up to 50 saves waiting for Devos when it isn't running. You can see and discard them in the extension's settings.

Removing the extension deletes this data. Revoke the token in Devos under **Browser extension** or with `devos extension revoke`.

## What it does not do

It does not run scripts inside the pages you visit, read page content, or read pages you don't save (except addresses, with the optional tick, as above). It does not sell or share data.

## Contact

Questions: open an issue at <https://github.com/Abhinav-a-bit-2/Devos-vault/issues>.
