import os
import sys

from harness.adapters import console_io, file_io, module_io
from harness.entries import live_adapters, live_paths
from harness.hooks import find_stop_hook_misfires as finder
from harness.shared import claude_temp, env_names, exit_codes, python_args, session_home, text_lines


def main(arguments: list[str]) -> int:
    adapters = live_adapters.live()
    profile = os.environ.get(env_names.USERPROFILE, os.path.expanduser("~"))
    facts = os.path.join(claude_temp.stop_gate_state_root_of(adapters), finder.FACTS_LOG)
    parser = finder.parser(facts, finder.projects_dir(session_home.workspace_root(adapters.environ), profile))
    parsed = parser.parse_args(arguments)
    options = finder.Options(
        live_paths.argument(parser, parsed.facts),
        live_paths.argument(parser, parsed.projects),
        parsed.session,
        live_paths.argument(parser, parsed.workspace),
    )
    gate = module_io.load(
        finder.GATE_MODULE, os.path.join(os.path.dirname(finder.__file__), finder.INVOKE_STOP_GATE_PY)
    )
    work = file_io.make_temp_dir(finder.WORK_PREFIX, claude_temp.scratch_dir_of(adapters))
    try:
        replay = finder.Replay(gate, file_io, work, options.workspace, adapters.record, adapters)
        lines = finder.run(options, replay)
    finally:
        file_io.remove_tree(work)
    console_io.write_out(text_lines.printed(lines))
    return exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
