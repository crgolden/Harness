from collections.abc import Iterable
from dataclasses import replace

from harness.adapters import console_io
from harness.entries import live_paths
from harness.shared import exit_codes, text_lines, verdict_ledger

OUTSIDE_EXIT = 2


def printed(lines: Iterable[str]) -> str:
    return "".join(line + text_lines.LINE_END for line in lines)


def main(arguments: list[str], ledger: verdict_ledger.Ledger, usage: str | None) -> int:
    request = verdict_ledger.route(arguments)
    if request is None:
        console_io.write_error(usage or text_lines.LINE_END)
        return verdict_ledger.REFUSED_EXIT
    try:
        source = None if request.source is None else live_paths.confined(request.source)
        request = replace(request, folder=live_paths.confined(request.folder), source=source)
    except ValueError as refusal:
        console_io.write_error(printed([str(refusal)]))
        return OUTSIDE_EXIT
    try:
        lines = ledger.run(request)
    except verdict_ledger.Refused as refusal:
        console_io.write_out(printed(refusal.lines))
        console_io.write_error(printed([str(refusal)]))
        return refusal.code
    console_io.write_out(printed(lines))
    return exit_codes.SUCCEEDED
