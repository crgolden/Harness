import ast
import dataclasses
import os
from collections.abc import Iterable, Mapping
from typing import Final

from harness.hooks import coordination, stop_tokens
from harness.ports import TextFiles

FIRST_TARGET: Final = 0
TEXT_ARGUMENT: Final = 1
ONE_TARGET = 1
MESSAGE_ARGUMENTS = 2
FIRST_ARGUMENT: Final = 0

HERE = os.path.dirname(os.path.abspath(__file__))

HOLDS_BACK = "holds back"


STOP_HOOK_RULES_TXT = "stop-hook-rules.txt"
VERIFIED = "VERIFIED:"
REFUSING = "REFUSING:"

STOP_CHECK = os.path.join(HERE, "stop_check.py")
OPENING_HELP = "here to help you reach your goal"
HINDERING_WORDS = ("hold back", HOLDS_BACK, "works against", "work against", "costs the session")


def folded(text: str) -> str:
    return " ".join(text.lower().split())


def hindering(text: str) -> list[str]:
    lower = text.lower()
    return [words for words in HINDERING_WORDS if words in lower]


TURN_ASSERTING = ("end the turn", "cannot count")
TURN_ASSERTING_PROBLEM = "the consent reason, read in a typed turn and an unattended one alike, says: {}"


def turn_asserting(reason: str) -> list[str]:
    lower = folded(reason)
    return [TURN_ASSERTING_PROBLEM.format(phrase) for phrase in TURN_ASSERTING if phrase in lower]


CRASH_REASON = "FAILED_REASON"
BUGGED_MARK = stop_tokens.BUGGED + stop_tokens.TOKEN_COLON
NO_REFUSALS_PROBLEM = "no Stop hook refusal was found to judge"
UNHELPFUL_REFUSAL_PROBLEM = "the Stop hook refusal {} never says the gate helps or never names " + BUGGED_MARK
HELP_LINE_LACKS_PROBLEM = "a help line never says: {}"
HELP_LINE_HINDERS_PROBLEM = "a help line reads as hindering: {}"
REASON_LINE_LIMIT = 5
LONG_REFUSAL_PROBLEM = "the Stop hook refusal {name} runs past {limit} lines"


def message_defaults(tree: ast.Module) -> dict[str, str]:
    return {
        statement.targets[FIRST_TARGET].id: statement.value.args[TEXT_ARGUMENT].value
        for statement in tree.body
        if isinstance(statement, ast.Assign)
        and len(statement.targets) == ONE_TARGET
        and isinstance(statement.targets[FIRST_TARGET], ast.Name)
        and isinstance(statement.value, ast.Call)
        and len(statement.value.args) == MESSAGE_ARGUMENTS
        and isinstance(statement.value.args[TEXT_ARGUMENT], ast.Constant)
        and isinstance(statement.value.args[TEXT_ARGUMENT].value, str)
    }


def refused_names(tree: ast.Module, refuser: str) -> set[str]:
    return {
        node.args[FIRST_ARGUMENT].id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == refuser
        and node.args
        and isinstance(node.args[FIRST_ARGUMENT], ast.Name)
    }


def refusals(source: str, refuser: str) -> dict[str, str]:
    tree = ast.parse(source)
    defaults = message_defaults(tree)
    return {
        name: defaults[name]
        for name in refused_names(tree, refuser)
        if name in defaults and name.endswith(stop_tokens.REASON_SUFFIX) and name != CRASH_REASON
    }


def refusal_problems(found: Mapping[str, str], helps: Iterable[str], bugged: Iterable[str]) -> list[str]:
    if not found:
        return [NO_REFUSALS_PROBLEM]
    helping, naming = tuple(helps), (BUGGED_MARK, *bugged)
    return [
        UNHELPFUL_REFUSAL_PROBLEM.format(name)
        for name, text in sorted(found.items())
        if not any(help_text in text for help_text in helping) or not any(mark in text for mark in naming)
    ]


def long_refusals(found: Mapping[str, str]) -> list[str]:
    return [
        LONG_REFUSAL_PROBLEM.format(name=name, limit=REASON_LINE_LIMIT)
        for name, text in sorted(found.items())
        if len(text.strip().splitlines()) > REASON_LINE_LIMIT
    ]


def help_line_problems(lines: Iterable[str]) -> list[str]:
    problems = [HELP_LINE_LACKS_PROBLEM.format(OPENING_HELP) for line in lines if OPENING_HELP not in line.lower()]
    return problems + [HELP_LINE_HINDERS_PROBLEM.format(words) for line in lines for words in hindering(line)]


@dataclasses.dataclass(frozen=True)
class Shipped:
    refuser: str
    helps: tuple[str, ...]
    bugged: tuple[str, ...]
    help_lines: tuple[str, ...]


def problems(files: TextFiles, shipped: Shipped) -> list[str]:
    found = turn_asserting(coordination.UNCONSENTED)
    shipped_refusals = refusals(files.read_text(STOP_CHECK), shipped.refuser)
    found += refusal_problems(shipped_refusals, shipped.helps, shipped.bugged) + long_refusals(shipped_refusals)
    return found + help_line_problems(shipped.help_lines)
