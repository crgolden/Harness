import os
import traceback
from datetime import UTC, datetime

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, RefusingAppends, bound, fake_adapters
from tests.words import folder, word


class Failing:
    def __init__(self, achieved: bool = False) -> None:
        self.met = achieved
        self.decisions: list[tuple[str, str, str]] = []
        self.errors: list[tuple[str, str, BaseException]] = []
        self.asked: list[handle.Session] = []

    def write_decision(self, root: str, session: str, signal: str) -> None:
        self.decisions.append((root, session, signal))

    def write_error(self, root: str, session: str, error: BaseException) -> None:
        self.errors.append((root, session, error))

    def achieved(self, transcript: handle.Session) -> bool:
        self.asked.append(transcript)
        return self.met

    def failure(self) -> check.Failure:
        return check.Failure(self.write_decision, self.write_error, self.achieved)


class Recorded:
    def __init__(self) -> None:
        self.errors: list[BaseException] = []

    def record(self, error: BaseException) -> None:
        self.errors.append(error)


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def test_must_name_the_error_of_a_stop_the_hook_failed_to_judge() -> None:
    failing, error = Failing(), LookupError(word())
    out = check.failed_stop(error, None, handle.EMPTY, None, failure=failing.failure())
    assert out == check.envelope(
        check.ERROR_SIGNAL, check.refused(check.FAILED_REASON, error=check.error_summary(error))
    )


def test_must_end_the_turn_of_a_failed_stop_whose_goal_was_met() -> None:
    failing, text = Failing(achieved=True), generated.text()
    payload = {protocol.LAST_ASSISTANT_MESSAGE: text}
    out = check.failed_stop(LookupError(word()), payload, handle.EMPTY, None, failure=failing.failure())
    assert out == check.envelope(check.GOAL_ACHIEVED_SIGNAL, None, text=text)


def test_must_log_the_failed_decision_and_its_error_under_the_state_root() -> None:
    failing, error, root, session = Failing(), LookupError(word()), folder(word()), word()
    check.failed_stop(error, {protocol.SESSION_ID: session}, handle.EMPTY, root, failure=failing.failure())
    decision = check.ERROR_DECISION_PREFIX + LookupError.__name__
    assert (failing.decisions, failing.errors) == ([(root, session, decision)], [(root, session, error)])


def test_control_a_failed_stop_with_no_state_root_logs_nothing() -> None:
    failing = Failing()
    check.failed_stop(LookupError(word()), {protocol.SESSION_ID: word()}, handle.EMPTY, None, failure=failing.failure())
    assert (failing.decisions, failing.errors) == ([], [])


def test_must_name_the_session_from_the_transcript_when_the_payload_names_none() -> None:
    failing, stem, root = Failing(), word(), folder(word())
    transcript = handle.named(folder(stem + os.extsep + word()))
    check.failed_stop(LookupError(word()), None, transcript, root, failure=failing.failure())
    assert picks.second(picks.first(failing.decisions)) == stem


def test_must_ask_the_goal_of_the_transcript_the_stop_failed_on() -> None:
    failing, path = Failing(), handle.named(folder(word()))
    check.failed_stop(LookupError(word()), None, path, None, failure=failing.failure())
    assert failing.asked == [path]


def test_must_log_the_live_failures_decision_and_error_through_the_handed_files() -> None:
    files, root, session, signal = FakeFiles(), folder(word()), word(), word()
    adapters = fake_adapters(files)
    live = check.process_failure(adapters)
    live.write_decision(root, session, signal)
    live.write_error(root, session, LookupError(word()))
    logged = (
        files.is_file(os.path.join(root, claude_temp.DECISIONS_LOG)),
        files.is_file(os.path.join(root, check.ERRORS_LOG)),
    )
    assert (logged, *bound(live.achieved)) == (
        (True, True),
        check.achieved_despite_error,
        dict(achieved=adapters, record=adapters.record),
    )


def test_must_end_a_failed_stop_whose_goal_was_met() -> None:
    record = list[BaseException]().append
    assert check.achieved_despite_error(handle.named(folder(word())), achieved=lambda _: True, record=record) is True


def test_control_an_unmet_goal_keeps_a_failed_stop_refused() -> None:
    record = list[BaseException]().append
    assert check.achieved_despite_error(handle.named(folder(word())), achieved=lambda _: False, record=record) is False


def test_must_keep_a_failed_stop_refused_and_record_when_the_goal_reader_fails() -> None:
    recorded, error = Recorded(), LookupError(word())

    def failing_reader(_: handle.Session) -> bool:
        raise error

    assert (
        check.achieved_despite_error(handle.named(folder(word())), achieved=failing_reader, record=recorded.record),
        recorded.errors,
    ) == (
        False,
        [error],
    )


def test_control_no_transcript_asks_no_goal() -> None:
    failing = Failing(achieved=True)
    assert (
        check.achieved_despite_error(handle.EMPTY, achieved=failing.achieved, record=list[BaseException]().append),
        failing.asked,
    ) == (False, [])


def test_must_log_a_decision_as_its_moment_session_and_signal() -> None:
    files, root, session, signal, at = FakeFiles(), folder(word()), word(), word(), moment()
    check.write_decision(root, session, signal, files=files, now=at, record=list[BaseException]().append)
    line = check.LOG_FIELD_JOIN.join((at.isoformat(), session, signal)) + text_lines.LINE_END
    assert files.read_text(os.path.join(root, claude_temp.DECISIONS_LOG)) == line


def test_must_append_each_decision_to_the_log() -> None:
    files, root, session, at = FakeFiles(), folder(word()), word(), moment()
    first, second = word(), word()
    check.write_decision(root, session, first, files=files, now=at, record=list[BaseException]().append)
    check.write_decision(root, session, second, files=files, now=at, record=list[BaseException]().append)
    logged = check.decision_line(at, session, first) + check.decision_line(at, session, second)
    assert files.read_text(os.path.join(root, claude_temp.DECISIONS_LOG)) == logged


def test_must_record_a_decision_that_could_not_be_logged() -> None:
    recorded = Recorded()
    check.write_decision(folder(word()), word(), word(), files=RefusingAppends(), now=moment(), record=recorded.record)
    assert [type(error) for error in recorded.errors] == [FileNotFoundError]


def test_must_log_an_error_with_its_head_line_and_its_trace() -> None:
    files, root, session, at, text = FakeFiles(), folder(word()), word(), moment(), word()
    error = LookupError(text)
    check.write_error(root, session, error, files=files, now=at, record=list[BaseException]().append)
    head = check.LOG_FIELD_JOIN.join((at.isoformat(), session, LookupError.__name__ + check.ERROR_JOIN + text))
    trace = "".join(traceback.format_exception(error))
    assert (
        files.read_text(os.path.join(root, check.ERRORS_LOG))
        == head + text_lines.LINE_END + trace + text_lines.LINE_END
    )


def test_must_cut_a_logged_error_at_its_width() -> None:
    files, root, session, at = FakeFiles(), folder(word()), word(), moment()
    kept = generated.lowercase_token(check.LOGGED_ERROR_WIDTH)
    check.write_error(
        root, session, LookupError(kept + word()), files=files, now=at, record=list[BaseException]().append
    )
    head = check.LOG_FIELD_JOIN.join((at.isoformat(), session, LookupError.__name__ + check.ERROR_JOIN + kept))
    assert files.read_text(os.path.join(root, check.ERRORS_LOG)).startswith(head + text_lines.LINE_END)


def test_must_record_an_error_that_could_not_be_logged() -> None:
    recorded = Recorded()
    check.write_error(
        folder(word()), word(), LookupError(word()), files=RefusingAppends(), now=moment(), record=recorded.record
    )
    assert [type(error) for error in recorded.errors] == [FileNotFoundError]
