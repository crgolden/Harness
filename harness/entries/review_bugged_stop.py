import functools
import os
import sys
from datetime import UTC, datetime

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
ARGUMENTS_START = 1


def main(arguments: list[str]) -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io, file_io, process_io
    from harness.adapters.session_start_io import user_variable
    from harness.entries import live_adapters, live_paths
    from harness.hooks import review_bugged_stop as bugged
    from harness.hooks import stop_tokens
    from harness.shared import claude_temp, session_home

    adapters = live_adapters.live()
    parser = bugged.parser(os.environ)
    options = parser.parse_args(arguments)
    session_id = bugged.checked_session(parser, options)
    claim_file = live_paths.argument(parser, options.claim_file)
    workspace = live_paths.argument(parser, options.workspace) or session_home.workspace_root(adapters.environ)
    claim = bugged.claim_of(parser, options, claim_file, file_io)
    place = bugged.Review(
        files=file_io,
        launch=process_io.run,
        environ=os.environ,
        user_variable=user_variable,
        program_on_path=process_io.program_on_path,
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        scratch=claude_temp.scratch_dir_of(adapters),
        state_root=claude_temp.stop_gate_state_root_of(adapters),
        rules_path=os.path.join(os.path.dirname(bugged.__file__), stop_tokens.STOP_HOOK_RULES_TXT),
        now=lambda: datetime.now(UTC),
    )
    code, lines = bugged.run(claim, session_id, workspace, place)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == RUN_NAME:
    sys.exit(main(sys.argv[ARGUMENTS_START:]))
