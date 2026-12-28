import re

from harness.shared import deferred_pattern

ASSISTANT = "assistant"
USER = "user"
PERMISSIONS = "permissions"
ALLOW = "allow"
ENV = "env"
DENY = "deny"
HOOKS = "hooks"
DONT_ASK = "dontAsk"
ATTACHMENT = "attachment"
CONTENT = "content"
MESSAGE = "message"
TIMESTAMP = "timestamp"
SESSION_ID = "session_id"
AGENT_ID = "agent_id"
IS_COMPACT_SUMMARY = "isCompactSummary"
IS_ERROR = "is_error"
IS_META = "isMeta"
PROMPT_ID = "promptId"
PROMPT_SOURCE = "promptSource"
TYPED_SOURCE = "typed"
LAST_PROMPT_ELLIPSIS = "…"
QUEUED_SOURCE = "queued"
SDK_SOURCE = "sdk"
QUEUED_COMMAND = "queued_command"
TOOL_RESULT = "tool_result"
TOOL_USE = "tool_use"
TOOL_USE_ID = "tool_use_id"
TYPE = "type"
HANDLER_ARGS = "args"
HANDLER_URL = "url"
POLICY_SETTINGS = "policy_settings"
SUBTYPE = "subtype"
LOCAL_COMMAND = "local_command"
UUID = "uuid"
PARENT_UUID = "parentUuid"
LOGICAL_PARENT_UUID = "logicalParentUuid"
LEAF_UUID = "leafUuid"
COMMAND_UUID = "commandUuid"
SOURCE_UUID = "source_uuid"
COMPACT_BOUNDARY = "compact_boundary"
RECORD_HASH = "hash"
TEXT = "text"
IMAGE = "image"
BLOCK_ID = "id"
TOOL_NAME_FIELD = "name"
TOOL_INPUT_FIELD = "input"
SEND_TO = "to"
ORIGIN_KIND = "kind"
HUMAN = "human"
PEER = "peer"
AI_TITLE = "aiTitle"
AI_TITLE_RECORD = "ai-title"

HOOK_EVENT_NAME = "hook_event_name"
STOP_EVENT = "Stop"
LAST_ASSISTANT_MESSAGE = "last_assistant_message"
STOP_HOOK_ACTIVE = "stop_hook_active"
BACKGROUND_TASKS = "background_tasks"
TOOL_CALLS = "tool_calls"
TOOL_INPUT = "tool_input"
TOOL_NAME = "tool_name"
TOOL_RESPONSE = "tool_response"

HOOK_EVENT_NAME_OUTPUT = "hookEventName"
HOOK_SPECIFIC_OUTPUT = "hookSpecificOutput"
STOP_REASON = "stopReason"
SYSTEM_MESSAGE = "systemMessage"

COMMAND = "command"
PROMPT = "prompt"
FETCHED_URL = "url"
FILE_PATH = "file_path"
NEW_STRING = "new_string"
NOTEBOOK_PATH = "notebook_path"
NEW_SOURCE = "new_source"
OLD_STRING = "old_string"

ADDITIONAL_CONTEXT = "additionalContext"
ADDITIONAL_CONTEXT_LIMIT = 10_000
PERMISSION_DECISION = "permissionDecision"
PERMISSION_MODE = "permission_mode"
DEFAULT_PERMISSION_MODE = "default"
DONT_ASK_PERMISSION_MODE = "dontAsk"
SOURCE = "source"
CWD = "cwd"
CONFIG_SOURCE = "config"
PERMISSION_DECISION_REASON = "permissionDecisionReason"

API_REQUEST = "api-request"
API_REQUEST_BLOB = "api-request-blob"
API_REQUEST_SHAPE = "api-request-shape"
DATA_FLOW_RECORDS = "data-flow-records"
FILE_HISTORY_SNAPSHOT = "file-history-snapshot"
BOOKKEEPING_TYPES = (DATA_FLOW_RECORDS, FILE_HISTORY_SNAPSHOT)
QUERY_SOURCE = "querySource"
MAIN_THREAD_QUERY = "repl_main_thread"
IS_SIDECHAIN = "isSidechain"
ROLE = "role"
POP_ALL = "popAll"
GOAL_STATUS = "goal_status"
HOOK_ADDITIONAL_CONTEXT = "hook_additional_context"
HOOK_EVENT = "hookEvent"
THINKING = "thinking"
SIGNATURE = "signature"
NARRATION = "narration"
SIGNATURE_LABEL_TAG = 0x42
CROSS_SESSION_NOTICE_OPEN = "[Cross-session"
IDLE_NOTICE = CROSS_SESSION_NOTICE_OPEN + " idle notice]"
PEER_SESSION_SENT = "Another Claude session sent a message"
SKILL_BASE_DIRECTORY = "Base directory for this skill"
PEER_FROM_ATTRIBUTE = "from"
PEER_NAME_ATTRIBUTE = "from-name"
TAG_ATTRIBUTE = '{}="{}"'
HALT_ATTACHMENT = "hook_stopped_continuation"
TURN_END_SUBTYPE = "turn_duration"
STOP_SUMMARY_SUBTYPE = "stop_hook_summary"
HOOK_CANCELLED = "hook_cancelled"
TOOL_DENIAL_KIND = "toolDenialKind"
USER_REJECTED = "user-rejected"
HOOK_ERRORS = "hookErrors"
HOOK_COUNT = "hookCount"
HOOK_ATTACHMENT_PREFIX = "hook_"
TIMED_OUT = "timedOut"
TIMEOUT_MS = "timeoutMs"
DURATION_MS = "durationMs"
LAST_PROMPT = "lastPrompt"
LAST_PROMPT_RECORD = "last-prompt"
QUEUE_OPERATION = "queue-operation"
OPERATION = "operation"
OPERATION_REASON = "reason"
ENQUEUE = "enqueue"
REMOVE = "remove"
DEQUEUE = "dequeue"
SYSTEM = "system"
HOOK_NAME = "hookName"
TASK_NOTIFICATION = "task-notification"
SESSION_START = "SessionStart"
USER_PROMPT_SUBMIT = "UserPromptSubmit"
MESSAGE_DISPLAY = "MessageDisplay"
MATCHER = "matcher"
GOAL_CONDITION = "condition"
GOAL_MET = "met"
GOAL_SENTINEL = "sentinel"
AUTO_CONTINUATION = "auto-continuation"
STDOUT = "stdout"
DESCRIPTION = "description"
SUBAGENTS = "subagents"
ORIGIN = "origin"
DECISION = "decision"
DECISION_BLOCK = "block"
DECISION_REASON = "reason"
SYSTEM_REMINDER_OPEN = "<system-reminder>"
PERSISTED_OPEN = "<persisted-output>"
SAVED_TO = "Full output saved to: "
SAVED_PATH_GROUP = 1
SAVED_OUTPUT = deferred_pattern.deferred(
    r"\A\s*" + re.escape(PERSISTED_OPEN) + r"\s*\r?\n[^\r\n]*" + re.escape(SAVED_TO) + r"([^\r\n]+)"
)
PASTED_CONTENT = "pasted_content"
TAG_OPEN = "<"
CLOSING_TAG_OPEN = "</"
TAG_CLOSE = ">"
PEER_MESSAGE_TAG = "cross-session-message"
PEER_MESSAGE_OPEN = TAG_OPEN + PEER_MESSAGE_TAG
PEER_NOTICE_OPEN = "[Cross-session "
NOT_OPERATOR_QUEUE_OPENS = (PEER_MESSAGE_OPEN, TAG_OPEN + TASK_NOTIFICATION, PEER_NOTICE_OPEN)
PEER_HOPS_ATTRIBUTE = "hop-chain"
BEFORE_PEER_HOPS = r"\1"
PEER_HOPS = deferred_pattern.deferred(
    r"\A(\s*" + re.escape(PEER_MESSAGE_OPEN) + r"\b[^>]*?) " + re.escape(PEER_HOPS_ATTRIBUTE) + r'="[^"]*"'
)
COMMAND_NAME_TAG = "command-name"
COMMAND_SLASH = "/"
SKILL_NAMESPACE_MARK = ":"
COMMAND_MESSAGE_TAG = "command-message"
COMMAND_ARGS_TAG = "command-args"
BASH_INPUT_TAG = "bash-input"
GOAL_COMMAND_NAME = "goal"
GOAL_COMMAND = COMMAND_SLASH + GOAL_COMMAND_NAME
STOP_BLOCK_CAP = 9
NOTIFICATION_OPEN = "<task-notification>"
NOTIFICATION_CLOSE = "</task-notification>"
NOTIFICATION_COMPLETED = "<status>completed</status>"
NOTIFICATION_TASK_ID = "<task-id>{}</task-id>"
BACKGROUND_LAUNCH_TEXT = (
    "Command running in background with ID: {}. Output is being written to: {}. You will be notified when it completes."
)
TOOL_USE_RESULT = "toolUseResult"
BACKGROUND_TASK_ID = "backgroundTaskId"
BACKGROUND_OUTPUT_PATH = "backgroundOutputPath"
RESULT_AGENT_ID = "agentId"
RESULT_STATUS = "status"
ASYNC_LAUNCHED = "async_launched"
RESUMED_AGENT_ID = "resumedAgentId"
RESULT_SUCCESS = "success"
STATUS_TAG = "status"
TASK_RUNNING = "running"
IS_ASYNC = "isAsync"
OUTPUT_FILE = "outputFile"
OUTPUT_SUFFIX = ".output"
TASKS_FOLDER = "tasks"
OUTPUT_WRITTEN = "Output is being written to: "
RUN_IN_BACKGROUND = "run_in_background"
TASK_ID = "task_id"
HOOK_ERROR = " hook error:"
EVENT_SEPARATOR = ":"
PID_DOMAIN = "pidDomain"
REJECTION_SAID = "the user said:"
REJECTION_NOTE = "\n\nNote: The user's next message"
ERROR_LEAD = "Error: "
REJECTION_SENTENCE = "The user doesn't want to proceed with this tool use."
REJECTION_RESULT = ERROR_LEAD + REJECTION_SENTENCE
MID_TURN_PREFIX = "The user sent a new message while you were working:\n"
INTERRUPT_MARK = "[Request interrupted by user"
ANSWER_PREFIXES = ("Your questions have been answered", "The user answered", "User has answered")
LOCAL_COMMANDS = {
    "add-dir",
    "agents",
    "artifacts",
    "bashes",
    "clear",
    "compact",
    "config",
    "context",
    "cost",
    "doctor",
    "exit",
    "export",
    "fast",
    "feedback",
    "help",
    "hooks",
    "ide",
    "login",
    "logout",
    "mcp",
    "model",
    "output-style",
    "permissions",
    "plugin",
    "privacy-settings",
    "quit",
    "release-notes",
    "resume",
    "rewind",
    "stats",
    "status",
    "statusline",
    "tasks",
    "terminal-setup",
    "theme",
    "upgrade",
    "usage",
    "vim",
    "workflows",
}
INTERRUPT_MARKERS = (
    INTERRUPT_MARK + "]",
    INTERRUPT_MARK + " for tool use]",
)
MID_TURN_SUFFIX = "\n\nThis is how Claude Code surfaces messages the user sends mid-turn"
ABSORBED_MID_TURN = "absorbed_mid_turn"
STOP_FEEDBACK_PREFIX = "Stop hook feedback:"

HOOK_TIMEOUT = "timeout"
PRE_TOOL_USE = "PreToolUse"
POST_TOOL_USE = "PostToolUse"
POST_TOOL_BATCH = "PostToolBatch"
HANDLER_ASYNC = "async"

SESSION_ENV = "CLAUDE_CODE_SESSION_ID"
CONFIG_DIR_ENV = "CLAUDE_CONFIG_DIR"

ACTION = "action"
DOC_ID = "doc_id"
COLLECTION = "collection"
NEW_STR = "new_str"
STR_REPLACE = "str_replace"
WRITES = "writes"

RECORD_ITEM_SEPARATOR = ","
RECORD_KEY_SEPARATOR = ":"
RECORD_SEPARATORS = (RECORD_ITEM_SEPARATOR, RECORD_KEY_SEPARATOR)
RECORD_OPEN = "{"
RECORD_QUOTE = '"'
SESSIONS_FOLDER = "sessions"
MEMORY_FOLDER = "memory"
PROGRAM = "claude"
LOCAL_PROGRAM_FOLDER = (".local", "bin")
LOCAL_PROGRAM_NAMES = ("claude.exe", PROGRAM)
PROJECTS_FOLDER = "projects"
SCRATCHPAD_FOLDER = "scratchpad"
PUSH_STATUS = "status"

ARTIFACT = "Artifact"
ARTIFACT_DATA = "ArtifactData"
ARTIFACT_UPDATE = "update"
ARTIFACT_DELETE = "delete"
ARTIFACT_GET = "get"
ARTIFACT_QUERY = "query"
ARTIFACT_LIST = "list"
ARTIFACT_SET = "set"
ARTIFACT_BATCH = "batch"
ARTIFACT_PROFILES = "profiles"
ARTIFACT_URL = "url"
ARTIFACT_ASSET = "asset"
ARTIFACT_TYPE_URL = "type_url"
WRITE_OP = "op"
PUBLISH_ACTION = "publish"
READ_ACTION = "read"
OPEN_ACTION = "open"
QUICKSTART_ACTION = "quickstart"
DECISION_ACCEPT = "accept"
DOCUMENT_DATA = "data"
ARTIFACT_HOST = "https://claude.ai/"
ARTIFACT_SEGMENT = "artifact/"
ARTIFACT_PAGE_URL = ARTIFACT_HOST + ARTIFACT_SEGMENT
ARTIFACT_WHERE = "where"
ARTIFACT_ORDER_BY = "order_by"
ARTIFACT_LIMIT = "limit"
ARTIFACT_NEXT_CURSOR = "next_cursor"
ARTIFACT_FIELD = "field"
ARTIFACT_OLD_STR = "old_str"
MCP_SEPARATOR = "__"
ARTIFACTS_SERVER_RULE = MCP_SEPARATOR.join(("mcp", "claude-artifacts"))
ARTIFACTS_SERVER = ARTIFACTS_SERVER_RULE + MCP_SEPARATOR
DB_WRITE = ARTIFACTS_SERVER + "db_write"
DB_STR_REPLACE = ARTIFACTS_SERVER + "db_str_replace"
DB_GET = ARTIFACTS_SERVER + "db_get"
DB_LIST = ARTIFACTS_SERVER + "db_list"
DB_QUERY = ARTIFACTS_SERVER + "db_query"
DB_TOOLS = (DB_WRITE, DB_STR_REPLACE, DB_GET, DB_LIST, DB_QUERY)
PUBLISH_FILES = ARTIFACTS_SERVER + "publish_files"
PUBLISH_VERSION = ARTIFACTS_SERVER + "publish_version"
EDIT_VERSION = ARTIFACTS_SERVER + "edit_version"
PUBLISH_TOOLS = (PUBLISH_FILES, PUBLISH_VERSION, EDIT_VERSION)
DB_REMOVE = "remove"
DECLARE_CAPABILITIES = ARTIFACTS_SERVER + "declare_capabilities"
DELETE_ARTIFACT = ARTIFACTS_SERVER + "delete_artifact"
ASSET_TOOLS = (
    ARTIFACTS_SERVER + "upload_asset",
    ARTIFACTS_SERVER + "copy_asset",
    ARTIFACTS_SERVER + "copy_file",
)
PAGE_TOOLS = (*PUBLISH_TOOLS, DELETE_ARTIFACT, *ASSET_TOOLS)
DB_SLUG = "slug"
DB_OPS = "ops"
DB_PATH = "path"
DB_PATH_SEPARATOR = "/"
DB_ORDER_BY = "orderBy"
DB_FIELD = "field"
DB_ORDER_DIRECTION = "direction"
DB_DESCENDING = "desc"
DB_DESCENDING_MARK = "-"
DB_FILTER_OP = "op"
DB_FILTER_VALUE = "value"
DB_FILES = "files"
DB_FILE_AS = "as"
DB_FILE_PATH = "path"
DB_ENTRY_FILE = "index.html"
DB_RESULTS = "results"
DB_NOTICE = "notice"
DB_NEXT_CURSOR = "nextCursor"
DB_EXISTS = "exists"
DB_VERSION = "version"
DB_DOCUMENT_TAG = "untrusted-document-"
QUESTION_ANSWERS = "answers"
QUESTION_PROMPTS = "questions"
PATTERN = "pattern"
REGISTRY_SESSION_ID = "sessionId"
REGISTRY_NAME = "name"
REGISTRY_PID = "pid"
REGISTRY_PROC_START = "procStart"
REGISTRY_SOCKET = "messagingSocketPath"
REGISTRY_UPDATED_AT = "updatedAt"
PID_DOMAIN_WIN32 = "win32:"
UDS_SCHEME = "uds:"
POWERSHELL = "PowerShell"
BASH = "Bash"
READ = "Read"
GLOB = "Glob"
GREP = "Grep"
SKILL = "Skill"
SKILL_FIELD = "skill"
SEARCH_PATH = "path"
ASK_USER_QUESTION = "AskUserQuestion"
LIST_AGENTS = "ListAgents"
TOOL_SEARCH = "ToolSearch"
WEB_FETCH = "WebFetch"
WEB_SEARCH = "WebSearch"
NOTEBOOK_EDIT = "NotebookEdit"
EDIT = "Edit"
WRITE = "Write"
MULTI_EDIT = "MultiEdit"
AGENT = "Agent"
TASK = "Task"
TASK_STOP = "TaskStop"
PUSH_NOTIFICATION = "PushNotification"
SEND_MESSAGE = "SendMessage"
STRUCTURED_OUTPUT = "StructuredOutput"
REPLY_TOOLS = (SEND_MESSAGE, LIST_AGENTS, TOOL_SEARCH)
MCP_JSON = ".mcp.json"


def opening(tag: str) -> str:
    return TAG_OPEN + tag + TAG_CLOSE


def closing(tag: str) -> str:
    return CLOSING_TAG_OPEN + tag + TAG_CLOSE


def quoted(word: str) -> bytes:
    return (RECORD_QUOTE + word + RECORD_QUOTE).encode()


def keyed(key: str, value: str) -> bytes:
    return quoted(key) + RECORD_KEY_SEPARATOR.encode() + quoted(value)


def typed_as(kind: str) -> bytes:
    return keyed(TYPE, kind)


GOAL_COMMAND_LINE = opening(COMMAND_NAME_TAG) + GOAL_COMMAND + closing(COMMAND_NAME_TAG)
GOAL_MESSAGE_LINE = opening(COMMAND_MESSAGE_TAG) + GOAL_COMMAND_NAME + closing(COMMAND_MESSAGE_TAG)
COMMAND_ARGS_OPEN = opening(COMMAND_ARGS_TAG)
SHELL_INPUT_OPEN = opening(BASH_INPUT_TAG)
SHELL_INPUT_CLOSE = closing(BASH_INPUT_TAG)
COMMAND_ARGS_CLOSE = closing(COMMAND_ARGS_TAG)
GOAL_CLEAR_ARGUMENT = "clear"
