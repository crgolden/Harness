from harness.shared import claude_code_protocol as protocol
from harness.transcripts.store import Query

OPERATOR = Query(origin_kinds=frozenset({protocol.HUMAN}))
REJECTIONS = Query(types=frozenset({protocol.USER}), is_error=True)
RIDERS = Query(types=frozenset({protocol.USER}), has_text=True)
ASSISTANT = Query(types=frozenset({protocol.ASSISTANT}))
SUMMARIES = Query(is_compact_summary=True)
GOAL_STATUS = Query(attachment_types=frozenset({protocol.GOAL_STATUS}))
QUEUE = Query(types=frozenset({protocol.QUEUE_OPERATION}))
OPERATOR_INPUT = Query(either=(OPERATOR, REJECTIONS, RIDERS))
USERS = Query(types=frozenset({protocol.USER}))
QUEUED = Query(attachment_types=frozenset({protocol.QUEUED_COMMAND}))
PROMPTS = Query(types=frozenset({protocol.USER}), has_tool_use_result=False)
INPUT = Query(either=(PROMPTS, RIDERS, QUEUED, QUEUE))
FAILED_RESULTS = Query(is_error=True)
REQUESTS = Query(types=frozenset({protocol.API_REQUEST}))
COMPACTIONS = Query(subtypes=frozenset({protocol.COMPACT_BOUNDARY}))
TURN_STARTS = Query(
    either=(
        Query(types=frozenset({protocol.USER}), has_tool_use_result=False),
        Query(types=frozenset({protocol.ATTACHMENT})),
    )
)
ARTIFACT_CALLS = Query(
    tool_names=frozenset({protocol.ARTIFACT, protocol.ARTIFACT_DATA}),
    tool_prefixes=frozenset({protocol.ARTIFACTS_SERVER}),
)


def tools(*names: str) -> Query:
    return Query(tool_names=frozenset(names))
