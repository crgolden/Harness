import html
from collections.abc import Callable, Iterable, Mapping, Sequence
from types import MappingProxyType
from typing import Any, NamedTuple

from harness.shared import (
    claude_temp,
    deferred_pattern,
    gate_status,
    json_fields,
    plain_words,
    run_output,
    text_lines,
)

TEMPLATE_PARTS = ("parking-lot", "assets", "commit-page.html")
PAGE_TITLE_SLOT = "{{MACHINE}}"
READ_AT_SLOT = "{{READ_AT}}"
LINE_SLOT = "{{LINE}}"
CARDS_SLOT = "{{CARDS}}"

NOTHING = 0
FIRST_PLACE = 1
ONE = 1

UNPUSHED = ("rev-list", "--count", "HEAD", "--not", "--remotes=origin")
BEHIND = ("rev-list", "--count", "HEAD..origin/HEAD")
UNREADABLE_COUNT = "git {arguments} failed: {error}"
UNREADABLE_FILES = "git status failed"

COMMIT_THIS = "Commit and push this"
PUSH_THIS = "Push this: {count} not on origin yet"
NOT_YET = "Nothing to do yet: {reason}"
UNREAD = "this checkout could not be read ({problem})"
RUNNING = "its gate is running, {finished} steps done"
RUNNING_STEP = "its gate is running, {finished} steps done, now on {step}"
QUEUED = "it is number {place} in line for its gate"
EDITING = "it is still being edited"
BEHIND_ORIGIN = "origin has {count} newer, which has to be merged in first"
NO_MESSAGE = "its commit message is not written yet"
NOT_IN_LINE = "{reason}, and it is not in line for one"
FAILED = "its gate failed"
NEVER_RAN = "it has not been through its gate"
CHANGED = "files changed since its gate passed, so it needs another"
EXPIRED = "its gate passed over a day ago, so it needs another"
STOPPED = "its gate was stopped before it finished, so it needs another"
DRIFTED = "files changed while its gate ran, so it needs another"
NO_RESULT = "its gate has no result for these files, so it needs another"
STATE_REASONS = {
    gate_status.RED: FAILED,
    gate_status.NEVER_GATED: NEVER_RAN,
    gate_status.GREEN_STALE: CHANGED,
    gate_status.GREEN_STALE_AUDIT: EXPIRED,
    gate_status.STOPPED: STOPPED,
    gate_status.VERDICT_DRIFTED: DRIFTED,
}

FILE_WORDS = ("{count} uncommitted file", "{count} uncommitted files")
COMMIT_WORDS = ("{count} commit", "{count} commits")
LINE_ROW = '<li class="wrap-anywhere">{text}</li>'
LINE_FREE = "No gate is running"
LINE_RUNNING = "{repo}: its gate is running"
LINE_HELD = "A gate is running for {owner}"
OWNER_REPO = "repo"
OWNER_GATE = "gate"
RE_SLOT_OWNER = deferred_pattern.deferred(OWNER_GATE + r" (?P<repo>\S+) ")
LINE_WAITING = "{repo}: number {place} in line"
EMPTY_PAGE = (
    '<p class="m-0 rounded-md border border-l-4 border-rule border-l-done bg-surface px-4 py-3">'
    "Nothing to commit or push on this machine.</p>"
)
READY_TONE = "border-l-done"
WAITING_TONE = "border-l-wait"
READY_TEXT = "text-done"
WAITING_TEXT = "text-wait"
CARD = (
    '<article class="grid gap-2 rounded-md border border-l-4 border-rule bg-surface px-4 py-3 {tone}">'
    '<p class="m-0 font-semibold {text}">{instruction}</p>'
    '<h2 class="m-0 text-lg font-semibold">{repo}</h2>'
    '<p class="m-0 text-sm text-muted wrap-anywhere">{path} &middot; {counts}</p>{message}</article>'
)
MESSAGE = '<pre class="m-0 rounded bg-bg px-3 py-2 font-sans text-sm whitespace-pre-wrap wrap-anywhere">{message}</pre>'
COPY = (
    '<div><button type="button" class="cursor-pointer rounded border border-rule bg-bg px-3 py-1 text-sm" data-copy>'
    "Copy message</button></div>"
)
COUNT_JOIN = ", "

type Record = dict[str, Any]


class Instruction(NamedTuple):
    ready: bool
    text: str


class Change(NamedTuple):
    repo: str
    path: str
    files: int = NOTHING
    unpushed: int = NOTHING
    behind: int = NOTHING
    covered: int = NOTHING
    status: Mapping[str, Any] = MappingProxyType({})
    message: str | None = None
    editing: bool = False
    place: int | None = None
    problem: str | None = None


class Reads(NamedTuple):
    repos: Callable[[], list[str]]
    checkouts: Callable[[str], list[str]]
    changed: Callable[[str], list[str] | None]
    git: Callable[..., Any]
    status: Callable[[str, str], Mapping[str, Any]]
    covered: Callable[[str, Sequence[str]], int]
    message: Callable[[str], str | None]
    editing: Callable[[str], bool]
    slot: Callable[[], Record | None]
    queue: Callable[[], list[Record]]
    queued_checkout: Callable[[str, str], str | None]


def counted(count: int, words: tuple[str, str]) -> str:
    single, several = words
    return (single if count == ONE else several).format(count=count)


def running_reason(status: Mapping[str, Any]) -> str:
    progress = json_fields.mapping(dict(status), gate_status.PROGRESS)
    finished = progress.get(gate_status.FINISHED) or NOTHING
    step = json_fields.text(progress, gate_status.CURRENT)
    return RUNNING.format(finished=finished) if step is None else RUNNING_STEP.format(finished=finished, step=step)


def gate_reason(change: Change) -> str | None:
    state = change.status.get(gate_status.STATUS_STATE)
    if state == gate_status.VERDICT_RUNNING:
        return running_reason(change.status)
    if change.place is not None:
        return QUEUED.format(place=change.place)
    if not change.covered or state in gate_status.GREEN_STATES:
        return None
    return NOT_IN_LINE.format(reason=STATE_REASONS.get(str(state), NO_RESULT))


def waiting_reason(change: Change) -> str | None:
    if change.problem is not None:
        return UNREAD.format(problem=change.problem)
    if change.status.get(gate_status.STATUS_STATE) != gate_status.VERDICT_RUNNING and change.editing:
        return EDITING
    reason = gate_reason(change)
    if reason is not None:
        return reason
    if change.behind:
        return BEHIND_ORIGIN.format(count=counted(change.behind, COMMIT_WORDS))
    return NO_MESSAGE if change.files and change.message is None else None


def instruction(change: Change) -> Instruction:
    reason = waiting_reason(change)
    if reason is not None:
        return Instruction(False, NOT_YET.format(reason=reason))
    if change.files:
        return Instruction(True, COMMIT_THIS)
    return Instruction(True, PUSH_THIS.format(count=counted(change.unpushed, COMMIT_WORDS)))


def count_of(checkout: str, arguments: Sequence[str], reads: Reads) -> int:
    ran = reads.git(checkout, *arguments)
    printed = run_output.succeeded_stripped(ran)
    if printed is None:
        raise RuntimeError(UNREADABLE_COUNT.format(arguments=plain_words.SPACE.join(arguments), error=ran.stderr))
    return int(printed)


def places(reads: Reads) -> dict[str, int]:
    found: dict[str, int] = {}
    for place, entry in enumerate(reads.queue(), FIRST_PLACE):
        repo = json_fields.text(entry, claude_temp.GATE_QUEUE_REPO)
        session = json_fields.text(entry, claude_temp.GATE_QUEUE_SESSION)
        if repo is None or session is None:
            continue
        checkout = reads.queued_checkout(repo, session)
        if checkout is not None:
            found.setdefault(checkout, place)
    return found


def read_change(repo: str, checkout: str, reads: Reads) -> Change | None:
    try:
        files = reads.changed(checkout)
        if files is None:
            return Change(repo, checkout, problem=UNREADABLE_FILES)
        unpushed = count_of(checkout, UNPUSHED, reads)
        if not files and not unpushed:
            return None
        return Change(
            repo,
            checkout,
            files=len(files),
            unpushed=unpushed,
            behind=count_of(checkout, BEHIND, reads),
            covered=reads.covered(checkout, files),
            status=reads.status(repo, checkout),
            message=reads.message(checkout) if files else None,
            editing=reads.editing(checkout),
        )
    except (OSError, ValueError, RuntimeError) as error:
        return Change(repo, checkout, problem=str(error))


def changes(reads: Reads) -> list[Change]:
    found = [
        change
        for repo in reads.repos()
        for checkout in reads.checkouts(repo)
        if (change := read_change(repo, checkout, reads)) is not None
    ]
    placed = places(reads)
    return [change._replace(place=placed.get(change.path)) for change in found]


def ordered(found: Iterable[Change]) -> list[Change]:
    return sorted(found, key=lambda change: (not instruction(change).ready, change.repo.lower(), change.path.lower()))


def holder_text(holder: Record) -> str:
    owner = json_fields.text(holder, claude_temp.GATE_SLOT_OWNER)
    named = None if owner is None else RE_SLOT_OWNER.match(owner)
    return LINE_HELD.format(owner=owner) if named is None else LINE_RUNNING.format(repo=named[OWNER_REPO])


def line_texts(reads: Reads) -> list[str]:
    holder = reads.slot()
    first = LINE_FREE if holder is None else holder_text(holder)
    waiting = [
        LINE_WAITING.format(repo=json_fields.text(entry, claude_temp.GATE_QUEUE_REPO), place=place)
        for place, entry in enumerate(reads.queue(), FIRST_PLACE)
    ]
    return [first, *waiting]


def message_markup(change: Change, ready: bool) -> list[str]:
    if change.message is None:
        return []
    shown = MESSAGE.format(message=html.escape(change.message))
    return [shown, COPY] if ready else [shown]


def card(change: Change) -> str:
    told = instruction(change)
    counts = [
        counted(count, words) for count, words in ((change.files, FILE_WORDS), (change.unpushed, COMMIT_WORDS)) if count
    ]
    return CARD.format(
        tone=READY_TONE if told.ready else WAITING_TONE,
        text=READY_TEXT if told.ready else WAITING_TEXT,
        instruction=html.escape(told.text),
        repo=html.escape(change.repo),
        path=html.escape(change.path),
        counts=COUNT_JOIN.join(counts),
        message=text_lines.LINE_END.join(message_markup(change, told.ready)),
    )


def rendered(template: str, machine: str, read_at: str, reads: Reads) -> str:
    cards = [card(change) for change in ordered(changes(reads))]
    line = [LINE_ROW.format(text=html.escape(text)) for text in line_texts(reads)]
    return (
        template.replace(PAGE_TITLE_SLOT, html.escape(machine))
        .replace(READ_AT_SLOT, html.escape(read_at))
        .replace(LINE_SLOT, text_lines.LINE_END.join(line))
        .replace(CARDS_SLOT, text_lines.LINE_END.join(cards) or EMPTY_PAGE)
    )
