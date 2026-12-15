import argparse
import json
import os

from harness.ports import TextFiles
from harness.shared import argparse_words, exit_codes, gates_checkout, json_fields

CONFIG_OPTION = "--config"
NO_GATES_CHECKOUT = f"{gates_checkout.GATE_LIBRARY} names no Gates checkout, so no rule doc can be read"
EMPTY_CONFIG = "the config names no doc"
NO_PHRASES = "{doc} names no phrase"
CHECK = "check"
MISSING = "missing"
DOC_SEPARATOR = "/"
PROBLEM = "{doc}: {phrase}"
MISSING_LINE = "MISSING  {line}"
SUMMARY = "{present} of {total} required phrase(s) present in {docs} doc(s)"


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    commands = command.add_subparsers(dest=argparse_words.COMMAND_DEST, required=True)
    commands.add_parser(CHECK).add_argument(CONFIG_OPTION, required=True)
    return command


def load_config(path: str, files: TextFiles) -> object:
    loaded = json.loads(files.read_text(path))
    if not isinstance(loaded, dict):
        return loaded
    return {doc: phrases for doc, phrases in loaded.items() if doc != json_fields.SCHEMA_KEY}


def config_problems(required: object) -> list[str]:
    if not isinstance(required, dict) or not required:
        return [EMPTY_CONFIG]
    return [NO_PHRASES.format(doc=doc) for doc, phrases in sorted(required.items()) if not phrases]


def missing_phrases(root: str, required: dict[str, list[str]], files: TextFiles) -> list[str]:
    missing: list[str] = []
    for doc, phrases in sorted(required.items()):
        try:
            text = files.read_text(os.path.join(root, *doc.split(DOC_SEPARATOR)))
        except OSError:
            missing.append(PROBLEM.format(doc=doc, phrase=MISSING))
            continue
        missing.extend(PROBLEM.format(doc=doc, phrase=phrase) for phrase in phrases if phrase not in text)
    return missing


def run(config: str, files: TextFiles, gates: str | None) -> tuple[int, list[str]]:
    if not gates:
        return exit_codes.FAILED, [NO_GATES_CHECKOUT]
    required = load_config(config, files)
    problems = config_problems(required)
    if problems or not isinstance(required, dict):
        return exit_codes.FAILED, problems
    missing = missing_phrases(gates, required, files)
    total = sum(len(phrases) for phrases in required.values())
    summary = SUMMARY.format(present=total - len(missing), total=total, docs=len(required))
    return (exit_codes.FAILED if missing else exit_codes.SUCCEEDED), [
        *(MISSING_LINE.format(line=line) for line in missing),
        summary,
    ]
