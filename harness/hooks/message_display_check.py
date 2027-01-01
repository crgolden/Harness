import functools
import json
from collections.abc import Callable, Mapping
from typing import Any

from harness.hooks import hook_timings, parking_lot_fields, question_mentions, recorded_questions
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

DISPLAYCONTENT = "displayContent"
DELTA = "delta"
TIMINGS_HOOK = "display"
MARK = messages.Message("message_display_check.MARK", " [{ids}: the session record does not hold it open]")
MARK_JOIN = ", "
ID_JOIN = "-"
MESSAGE_DISPLAY_LAUNCHER = r"""import os,runpy,sys
r=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),os.environ.get('HARNESS_ROOT') or '?')
sys.path.insert(0,r)
p=os.path.join(r,'harness','entries','message_display_hook.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:pass
"""

type Statuses = Mapping[str, str]
type TurnReader = Callable[[handle.Session], Statuses]


def live_statuses(transcript: handle.Session, *, adapters: Adapters) -> Statuses:
    return recorded_questions.statuses(recorded_questions.of_transcript(transcript, adapters=adapters) or [])


def process_turns(adapters: Adapters) -> TurnReader:
    return functools.partial(live_statuses, adapters=adapters)


def unshown(line: str, statuses: Statuses) -> list[str]:
    mentions = question_mentions
    if mentions.RE_PROSE_REPORT.search(line) or mentions.RE_WITHDRAWING.search(line):
        return []
    if mentions.RE_TABLE_ROW.match(line) and not mentions.RE_OPERATOR_WAIT_CUE.search(line):
        return []
    unquoted = mentions.RE_QUOTED_SPAN.sub("", mentions.RE_URL.sub("", line))
    named = []
    for short in sorted(set(mentions.RE_SHORT_ID_MENTION.findall(unquoted.lower()))):
        shown = next(
            (status for doc_id, status in statuses.items() if plain_words.before(doc_id, ID_JOIN) == short), None
        )
        if shown != parking_lot_fields.OPEN:
            named.append(short)
    return named


def marked(line: str, named: list[str]) -> messages.Text:
    if not named:
        return messages.Text(line)
    return messages.concatenated(messages.Text(line), messages.text(MARK, ids=MARK_JOIN.join(named)))


def displayed(delta: str, statuses: Statuses) -> messages.Text | None:
    lines = [(line, unshown(line, statuses)) for line in delta.split(text_lines.LINE_END)]
    if not any(named for _, named in lines):
        return None
    return messages.joined(text_lines.LINE_END, [marked(line, named) for line, named in lines])


def timing_fields(event: Mapping[str, Any]) -> list[tuple[str, object]]:
    return hook_timings.run_fields(protocol.MESSAGE_DISPLAY, event.get(protocol.SESSION_ID))


def respond(
    event: object, transcript: handle.Session, turn_records: TurnReader | Adapters, catalog: Mapping[str, object]
) -> str | None:
    delta = event.get(DELTA) if isinstance(event, dict) else None
    if not isinstance(delta, str) or not transcript or not question_mentions.RE_SHORT_ID_MENTION.search(delta.lower()):
        return None
    replaced = displayed(delta, built(turn_records, process_turns)(transcript))
    if replaced is None:
        return None
    return json.dumps(
        {
            protocol.HOOK_SPECIFIC_OUTPUT: {
                protocol.HOOK_EVENT_NAME_OUTPUT: protocol.MESSAGE_DISPLAY,
                DISPLAYCONTENT: messages.render(replaced, catalog),
            }
        }
    )
