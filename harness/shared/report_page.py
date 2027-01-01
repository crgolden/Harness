import html
import re

TITLE = "<title>{title}</title>\n"
RE_STYLE = re.compile(r"\{\{(?P<name>[a-z-]+)\}\}")
STYLE_NAME = "name"
STYLE_SLOT = "{{{{{name}}}}}"

BADGE = "inline-block px-2 py-px rounded-full text-xs font-bold border border-current whitespace-nowrap"
BOX = "bg-surface border border-rule rounded-md"
STYLES = {
    "page": "w-full max-w-[1100px] mx-auto px-4 pt-7 pb-14 grid gap-7",
    "header": "grid gap-1.5 min-w-0",
    "label": "text-[0.72rem] uppercase tracking-[0.08em] text-muted font-semibold",
    "lede": "text-ink-2 m-0 max-w-[65ch]",
    "meta": "m-0 flex flex-wrap gap-x-3.5 gap-y-1 text-[0.82rem] text-muted",
    "muted": "m-0 text-[0.82rem] text-muted wrap-anywhere",
    "mono": "font-mono text-[0.85em] wrap-anywhere",
    "stack": "grid gap-3 min-w-0",
    "card": BOX + " border-l-4 px-[18px] py-4 grid gap-3 content-start min-w-0",
    "panel": BOX + " px-[18px] py-4 grid gap-3 min-w-0",
    "card-head": "flex flex-wrap gap-2 items-start justify-between",
    "text": "m-0 wrap-anywhere max-w-[68ch]",
    "evidence": "m-0 text-[0.82rem] text-ink-2 wrap-anywhere font-mono",
    "badge": BADGE,
    "badges": "flex flex-wrap gap-2 items-center",
    "bullets": "list-disc m-0 pl-5 grid gap-1 text-[0.88rem] text-ink-2 wrap-anywhere",
    "rows": "list-none m-0 p-0 grid " + BOX,
    "row": "grid gap-1.5 px-3.5 py-2.5 border-b border-rule last:border-b-0 min-w-0",
    "empty": "text-ink-2 m-0 bg-surface border border-dashed border-rule rounded-md px-[18px] py-4",
    "notice": "m-0 " + BOX + " border-l-4 border-l-wait px-[18px] py-3",
    "table": "overflow-x-auto " + BOX,
    "tiles": "grid gap-3 grid-cols-[repeat(auto-fit,minmax(150px,1fr))]",
    "tile": BOX + " px-4 py-3 grid gap-1 content-start min-w-0",
    "tile-value": "text-[1.6rem] font-semibold leading-tight tabular-nums wrap-anywhere",
    "fold": "grid gap-3.5 min-w-0 [&[open]>summary]:mb-3.5",
    "fold-small": "text-[0.88rem] font-normal text-ink-2",
    "figure": "m-0 " + BOX + " px-[18px] py-4 overflow-x-auto min-w-0",
    "track": "flex h-3.5 overflow-hidden rounded-[3px] bg-heat-0",
    "legend": "flex flex-wrap gap-x-4 gap-y-1.5 text-[0.82rem] text-ink-2",
    "swatch": "inline-block size-2.5 rounded-[2px] mr-1.5",
}


def styled(markup: str) -> str:
    return RE_STYLE.sub(lambda found: STYLES[found.group(STYLE_NAME)], markup)


def opening(title: str, head: str) -> str:
    return TITLE.format(title=html.escape(title)) + head
