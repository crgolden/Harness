import sys

from harness import launch_session_start
from harness.adapters import console_io, file_io
from harness.hooks import (
    invoke_hook_dispatcher,
    invoke_session_activity,
    message_display_check,
    permission_requests,
    prompt_check,
    settings_sample_lint,
    stop_check,
)
from harness.shared import claude_code_protocol, env_names, exit_codes, harness_root, python_args, text_lines

COMMITTED_LAUNCHERS = {
    claude_code_protocol.PRE_TOOL_USE: (invoke_hook_dispatcher.LAUNCHER, None),
    claude_code_protocol.POST_TOOL_USE: (invoke_hook_dispatcher.LAUNCHER, None),
    claude_code_protocol.POST_TOOL_BATCH: (invoke_hook_dispatcher.LAUNCHER, claude_code_protocol.HANDLER_ASYNC),
    claude_code_protocol.SESSION_START: (launch_session_start.SESSION_START_LAUNCHER, None),
    claude_code_protocol.STOP_EVENT: (stop_check.STOP_LAUNCHER, None),
    claude_code_protocol.USER_PROMPT_SUBMIT: (prompt_check.PROMPT_LAUNCHER, None),
    claude_code_protocol.MESSAGE_DISPLAY: (message_display_check.MESSAGE_DISPLAY_LAUNCHER, None),
    claude_code_protocol.PERMISSION_REQUEST: (permission_requests.PERMISSION_REQUEST_LAUNCHER, None),
    claude_code_protocol.FILE_CHANGED: (
        invoke_session_activity.FILE_CHANGED_LAUNCHER,
        claude_code_protocol.HANDLER_ASYNC_REWAKE,
    ),
}


def read_sample(path: str) -> str | None:
    try:
        return file_io.read_text(path)
    except OSError:
        return None


def main() -> int:
    path = harness_root.SETTINGS_SAMPLE
    sample = settings_sample_lint.parsed(read_sample(path))
    found = settings_sample_lint.problems(path, sample, COMMITTED_LAUNCHERS)
    lines = found or [settings_sample_lint.CURRENT.format(path=path, name=env_names.HARNESS_ROOT)]
    console_io.write_out(text_lines.LINE_END.join(lines) + text_lines.LINE_END)
    return exit_codes.FAILED if found else exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main())
