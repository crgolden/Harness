import functools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import triage_root
from harness.shared import claude_code_protocol, messages, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import folding, queries, store

NO_BLOCKS = 0

MARKER = "TRIAGE STOP HOOK:"
MAX_BLOCKS = 3
STOP_KIND = "triage stop"
OUTPUT = "output"
BLOCKS = "blocks"
NEEDLES = ((claude_code_protocol.STRUCTURED_OUTPUT.encode(), MARKER.encode()),)
NO_RESULT = messages.Message(
    "triage_stop_check.NO_RESULT",
    "you have not given your structured result. Call StructuredOutput with report, draft_repo, cause "
    "and issue_id as your final step.",
)
MARKER_GAP = " "
UNJUDGED = messages.Message(
    "triage_stop_check.UNJUDGED", "triage stop hook could not judge the stop ({error}); allowing it\n"
)


class StopFiles(ports.RealPaths, ports.FileChecks, Protocol): ...


@dataclass(frozen=True)
class Stops:
    files: StopFiles
    environ: Mapping[str, str]
    fold: Callable[..., Any]
    catalog: Callable[[], Mapping[str, object]]


STOP_LINES = store.Query(
    either=(
        queries.tools(claude_code_protocol.STRUCTURED_OUTPUT),
        queries.USERS,
        store.Query(types=frozenset({claude_code_protocol.ATTACHMENT})),
    )
)


def process_stops(adapters: Adapters) -> Stops:
    def fold(path: str, kind: str, needles: Any, initial: Callable[[], Any], step: Callable[..., Any]) -> Any:
        folded = folding.fold(path, kind, STOP_LINES, needles, initial, step, transcripts=adapters)
        return initial() if folded is None else folded

    return Stops(
        files=adapters.files,
        environ=adapters.environ,
        fold=fold,
        catalog=functools.partial(messages.process_catalog, adapters),
    )


def message_blocks(record: dict[str, Any]) -> list[Any]:
    message = record.get(claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    return content if isinstance(content, list) else []


def record_output(record: dict[str, Any]) -> dict[str, Any] | None:
    found = None
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.ASSISTANT:
        return found
    for block in message_blocks(record):
        if (
            isinstance(block, dict)
            and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
            and block.get(claude_code_protocol.TOOL_NAME_FIELD) == claude_code_protocol.STRUCTURED_OUTPUT
        ):
            given = block.get(claude_code_protocol.TOOL_INPUT_FIELD)
            found = given if isinstance(given, dict) else {}
    return found


def record_blocks(record: dict[str, Any]) -> int:
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.USER:
        return NO_BLOCKS
    message = record.get(claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    texts = (
        [content]
        if isinstance(content, str)
        else [block.get(claude_code_protocol.TEXT) for block in message_blocks(record) if isinstance(block, dict)]
    )
    return len([text for text in texts if isinstance(text, str) and MARKER in text])


def fresh() -> dict[str, Any]:
    return {OUTPUT: None, BLOCKS: NO_BLOCKS}


def stop_step(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    output = record_output(record)
    return {
        OUTPUT: state[OUTPUT] if output is None else output,
        BLOCKS: state[BLOCKS] + record_blocks(record),
    }


def problem(output: dict[str, Any] | None) -> messages.Text | None:
    return messages.text(NO_RESULT) if output is None else None


def decide(payload: dict[str, Any], *, stops: Stops | Adapters) -> messages.Text | None:
    place = built(stops, process_stops)
    path = triage_root.confined(
        payload.get(claude_code_protocol.TRANSCRIPT_PATH) or None, triage_root.root_in(place.environ), place.files
    )
    if path is None or not place.files.is_file(path):
        return None
    state = place.fold(path, STOP_KIND, NEEDLES, fresh, stop_step)
    if state[BLOCKS] >= MAX_BLOCKS:
        return None
    reason = problem(state[OUTPUT])
    return messages.concatenated(messages.Text(MARKER + MARKER_GAP), reason) if reason else None


def respond(raw: bytes, stops: Stops | Adapters) -> tuple[str | None, str | None]:
    try:
        place = built(stops, process_stops)
        payload = json.loads(raw.decode(text_lines.UTF8, errors=text_lines.REPLACE) or json.dumps({}))
        reason = decide(payload, stops=place)
        catalog = place.catalog()
    except Exception as error:
        return None, messages.render(messages.text(UNJUDGED, error=error), {})
    if not reason:
        return None, None
    verdict = {
        claude_code_protocol.DECISION: claude_code_protocol.DECISION_BLOCK,
        claude_code_protocol.DECISION_REASON: messages.render(reason, catalog),
    }
    return json.dumps(verdict), None
