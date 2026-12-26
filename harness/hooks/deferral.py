import functools
import json
import os
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from harness import ports
from harness.hooks import declaration_fields as fields
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    deferred_pattern,
    json_fields,
    messages,
    plain_words,
    stop_tokens,
)
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

WAITING_STATE = "waiting"

BACKTICK = "`"
DEFERRAL_PHRASES = ("until then", "meanwhile", "in the meantime")
WAITS_BEHIND = ("wait behind", "waits behind")
STILL_OPEN = "still open:"
ONCE = "once"
ONCE_SUBJECTS = ("its", "the", "their", "that")
POSSESSIVE = "'s"
OWNER_SUFFIX = r"[\w-]+" + re.escape(POSSESSIVE)
ONCE_OBJECTS = ("gate", "run", "landing", "probe")
ONCE_VERBS = ("finishes", "lands", "ends", "is done")
HOW_DEFERS = messages.Message("deferral.HOW_DEFERS", "defers")
HOW_ASKS = messages.Message("deferral.HOW_ASKS", "ends on a question")
QUESTION_TAIL = 100
LINK_KEYS = (fields.AFTER, fields.UNTIL)
LINK_COMMANDS = (fields.ADD, fields.LINK)
QUOTE_WORDS = 4
SHOWN_ITEMS = 5
ITEM_JOIN = ", "
REASON = messages.Message(
    "deferral.REASON",
    "Blocked: the text you wrote since your last tool call {how} ({phrase!r}) while {count} declared item(s) wait "
    "on nothing that can be shown: {items}. That text has already reached the operator, so this corrects rather "
    "than prevents. Do that item's next step now, or establish its blocker for real: park the question and mark "
    "the item pending, or message the peer it waits on and link the wait (declaration_cli.py link). A wait you can "
    "resolve yourself, a message or a sync, is work, not a wait.",
)


def either(*alternatives: str) -> str:
    return "(?:" + "|".join(alternatives) + ")"


def escaped(words: Iterable[str]) -> list[str]:
    return [re.escape(word) for word in words]


RE_QUOTED = deferred_pattern.deferred(
    lambda: re.compile(
        either(
            re.escape(plain_words.FENCE) + ".*?" + re.escape(plain_words.FENCE),
            BACKTICK + "[^" + BACKTICK + r"\n]*" + BACKTICK,
            plain_words.DOUBLE_QUOTE + "[^" + plain_words.DOUBLE_QUOTE + r"\n]*" + plain_words.DOUBLE_QUOTE,
            plain_words.CURLY_OPEN + "[^" + plain_words.CURLY_CLOSE + r"\n]*" + plain_words.CURLY_CLOSE,
        ),
        re.DOTALL,
    )
)
RE_ONCE = (
    r"\b"
    + ONCE
    + " "
    + either(*escaped(ONCE_SUBJECTS), OWNER_SUFFIX)
    + " "
    + either(*escaped(ONCE_OBJECTS))
    + " "
    + either(*escaped(ONCE_VERBS))
    + r"\b"
)
RE_DEFERRAL = deferred_pattern.deferred(
    lambda: re.compile(
        either(
            *(r"\b" + phrase + r"\b" for phrase in escaped(DEFERRAL_PHRASES + WAITS_BEHIND)),
            r"\b" + re.escape(STILL_OPEN),
            RE_ONCE,
        ),
        re.IGNORECASE,
    )
)


class BlockChecks(Protocol):
    def question_answered(self, question: str) -> bool: ...

    def peer_wait_measured(self, item: str) -> bool: ...

    def messaged_since(self, peer: str, item_id: str | None) -> bool: ...

    def own_gate_active(self) -> bool: ...


def deferral_phrase(text: str | None) -> tuple[messages.Message, str] | None:
    if not text:
        return None
    plain = RE_QUOTED.sub(" ", text)
    found = RE_DEFERRAL.search(plain)
    if found:
        return HOW_DEFERS, found.group()
    lines = [line.strip() for line in plain.splitlines() if line.strip()]
    last = next(reversed(lines), None)
    if last is not None and last.endswith(stop_tokens.QUESTION_MARK):
        return HOW_ASKS, last[-QUESTION_TAIL:]
    return None


def holder(slot_path: str, files: ports.TextFiles) -> str | None:
    try:
        record = json.loads(files.read_text(slot_path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return None
    owner = record.get(claude_temp.GATE_SLOT_OWNER) if isinstance(record, dict) else None
    return str(owner).lower() if owner else None


class Blocks:
    def __init__(
        self, transcript: handle.Session, session_id: str, declaration_path: str, *, adapters: Adapters
    ) -> None:
        self.transcript, self.session_id, self.declaration_path = transcript, session_id, declaration_path
        self.adapters = adapters

    def question_answered(self, question: str) -> bool:
        from harness.hooks import declaration

        return question in {
            str(answer.get(fields.ID)) for answer in declaration.page_answers(self.transcript, adapters=self.adapters)
        }

    def peer_wait_measured(self, item: str) -> bool:
        from harness.hooks import stop_check

        found = stop_check.declared_peer_waits(self.transcript, peer_waits=self.adapters)
        if found is None:
            return False
        waits, _ = found
        return any(text == item and state == WAITING_STATE for _, text, state, _, _ in waits)

    def messaged_since(self, peer: str, item_id: str | None) -> bool:
        from harness.hooks import declaration, stop_check

        since = link_time(declaration.events(self.declaration_path, self.adapters), item_id)
        head = next(
            (
                entry
                for entry in stop_check.reachable_peers(self.transcript, reachable=self.adapters)
                if json_fields.same_text(entry, claude_code_protocol.REGISTRY_SESSION_ID, peer)
            ),
            {claude_code_protocol.REGISTRY_SESSION_ID: peer},
        )
        return stop_check.messaged(stop_check.sent_messages(self.transcript, since, adapters=self.adapters), head)

    def own_gate_active(self) -> bool:
        from harness.hooks import stop_check

        folder = stop_check.slot_folder(None, adapters=self.adapters)
        slot = os.path.join(folder, claude_temp.GATE_SLOT_RECORD)
        owner = holder(slot, self.adapters.files)
        held = owner is not None and self.session_id.lower() in owner
        return stop_check.still_queued(folder, self.session_id, handovers=self.adapters) or held


def link_time(events: Iterable[dict[str, Any]], item_id: str | None) -> float | None:
    if item_id is None:
        return None
    stamps = [
        datetime.fromisoformat(str(event[fields.EVENT_AT])).timestamp()
        for event in events
        if event.get(fields.ID) == item_id
        and event.get(fields.EVENT_COMMAND) in LINK_COMMANDS
        and event.get(fields.EVENT_AT)
    ]
    return max(stamps) if stamps else None


def quoted_item(link: str, items: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    if len(link.split()) < QUOTE_WORDS:
        return None
    return next(
        (item for item in items if (text := json_fields.text(item, fields.ITEM)) is not None and link.strip() in text),
        None,
    )


def is_blocked(item: dict[str, Any], every: list[dict[str, Any]], blocks: BlockChecks) -> bool:
    pending = item.get(fields.PENDING)
    if isinstance(pending, str) and pending:
        return not blocks.question_answered(pending)
    wait = item.get(fields.WAITS_ON)
    if isinstance(wait, dict) and wait.get(fields.PEER):
        text = json_fields.text(item, fields.ITEM)
        return (
            text is not None
            and blocks.peer_wait_measured(text)
            and blocks.messaged_since(str(wait[fields.PEER]), json_fields.text(item, fields.ID))
        )
    for key in LINK_KEYS:
        link = item.get(key)
        if isinstance(link, str) and link:
            quoted = quoted_item(link, every)
            return bool(quoted and quoted.get(fields.DONE)) or blocks.own_gate_active()
    return False


def unblocked(view: dict[str, Any] | None, blocks: BlockChecks) -> list[str]:
    if not view:
        return []
    repos = view.get(fields.REPOS) or {}
    every = [item for items in repos.values() for item in items] + list(view.get(fields.STANDING) or [])
    return [
        str(item.get(fields.ID)) for item in every if not item.get(fields.DONE) and not is_blocked(item, every, blocks)
    ]


def deferral_problem(text: str | None, view: dict[str, Any] | None, blocks: BlockChecks) -> messages.Text | None:
    found = deferral_phrase(text)
    if found is None:
        return None
    open_ids = unblocked(view, blocks)
    if not open_ids:
        return None
    how, phrase = found
    items = ITEM_JOIN.join(open_ids[:SHOWN_ITEMS])
    return messages.text(REASON, how=messages.text(how), phrase=phrase, count=len(open_ids), items=items)


@dataclass(frozen=True)
class Session:
    declaration_path: Callable[[str], str]
    view: Callable[[str], dict[str, Any] | None]
    blocks: Callable[[handle.Session, str, str], BlockChecks]


def process_session(adapters: Adapters) -> Session:
    from harness.hooks import declaration
    from harness.shared import session_home

    return Session(
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        view=functools.partial(declaration.read_view, store=adapters),
        blocks=functools.partial(Blocks, adapters=adapters),
    )


def session_problem(
    text: str | None, transcript: handle.Session, session_id: str | None, session: Session | Adapters
) -> messages.Text | None:
    if not transcript or not session_id or deferral_phrase(text) is None:
        return None
    session = built(session, process_session)
    path = session.declaration_path(session_id)
    return deferral_problem(text, session.view(path), session.blocks(transcript, session_id, path))
