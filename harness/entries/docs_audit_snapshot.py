import sys
from dataclasses import replace
from datetime import datetime

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args
from harness.skills.docs_audit import snapshot


def main(arguments: list[str]) -> int:
    request = snapshot.route(arguments)
    if request is None:
        console_io.write_error(snapshot.USAGE)
        return snapshot.REFUSED_EXIT
    if isinstance(request, snapshot.Verify):
        request = replace(request, archive=live_paths.cli_path(request.archive), root=live_paths.cli_path(request.root))
    else:
        request = replace(
            request,
            docs_root=live_paths.cli_path(request.docs_root),
            run=live_paths.cli_path(request.run),
            also=tuple(live_paths.cli_path(path) for path in request.also),
        )
    code, lines = snapshot.run(request, file_io, live_paths.roots(), datetime.now())
    write = console_io.write_error if code else console_io.write_out
    write("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
