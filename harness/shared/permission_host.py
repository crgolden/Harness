import json
from typing import Any

from harness.shared import claude_code_protocol, json_fields

SERVER = "host"
TOOL = "decide"
PROMPT_TOOL = claude_code_protocol.MCP_SEPARATOR.join(("mcp", SERVER, TOOL))
ID = "id"
METHOD = "method"
INITIALIZE = "initialize"
LIST_TOOLS = "tools/list"
CALL_TOOL = "tools/call"
PROTOCOL_VERSION = "protocolVersion"
PARAMS = "params"
RESULT = "result"
VERSION = "1"
VERSION_FIELD = "version"
CAPABILITIES = "capabilities"
TOOLS = "tools"
SERVER_INFO = "serverInfo"
INPUT_SCHEMA = "inputSchema"
ANY_INPUT = {claude_code_protocol.TYPE: "object", "additionalProperties": True}
JSON_RPC = {"jsonrpc": "2.0"}
UNOFFERED_TOOLS = (claude_code_protocol.ASK_USER_QUESTION, claude_code_protocol.EXIT_PLAN_MODE)
UNANSWERED_AFTER_SECONDS = 600
ARGUMENTS = "arguments"
DESCRIPTION = "Denies every permission request nobody answers elsewhere."
DENIED = (
    "Nobody is here to approve this call, so it is denied. Do it in a way the allow rules cover, or leave it out and "
    "say so. If the work cannot be finished without it, park a question for the operator."
)

type Doc = dict[str, Any]


def result_of(request: Doc) -> Doc:
    method = request[METHOD]
    if method == INITIALIZE:
        return {
            PROTOCOL_VERSION: request[PARAMS][PROTOCOL_VERSION],
            CAPABILITIES: {TOOLS: {}},
            SERVER_INFO: {claude_code_protocol.TOOL_NAME_FIELD: SERVER, VERSION_FIELD: VERSION},
        }
    if method == LIST_TOOLS:
        offered = {
            claude_code_protocol.TOOL_NAME_FIELD: TOOL,
            claude_code_protocol.DESCRIPTION: DESCRIPTION,
            INPUT_SCHEMA: ANY_INPUT,
        }
        return {TOOLS: [offered]}
    if method == CALL_TOOL:
        verdict = {
            claude_code_protocol.PERMISSION_BEHAVIOR: claude_code_protocol.DENY,
            claude_code_protocol.MESSAGE: DENIED,
        }
        block = {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: json.dumps(verdict)}
        return {claude_code_protocol.CONTENT: [block]}
    return {}


def operator_may_answer(line: bytes) -> bool:
    request = json.loads(line)
    asked = json_fields.mapping(json_fields.mapping(request, PARAMS), ARGUMENTS)
    named = json_fields.text(asked, claude_code_protocol.TOOL_NAME)
    return json_fields.text(request, METHOD) == CALL_TOOL and named not in UNOFFERED_TOOLS


def answer(line: bytes) -> str | None:
    request = json.loads(line)
    if json_fields.text(request, METHOD) is None or ID not in request:
        return None
    return json.dumps({**JSON_RPC, ID: request[ID], RESULT: result_of(request)})
