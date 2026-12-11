import json
from collections.abc import Callable
from typing import Any

from harness.hooks import mid_turn
from harness.hooks import queued_commands as queued
from harness.shared import claude_code_protocol as protocol
from tests import picks
from tests.words import folder, word


def queue(operation: str, content: str, **extra: str) -> bytes:
    return json.dumps(
        {protocol.TYPE: protocol.QUEUE_OPERATION, protocol.OPERATION: operation, protocol.CONTENT: content, **extra}
    ).encode()


class ReplayFold:
    def __init__(self, *lines: bytes) -> None:
        self.lines, self.asked = lines, list[tuple[Any, ...]]()

    def __call__(
        self,
        path: str,
        kind: str,
        initial: Callable[[], Any],
        step: Callable[..., Any],
        digest: str,
        root: Any,
        *,
        groups: Any,
    ) -> Any:
        self.asked.append((path, kind, digest, root, groups))
        state = initial()
        for offset, line in enumerate(self.lines):
            state = step(state, line, offset)
        return state


def pending(fold: ReplayFold, path: str | None = None, root: str | None = None, digest: str | None = None) -> list[str]:
    stamp = digest or word()
    return queued.pending_input(path or folder(word()), root, fold, lambda: stamp)


def test_must_report_a_queued_shell_command_the_turn_has_not_taken() -> None:
    command = word()
    assert pending(ReplayFold(queue(protocol.ENQUEUE, command))) == [command]


def test_must_ask_the_fold_for_the_transcript_its_kind_digest_cache_and_queue_needle() -> None:
    fold, path, root, digest = ReplayFold(), folder(word()), folder(word()), word()
    pending(fold, path, root, digest)
    assert fold.asked == [(path, queued.FOLD_KIND, digest, root, ((queued.QUEUE_RECORD,),))]


def test_control_a_queued_peer_message_is_no_operator_input() -> None:
    peer = protocol.PEER_MESSAGE_OPEN + " " + word()
    assert pending(ReplayFold(queue(protocol.ENQUEUE, peer))) == []


def test_control_a_queued_task_notification_is_no_operator_input() -> None:
    notice = picks.second(queued.NOT_OPERATOR_INPUT) + word()
    assert pending(ReplayFold(queue(protocol.ENQUEUE, notice))) == []


def test_control_a_message_absorbed_mid_turn_is_no_longer_waiting() -> None:
    message = word()
    fold = ReplayFold(
        queue(protocol.ENQUEUE, message), queue(protocol.REMOVE, message, reason=mid_turn.ABSORBED_MID_TURN)
    )
    assert pending(fold) == []


def test_must_drop_the_oldest_input_on_a_dequeue_naming_none_held() -> None:
    first, second = word(), word()
    fold = ReplayFold(queue(protocol.ENQUEUE, first), queue(protocol.ENQUEUE, second), queue(protocol.DEQUEUE, word()))
    assert pending(fold) == [second]


def test_must_empty_the_queue_on_a_pop_of_all() -> None:
    fold = ReplayFold(queue(protocol.ENQUEUE, word()), queue(protocol.POP_ALL, word()))
    assert pending(fold) == []


def test_control_a_removal_from_an_empty_queue_changes_nothing() -> None:
    assert pending(ReplayFold(queue(protocol.REMOVE, word()))) == []


def test_control_an_unknown_operation_changes_nothing() -> None:
    command = word()
    assert pending(ReplayFold(queue(protocol.ENQUEUE, command), queue(word(), command))) == [command]


def test_control_a_line_naming_no_queue_operation_is_skipped() -> None:
    assert pending(ReplayFold(json.dumps({protocol.CONTENT: word()}).encode())) == []


def test_control_a_queue_line_that_is_no_json_is_skipped() -> None:
    assert pending(ReplayFold(queued.QUEUE_RECORD + word().encode())) == []


def test_control_a_queue_line_of_another_type_is_skipped() -> None:
    line = json.dumps({protocol.TYPE: word(), protocol.CONTENT: protocol.QUEUE_OPERATION}).encode()
    assert pending(ReplayFold(line)) == []


def test_control_a_fold_holding_no_list_reads_nothing_pending() -> None:
    assert (
        queued.pending_input(folder(word()), None, lambda *arguments, **keywords: {queued.PENDING: word()}, word) == []
    )
