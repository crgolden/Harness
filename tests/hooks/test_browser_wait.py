import os
from collections.abc import Callable

import pytest

from harness.hooks import browser_wait
from harness.hooks import gate_cadence_check as check
from harness.shared import messages, plain_words, utc_marks
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import ASSIGN, CLOSE_CALL, DOT, OPEN_CALL, Bench, call, source
from tests.words import line, quoted, word

BLOCK_OPEN = "{"
BLOCK_CLOSE = "}"
ARROW = "=>"
BELOW = "<"
COLON = ":"
EQUALS = "="
ELEMENT = "#"
LINE_COMMENT = "//"
COMMENT_OPEN = "/*"
COMMENT_CLOSE = "*/"
STATEMENT_END = ";"
MILLISECONDS = int(utc_marks.MILLISECONDS_PER_SECOND)
WHILE, FOR = browser_wait.LOOP_WORDS
CLOCK = picks.first(browser_wait.CLOCK_READS)


def milliseconds(seconds: int) -> str:
    return str(seconds * MILLISECONDS)


def waited(*lines: str) -> str | None:
    return browser_wait.wait_call(source(*lines))


def step() -> str:
    return line(word() + DOT + call(word(), quoted(ELEMENT + word())))


def page_wait(limit: str) -> str:
    options = line(BLOCK_OPEN, browser_wait.TIMEOUT_FIELD + COLON, limit, BLOCK_CLOSE)
    return word() + DOT + call(browser_wait.PAGE_WAIT, quoted(ELEMENT + word()), options)


def pause(amount: str) -> str:
    return word() + DOT + call(browser_wait.FIXED_PAUSE, amount)


def timer(amount: str) -> str:
    callback = line(call(word(), word(), word()), ARROW, call(word(), word(), word()))
    return call(browser_wait.TIMER, callback, amount)


def loop(word_of_loop: str, condition: str, *body: str) -> list[str]:
    return [line(word_of_loop, OPEN_CALL + condition + CLOSE_CALL, BLOCK_OPEN), *body, BLOCK_CLOSE]


def counted_loop(*body: str) -> list[str]:
    return loop(FOR, line(word(), word(), word()), *body)


def until_deadline(clock: str = CLOCK) -> str:
    return line(call(clock), BELOW, word())


def short() -> int:
    return generated.at_most(browser_wait.SETTLE_PAUSE_SECONDS)


def past_short() -> int:
    return generated.above(browser_wait.SETTLE_PAUSE_SECONDS)


def within_page_wait() -> int:
    return generated.at_most(browser_wait.LONGEST_PAGE_WAIT_SECONDS)


def browser_script() -> str:
    return generated.file_name(generated.extension())


def browser_command(path: str, joined: str = EQUALS) -> str:
    return line(browser_wait.BROWSER_CLI, word(), browser_wait.SCRIPT_OPTION + joined + path)


def refusal(path: str, wait: str) -> messages.Text:
    return messages.text(
        check.BROWSER_WAIT_REASON,
        script=os.path.basename(path),
        call=wait,
        page_seconds=browser_wait.LONGEST_PAGE_WAIT_SECONDS,
        settle_seconds=browser_wait.SETTLE_PAUSE_SECONDS,
    )


@pytest.mark.parametrize("loop_word", browser_wait.LOOP_WORDS)
@pytest.mark.parametrize("clock", browser_wait.CLOCK_READS)
def test_must_find_a_loop_on_the_clock(loop_word: str, clock: str) -> None:
    assert waited(step(), *loop(loop_word, until_deadline(clock), step())) is not None


@pytest.mark.parametrize("condition", browser_wait.ENDLESS_CONDITIONS)
def test_must_find_an_endless_loop_that_waits_for_the_page(condition: str) -> None:
    assert waited(*loop(WHILE, condition, page_wait(milliseconds(within_page_wait())))) is not None


def test_must_find_an_endless_counting_loop_that_waits_for_the_page() -> None:
    endless = STATEMENT_END + STATEMENT_END
    assert waited(*loop(FOR, endless, page_wait(milliseconds(within_page_wait())))) is not None


@pytest.mark.parametrize("condition", browser_wait.ENDLESS_CONDITIONS)
def test_control_an_endless_loop_that_waits_for_nothing_is_no_wait(condition: str) -> None:
    assert waited(*loop(WHILE, condition, step())) is None


def test_must_find_a_fixed_pause_past_the_settle_bound() -> None:
    assert waited(step(), pause(milliseconds(past_short())), step()) is not None


def test_control_a_short_fixed_pause_outside_a_loop_is_no_wait() -> None:
    assert waited(step(), pause(milliseconds(short())), step(), pause(milliseconds(short()))) is None


def test_must_find_a_fixed_pause_whose_length_is_read_at_run_time() -> None:
    assert waited(step(), pause(word())) is not None


def test_must_find_a_short_fixed_pause_in_a_loop() -> None:
    assert waited(*counted_loop(step(), pause(milliseconds(short())))) is not None


def test_must_find_a_timer_past_the_settle_bound() -> None:
    assert waited(timer(milliseconds(past_short()))) is not None


def test_control_a_short_timer_whose_callback_holds_commas_is_no_wait() -> None:
    assert waited(timer(milliseconds(short()))) is None


def test_must_find_a_timer_whose_length_is_read_at_run_time() -> None:
    assert waited(timer(word())) is not None


def test_must_find_a_page_wait_past_the_longest_allowed() -> None:
    past = generated.above(browser_wait.LONGEST_PAGE_WAIT_SECONDS)
    assert waited(page_wait(milliseconds(past))) is not None


def test_must_find_a_page_wait_whose_limit_is_written_as_a_product() -> None:
    minutes = line(
        str(generated.above(MILLISECONDS)),
        browser_wait.MULTIPLY,
        str(browser_wait.LONGEST_PAGE_WAIT_SECONDS),
        browser_wait.MULTIPLY,
        str(MILLISECONDS),
    )
    assert waited(page_wait(minutes)) is not None


def test_must_find_a_page_wait_with_no_limit() -> None:
    assert waited(page_wait(str(browser_wait.NO_LIMIT))) is not None


def test_control_a_page_wait_within_the_longest_allowed_is_no_wait() -> None:
    assert waited(step(), page_wait(milliseconds(browser_wait.LONGEST_PAGE_WAIT_SECONDS)), step()) is None


def test_control_a_page_wait_for_each_of_several_pages_is_no_wait() -> None:
    assert waited(*counted_loop(step(), page_wait(milliseconds(within_page_wait())))) is None


def test_control_a_clock_read_that_only_times_a_step_is_no_wait() -> None:
    assert waited(word() + ASSIGN + call(CLOCK), step(), call(word(), call(CLOCK))) is None


def test_control_a_wait_named_in_a_comment_is_no_wait() -> None:
    wait = pause(milliseconds(past_short()))
    assert waited(line(LINE_COMMENT, wait), line(COMMENT_OPEN, wait, COMMENT_CLOSE), step()) is None


def test_must_refuse_a_browser_script_that_watches_a_page_until_a_deadline() -> None:
    bench = Bench()
    change = word() + ASSIGN + page_wait(milliseconds(within_page_wait()))
    lines = [step(), *loop(WHILE, until_deadline(), change), step()]
    path = bench.script(browser_script(), *lines)
    found = waited(*lines)
    assert found is not None
    reason = check.script_abuse(browser_command(path), bench.workspace, cadence=bench.cadence)
    assert reason == refusal(path, found)


@pytest.mark.parametrize("joined", [EQUALS, plain_words.SPACE])
@pytest.mark.parametrize("written", [str, quoted])
def test_must_open_a_browser_script_however_its_path_is_given(joined: str, written: Callable[[str], str]) -> None:
    bench = Bench()
    path = bench.script(browser_script(), pause(word()))
    command = browser_command(written(path), joined)
    assert check.script_abuse(command, bench.workspace, cadence=bench.cadence) is not None


def test_control_an_ordinary_browser_test_runs() -> None:
    bench = Bench()
    wait = page_wait(milliseconds(within_page_wait()))
    path = bench.script(browser_script(), step(), wait, step())
    assert check.script_abuse(browser_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_reviewed_browser_script_is_its_own_repos_judgment() -> None:
    bench = Bench()
    path = bench.script(browser_script(), pause(word()))
    bench.reviewed_paths.add(path)
    assert check.script_abuse(browser_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_browser_script_that_is_not_there_is_left_to_the_browser() -> None:
    bench = Bench()
    path = browser_script()
    assert check.script_abuse(browser_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_browser_command_with_no_script_names_none() -> None:
    assert browser_wait.script_path(line(browser_wait.BROWSER_CLI, word())) is None
