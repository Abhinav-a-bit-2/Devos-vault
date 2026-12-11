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
typography:
  caption:
    fontSize: 11px
    fontWeight: 500
  body-small:
    fontSize: 12px
    fontWeight: 400
  body:
    fontSize: 14px
    fontWeight: 400
  title-small:
    fontSize: 16px
    fontWeight: 650
  title:
    fontSize: 20px
    fontWeight: 650
  heading:
    fontSize: 27px
    fontWeight: 650
rounded:
  sm: 4px
  md: 6px
  lg: 8px
  xl: 10px
---

# Devos design system

Written 2026-12-11 from the look the app already has, so that pages can be checked against it (the design-qe skill reads the tokens above). It is the target for new and audited surfaces. Older parts of the app still use one-off grays and sizes below 11px; move them onto these tokens when you touch them.

## Rules

- **Text contrast.** Every text colour must reach 4.5:1 on its background (WCAG AA). `ink-muted` is the lightest text colour allowed on `surface` and `canvas`. Placeholder and disabled text are the only exceptions.
- **Type scale.** 11px is the smallest size, for captions, chips, and counts. Body copy in panels is 12px; reading text such as descriptions is 12px to 14px with line height 1.45 to 1.7. All-caps labels get 0.06em or more letter spacing.
- **Links and text buttons** use `primary-text`. Filled buttons use `primary` with white text.
- **Status colours carry one meaning each.** `success` means confirmed or done, `warning` means needs attention or not imported, `danger` means failed or destructive, `lineage` means a derived relationship. Do not reuse `primary-soft` chips for a status, because blue reads as a link.
- **Never colour alone.** Each status chip has a word, and icons that carry meaning have a label.
- **Touch targets.** Interactive elements are at least 32px tall on desktop and 44px on screens 600px wide or less.
- **Focus.** Keep the global 3px focus outline; never remove it.
- **Radii.** 4px chips, 6px controls and rows, 8px panels, 10px page cards.
