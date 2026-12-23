import json
import os
from collections.abc import Callable
from typing import Any

from harness.hooks import shell_command_rules, triage_check, triage_stop_check
from harness.shared import allowed_paths, env_names, exit_codes, text_lines
from harness.testing import generated
from tests import words
from tests.fakes import FakeFiles, FakeProcesses, fake_adapters, unresolvable
from tests.hooks import shell_bench


class LinkedFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.targets: dict[str, str] = {}
        self.resolved: list[str] = []

    def link(self, link: str, target: str) -> None:
        self.make_dirs(link)
        self.targets[os.path.normcase(os.path.normpath(link))] = os.path.normpath(target)

    def real_path(self, path: str) -> str:
        self.resolved.append(path)
        return self.followed(path)

    def is_file(self, path: str) -> bool:
        return super().is_file(self.followed(path))

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        return super().read_text(self.followed(path), errors)

    def followed(self, path: str) -> str:
        current = os.path.normpath(path)
        for _ in (*self.targets, path):
            folded = os.path.normcase(current)
            prefix = next(
                (link for link in sorted(self.targets, key=len, reverse=True) if allowed_paths.within(folded, link)),
                None,
            )
            if prefix is None:
                return current
            current = self.targets[prefix] + current[len(prefix) :]
        return current


def new_root() -> str:
    return words.folder(generated.lowercase_token(), generated.lowercase_token())


def make_file(files: FakeFiles, path: str, text: str | None = None) -> str:
    files.write_text(path, generated.lowercase_token() if text is None else text)
    return path


def write_config(files: FakeFiles, path: str, raw: dict[str, Any]) -> str:
    files.write_text(path, json.dumps(raw))
    return path


def environ_for(base: str | None) -> dict[str, str]:
    return {} if base is None else {env_names.HARNESS_TRIAGE_ROOT: base}


def triage_of(
    files: LinkedFiles,
    *,
    runs: FakeProcesses | None = None,
    resolve: Callable[[str, None], list[Any]] = unresolvable,
    environ: dict[str, str] | None = None,
    errors: list[BaseException] | None = None,
) -> triage_check.Triage:
    recorded = [] if errors is None else errors

    def record(error: BaseException) -> str:
        recorded.append(error)
        return type(error).__name__

    return triage_check.Triage(
        files=files,
        runs=runs or FakeProcesses(lambda arguments: (exit_codes.SUCCEEDED, text_lines.LINE_END)),
        resolve=resolve,
        environ=environ or {},
        record=record,
        report_calls=triage_check.process_triage(fake_adapters(files)).report_calls,
        shell=shell_bench.Bench(files=files).shell(),
        judge_shell=shell_command_rules.evaluate,
        catalog=dict,
    )


def stops_of(files: LinkedFiles, environ: dict[str, str]) -> triage_stop_check.Stops:
    handled = triage_stop_check.process_stops(fake_adapters(files))
    return triage_stop_check.Stops(files, environ, handled.outputs, handled.blocks, dict)
