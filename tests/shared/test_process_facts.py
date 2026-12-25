from datetime import timedelta

from harness.shared import plain_words, process_facts
from harness.testing import generated

RUNNING = process_facts.Liveness(opened=True, access_denied=False, active=True)


def live_state() -> str:
    return generated.lowercase_token()


def stat_line(name: str, state: str) -> str:
    return f"{generated.number()} ({name}) {state} {generated.number()} {generated.number()}"


def test_must_read_a_delivered_signal_to_a_process_in_any_other_state_as_running() -> None:
    line = stat_line(generated.lowercase_token(), live_state())
    assert process_facts.liveness(process_facts.SIGNAL_DELIVERED, line) == RUNNING


def test_must_read_a_zombie_and_a_dead_process_as_opened_but_not_active() -> None:
    gone = process_facts.Liveness(opened=True, access_denied=False, active=False)
    states = (process_facts.ZOMBIE_STATE, process_facts.DEAD_STATE)
    lines = [stat_line(generated.lowercase_token(), state) for state in states]
    assert [process_facts.liveness(process_facts.SIGNAL_DELIVERED, line) for line in lines] == [gone, gone]


def test_control_a_name_holding_a_parenthesis_and_a_gone_state_reads_the_state_after_it() -> None:
    name = f"{generated.lowercase_token()}) {process_facts.ZOMBIE_STATE} {generated.lowercase_token()}"
    assert process_facts.liveness(process_facts.SIGNAL_DELIVERED, stat_line(name, live_state())) == RUNNING


def test_must_read_a_delivered_signal_with_no_stat_file_as_running() -> None:
    assert process_facts.liveness(process_facts.SIGNAL_DELIVERED, None) == RUNNING


def test_must_read_a_refused_signal_as_access_denied() -> None:
    expected = process_facts.Liveness(opened=False, access_denied=True, active=False)
    assert process_facts.liveness(process_facts.SIGNAL_REFUSED, None) == expected


def test_must_read_no_process_as_unopened() -> None:
    expected = process_facts.Liveness(opened=False, access_denied=False, active=False)
    line = stat_line(generated.lowercase_token(), live_state())
    assert process_facts.liveness(process_facts.SIGNAL_NO_PROCESS, line) == expected


def test_must_read_no_state_from_a_stat_line_ending_at_the_name() -> None:
    assert process_facts.run_state(f"{generated.number()} ({generated.lowercase_token()})") is None


def timed_line(ticks: int) -> str:
    fields = [live_state()]
    fields += [str(generated.number()) for _ in range(process_facts.START_TICKS_FIELD - len(fields))]
    return f"{generated.number()} ({generated.lowercase_token()}) {plain_words.SPACE.join([*fields, str(ticks)])}"


def test_must_read_an_age_as_the_uptime_past_the_start_ticks() -> None:
    rate, started, age = generated.number(), generated.number(), generated.number()
    uptime = f"{started + age} {generated.number()}"
    assert process_facts.age_from_proc(timed_line(started * rate), uptime, rate) == age


def test_control_a_stat_line_with_no_start_or_no_uptime_reads_no_age() -> None:
    rate, uptime = generated.number(), str(generated.number())
    short = stat_line(generated.lowercase_token(), live_state())
    found = [
        process_facts.age_from_proc(short, uptime, rate),
        process_facts.age_from_proc(None, uptime, rate),
        process_facts.age_from_proc(timed_line(generated.number()), None, rate),
    ]
    assert found == [None] * len(found)


def test_must_read_each_form_of_an_elapsed_time() -> None:
    days, hours, minutes, seconds = (generated.number() for _ in process_facts.RE_ELAPSED.groupindex)
    short = timedelta(minutes=minutes, seconds=seconds)
    longer = short + timedelta(hours=hours)
    forms = (f" {minutes}:{seconds}\n", f"{hours}:{minutes}:{seconds}", f"{days}-{hours}:{minutes}:{seconds}")
    assert [process_facts.age_from_elapsed(form) for form in forms] == [
        short.total_seconds(),
        longer.total_seconds(),
        (longer + timedelta(days=days)).total_seconds(),
    ]


def test_control_text_that_is_no_elapsed_time_reads_no_age() -> None:
    texts = (None, generated.blank(), generated.lowercase_token())
    assert [process_facts.age_from_elapsed(text) for text in texts] == [None] * len(texts)


def test_must_signal_only_a_positive_pid() -> None:
    pids = (process_facts.NO_PROCESS, -generated.number(), generated.number())
    assert [process_facts.may_signal(pid) for pid in pids] == [False, False, True]
