import functools
import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any

from harness.hooks import question_mentions
from harness.hooks.parked_questions import is_human_record
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built

DISPLAYCONTENT = "displayContent"
DELTA = "delta"
MARK = messages.Message("message_display_check.MARK", " [{ids}: its status is not verified by a read this turn]")
MARK_JOIN = ", "
ID_JOIN = "-"
OPEN = "open"
FOLD_KIND = "message display turn"
NEEDLES = (('"' + protocol.TYPE + '"').encode(),)
MESSAGE_DISPLAY_LAUNCHER = r"""import os,runpy,sys
r=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),os.environ.get('HARNESS_ROOT') or '?')
sys.path.insert(0,r)
p=os.path.join(r,'harness','entries','message_display_hook.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:pass
"""

type Record = dict[str, Any]
type TurnReader = Callable[[str], list[Record]]


def live_turn_records(transcript_path: str, *, adapters: Adapters) -> list[Record]:
    from harness.hooks import transcript_fold

    return transcript_fold.records_after(
        transcript_path,
        FOLD_KIND,
        NEEDLES,
        is_human_record,
        NEEDLES,
        transcript_fold.reader_digest(live_turn_records, is_human_record),
        folds=adapters,
    )


def process_turns(adapters: Adapters) -> TurnReader:
    return functools.partial(live_turn_records, adapters=adapters)


def parse(raw: bytes) -> Record | None:
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def page_reads(records: Iterable[Record]) -> tuple[bool, dict[str, Any]]:
    reads = question_mentions.PageReads(None)
    for record in records:
        for part in question_mentions.content_parts(record):
            reads.take(part)
    return reads.covers_all, reads.statuses


def unshown(line: str, covers_all: bool, statuses: Mapping[str, Any]) -> list[str]:
    mentions = question_mentions
    if mentions.RE_PROSE_REPORT.search(line) or mentions.RE_WITHDRAWING.search(line):
        return []
    if mentions.RE_TABLE_ROW.match(line) and not mentions.RE_OPERATOR_WAIT_CUE.search(line):
        return []
    unquoted = mentions.RE_QUOTED_SPAN.sub("", mentions.RE_URL.sub("", line))
    named = []
    for short in sorted(set(mentions.RE_SHORT_ID_MENTION.findall(unquoted.lower()))):
        shown = next(
            (status for doc_id, status in statuses.items() if plain_words.before(doc_id, ID_JOIN).lower() == short),
            None,
        )
        if shown == OPEN or (shown is None and covers_all):
            continue
        named.append(short)
    return named


def marked(line: str, named: list[str]) -> messages.Text:
    if not named:
        return messages.Text(line)
    return messages.concatenated(messages.Text(line), messages.text(MARK, ids=MARK_JOIN.join(named)))


def displayed(delta: str, records: Iterable[Record]) -> messages.Text | None:
    covers_all, statuses = page_reads(records)
    lines = [(line, unshown(line, covers_all, statuses)) for line in delta.split(text_lines.LINE_END)]
    if not any(named for _, named in lines):
        return None
    return messages.joined(text_lines.LINE_END, [marked(line, named) for line, named in lines])


def respond(
    event: object, transcript: str | None, turn_records: TurnReader | Adapters, catalog: Mapping[str, object]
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
