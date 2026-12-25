import dataclasses
import json
import os
import re
import types
from datetime import UTC, datetime, timedelta, timezone

import pytest

from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, messages, process_liveness, stop_tokens, text_lines, utc_marks
from harness.skills.hook_status import hook_status
from harness.testing import generated
from tests import picks
from tests.skills.hook_status.hook_status_bench import (
    REFUSED,
    Bench,
    exited,
    moment,
    peer_tag,
    place,
    running,
)


def labelled_module(name: str, value: object) -> types.SimpleNamespace:
    return types.SimpleNamespace(**{name: value})


def placeholder() -> str:
    return f"{{{generated.lowercase_token()}}}"


def test_must_read_the_profile_and_machine_from_the_environment() -> None:
    profile, machine = place(), generated.uppercase_token()
    workspace, stop_state, slot, quarantine = place(), place(), place(), place()
    environ = {env_names.USERPROFILE: profile, env_names.COMPUTERNAME: machine}
    config = os.path.join(profile, claude_temp.CLAUDE_FOLDER)
    assert hook_status.places(environ, workspace, stop_state, slot, quarantine) == hook_status.Places(
        profile=profile,
        machine=machine,
        registry=os.path.join(config, protocol.SESSIONS_FOLDER),
        projects=os.path.join(config, protocol.PROJECTS_FOLDER),
        workspace=workspace,
        stop_state=stop_state,
        slot=slot,
        quarantine=quarantine,
    )


def test_must_show_the_projects_folder_under_the_configured_folder() -> None:
    config = place()
    environ = {env_names.USERPROFILE: place(), protocol.CONFIG_DIR_ENV: config}
    places = hook_status.places(environ, place(), place(), place(), place())
    assert places.projects == os.path.join(config, protocol.PROJECTS_FOLDER)


def test_must_read_the_registry_under_the_configured_folder() -> None:
    config = place()
    environ = {env_names.USERPROFILE: place(), protocol.CONFIG_DIR_ENV: config}
    places = hook_status.places(environ, place(), place(), place(), place())
    assert places.registry == os.path.join(config, protocol.SESSIONS_FOLDER)


def test_must_name_the_machine_unknown_when_the_environment_names_a_blank_one() -> None:
    environ = {env_names.USERPROFILE: place(), env_names.COMPUTERNAME: generated.blank()}
    assert hook_status.places(environ, place(), place(), place(), place()).machine == hook_status.UNKNOWN_MACHINE


def test_must_name_no_machine_unknown_when_its_name_is_unset() -> None:
    environ = {env_names.USERPROFILE: place()}
    assert hook_status.places(environ, place(), place(), place(), place()).machine == hook_status.UNKNOWN_MACHINE


def test_must_read_every_hook_table_row_in_order() -> None:
    rows = [{generated.lowercase_token(): generated.text()}, {generated.lowercase_token(): generated.text()}]
    assert hook_status.hook_table(json.dumps(rows)) == tuple(rows)


def test_must_read_each_diagram_from_its_own_file_titled_in_order() -> None:
    bench, where = Bench(), place()
    first, second, third = generated.text(), generated.text(), generated.text()
    (one, one_file), (two, two_file), (three, three_file) = hook_status.DIAGRAMS
    bench.files.write_text(os.path.join(where, one_file), first + text_lines.LINE_END)
    bench.files.write_text(os.path.join(where, two_file), second + text_lines.LINE_END)
    bench.files.write_text(os.path.join(where, three_file), third + text_lines.LINE_END)
    assert hook_status.diagrams(where, bench.files) == ((one, first), (two, second), (three, third))


@pytest.mark.parametrize("diagram", hook_status.DIAGRAMS)
def test_must_fail_naming_a_diagram_file_that_is_missing(diagram: tuple[str, ...]) -> None:
    bench, where = Bench(), place()
    _, name = diagram
    (_, one_file), (_, two_file), (_, three_file) = hook_status.DIAGRAMS
    bench.files.write_text(os.path.join(where, one_file), generated.text())
    bench.files.write_text(os.path.join(where, two_file), generated.text())
    bench.files.write_text(os.path.join(where, three_file), generated.text())
    bench.files.remove(os.path.join(where, name))
    with pytest.raises(FileNotFoundError, match=re.escape(name)):
        hook_status.diagrams(where, bench.files)


def test_must_read_milliseconds_since_the_epoch_as_utc() -> None:
    millis = generated.number()
    assert hook_status.parse_time(millis) == datetime.fromtimestamp(millis / utc_marks.MILLISECONDS_PER_SECOND, tz=UTC)


def test_must_read_no_value_as_no_time() -> None:
    assert hook_status.parse_time(None) is None


def test_must_read_unparsable_text_as_no_time() -> None:
    assert hook_status.parse_time(generated.text()) is None


def test_must_read_a_list_as_no_time() -> None:
    assert hook_status.parse_time([moment().isoformat()]) is None


def test_must_read_a_naive_time_as_utc() -> None:
    at = moment()
    assert hook_status.parse_time(at.replace(tzinfo=None).isoformat()) == at


def test_control_an_offset_time_keeps_its_offset() -> None:
    offset = timedelta(seconds=hook_status.HOUR)
    parsed = hook_status.parse_time(moment().astimezone(timezone(offset)).isoformat())
    assert parsed is not None
    assert parsed.utcoffset() == offset


def test_must_say_a_moment_in_the_future_is_no_seconds_old() -> None:
    now = moment()
    assert hook_status.age_text(now + timedelta(seconds=generated.number()), now) == hook_status.AGE_SECONDS.format(
        hook_status.NO_AGE
    )


def test_must_say_an_age_under_a_minute_in_seconds() -> None:
    now, seconds = moment(), generated.number(largest=hook_status.MINUTE)
    assert hook_status.age_text(now - timedelta(seconds=seconds), now) == hook_status.AGE_SECONDS.format(seconds)


def test_must_say_an_age_under_an_hour_in_minutes() -> None:
    now, minutes = moment(), generated.positive_below(hook_status.MINUTE)
    age = timedelta(minutes=minutes, seconds=generated.natural_below(hook_status.MINUTE))
    assert hook_status.age_text(now - age, now) == hook_status.AGE_MINUTES.format(minutes)


def test_must_say_an_age_under_a_day_in_hours_and_minutes() -> None:
    now = moment()
    hours, minutes = (
        generated.positive_below(hook_status.DAY // hook_status.HOUR),
        generated.natural_below(hook_status.MINUTE),
    )
    age = timedelta(hours=hours, minutes=minutes)
    assert hook_status.age_text(now - age, now) == hook_status.AGE_HOURS.format(hours, minutes)


def test_must_say_an_age_of_a_day_or_more_in_days() -> None:
    now, days = moment(), generated.positive_below(generated.LARGEST_NUMBER)
    assert hook_status.age_text(now - timedelta(days=days), now) == hook_status.AGE_DAYS.format(days)


def test_control_no_moment_has_an_unknown_age() -> None:
    assert hook_status.age_text(None, moment()) == hook_status.AGE_UNKNOWN


def test_must_judge_the_recorded_process_running() -> None:
    bench, pid, created = Bench(), generated.number(), generated.number()
    bench.processes[pid] = running(created)
    assert hook_status.process_running(pid, str(created), bench.status()) is True


def test_must_judge_a_process_with_no_recorded_start_running() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = running(generated.number())
    assert hook_status.process_running(pid, None, bench.status()) is True


def test_must_judge_a_blank_recorded_start_as_none() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = running(generated.number())
    assert hook_status.process_running(pid, generated.blank(), bench.status()) is True


def test_must_judge_a_process_of_another_creation_time_a_different_process() -> None:
    bench, pid, created = Bench(), generated.number(), generated.number()
    bench.processes[pid] = running(created + generated.number())
    assert hook_status.process_running(pid, str(created), bench.status()) is False


def test_must_judge_a_process_begun_after_its_entry_was_written_a_different_process() -> None:
    bench, pid, updated = Bench(), generated.number(), generated.number()
    written = process_liveness.written_at(updated)
    assert written is not None
    later = written + process_liveness.START_RESOLUTION_SECONDS + generated.number()
    bench.processes[pid] = dataclasses.replace(running(), began=later)
    assert hook_status.process_running(pid, None, bench.status(), updated) is False


def test_control_a_process_begun_before_its_entry_was_written_is_running() -> None:
    bench, pid, updated = Bench(), generated.number(), generated.number()
    written = process_liveness.written_at(updated)
    assert written is not None
    bench.processes[pid] = dataclasses.replace(running(), began=written - generated.number())
    assert hook_status.process_running(pid, None, bench.status(), updated) is True


def test_control_a_creation_time_the_table_cannot_read_is_not_compared() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = running()
    assert hook_status.process_running(pid, str(generated.number()), bench.status()) is True


def test_must_judge_an_exited_process_not_running() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = exited()
    assert hook_status.process_running(pid, None, bench.status()) is False


def test_must_judge_a_process_whose_open_is_refused_as_access_denied_running() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = REFUSED
    assert hook_status.process_running(pid, None, bench.status()) is True


def test_must_judge_a_pid_that_cannot_be_opened_not_running() -> None:
    assert hook_status.process_running(generated.number(), None, Bench().status()) is False


def test_must_judge_a_pid_that_is_no_integer_not_running() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = running()
    assert hook_status.process_running(str(pid), None, bench.status()) is False


def test_must_judge_pid_zero_not_running() -> None:
    bench = Bench()
    bench.processes[hook_status.NO_PID] = running()
    assert hook_status.process_running(hook_status.NO_PID, None, bench.status()) is False


def test_must_judge_a_process_on_another_platform_by_its_status() -> None:
    bench, pid = Bench(), generated.number()
    bench.processes[pid] = running()
    bench.platform = generated.lowercase_token()
    assert (
        hook_status.process_running(pid, None, bench.status()),
        hook_status.process_running(pid + generated.number(), None, bench.status()),
    ) == (True, False)


def test_must_spell_a_session_id_in_its_canonical_form() -> None:
    session_id = generated.session_id()
    assert hook_status.session_uuid(session_id.upper()) == session_id


def test_must_read_an_id_that_is_no_uuid_as_none() -> None:
    assert hook_status.session_uuid(os.path.join(os.pardir, generated.session_id())) is None


def test_must_keep_a_registry_entry_with_its_session_id_in_canonical_form() -> None:
    bench, session_id = Bench(), generated.session_id()
    entry = bench.register(session_id.upper(), generated.number())
    assert hook_status.registry_entries(bench.status()) == [{**entry, protocol.REGISTRY_SESSION_ID: session_id}]


def test_must_drop_a_registry_entry_whose_session_id_names_a_path() -> None:
    bench = Bench()
    bench.register(os.path.join(os.pardir, os.pardir, generated.session_id()), generated.number())
    assert hook_status.registry_entries(bench.status()) == []


def test_must_read_the_first_line_that_holds_text_stripped() -> None:
    text = generated.text()
    assert (
        hook_status.first_line(
            text_lines.LINE_END.join((generated.blank(), generated.blank() + text, generated.text()))
        )
        == text
    )


def test_must_cut_a_first_line_past_its_limit_with_an_ellipsis() -> None:
    text = generated.lowercase_token(hook_status.LINE_LIMIT + generated.count())
    assert hook_status.first_line(text) == text[: hook_status.LINE_LIMIT] + hook_status.ELLIPSIS


def test_control_a_first_line_at_its_limit_is_whole() -> None:
    text = generated.lowercase_token(hook_status.LINE_LIMIT)
    assert hook_status.first_line(text) == text


def test_must_read_no_text_as_no_first_line() -> None:
    assert hook_status.first_line(None) is None


def test_must_read_blank_lines_alone_as_no_first_line() -> None:
    assert hook_status.first_line(text_lines.LINE_END.join((generated.blank(), generated.blank()))) is None


def test_must_sign_a_check_with_its_reason_constant() -> None:
    label, literal = generated.text(), generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS)
    module = labelled_module(generated.uppercase_token() + stop_tokens.REASON_SUFFIX, literal)
    assert hook_status.module_signatures(label, module, {}) == [(label, literal)]


@pytest.mark.parametrize("reason_name", hook_status.REASON_NAMES)
def test_must_sign_a_template_by_its_longest_literal_run(reason_name: str) -> None:
    label, literal = generated.text(), generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS)
    template = placeholder() + generated.letter() + placeholder() + literal + placeholder()
    module = labelled_module(reason_name, template)
    assert hook_status.module_signatures(label, module, {}) == [(label, literal)]


@pytest.mark.parametrize("reason_name", hook_status.REASON_NAMES)
def test_must_sign_a_reason_of_several_lines_by_its_longest_line(reason_name: str) -> None:
    label, literal = generated.text(), generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS)
    module = labelled_module(reason_name, generated.letter() + text_lines.LINE_END + literal)
    assert hook_status.module_signatures(label, module, {}) == [(label, literal)]


def test_must_sign_a_message_reason_by_its_override() -> None:
    label, name = generated.text(), generated.uppercase_token() + stop_tokens.REASON_SUFFIX
    default = messages.Message(generated.lowercase_token(), generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS))
    override = generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS)
    module = labelled_module(name, default)
    assert hook_status.module_signatures(label, module, {default.key: override}) == [(label, override)]


def test_control_an_override_whose_slots_differ_keeps_the_default_signature() -> None:
    label, name = generated.text(), generated.uppercase_token() + stop_tokens.REASON_SUFFIX
    literal = generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS)
    default = messages.Message(generated.lowercase_token(), literal)
    override = generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS) + placeholder()
    module = labelled_module(name, default)
    assert hook_status.module_signatures(label, module, {default.key: override}) == [(label, literal)]


@pytest.mark.parametrize("reason_name", hook_status.REASON_NAMES)
def test_control_a_reason_shorter_than_a_signature_signs_nothing(reason_name: str) -> None:
    literal = generated.lowercase_token(generated.positive_below(hook_status.SIGNATURE_MIN_CHARS))
    module = labelled_module(reason_name, literal)
    assert hook_status.module_signatures(generated.text(), module, {}) == []


def test_control_a_reason_that_is_no_string_signs_nothing() -> None:
    module = labelled_module(generated.uppercase_token() + stop_tokens.REASON_SUFFIX, generated.number())
    assert hook_status.module_signatures(generated.text(), module, {}) == []


def test_control_a_constant_that_names_no_reason_signs_nothing() -> None:
    module = labelled_module(generated.uppercase_token(), generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS))
    assert hook_status.module_signatures(generated.text(), module, {}) == []


def test_must_sign_every_check_module_in_the_order_they_are_listed() -> None:
    literal = generated.lowercase_token(hook_status.SIGNATURE_MIN_CHARS)
    modules = dict.fromkeys(hook_status.CHECK_MODULES, labelled_module(picks.first(hook_status.REASON_NAMES), literal))
    labels = tuple(hook_status.CHECK_MODULES.values())
    signatures = hook_status.load_signatures(modules, {})
    assert (len(signatures), picks.first(signatures), picks.last(signatures)) == (
        len(labels),
        (picks.first(labels), literal),
        (picks.last(labels), literal),
    )


def test_must_name_the_check_whose_reason_a_denial_carries() -> None:
    label, literal = generated.text(), generated.text()
    reason = generated.text() + literal + generated.text()
    assert hook_status.check_for_reason(reason, [(generated.text(), generated.text()), (label, literal)]) == label


def test_must_name_the_first_check_when_a_reason_carries_two() -> None:
    first, second = (generated.text(), generated.text()), (generated.text(), generated.text())
    assert hook_status.check_for_reason(picks.second(first) + picks.second(second), [first, second]) == picks.first(
        first
    )


def test_control_a_reason_no_check_wrote_names_no_check() -> None:
    assert hook_status.check_for_reason(generated.text(), [(generated.text(), generated.text())]) is None


def test_must_name_the_peer_a_cross_session_message_carries() -> None:
    name = generated.lowercase_token()
    assert hook_status.peer_name(peer_tag(name, generated.text())) == name


def test_must_name_a_peer_with_a_blank_name_a_peer() -> None:
    assert hook_status.peer_name(peer_tag(generated.blank(), generated.text())) == hook_status.A_PEER


def test_control_text_holding_no_message_names_a_peer() -> None:
    assert hook_status.peer_name(generated.text()) == hook_status.A_PEER
