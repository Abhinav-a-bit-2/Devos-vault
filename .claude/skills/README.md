# Vendored Claude Code skills

Project skills for UI/UX work on the Devos web app (`web/`, React 19 + Vite, plain CSS).
Claude Code loads every folder here that holds a `SKILL.md`. These are third-party copies,
reviewed before vendoring; edit them here only with a note below.

| Skill | Source | License | Use it for |
|---|---|---|---|
| `ui-ux-pro-max` | [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) `.claude/skills/ui-ux-pro-max` @ `95b29e8` (v2.15.0) | MIT | Offline, searchable design data (styles, palettes, type pairings, 141 UX rules, React guidance) via `python3 scripts/search.py` |
| `design-audit` | [bencium/bencium-marketplace](https://github.com/bencium/bencium-marketplace) `design-audit` @ `00261c1` | MIT | Phased visual audit of existing screens, no functional changes |
| `ui-typography` | same repo, `typography` @ `00261c1` | MIT | Typographic correctness (quotes, dashes, hierarchy) in generated UI |
| `bencium-controlled-ux-designer` | same repo @ `00261c1` | MIT | Building UI with an ask-first rule for visual decisions; accessibility, motion and responsive references |
| `design-qe` | same repo @ `00261c1` | MIT (vendored axe-core MPL-2.0, pixelmatch ISC) | Measured design QA in a browser: tokens, breakpoints, screenshot baselines, axe checks |

## Local changes
- `ui-ux-pro-max`: dropped `scripts/tests/` (upstream test suite and fixtures, not needed to run the skill).
- `design-audit`, `ui-typography`: moved the reference files into `references/` so the paths in `SKILL.md` resolve.
- Added each upstream `LICENSE` to its skill folder.

## What runs code
- `ui-ux-pro-max/scripts/*.py`: stdlib Python only, reads the bundled CSVs, makes no network calls.
  `--persist` / `--preview` write files under `--output-dir`; the generated `preview.html` links Google Fonts.
- `design-qe/scripts/dqe.mjs`: Node 20+, no install. `serve` starts an HTTP server on 127.0.0.1:8787 with
  `Access-Control-Allow-Origin: *` that writes results into its run folder while it runs; stop it when done.
  The in-page script can fall back to loading axe-core from cdn.jsdelivr.net.
- The other skills are Markdown only.

## Not vendored
From ui-ux-pro-max: `ui-styling` (Tailwind/shadcn, 5.8 MB of fonts), `design-system` (mostly slide tokens,
network fetch script), `design`, `brand`, `banner-design`, `slides` (marketing assets).
From bencium: `bencium-impact-designer` (overlaps the controlled designer), `bencium-innovative-ux-designer`
(brand exploration), `relationship-design`, `emotion-statusline` (installs hooks and a status line),
and the non-design skills.
