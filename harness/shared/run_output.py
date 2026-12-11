from harness.ports import Ran, Reported
from harness.shared import exit_codes


def output_lines(run: Ran) -> list[str]:
    return [line for line in run.stdout.splitlines() if line.strip()] if run.stdout is not None else []


def succeeded_output(run: Ran) -> str | None:
    return run.stdout if run.returncode == exit_codes.SUCCEEDED else None


def stripped_output(run: Ran) -> str | None:
    return run.stdout.strip() if run.stdout is not None else None


def succeeded_stripped(run: Ran) -> str | None:
    return stripped_output(run) if run.returncode == exit_codes.SUCCEEDED else None


def stripped_error(run: Reported) -> str | None:
    return run.stderr.strip() if run.stderr is not None else None


def combined_output(run: Reported) -> str:
    return "".join(part for part in (run.stdout, run.stderr) if part is not None)


def reported_text(run: Reported) -> str | None:
    return next((text for text in (run.stderr, run.stdout) if text is not None and text.strip()), None)
