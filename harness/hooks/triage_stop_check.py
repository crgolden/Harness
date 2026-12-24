import functools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import triage_root
from harness.shared import claude_code_protocol, messages, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

MARKER = "TRIAGE STOP HOOK:"
MAX_BLOCKS = 3
NO_RESULT = messages.Message(
    "triage_stop_check.NO_RESULT",
    "you have not given your structured result. Call StructuredOutput with report, draft_repo, cause "
    "and issue_id as your final step.",
)
UNJUDGED = messages.Message(
    "triage_stop_check.UNJUDGED", "triage stop hook could not judge the stop ({error}); allowing it\n"
)


class StopFiles(ports.RealPaths, ports.FileChecks, Protocol): ...


@dataclass(frozen=True)
class Stops:
    files: StopFiles
    environ: Mapping[str, str]
    outputs: Callable[[handle.Session], list[session.ToolCall] | session.Unavailable]
    blocks: Callable[[handle.Session], int | session.Unavailable]
    catalog: Callable[[], Mapping[str, object]]


OUTPUT_TOOLS = (claude_code_protocol.STRUCTURED_OUTPUT,)
NEWEST_OUTPUT = session.NewestCalls(1)
NO_BLOCKS = 0
NO_OUTPUTS: list[session.ToolCall] = []


def process_stops(adapters: Adapters) -> Stops:
    return Stops(
        files=adapters.files,
        environ=adapters.environ,
        outputs=lambda transcript: session.tool_calls(transcript, OUTPUT_TOOLS, NEWEST_OUTPUT, transcripts=adapters),
        blocks=lambda transcript: session.marked_feedback_count(transcript, MARKER, MAX_BLOCKS, transcripts=adapters),
        catalog=functools.partial(messages.process_catalog, adapters),
    )


def problem(given: bool) -> messages.Text | None:
    return None if given else messages.text(NO_RESULT)


def decide(payload: dict[str, Any], *, stops: Stops | Adapters) -> messages.Text | None:
    place = built(stops, process_stops)
    transcript = session.confined(handle.of(payload), triage_root.roots_in(place.environ), files=place.files)
    if not transcript:
        return None
    with session.one_read():
        blocks = place.blocks(transcript)
        if blocks is session.Unavailable.MISSING or session.otherwise(blocks, NO_BLOCKS) >= MAX_BLOCKS:
            return None
        reason = problem(bool(session.otherwise(place.outputs(transcript), NO_OUTPUTS)))
    return messages.concatenated(messages.Text(MARKER + plain_words.SPACE), reason) if reason else None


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
