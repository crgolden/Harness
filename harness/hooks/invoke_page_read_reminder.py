import functools
import json
import os
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple, Protocol

from harness.hooks import declaration_fields, hook_timings, parking_lot_fields
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, session_home, sha256_digest, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

PREFIX = messages.Message("invoke_page_read_reminder.PREFIX", "Declaration notice, owing no page read: {notices}.")
NOTICE_STATE_FOLDER = "page-read-notice"
TIMING_HOOK = "page-read"
NOTHING_OWED = "nothing owed"
PAGE_URL_SPAN = "page_url"
MARKER_SPAN = "marker"
TOOL_FIELD = "tool"
MARKER_KEY = "marker"
STORES_KEY = "stores"
CLAIM_SUFFIX = ".claim"
NAME_SEPARATOR = "."
DIGEST_WIDTH = 32
NOTICE_SEPARATOR = "; "
STALE_ITEM = messages.Message("invoke_page_read_reminder.STALE_ITEM", "{item} on {question}")
ITEM_SEPARATOR = ", "
PENDING_NOTICE = messages.Message(
    "invoke_page_read_reminder.PENDING_NOTICE",
    "open items still pending on a question the operator answered: {items}. Clear each with declaration_cli.py "
    "pending <id>, or all of them with session_record_cli.py answers where this session keeps a record, and declare "
    "the work its answer directs",
)

type View = dict[str, Any]
type Fields = Iterable[tuple[str, object]]


class NoticeFiles(Protocol):
    def read_text(self, path: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def make_dirs(self, path: str) -> None: ...

    def create_new(self, path: str) -> None: ...


class Notices(NamedTuple):
    files: NoticeFiles
    root: str
    marker: Callable[[handle.Session], str | None]
    page_url: Callable[[str], str | None]
    view: Callable[[str], View | None]
    answered: Callable[[handle.Session], Iterable[str]]
    timings: Callable[[str, hook_timings.Clock, Fields], object]


def process_notices(adapters: Adapters) -> Notices:
    from harness.hooks import declaration, session_obligations, stop_check
    from harness.shared import claude_temp, session_home

    def view(session: str) -> View | None:
        return declaration.read_view(session_home.declaration_path(session, adapters=adapters), adapters)

    def answered(transcript: handle.Session) -> list[str]:
        return [
            str(answer.get(parking_lot_fields.ROW_ID))
            for answer in declaration.page_answers(transcript, adapters=adapters)
        ]

    return Notices(
        files=adapters.files,
        root=os.path.join(claude_temp.account_root_of(adapters), NOTICE_STATE_FOLDER),
        marker=functools.partial(stop_check.last_operator_marker, adapters=adapters),
        page_url=functools.partial(session_obligations.question_place, adapters=adapters),
        view=view,
        answered=answered,
        timings=lambda hook, clock, fields: hook_timings.write(
            hook,
            clock,
            fields,
            root=claude_temp.account_root_of(adapters),
            files=adapters.files,
            record=adapters.record,
        ),
    )


def notice_state_path(session: str, notices: Notices) -> str:
    return os.path.join(notices.root, session + session_home.JSON_SUFFIX)


def claim_path(session: str, marker: str | None, notices: Notices) -> str:
    digest = sha256_digest.hex_of(str(marker).encode(text_lines.UTF8))[:DIGEST_WIDTH]
    return os.path.join(notices.root, session + NAME_SEPARATOR + digest + CLAIM_SUFFIX)


def stores_told(session: str, marker: str | None, notices: Notices) -> set[str]:
    try:
        given = json.loads(notices.files.read_text(notice_state_path(session, notices)))
    except OSError, ValueError:
        return set()
    if not isinstance(given, dict) or given.get(MARKER_KEY) != marker:
        return set()
    return {str(store) for store in given.get(STORES_KEY) or []}


def claim_notice(session: str, marker: str | None, notices: Notices) -> bool:
    path = claim_path(session, marker, notices)
    try:
        notices.files.make_dirs(os.path.dirname(path))
        notices.files.create_new(path)
    except FileExistsError:
        return False
    except OSError:
        return True
    return True


def record_told(session: str, marker: str | None, stores: set[str], notices: Notices) -> None:
    path = notice_state_path(session, notices)
    notices.files.make_dirs(os.path.dirname(path))
    notices.files.write_text(path, json.dumps({MARKER_KEY: marker, STORES_KEY: sorted(stores)}))


def after_tool(
    payload: dict[str, Any], transcript: handle.Session, *, notices: Notices | Adapters
) -> messages.Text | None:
    place = built(notices, process_notices)
    clock = hook_timings.Clock()
    try:
        return notice_after_tool(payload, transcript, clock, place)
    finally:
        place.timings(TIMING_HOOK, clock, [(TOOL_FIELD, payload.get(protocol.TOOL_NAME))])


def notice_after_tool(
    payload: dict[str, Any], transcript: handle.Session, clock: hook_timings.Clock, notices: Notices
) -> messages.Text | None:
    session = payload.get(protocol.SESSION_ID)
    marker = None
    if isinstance(session, str):
        with clock.span(MARKER_SPAN):
            marker = notices.marker(transcript)
        if stores_told(session, marker, notices) or not claim_notice(session, marker, notices):
            return None
    owed = owed_reads(payload, transcript, notices, clock)
    if not isinstance(session, str):
        return format_notice(owed)
    if not owed:
        record_told(session, marker, {NOTHING_OWED}, notices)
        return None
    told = stores_told(session, marker, notices)
    fresh = {store: reason for store, reason in owed.items() if store not in told}
    if not fresh:
        return None
    record_told(session, marker, told | set(fresh), notices)
    return format_notice(fresh)


def format_notice(owed: dict[str, messages.Text]) -> messages.Text | None:
    if not owed:
        return None
    return messages.text(PREFIX, notices=messages.joined(NOTICE_SEPARATOR, owed.values()))


def reminder(
    payload: dict[str, Any], transcript: handle.Session, *, notices: Notices | Adapters
) -> messages.Text | None:
    return format_notice(owed_reads(payload, transcript, built(notices, process_notices)))


def owed_reads(
    payload: dict[str, Any],
    transcript: handle.Session,
    notices: Notices,
    clock: hook_timings.Clock | None = None,
) -> dict[str, messages.Text]:
    clock = clock if clock is not None else hook_timings.Clock()
    session = payload.get(protocol.SESSION_ID)
    if not transcript or not isinstance(session, str):
        return {}
    with clock.span(PAGE_URL_SPAN):
        page_url = notices.page_url(session)
    if not page_url:
        return {}
    with clock.span(declaration_fields.PENDING):
        pending = answered_pending(session, transcript, notices)
    return {declaration_fields.PENDING: pending} if pending else {}


def answered_pending(session: str, transcript: handle.Session, notices: Notices) -> messages.Text | None:
    data = notices.view(session)
    if data is None:
        return None
    items = [item for listed in (data.get(declaration_fields.REPOS) or {}).values() for item in listed]
    items += list(data.get(declaration_fields.STANDING) or [])
    waiting = [item for item in items if not item.get(declaration_fields.DONE) and item.get(declaration_fields.PENDING)]
    if not waiting:
        return None
    answered = set(notices.answered(transcript))
    stale = [
        messages.text(STALE_ITEM, item=item.get(declaration_fields.ID), question=item[declaration_fields.PENDING])
        for item in waiting
        if item[declaration_fields.PENDING] in answered
    ]
    if not stale:
        return None
    return messages.text(PENDING_NOTICE, items=messages.joined(ITEM_SEPARATOR, stale))
