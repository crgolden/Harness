from collections.abc import Iterable

from harness.skills.parking_lot import parking_lot

MARKERS = (
    "<title>" + parking_lot.SESSION_SLOT + " Parking Lot</title>",
    '<span class="font-mono text-[0.85em]">' + parking_lot.SESSION_ID_SLOT + "</span>",
    "html[data-theme=dark]",
    "html[data-theme=light]",
    's === "withdrawn"',
    '<summary id="log-h">Done so far</summary>',
    'logSummary.textContent = "Done so far (" + rows.length + ")"',
    '<summary id="asks-read-h">Replies you have read</summary>',
    'db.collection("asks")',
)
OPEN_FOLD = '<details class="grid gap-3.5 [&[open]>summary]:mb-3.5" open'

MISSING_MARKER_PROBLEM = "the page template does not carry: {}"
OPEN_FOLD_PROBLEM = "a folded section of the page template starts open: " + OPEN_FOLD


def page_problems(page: str, markers: Iterable[str]) -> list[str]:
    problems = [MISSING_MARKER_PROBLEM.format(marker) for marker in markers if marker not in page]
    return problems + ([OPEN_FOLD_PROBLEM] if OPEN_FOLD in page else [])
