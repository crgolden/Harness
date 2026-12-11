import os
import sys
from datetime import UTC, datetime

from harness.shared import hook_errors
from harness.testing import generated
from tests.fakes import FakeFiles, RefusingFolders

HANDLER_HEAD = """try:
    {call}()
except {caught}:
"""
BARE_HANDLER_HEAD = """try:
    {call}()
except:
"""
PASS_BODY = """    pass
"""
RAISE_BODY = """    raise
"""
RETURN_NONE_BODY = """    return None
"""
CALL_BODY = """    {function}({argument})
"""
ASSIGN_BODY = """    {target} = {name}
"""
BOUND_HANDLER_HEAD = """try:
    {call}()
except {caught} as {name}:
"""
TUPLE_HANDLER_HEAD = """try:
    {call}()
except ({first}, {second}) as {name}:
"""


def raised[E: BaseException](error: E) -> E:
    try:
        raise error
    except type(error) as caught:
        return caught


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def occasion(when: datetime) -> hook_errors.Occasion:
    return hook_errors.Occasion(when, generated.number(), generated.text())


def day_log(root: str, when: datetime) -> str:
    return os.path.join(root, hook_errors.FOLDER, hook_errors.HOOK_ERRORS_LOG.format(when.strftime(hook_errors.Y_M_D)))


def test_must_keep_one_log_file_per_utc_day_under_the_root() -> None:
    root, when = generated.lowercase_token(), moment()
    assert hook_errors.log_path(when, root) == day_log(root, when)


def test_must_move_the_log_root_to_the_folder_the_variable_names() -> None:
    root = generated.lowercase_token()
    assert hook_errors.log_root_in({hook_errors.ROOT_VARIABLE: root}, generated.lowercase_token()) == root


def test_control_with_no_variable_the_log_root_is_the_account_root() -> None:
    account = generated.lowercase_token()
    assert hook_errors.log_root_in({}, account) == account


def test_must_summarize_an_exception_by_its_type_and_message() -> None:
    message = generated.text()
    expected = hook_errors.SUMMARY.format(kind=ValueError.__name__, message=message)
    assert hook_errors.summary(ValueError(message)) == expected


def test_control_an_exception_with_no_message_is_summarized_by_its_type_alone() -> None:
    assert hook_errors.summary(KeyboardInterrupt()) == KeyboardInterrupt.__name__


def test_must_place_a_raised_exception_at_the_frame_holding_the_try() -> None:
    error = raised(RuntimeError(generated.text()))
    assert error.__traceback__ is not None
    expected = hook_errors.CAUGHT_AT.format(
        file=os.path.basename(__file__), line=error.__traceback__.tb_lineno, name=raised.__name__
    )
    assert hook_errors.caught_at(error) == expected


def test_control_an_exception_never_raised_is_placed_at_the_frame_the_depth_names() -> None:
    def caller() -> tuple[str, int]:
        return hook_errors.caught_at(RuntimeError(), depth=hook_errors.CALLER_DEPTH), sys._getframe().f_lineno

    found, line = caller()
    assert found == hook_errors.CAUGHT_AT.format(file=os.path.basename(__file__), line=line, name=caller.__name__)


def test_must_append_the_entry_and_return_the_summary() -> None:
    files, root, when, message = FakeFiles(), generated.lowercase_token(), moment(), generated.text()
    error, place = raised(LookupError(message)), occasion(when)
    returned = hook_errors.record_with(error, files, root, place)
    assert (returned, files.read_text(day_log(root, when))) == (
        hook_errors.summary(error),
        hook_errors.entry(error, place),
    )


def test_must_start_the_entry_with_its_moment_process_and_place() -> None:
    error, place = raised(LookupError(generated.text())), occasion(moment())
    expected = hook_errors.ENTRY_HEAD.format(
        at=place.moment.isoformat(), pid=place.pid, caught=place.caught, summary=hook_errors.summary(error)
    )
    assert hook_errors.entry(error, place).startswith(expected)


def test_control_a_second_record_appends_after_the_first() -> None:
    files, root, when = FakeFiles(), generated.lowercase_token(), moment()
    first, second = raised(ValueError(generated.text())), raised(ValueError(generated.text()))
    first_place, second_place = occasion(when), occasion(when)
    hook_errors.record_with(first, files, root, first_place)
    hook_errors.record_with(second, files, root, second_place)
    assert files.read_text(day_log(root, when)) == hook_errors.entry(first, first_place) + hook_errors.entry(
        second, second_place
    )


def test_must_name_why_when_the_log_cannot_be_written() -> None:
    root, when, error = generated.lowercase_token(), moment(), raised(ValueError(generated.text()))
    path = day_log(root, when)
    why = hook_errors.summary(NotADirectoryError(os.path.dirname(path)))
    assert hook_errors.record_with(error, RefusingFolders(), root, occasion(when)) == hook_errors.NOT_LOGGED.format(
        summary=hook_errors.summary(error), path=path, why=why
    )


def head(caught: str) -> str:
    return HANDLER_HEAD.format(call=generated.lowercase_token(), caught=caught)


def bound(name: str) -> str:
    return BOUND_HANDLER_HEAD.format(call=generated.lowercase_token(), caught=Exception.__name__, name=name)


def called(function: str, argument: str) -> str:
    return CALL_BODY.format(function=function, argument=argument)


def test_must_find_a_broad_handler_that_passes() -> None:
    opened = head(Exception.__name__)
    assert hook_errors.unrecorded_handlers(opened + PASS_BODY) == [len(opened.splitlines())]


def test_must_find_a_bare_except() -> None:
    opened = BARE_HANDLER_HEAD.format(call=generated.lowercase_token())
    assert hook_errors.unrecorded_handlers(opened + PASS_BODY) == [len(opened.splitlines())]


def test_must_find_a_handler_of_base_exception() -> None:
    opened = head(BaseException.__name__)
    assert hook_errors.unrecorded_handlers(opened + PASS_BODY) == [len(opened.splitlines())]


def test_must_find_exception_inside_a_tuple() -> None:
    opened = TUPLE_HANDLER_HEAD.format(
        call=generated.lowercase_token(),
        first=ValueError.__name__,
        second=Exception.__name__,
        name=generated.lowercase_token(),
    )
    assert hook_errors.unrecorded_handlers(opened + PASS_BODY) == [len(opened.splitlines())]


def test_must_find_a_bound_exception_never_used() -> None:
    opened = bound(generated.lowercase_token())
    assert hook_errors.unrecorded_handlers(opened + RETURN_NONE_BODY) == [len(opened.splitlines())]


def test_must_find_a_handler_recording_another_name() -> None:
    opened = bound(generated.lowercase_token())
    body = called(generated.lowercase_token(), generated.uppercase_token())
    assert hook_errors.unrecorded_handlers(opened + body) == [len(opened.splitlines())]


def test_control_a_handler_recording_its_exception_is_not_found() -> None:
    name = generated.lowercase_token()
    assert hook_errors.unrecorded_handlers(bound(name) + called(generated.lowercase_token(), name)) == []


def test_control_a_handler_handing_its_exception_on_is_not_found() -> None:
    name = generated.lowercase_token()
    body = ASSIGN_BODY.format(target=generated.uppercase_token(), name=name)
    assert hook_errors.unrecorded_handlers(bound(name) + body) == []


def test_control_a_handler_that_raises_again_is_not_found() -> None:
    assert hook_errors.unrecorded_handlers(head(Exception.__name__) + RAISE_BODY) == []


def test_control_a_narrow_handler_is_not_found() -> None:
    assert hook_errors.unrecorded_handlers(head(ValueError.__name__) + PASS_BODY) == []


def test_must_find_every_broad_handler_in_line_order() -> None:
    first = head(Exception.__name__)
    second = first + PASS_BODY + head(Exception.__name__)
    found = hook_errors.unrecorded_handlers(second + PASS_BODY)
    assert found == [len(first.splitlines()), len(second.splitlines())]


class Bundle:
    def __init__(self) -> None:
        self.recorded: list[BaseException] = []

    def record(self, error: BaseException) -> None:
        self.recorded.append(error)


def test_must_record_through_the_bundle_a_caller_handed_in() -> None:
    bundle, error = Bundle(), RuntimeError(generated.text())
    hook_errors.record_through(bundle, error)
    assert bundle.recorded == [error]
