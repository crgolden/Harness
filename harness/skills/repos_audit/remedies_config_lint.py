import functools
from collections.abc import Callable
from typing import Any

from harness.shared import exit_codes
from harness.skills.repos_audit import findings_ledger, inventory, remedies

UNSUPPLIED = "the {name} {part} names a field remedies.py never supplies: {field}"
EMPTY = "the {name} {part} formats to nothing"
UNREACHED_ENTRY = "the entry {name} is one no finding kind reaches"
UNREACHED_TITLE = "the title {key} names a work item no finding kind reaches"
NOT_LOADED = "{error}"
VERDICT = "REMEDIES CONFIG: {verdict}"
PASSED = "PASSED"
FAILED = "FAILED"
FAILURE = 1
SAMPLE_FILE = "sample"
SAMPLE_TEST_FILE = inventory.TEST_FOLDERS[0] + "/" + SAMPLE_FILE
SAMPLE_PLACES = (SAMPLE_FILE, SAMPLE_TEST_FILE, SAMPLE_FILE + remedies.GENERATED_SUFFIXES[0])


def formatted(name: str, part: str, render: Callable[[], str]) -> list[str]:
    try:
        text = render()
    except KeyError as missing:
        return [UNSUPPLIED.format(name=name, part=part, field=next(iter(missing.args)))]
    return [] if text else [EMPTY.format(name=name, part=part)]


def owner_text(entry: dict[str, Any]) -> str:
    return remedies.owner_of(entry)


def reached(config: dict[str, Any]) -> set[tuple[str, str]]:
    return {
        remedies.entry_name(kind, rel, SAMPLE_FILE, config) for kind in inventory.FINDING_KINDS for rel in SAMPLE_PLACES
    }


def reach_problems(config: dict[str, Any]) -> list[str]:
    pairs = reached(config)
    entries = {entry for entry, _ in pairs} | {remedies.UNKNOWN_ENTRY}
    keys = {key for _, key in pairs}
    return [UNREACHED_ENTRY.format(name=name) for name in sorted(config[remedies.ENTRIES]) if name not in entries] + [
        UNREACHED_TITLE.format(key=key) for key in sorted(config[remedies.TITLES]) if key not in keys
    ]


def config_problems(config: dict[str, Any], detail: str) -> list[str]:
    problems = []
    for name, entry in sorted(config[remedies.ENTRIES].items()):
        row = {
            findings_ledger.KIND_COLUMN: name,
            findings_ledger.FILE_COLUMN: detail,
            findings_ledger.DETAIL_COLUMN: detail,
        }
        fields = remedies.action_fields(row, {}, config)
        problems += formatted(name, remedies.ACTION, functools.partial(remedies.action_text, entry, fields))
        problems += formatted(name, remedies.OWNER, functools.partial(owner_text, entry))
    return problems + reach_problems(config)


def run(text: str, source: str) -> tuple[int, list[str]]:
    try:
        problems = config_problems(remedies.load_config(text, source), SAMPLE_FILE)
    except ValueError as error:
        problems = [NOT_LOADED.format(error=error)]
    return (FAILURE if problems else exit_codes.SUCCEEDED), [
        *problems,
        VERDICT.format(verdict=FAILED if problems else PASSED),
    ]
