import dataclasses
import json
import os
import types
from types import SimpleNamespace
from typing import Any

import pytest

from harness.hooks import find_stop_hook_misfires as finder
from harness.hooks import stop_tokens
from harness.shared import claude_code_protocol, claude_temp, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.words import SPACE, folder, word

SIGNAL_BLOCK = finder.BLOCK_PREFIX + stop_tokens.TOKEN_COLON + str(generated.number())


def drive_folder() -> str:
    return folder(word())


def assistant_line(text: str, at: str) -> str:
    block = {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: text}
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.TIMESTAMP: at,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
    }
    return json.dumps(record) + text_lines.LINE_END


def tab_lines(rows: list[list[str]]) -> str:
    return "".join(finder.TAB.join(row) + text_lines.LINE_END for row in rows)


def field(key: str, value: object) -> str:
    return key + finder.EQUALS + str(value)


@dataclasses.dataclass
class Call:
    payload: dict[str, str]
    cut: str
    state: str
    budget: int
    machine: Any
    runner: object
    adapters: object
    state_existed: bool


class Gate:
    def __init__(self, files: FakeFiles, output: str | None) -> None:
        self.files, self.output, self.signal = files, output, word()
        self.calls: list[Call] = []
        self.module = types.ModuleType(word())
        vars(self.module).update(decide=self.decide, MachineState=SimpleNamespace)

    def decide(
        self,
        payload: dict[str, str],
        cut: str,
        state: str,
        budget: int,
        machine: object,
        acceptance_runner: object,
        adapters: object,
    ) -> tuple[str, str | None]:
        existed = self.files.exists(state)
        self.calls.append(Call(payload, cut, state, budget, machine, acceptance_runner, adapters, existed))
        return self.signal, self.output


class Place:
    def __init__(self, allows: bool = False) -> None:
        self.files = FakeFiles()
        self.projects, self.work = drive_folder(), drive_folder()
        self.workspace = drive_folder()
        self.errors: list[BaseException] = []
        self.gate = Gate(self.files, None if allows else word())
        self.adapters = fake_adapters(self.files)

    def replay(self) -> finder.Replay:
        return finder.Replay(self.gate.module, self.files, self.work, self.workspace, self.errors.append, self.adapters)

    def transcript(self, text: str) -> tuple[str, int]:
        name = generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)
        self.files.write_text(os.path.join(self.projects, name), assistant_line(text, word()))
        return name, self.files.size(os.path.join(self.projects, name))

    def facts(self, rows: list[list[str]]) -> str:
        path = os.path.join(drive_folder(), finder.FACTS_LOG)
        self.files.write_text(path, tab_lines(rows))
        return path


def block_row(name: str, size: int, ahead: str) -> dict[str, Any]:
    return {
        finder.STAMP: word(),
        finder.SESSION: generated.session_id(),
        finder.SIGNAL: SIGNAL_BLOCK,
        finder.FIELDS: {finder.FILE_FIELD: name, finder.SIZE_FIELD: str(size), finder.AHEAD_FIELD: ahead},
    }


def junk_lines() -> list[str]:
    assistant = claude_code_protocol.ASSISTANT
    return [
        "{" + word() + text_lines.LINE_END,
        json.dumps([word()]) + text_lines.LINE_END,
        json.dumps(
            {claude_code_protocol.TYPE: assistant, claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: word()}}
        )
        + text_lines.LINE_END,
        json.dumps({claude_code_protocol.TYPE: assistant, claude_code_protocol.MESSAGE: word()}) + text_lines.LINE_END,
    ]


def states_existed(gate: Gate) -> list[bool]:
    return [call.state_existed for call in gate.calls]


def shown(blocks: list[list[str]]) -> list[str]:
    return [line for block in blocks for line in block]


def test_must_raise_on_any_acceptance_check_a_replay_is_asked_to_run() -> None:
    given = [word()]
    with pytest.raises(OSError, match=finder.NO_ACCEPTANCE):
        finder.refuse_acceptance_checks(given)


def test_control_a_missing_facts_file_reads_as_no_rows() -> None:
    assert finder.read_rows(drive_folder(), FakeFiles()) == []


def test_must_skip_a_short_row_and_a_field_with_no_value_sign() -> None:
    place = Place()
    at, session, signal, key, value = word(), word(), word(), word(), word()
    facts = place.facts([[word(), word()], [at, session, signal, field(key, value), word()]])
    assert finder.read_rows(facts, place.files) == [
        {finder.STAMP: at, finder.SESSION: session, finder.SIGNAL: signal, finder.FIELDS: {key: value}}
    ]


def test_must_latch_the_newest_assistant_text_ending_before_the_limit_past_junk() -> None:
    place = Place()
    first, at = word(), word()
    lines = [*junk_lines(), assistant_line(first, at)]
    limit = len("".join(lines).encode())
    path = os.path.join(place.projects, word())
    place.files.write_text(path, "".join(lines) + assistant_line(word(), word()))
    latched = finder.newest_assistant_text_before(path, limit, place.files, place.errors.append)
    expected = {finder.END: limit, finder.STAMP: at, claude_code_protocol.TEXT: first}
    assert (latched, [type(error) for error in place.errors]) == (expected, [json.JSONDecodeError])


def test_control_a_limit_before_any_assistant_text_latches_nothing() -> None:
    place = Place()
    name, size = place.transcript(word())
    path = os.path.join(place.projects, name)
    cut = generated.positive_below(size - len(text_lines.LINE_END))
    assert finder.newest_assistant_text_before(path, cut, place.files, place.errors.append) is None


def test_must_fold_whitespace_and_cut_a_line_to_its_width() -> None:
    first, second = word(), word()
    kept = generated.positive_below(len(second))
    width = len(first) + len(SPACE) + kept
    folded = finder.one_line(first + text_lines.LINE_END + finder.TAB + SPACE + second, width)
    assert folded == first + SPACE + second[:kept]


def test_must_skip_a_row_whose_size_is_not_a_number() -> None:
    place = Place()
    name, _ = place.transcript(word())
    row = block_row(name, generated.number(), word())
    row[finder.FIELDS][finder.SIZE_FIELD] = word()
    assert finder.replay_source(row, place.projects, place.files) is None


def test_control_a_row_naming_a_transcript_at_least_its_size_is_replayed() -> None:
    place = Place()
    name, size = place.transcript(word())
    source = finder.replay_source(block_row(name, size, word()), place.projects, place.files)
    assert source == (os.path.join(place.projects, name), size)


def test_must_skip_a_decision_whose_transcript_is_shorter_than_recorded() -> None:
    place = Place()
    name, size = place.transcript(word())
    row = block_row(name, size + generated.number(), word())
    assert finder.replay_source(row, place.projects, place.files) is None


def test_must_skip_a_facts_row_naming_a_transcript_outside_the_transcripts_folder() -> None:
    place = Place()
    name, size = place.transcript(word())
    escaping = os.path.join(os.pardir, os.path.basename(place.projects), name)
    other = os.path.join(os.path.dirname(place.projects), word())
    assert finder.replay_source(block_row(escaping, size, word()), other, place.files) is None


def test_must_clear_a_state_folder_the_previous_replay_left() -> None:
    place = Place()
    place.files.make_dirs(os.path.join(place.work, finder.STATE_FOLDER))
    name, size = place.transcript(word())
    finder.replay(place.replay(), name, os.path.join(place.projects, name), size)
    assert states_existed(place.gate) == [False]


def test_control_a_replay_cuts_the_transcript_at_the_size_the_gate_read() -> None:
    place = Place()
    name, size = place.transcript(word())
    cut = generated.positive_below(size)
    finder.replay(place.replay(), name, os.path.join(place.projects, name), cut)
    whole = place.files.read_bytes(os.path.join(place.projects, name))
    assert place.files.read_bytes(os.path.join(place.work, name)) == whole[:cut]


def test_must_hand_the_gate_the_cut_its_state_its_workspace_and_the_refusing_runner() -> None:
    place = Place()
    name, size = place.transcript(word())
    finder.replay(place.replay(), name, os.path.join(place.projects, name), size)
    [call] = place.gate.calls
    assert (call.cut, call.state, call.budget, call.runner) == (
        os.path.join(place.work, name),
        os.path.join(place.work, finder.STATE_FOLDER),
        finder.REPLAY_BUDGET,
        finder.refuse_acceptance_checks,
    )
    assert (call.machine.gate_workspace, call.machine.temp_root) == (
        place.workspace,
        os.path.join(place.work, finder.TEMP_FOLDER),
    )


def test_must_hand_the_gate_the_replays_adapters() -> None:
    place = Place()
    name, size = place.transcript(word())
    finder.replay(place.replay(), name, os.path.join(place.projects, name), size)
    [call] = place.gate.calls
    assert call.adapters is place.adapters


def test_must_count_a_skipped_block_a_misfire_and_a_drift() -> None:
    place = Place(allows=True)
    name, size = place.transcript(word())
    skipped, replayed = [block_row(word(), size, word())], [block_row(name, size, word())]
    counts, found = finder.replay_blocks(place.replay(), [*skipped, *replayed], place.projects)
    marked = finder.REPLAY_LINE.format(signal=place.gate.signal) + finder.MISFIRE_MARK
    expected = (len(replayed), len(skipped), len(replayed), len(replayed))
    assert (counts, marked in shown(found), finder.DRIFT_LINE in shown(found)) == (expected, True, True)


def test_must_mark_a_replay_that_now_allows_as_a_misfire() -> None:
    signal = word()
    assert finder.replay_line(signal, None) == finder.REPLAY_LINE.format(signal=signal) + finder.MISFIRE_MARK


def test_control_a_replay_that_still_blocks_carries_no_misfire_mark() -> None:
    signal = word()
    assert finder.replay_line(signal, word()) == finder.REPLAY_LINE.format(signal=signal)


def test_must_read_a_blank_replay_output_as_an_allow() -> None:
    place = Place()
    place.gate.output = generated.blank()
    name, size = place.transcript(word())
    assert finder.replay(place.replay(), name, os.path.join(place.projects, name), size) == (place.gate.signal, None)


def test_must_skip_a_row_naming_no_transcript() -> None:
    place = Place()
    row = {
        **block_row(word(), generated.number(), word()),
        finder.FIELDS: {finder.SIZE_FIELD: str(generated.number())},
    }
    assert finder.replay_source(row, place.projects, place.files) is None


def test_control_a_block_that_still_blocks_on_the_text_it_judged_prints_nothing() -> None:
    place = Place()
    text = word()
    name, size = place.transcript(text)
    blocks = [block_row(name, size, text)]
    none = finder.NONE_COUNTED
    assert finder.replay_blocks(place.replay(), blocks, place.projects) == ((len(blocks), none, none, none), [])


def test_control_a_run_with_a_misfire_prints_neither_the_all_clear_nor_nothing_checked() -> None:
    none = finder.NONE_COUNTED
    row = block_row(word(), generated.number(), word())
    lines = finder.summary_lines([row], generated.number(), none, generated.number(), none)
    assert (finder.ALL_CLEAR in lines, finder.NOTHING_CHECKED in lines) == (False, False)


def test_must_block_a_run_that_checked_nothing_never_prints_the_all_clear() -> None:
    none = finder.NONE_COUNTED
    row = block_row(word(), generated.number(), word())
    lines = finder.summary_lines([row], none, generated.number(), none, none)
    assert (finder.NOTHING_CHECKED in lines, finder.ALL_CLEAR in lines) == (True, False)


def test_control_a_run_that_checked_every_block_and_found_nothing_prints_the_all_clear() -> None:
    none = finder.NONE_COUNTED
    row = block_row(word(), generated.number(), word())
    assert finder.ALL_CLEAR in finder.summary_lines([row], generated.number(), none, none, none)


def test_must_report_a_facts_log_with_no_rows() -> None:
    place = Place()
    facts = drive_folder()
    options = finder.Options(facts, place.projects, None, None)
    assert finder.run(options, place.replay()) == [finder.NO_ROWS_LINE.format(facts=facts)]


def test_must_judge_only_the_session_a_session_filter_names() -> None:
    place = Place()
    kept = generated.session_id()
    kept_rows = [[word(), kept, SIGNAL_BLOCK, field(finder.FILE_FIELD, word())]]
    rows = [*kept_rows, [word(), generated.session_id(), SIGNAL_BLOCK, field(finder.FILE_FIELD, word())]]
    options = finder.Options(place.facts(rows), place.projects, kept, None)
    heading = [
        finder.COUNTS_LINE.format(rows=len(rows), blocks=len(kept_rows)),
        finder.TRANSCRIPTS_LINE.format(projects=place.projects),
    ]
    assert picks.first(finder.run(options, place.replay())) == text_lines.LINE_END.join(heading)


def test_must_name_a_workspaces_transcripts_folder_by_its_slug_under_the_profile() -> None:
    profile = drive_folder()
    workspace = folder(word(), word(), word())
    slug = finder.RE_SLUG_CHARACTER.sub(finder.SLUG_REPLACEMENT, workspace)
    assert finder.projects_dir(workspace, profile) == os.path.join(
        profile, claude_temp.CLAUDE_FOLDER, claude_code_protocol.PROJECTS_FOLDER, slug
    )


def test_control_the_command_line_defaults_to_the_facts_log_and_transcripts_it_is_handed() -> None:
    facts, projects = drive_folder(), drive_folder()
    parsed = finder.parser(facts, projects).parse_args([])
    assert (parsed.facts, parsed.projects, parsed.session, parsed.workspace) == (facts, projects, None, None)
