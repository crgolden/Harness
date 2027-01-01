# Design

Harness writes report pages: hook status, session audit, docs audit and repos audit by their builders, and memory audit
and config audit by the agent that ran them. Each is one HTML file handed over as a session's report, and all of them
look alike.

## Styling

- **One head for every report.** `harness/shared/report-head.html` holds the fonts, the Tailwind build, the tokens and
  the element defaults. A builder opens its page with `report_page.opening(title, head)`; a page written by hand starts
  with the same file. No report has a stylesheet, token or font of its own.
- **One class list per part.** `STYLES` in `harness/shared/report_page.py` names each part a report is made of (`page`,
  `card`, `tile`, `table`, `badge`) and its utility classes. Markup names a part as `{{card}}` and `report_page.styled`
  fills it in; a name `STYLES` does not hold is an error.
- **Tailwind CSS v4, browser build.** The head loads `@tailwindcss/browser` from `cdn.jsdelivr.net/npm/`, pinned to
  an exact version. The tag names the build's file (`dist/index.global.js`) and carries its `sha384` integrity hash and
  `crossorigin="anonymous"`, so a changed file is refused; a version bump recomputes the hash.
- **Every style is a utility class.** A measured width is an arbitrary value (`w-[41.5%]`), never a `style` attribute.
  Tailwind emits a token only when a class uses it, so an SVG takes its color from a class (`fill-heat-3`) too.
- **Light and dark from one token.** Each color token is a `light-dark(<light>, <dark>)` pair, and `html` sets
  `color-scheme: light dark`.
- **Element defaults in `@layer base`.** Rules on bare elements (`body`, headings, `table`, `summary`, `code`) set what
  every instance shares; nothing in that layer names a class.

## Tokens

| Use | Colors |
|---|---|
| Page and text | `bg`, `surface`, `ink`, `ink-2`, `muted`, `rule`, `accent`, `accent-ink` |
| State | `done`, `wait`, `serious`, `critical`, `info`; a card's left edge is `wait` while someone must act and `done` once settled |
| Amount, in a heat map or word cloud | `heat-0` to `heat-6` |

Fonts are `sans` (Public Sans) and `mono` (JetBrains Mono).
