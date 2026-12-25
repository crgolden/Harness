import functools
import os
import sys
from datetime import UTC, datetime

from harness.adapters import console_io, file_io, module_io, process_io
from harness.entries import live_adapters, live_paths
from harness.hooks import declaration, peer_message_check, session_obligations, session_quarantine
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    exit_codes,
    gate_status,
    harness_root,
    messages,
    python_args,
    session_home,
    text_lines,
)
from harness.skills.hook_status import hook_status
from harness.transcripts import session

DATA_FOLDER = os.path.join(harness_root.PACKAGE, "skills", "hook_status")
HOOK_TABLE = os.path.join(DATA_FOLDER, hook_status.HOOK_TABLE_FILE)
PAGE_TEMPLATE = os.path.join(DATA_FOLDER, hook_status.PAGE_FILE)
DIAGRAM_FOLDER = os.path.join(harness_root.skill_folder(hook_status.SKILL), hook_status.DIAGRAM_FOLDER)


def status() -> hook_status.Status:
    adapters = live_adapters.live()
    obligations = session_obligations.process_obligations(adapters)
    quarantine = session_quarantine.process_quarantine(adapters)
    peers = peer_message_check.process_peers(adapters)
    return hook_status.Status(
        places=hook_status.places(
            adapters.environ,
            session_home.workspace_root(adapters.environ),
            claude_temp.stop_hook_state_root_of(adapters),
            claude_temp.gate_slot_root_of(adapters),
            quarantine.root,
        ),
        files=file_io,
        platform=os.name,
        process_status=process_io.process_status,
        signatures=hook_status.load_signatures(
            {name: module_io.imported(name) for name in hook_status.CHECK_MODULES}, messages.process_catalog(adapters)
        ),
        latest_checkout=functools.partial(gate_status.latest_checkout, statuses=adapters),
        progress=gate_status.progress,
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        read_view=functools.partial(declaration.read_view, store=adapters),
        parking_url=lambda session_id: session_obligations.recorded_parking_url(session_id, obligations),
        ejected=lambda session_id, transcript: session_quarantine.quarantined(session_id, transcript, quarantine),
        peer_decision=lambda transcript: peer_message_check.decide(transcript, claude_code_protocol.READ, peers=peers),
        transcript_by_id=functools.partial(session.by_id, environ=adapters.environ, files=file_io),
        record_error=adapters.record,
        now=datetime.now(UTC),
        own_session=adapters.environ.get(claude_code_protocol.SESSION_ENV),
    )


def page() -> hook_status.PageData:
    return hook_status.PageData(
        template=file_io.read_text(PAGE_TEMPLATE),
        rows=hook_status.hook_table(file_io.read_text(HOOK_TABLE)),
        charts=hook_status.diagrams(DIAGRAM_FOLDER, file_io),
    )


def main(arguments: list[str]) -> int:
    command = hook_status.parser()
    options = command.parse_args(arguments)
    options.out = live_paths.argument(command, options.out)
    lines, written = hook_status.run(options, status, page)
    if written is not None:
        file_io.write_bytes(options.out, written.encode(text_lines.UTF8))
    console_io.use_utf8_output()
    console_io.write_out("".join(line + "\n" for line in lines))
    return exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
