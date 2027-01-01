import io
import json
from typing import Any

import pytest

from harness.shared import env_names, exit_codes, run_queue, text_lines
from harness.testing import generated

SESSION, REPOSITORY, SINCE = generated.session_id(), generated.repo_name(), generated.text()


class AnsweringPipe(io.BytesIO):
    def __init__(self, answer: str) -> None:
        super().__init__()
        self.answer = answer
        self.sent = bytearray()

    def write(self, data: Any) -> int:
        self.sent.extend(data)
        return len(data)

    def readline(self, _size: int | None = None) -> bytes:
        return self.answer.encode()


class Desk:
    def __init__(self, answer: str | None = None, *, listening: bool = True, owned: bool = True) -> None:
        self.name = generated.lowercase_token()
        self.answer = json.dumps(generated.text()) if answer is None else answer
        self.pipe = AnsweringPipe(self.answer + text_lines.LINE_END)
        self.service = run_queue.Service(
            environ={env_names.HARNESS_RUN_QUEUE_PIPE: self.name},
            wait_for=lambda name, _milliseconds: listening and name == self.name,
            open_pipe=lambda _name: self.pipe,
            owned=lambda _pipe: owned,
        )

    def run(self, *arguments: str) -> tuple[int, str]:
        return run_queue.run(list(arguments), self.service)


def asked(verb: str, session: str | None, repository: str | None, since: str | None) -> dict[str, Any]:
    return {
        run_queue.KIND_FIELD: run_queue.KINDS[verb],
        run_queue.SESSION_FIELD: session,
        run_queue.REPOSITORY_FIELD: repository,
        run_queue.HEAD_SINCE_FIELD: since,
    }


@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ([run_queue.LIST], asked(run_queue.LIST, None, None, None)),
        ([run_queue.HAND_OVER], asked(run_queue.HAND_OVER, None, None, None)),
        (
            [run_queue.JOIN, run_queue.SESSION, SESSION, run_queue.REPOSITORY, REPOSITORY],
            asked(run_queue.JOIN, SESSION, REPOSITORY, None),
        ),
        ([run_queue.LEAVE, run_queue.SESSION, SESSION], asked(run_queue.LEAVE, SESSION, None, None)),
        (
            [run_queue.EXPIRE, run_queue.SESSION, SESSION, run_queue.HEAD_SINCE, SINCE],
            asked(run_queue.EXPIRE, SESSION, None, SINCE),
        ),
        ([run_queue.START, run_queue.REPOSITORY, REPOSITORY], asked(run_queue.START, None, REPOSITORY, None)),
    ],
)
def test_must_send_the_action_and_print_the_answer(arguments: list[str], expected: dict[str, Any]) -> None:
    desk = Desk()
    outcome = desk.run(*arguments)
    assert (outcome, json.loads(desk.pipe.sent)) == ((exit_codes.SUCCEEDED, desk.answer), expected)


def test_must_end_the_action_with_a_line_end() -> None:
    desk = Desk()
    desk.run(run_queue.LIST)
    assert desk.pipe.sent.endswith(text_lines.LINE_END.encode())


def test_must_refuse_with_no_pipe_named() -> None:
    desk = Desk()
    service = desk.service._replace(environ={env_names.HARNESS_RUN_QUEUE_PIPE: generated.blank()})
    refusal = run_queue.NO_PIPE_NAMED.format(env_names.HARNESS_RUN_QUEUE_PIPE)
    assert run_queue.run([run_queue.LIST], service) == (exit_codes.FAILED, refusal)


def test_must_refuse_where_no_service_listens() -> None:
    desk = Desk(listening=False)
    assert desk.run(run_queue.LIST) == (exit_codes.FAILED, run_queue.NOT_LISTENING.format(desk.name))


def test_must_send_nothing_to_a_pipe_another_account_owns() -> None:
    desk = Desk(owned=False)
    outcome = desk.run(run_queue.LIST)
    assert outcome == (exit_codes.FAILED, run_queue.NOT_OURS.format(desk.name))
    assert not desk.pipe.sent


def test_must_refuse_a_pipe_closed_without_an_answer() -> None:
    desk = Desk(generated.blank())
    assert desk.run(run_queue.LIST) == (exit_codes.FAILED, run_queue.NO_ANSWER.format(desk.name))


def test_must_report_a_pipe_that_breaks() -> None:
    desk, reason = Desk(), generated.text()

    def broken(_name: str) -> AnsweringPipe:
        raise OSError(reason)

    assert run_queue.run([run_queue.LIST], desk.service._replace(open_pipe=broken)) == (exit_codes.FAILED, reason)
