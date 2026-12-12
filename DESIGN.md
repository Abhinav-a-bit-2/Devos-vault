---
colors:
  ink: "#23304a"
  ink-secondary: "#4a5a75"
  ink-muted: "#5f6d84"
  primary: "#506bd8"
  primary-text: "#4560c0"
  primary-soft: "#eef2ff"
  border: "#e5e9f0"
  canvas: "#f7f8fb"
  surface: "#ffffff"
  success: "#2f7a55"
  success-soft: "#e9f6ef"
  warning: "#8a6420"
  warning-soft: "#fbf4e6"
  danger: "#9b4b52"
  danger-soft: "#fff3f3"
  lineage: "#6c5a99"
  lineage-soft: "#f3f0fa"
  project-blue: "#4560c0"
  project-blue-soft: "#edf1fc"
  project-green: "#2f7a55"
  project-green-soft: "#e9f6ef"
  project-amber: "#8a6420"
  project-amber-soft: "#fbf4e6"
  project-purple: "#6c4fa0"
  project-purple-soft: "#f3effb"
  project-rose: "#a8475a"
  project-rose-soft: "#fbeef1"
  project-teal: "#276f73"
  project-teal-soft: "#e7f4f4"
  project-slate: "#4f5d74"
  project-slate-soft: "#eef1f5"
typography:
  caption:
    fontSize: 11px
    fontWeight: 500
  mono-small:
    fontSize: 12px
    fontWeight: 400
  body-small:
    fontSize: 13px
    fontWeight: 400
  label:
    fontSize: 13px
    fontWeight: 600
  body:
    fontSize: 14px
    fontWeight: 400
  body-strong:
    fontSize: 14px
    fontWeight: 600
  title-small:
    fontSize: 16px
    fontWeight: 650
  title:
    fontSize: 20px
    fontWeight: 650
  heading:
    fontSize: 27px
    fontWeight: 650
spacing:
  xs: 4px
  sm: 8px
  md: 12px
  lg: 16px
  xl: 24px
  2xl: 32px
rounded:
  sm: 4px
  md: 6px
  lg: 8px
  xl: 10px
---

# Devos design system

Written 2026-12-11 from the look the app already has and revised 2026-12-12 for a larger type scale and motion, so that pages can be checked against it (the design-qe skill reads the tokens above). It is the target for new and audited surfaces. Older parts of the app still use one-off grays and sizes below 11px; move them onto these tokens when you touch them.

## Rules

- **Text contrast.** Every text colour must reach 4.5:1 on its background (WCAG AA). `ink-muted` is the lightest text colour allowed on `surface` and `canvas`. Placeholder and disabled text are the only exceptions.
- **Type scale.** 11px is the smallest size, for chips, counts, and all-caps labels only. Row text, labels, buttons, and metadata are 13px; titles in rows and reading text such as descriptions are 14px with line height 1.5 to 1.7. 12px is for monospace values (hashes, revisions). All-caps labels get 0.06em or more letter spacing. Headings use -0.02em tracking. Weights are 400, 500, 600, and 650 (headings).
- **Font.** Inter Variable is bundled (Latin and Latin Extended, SIL Open Font License); other scripts fall back to the system font.
- **Tokens in CSS.** Every token above exists as a CSS variable in `web/src/style.css` (`--ink`, `--text-sm`, `--space-3`, `--radius-md`, and so on). New rules use the variables, never raw values.
- **Page status.** Each page opens with its heading, one sentence, and a status line of pills that say what needs you (warning) or that all is clear (success). No shared tagline.
- **Two-pane pages.** On desktop the detail pane stays in view (sticky) and opens the first item when that has no side effect; on screens 850px wide or less an empty detail pane is hidden.
- **Phone navigation.** A bottom tab bar: Library, Inbox, Queue, Decisions, and More (a sheet with the other sections). Counts stay visible on the tabs.
- **Motion.** Buttons scale to 0.97 on press (160ms, `--ease-out`). Dialogs fade and scale from 0.97 (200ms); the drawer slides from the right and the phone sheet rises from the bottom (300ms, `--ease-drawer`). Nothing else exceeds 300ms. Keyboard actions and typing never animate. Hover effects only apply on devices with a fine pointer. Under reduced motion, movement and scaling are dropped and short fades stay.
- **Feedback.** Actions that change state (mark done, dismiss, merge, retire, import) confirm with a toast (Sonner, bottom right; above the tab bar on phones). Reversible actions offer Undo in the toast.
- **Links and text buttons** use `primary-text`. Filled buttons use `primary` with white text.
- **Status colours carry one meaning each.** `success` means confirmed or done, `warning` means needs attention or not imported, `danger` means failed or destructive, `lineage` means a derived relationship. Do not reuse `primary-soft` chips for a status, because blue reads as a link.
- **Never colour alone.** Each status chip has a word, and icons that carry meaning have a label.
- **Project colours.** A project's colour (the `project-*` pairs) marks only that project: its initial mark, the picker, and the colour choice. The colour is never the only cue; the project's name is always beside it. Status colours keep their own meanings inside a project.
- **Visibility switch.** Pages that a project filters show a three-way switch, Project only, Related, and Whole vault, with one sentence under it that says what is shown. Items in the project are marked “In project” with a word, not a colour alone.
- **Touch targets.** Interactive elements are at least 32px tall on desktop and 44px on screens 600px wide or less.
- **Focus.** Keep the global 3px focus outline; never remove it.
- **Radii.** 4px chips, 6px controls and rows, 8px panels, 10px page cards.
