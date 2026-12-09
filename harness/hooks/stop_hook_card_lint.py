import ast
import dataclasses
import os
from collections.abc import Iterable, Mapping

from harness.hooks import coordination, goal_clear, landing_claims, session_obligations, stop_tokens
from harness.ports import TextFiles
from harness.shared import git_args, harness_root

HERE = os.path.dirname(os.path.abspath(__file__))

HOLDS_BACK = "holds back"


STOP_HOOK_RULES_TXT = "stop-hook-rules.txt"
VERIFIED = "VERIFIED:"
REFUSING = "REFUSING:"

CARD = os.path.join(HERE, STOP_HOOK_RULES_TXT)
STOP_CHECK = os.path.join(HERE, "stop_check.py")
SKILL = os.path.join(harness_root.skill_folder("artifact-usage"), "SKILL.md")
OPENING_HELP = "here to help you reach your goal"
HINDERING_WORDS = ("hold back", HOLDS_BACK, "works against", "work against", "costs the session")

PHRASES = (
    "can miss a real question",
    "answer the question yourself",
    "fully finished with empirical proof",
    "restate the question",
    "end the turn",
    "promise your next step",
    "actually running on this machine",
    "still running",
    "four consecutive words",
    "one stop per operator message",
    "silently working without reporting",
    "can check against the transcript",
    "quotes, in double quotes and verbatim, at least four words of the operator message it rests on",
    "a refusal resting on a premise nobody wrote down earns nothing",
    "`/goal` is a stop hook of its own",
    "ends the turn anyway",
    "with no goal pinned, a `needed:` or closing question asking them to run `/goal` earns the stop",
    "ends with a message that asks nothing",
    "a peer's question still owes its reply first",
    "this card's rules govern how a turn ends and decline nothing",
    "the request it declines: at least four words of the operator's newest message",
    "an earlier operator message alone declines nothing they just asked",
    "a refusal comes in place of working the request, never after it",
    "finished work is no refusal either",
    "a written rule alone (claude.md, agents) declines nothing the operator asked",
    "full output saved to:",
    "no tool but a read of that file runs until it is read",
    "until your parking-lot page exists",
    "hands the operator a decision or an action",
    "four refused stops in a row with no working tool call between them",
    "a read, a listing or a measuring command is not work",
    "every done item whose approval waits on an answer",
    "every earned stop then carries that goal's words verbatim",
    "run no tool until the operator has set a goal with `/goal`",
    "counts only in capitals and opening its own line; mid-sentence it is a word",
    "owes a closed work-product declaration",
    "line or closing question that asks the operator for a landing (any verb in harness/hooks/landing_words.py)"
    " carries the drafted commit messages",
    "is the stop for finished work waiting on the operator, never done: and never a question",
    "a `done:` owes more: it is refused while that worktree still holds work that has not landed",
    "in the reply text, in full",
    "a pointer to an earlier message, a scratchpad or any file is not a delivery",
    "carried forward from an earlier turn is not a delivery",
    git_args.STATUS_PORCELAIN,
    "nothing for a clean repo",
    "report what you closed in plain prose",
    '"everything waits on the operator" is a claim the gate measures, never a stop',
    "a rejected tool call refuses only that same call again",
    "any words they write after one, hold nothing: answer them, then work",
    "a rejection never ends a turn that has work left",
    "when the operator asks something, the answer is the turn's text",
    "with nothing declined and nothing workable, write one plain sentence of state and no token",
)
TOKENS = (
    landing_claims.NEEDED,
    REFUSING,
    "QUEUED:",
    "WAITING:",
    "DONE:",
    VERIFIED,
    "GOAL:",
    "SendMessage",
    "work-products\\<session>.json under the account root",
    "Co-Authored-By:",
    "Claude-Session:",
)
ABSENT = ("costs work first", "bounce", "finished work is no refusal either: with nothing declined, write")


OPENING_LACKS_HELP_PROBLEM = "the card's opening never says: {}"
OPENING_HINDERS_PROBLEM = "the card's opening reads as hindering: {}"
UNTAUGHT_PHRASE_PROBLEM = "the card does not teach: {}"
UNNAMED_TOKEN_PROBLEM = "the card does not name verbatim: {}"
DROPPED_PHRASE_PROBLEM = "the card offers what the gate dropped: {}"


def folded(text: str) -> str:
    return " ".join(text.lower().split())


def card_problems(card: str, phrases: Iterable[str], tokens: Iterable[str], absent: Iterable[str]) -> list[str]:
    lower = folded(card)
    problems = [UNTAUGHT_PHRASE_PROBLEM.format(phrase) for phrase in phrases if folded(phrase) not in lower]
    problems += [UNNAMED_TOKEN_PROBLEM.format(token) for token in tokens if token not in card]
    problems += [DROPPED_PHRASE_PROBLEM.format(phrase) for phrase in absent if folded(phrase) in lower]
    return problems


def hindering(text: str) -> list[str]:
    lower = text.lower()
    return [words for words in HINDERING_WORDS if words in lower]


PARAGRAPH_BREAK = "\n\n"
OPENING_INDEX = 1


def opening_problems(card: str) -> list[str]:
    paragraphs = card.split(PARAGRAPH_BREAK, OPENING_INDEX + 1)
    if len(paragraphs) <= OPENING_INDEX:
        return [OPENING_LACKS_HELP_PROBLEM.format(OPENING_HELP)]
    opening = paragraphs[OPENING_INDEX].lower()
    problems = [] if OPENING_HELP in opening else [OPENING_LACKS_HELP_PROBLEM.format(OPENING_HELP)]
    return problems + [OPENING_HINDERS_PROBLEM.format(words) for words in hindering(opening)]


def start_decision_problems(name: str, text: str) -> list[str]:
    return [
        f"{name} hands the operator a decision: {line.strip()}"
        for line in text.splitlines()
        if session_obligations.RE_START_DECISION.search(line)
    ]


TURN_ASSERTING = ("end the turn", "cannot count")
TURN_ASSERTING_PROBLEM = "the consent reason, read in a typed turn and an unattended one alike, says: {}"


def turn_asserting(reason: str) -> list[str]:
    lower = folded(reason)
    return [TURN_ASSERTING_PROBLEM.format(phrase) for phrase in TURN_ASSERTING if phrase in lower]


NOT_READ_ONLY_PROBLEM = "the {} skill's SKILL.md does not declare read-only: true, which the Stop hook reads"


def read_only_problems(read_only: set[str]) -> list[str]:
    return [] if goal_clear.SESSION_AUDIT in read_only else [NOT_READ_ONLY_PROBLEM.format(goal_clear.SESSION_AUDIT)]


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
        statement.targets[0].id: statement.value.args[1].value
        for statement in tree.body
        if isinstance(statement, ast.Assign)
        and len(statement.targets) == 1
        and isinstance(statement.targets[0], ast.Name)
        and isinstance(statement.value, ast.Call)
        and len(statement.value.args) == 2
        and isinstance(statement.value.args[1], ast.Constant)
        and isinstance(statement.value.args[1].value, str)
    }


def refused_names(tree: ast.Module, refuser: str) -> set[str]:
    return {
        node.args[0].id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == refuser
        and node.args
        and isinstance(node.args[0], ast.Name)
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
    read_only: set[str]
    refuser: str
    helps: tuple[str, ...]
    bugged: tuple[str, ...]
    help_lines: tuple[str, ...]


def problems(files: TextFiles, shipped: Shipped) -> list[str]:
    card = files.read_text(CARD)
    found = card_problems(card, PHRASES, TOKENS, ABSENT) + opening_problems(card)
    found += start_decision_problems(STOP_HOOK_RULES_TXT, card)
    found += start_decision_problems("the artifact-usage SKILL.md", files.read_text(SKILL))
    found += turn_asserting(coordination.UNCONSENTED)
    shipped_refusals = refusals(files.read_text(STOP_CHECK), shipped.refuser)
    found += refusal_problems(shipped_refusals, shipped.helps, shipped.bugged) + long_refusals(shipped_refusals)
    found += help_line_problems(shipped.help_lines)
    return found + read_only_problems(shipped.read_only)
