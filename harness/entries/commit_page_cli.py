import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
ARGUMENTS_START = 1
SERVE = "serve"
RENDER = "render"
USAGE = "usage: commit_page_cli.py serve|render\n"
NO_PORT = "set {variable} to a free port from {first} to {last}\n"
IN_USE = "port {port} is already in use, most likely by this page\n"
SUCCEEDED = 0
FAILED = 1
MISUSED = 2


def render() -> int:
    from datetime import UTC, datetime

    from harness.adapters import console_io, file_io
    from harness.entries import live_adapters
    from harness.hooks import commit_page_reads
    from harness.shared import commit_page, env_names, harness_root, utc_marks

    adapters = live_adapters.live()
    template = file_io.read_text(os.path.join(harness_root.SKILLS, *commit_page.TEMPLATE_PARTS))
    console_io.use_utf8_output()
    console_io.write_out(
        commit_page.rendered(
            template,
            adapters.environ[env_names.COMPUTERNAME],
            utc_marks.record_stamp(datetime.now(UTC)),
            commit_page_reads.process_reads(adapters),
        )
    )
    return SUCCEEDED


def serve() -> int:
    from harness.adapters import console_io, page_server_io, process_io
    from harness.shared import commit_page_server, env_names

    port = commit_page_server.port_in(os.environ)
    if port is None:
        console_io.write_error(
            NO_PORT.format(
                variable=env_names.HARNESS_COMMIT_PAGE_PORT,
                first=commit_page_server.FIRST_USER_PORT,
                last=commit_page_server.LAST_PORT,
            )
        )
        return MISUSED
    server = page_server_io.bound(
        port,
        lambda path, host, bound_port: commit_page_server.answered(
            path, host, bound_port, lambda: process_io.run([sys.executable, os.path.abspath(__file__), RENDER])
        ),
    )
    if server is None:
        console_io.write_error(IN_USE.format(port=port))
        return FAILED
    with server:
        server.serve_forever()
    return SUCCEEDED


def main(argv: list[str]) -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io

    actions = {SERVE: serve, RENDER: render}
    action = actions.get(next(iter(argv), USAGE))
    if action is None:
        console_io.write_error(USAGE)
        return MISUSED
    return action()


if __name__ == RUN_NAME:
    sys.exit(main(sys.argv[ARGUMENTS_START:]))
