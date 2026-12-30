from collections.abc import Iterable

from harness.skills.parking_lot import parking_lot

MARKERS = (
    "<title>" + parking_lot.SESSION_SLOT + " Parking Lot</title>",
    '<span class="font-mono text-[0.85em]">' + parking_lot.SESSION_ID_SLOT + "</span>",
    "html[data-theme=dark]",
    "html[data-theme=light]",
    'db.collection("commits")',
    's === "withdrawn"',
    'c.gateState !== "GREEN-CURRENT"',
    "c.gateCoveredCount",
    "c.ready === false",
    "c.notReadyReason",
    'c.ready === true && c.gateState === "RUNNING"',
    '" (as of " + when(c.writtenAt) + ")"',
    '<summary id="log-h">Done so far</summary>',
    'logSummary.textContent = "Done so far (" + rows.length + ")"',
    '<summary id="asks-read-h">Replies you have read</summary>',
    'db.collection("asks")',
    "update({ committedAt: new Date().toISOString() })",
    'el("button", "", "Committed")',
    '<div id="committed">',
    "committedAtOf(d.data()) ? marked : rows",
    "[c.committedAt, c.landedAt].filter(function (ts) { return ts && after(ts, c.writtenAt); })",
)
OPEN_FOLD = '<details class="grid gap-3.5 [&[open]>summary]:mb-3.5" open'

MISSING_MARKER_PROBLEM = "the page template does not carry: {}"
OPEN_FOLD_PROBLEM = "a folded section of the page template starts open: " + OPEN_FOLD


def page_problems(page: str, markers: Iterable[str]) -> list[str]:
    problems = [MISSING_MARKER_PROBLEM.format(marker) for marker in markers if marker not in page]
    return problems + ([OPEN_FOLD_PROBLEM] if OPEN_FOLD in page else [])
