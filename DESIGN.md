# Design

Harness ships three HTML pages: the parking-lot page (`skills/parking-lot/assets/parking-lot.html`), published once per
session as an artifact, the hook-status page (`harness/skills/hook_status/page.html`), written by the hook-status
skill, and the page of changes (`skills/parking-lot/assets/commit-page.html`), served on this machine alone.

## Styling

- **Tailwind CSS v4, browser build.** Each page loads `@tailwindcss/browser` from `cdn.jsdelivr.net/npm/`, pinned to
  an exact version, since an artifact page may load scripts only from a short list of hosts and jsDelivr is one of
  them. The tag names the build's file (`dist/index.global.js`) and carries its `sha384` integrity hash and
  `crossorigin="anonymous"`, so a changed file is refused; a version bump recomputes the hash. Every style is a
  utility class in the markup; a page holds no stylesheet of its own.
- **Tokens live in `@theme`.** Colors are `--color-*` tokens and fonts `--font-*` tokens in a
  `<style type="text/tailwindcss">` block, so utilities such as `bg-surface`, `text-muted` and `font-mono` read them.
- **Light and dark from one token.** Each color token is a `light-dark(<light>, <dark>)` pair. The page sets
  `color-scheme: light dark` on `html`, and `html[data-theme=dark]` or `html[data-theme=light]` pins one, which is how
  the artifact viewer's own theme setting reaches the page.
- **Element defaults in `@layer base`.** Rules on bare elements (`body`, headings, `table`, `button`, `textarea`,
  `summary`) set what every instance shares; nothing in that layer names a class.
- **Script-built markup takes its classes from one map.** The parking-lot page builds its cards in script, and every
  element it creates takes its utilities from the map `C` at the top of that script, so one component's look is
  spelled once.

## Tokens

| Page | Colors | Fonts |
|---|---|---|
| parking lot | `bg`, `surface`, `ink`, `ink-2`, `muted`, `rule`, `accent`, `accent-ink`, `wait`, `done` | `sans` (Public Sans), `mono` (JetBrains Mono) |
| hook status | `bg`, `surface`, `fg`, `muted`, `line`, `accent`, and one per severity: `good`, `warning`, `serious`, `critical`, `info` | `body` (Source Sans 3), `mono` (JetBrains Mono) |
