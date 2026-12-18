from harness.adapters import console_io
from harness.entries import live_paths
from harness.shared import text_lines, verdict_ledger


def main(arguments: list[str], ledger: verdict_ledger.Ledger, usage: str | None) -> int:
    answered = verdict_ledger.answer(arguments, ledger, usage, live_paths.confined)
    console_io.write_out("".join(line + text_lines.LINE_END for line in answered.lines))
    if answered.error is not None:
        console_io.write_error(answered.error)
    return answered.code
