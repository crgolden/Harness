import json
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any, BinaryIO, NamedTuple

from harness.shared import argparse_words, env_names, exit_codes, text_lines

if TYPE_CHECKING:
    import argparse

PROG = "run_queue_cli.py"
LIST = "list"
JOIN = "join"
LEAVE = "leave"
EXPIRE = "expire"
START = "start"
HAND_OVER = "hand-over"
KINDS = {LIST: "List", JOIN: "Join", LEAVE: "Leave", EXPIRE: "Expire", START: "Start", HAND_OVER: "HandOver"}

SESSION = "--session"
REPOSITORY = "--repository"
HEAD_SINCE = "--head-since"
SESSION_DEST = "session"
REPOSITORY_DEST = "repository"
HEAD_SINCE_DEST = "head_since"

KIND_FIELD = "kind"
SESSION_FIELD = "sessionId"
REPOSITORY_FIELD = "repository"
HEAD_SINCE_FIELD = "headSince"

OPEN_MILLISECONDS = 5000
NO_PIPE_NAMED = "REFUSED: {} is not set, so there is no run queue service to ask"
NOT_LISTENING = "REFUSED: no run queue service listens on {}"
NOT_OURS = "REFUSED: another account owns the pipe {}"
NO_ANSWER = "REFUSED: the run queue service closed {} without an answer"


class Service(NamedTuple):
    environ: Mapping[str, str]
    wait_for: Callable[[str, int], bool]
    open_pipe: Callable[[str], BinaryIO]
    owned: Callable[[BinaryIO], bool]


def parser() -> argparse.ArgumentParser:
    import argparse

    top = argparse.ArgumentParser(prog=PROG)
    commands = top.add_subparsers(dest=argparse_words.COMMAND_DEST, required=True)
    commands.add_parser(LIST)
    commands.add_parser(HAND_OVER)
    joined = commands.add_parser(JOIN)
    joined.add_argument(SESSION, dest=SESSION_DEST, required=True)
    joined.add_argument(REPOSITORY, dest=REPOSITORY_DEST, required=True)
    commands.add_parser(LEAVE).add_argument(SESSION, dest=SESSION_DEST, required=True)
    expired = commands.add_parser(EXPIRE)
    expired.add_argument(SESSION, dest=SESSION_DEST, required=True)
    expired.add_argument(HEAD_SINCE, dest=HEAD_SINCE_DEST, required=True)
    began = commands.add_parser(START)
    began.add_argument(SESSION, dest=SESSION_DEST)
    began.add_argument(REPOSITORY, dest=REPOSITORY_DEST, required=True)
    return top


def request(options: argparse.Namespace) -> dict[str, Any]:
    given = vars(options)
    return {
        KIND_FIELD: KINDS[options.command],
        SESSION_FIELD: given.get(SESSION_DEST),
        REPOSITORY_FIELD: given.get(REPOSITORY_DEST),
        HEAD_SINCE_FIELD: given.get(HEAD_SINCE_DEST),
    }


def exchanged(name: str, asked: dict[str, Any], service: Service) -> tuple[int, str]:
    if not service.wait_for(name, OPEN_MILLISECONDS):
        return exit_codes.FAILED, NOT_LISTENING.format(name)
    with service.open_pipe(name) as pipe:
        if not service.owned(pipe):
            return exit_codes.FAILED, NOT_OURS.format(name)
        pipe.write((json.dumps(asked) + text_lines.LINE_END).encode())
        answer = pipe.readline().decode().strip()
    return (exit_codes.SUCCEEDED, answer) if answer else (exit_codes.FAILED, NO_ANSWER.format(name))


def run(arguments: list[str], service: Service) -> tuple[int, str]:
    asked = request(parser().parse_args(arguments))
    name = service.environ.get(env_names.HARNESS_RUN_QUEUE_PIPE)
    if not name or not name.strip():
        return exit_codes.FAILED, NO_PIPE_NAMED.format(env_names.HARNESS_RUN_QUEUE_PIPE)
    try:
        return exchanged(name.strip(), asked, service)
    except OSError as failure:
        return exit_codes.FAILED, str(failure)
