import html
from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from harness.shared import claude_temp, commit_page, exit_codes, gate_status, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import Answer, FakeGit
from tests.words import folder, line, word

MARKUP = "<&>"


class Machine:
    def __init__(self) -> None:
        self.repo, self.path, self.text = generated.repo_name(), folder(word()), generated.text()
        self.files: list[str] | None = [word()]
        self.unpushed, self.behind = commit_page.NOTHING, commit_page.NOTHING
        self.state = gate_status.GREEN_CURRENT
        self.code, self.error = exit_codes.SUCCEEDED, generated.text()
        self.holder: dict[str, Any] | None = None
        self.waiting: list[dict[str, Any]] = []
        self.git = FakeGit(self.answer)

    def answer(self, checkout: str | None, arguments: tuple[str, ...]) -> Answer:
        counts = {commit_page.UNPUSHED: self.unpushed, commit_page.BEHIND: self.behind}
        return self.code, str(counts[arguments]), self.error

    def covered(self, checkout: str, files: Sequence[str]) -> int:
        return len(files)

    def queued(self) -> int:
        self.waiting.append(
            {claude_temp.GATE_QUEUE_REPO: self.repo, claude_temp.GATE_QUEUE_SESSION: generated.session_id()}
        )
        return len(self.waiting)

    def reads(self) -> commit_page.Reads:
        return commit_page.Reads(
            repos=lambda: [self.repo],
            checkouts=lambda repo: [self.path],
            changed=lambda checkout: self.files,
            git=self.git.git,
            status=lambda repo, checkout: {gate_status.STATUS_STATE: self.state},
            covered=self.covered,
            message=lambda checkout: self.text,
            editing=lambda checkout: False,
            slot=lambda: self.holder,
            queue=lambda: self.waiting,
            queued_checkout=lambda repo, session: self.path,
        )


def status(state: str, **progress: object) -> Mapping[str, Any]:
    return {gate_status.STATUS_STATE: state, gate_status.PROGRESS: progress}


def uncommitted(**changed: Any) -> commit_page.Change:
    files = generated.count()
    change = commit_page.Change(generated.repo_name(), folder(word()), files=files, message=generated.text())
    return change._replace(**changed)


def gated(state: str, **changed: Any) -> commit_page.Change:
    return uncommitted(covered=generated.count(), status=status(state), **changed)


def waits(reason: str) -> commit_page.Instruction:
    return commit_page.Instruction(False, commit_page.NOT_YET.format(reason=reason))


def test_must_say_commit_for_files_no_gate_covers_whatever_the_gate_says() -> None:
    change = uncommitted(status=status(gate_status.NEVER_GATED))
    assert commit_page.instruction(change) == commit_page.Instruction(True, commit_page.COMMIT_THIS)


@pytest.mark.parametrize("green_state", gate_status.GREEN_STATES)
def test_must_say_commit_for_covered_files_whose_gate_passed_on_them(green_state: str) -> None:
    assert commit_page.instruction(gated(green_state)) == commit_page.Instruction(True, commit_page.COMMIT_THIS)


def test_must_say_push_for_commits_origin_does_not_hold() -> None:
    unpushed = generated.count()
    change = commit_page.Change(generated.repo_name(), folder(word()), unpushed=unpushed)
    count = commit_page.counted(unpushed, commit_page.COMMIT_WORDS)
    assert commit_page.instruction(change) == commit_page.Instruction(True, commit_page.PUSH_THIS.format(count=count))


@pytest.mark.parametrize("unproven_state", commit_page.STATE_REASONS)
def test_must_say_why_covered_files_with_no_pass_wait(unproven_state: str) -> None:
    reason = commit_page.NOT_IN_LINE.format(reason=commit_page.STATE_REASONS[unproven_state])
    assert commit_page.instruction(gated(unproven_state)) == waits(reason)


def test_must_say_a_state_it_does_not_know_has_no_result() -> None:
    reason = commit_page.NOT_IN_LINE.format(reason=commit_page.NO_RESULT)
    assert commit_page.instruction(gated(generated.uppercase_token())) == waits(reason)


def test_must_say_how_many_steps_a_running_gate_finished_and_the_one_it_is_on() -> None:
    finished, step = generated.count(), generated.text()
    progress = {gate_status.FINISHED: finished, gate_status.CURRENT: step}
    change = uncommitted(status=status(gate_status.VERDICT_RUNNING, **progress))
    reason = commit_page.RUNNING_STEP.format(finished=finished, step=step)
    assert commit_page.instruction(change) == waits(reason)


def test_control_a_running_gate_naming_no_step_names_none() -> None:
    finished = generated.count()
    change = uncommitted(status=status(gate_status.VERDICT_RUNNING, **{gate_status.FINISHED: finished}))
    assert commit_page.instruction(change) == waits(commit_page.RUNNING.format(finished=finished))


def test_must_name_the_running_gate_of_a_repo_still_named_as_edited() -> None:
    change = gated(gate_status.VERDICT_RUNNING, editing=True)
    assert commit_page.instruction(change) == waits(commit_page.RUNNING.format(finished=commit_page.NOTHING))


def test_must_say_its_place_in_line() -> None:
    place = generated.count()
    change = gated(gate_status.NEVER_GATED, place=place)
    assert commit_page.instruction(change) == waits(commit_page.QUEUED.format(place=place))


def test_must_hold_back_a_change_still_being_edited() -> None:
    assert commit_page.instruction(gated(gate_status.GREEN_CURRENT, editing=True)) == waits(commit_page.EDITING)


def test_must_hold_back_a_change_origin_is_ahead_of() -> None:
    behind = generated.count()
    count = commit_page.counted(behind, commit_page.COMMIT_WORDS)
    change = gated(gate_status.GREEN_CURRENT, behind=behind)
    assert commit_page.instruction(change) == waits(commit_page.BEHIND_ORIGIN.format(count=count))


def test_must_hold_back_uncommitted_files_with_no_message() -> None:
    assert commit_page.instruction(uncommitted(message=None)) == waits(commit_page.NO_MESSAGE)


def test_must_say_a_checkout_could_not_be_read() -> None:
    problem = generated.text()
    change = commit_page.Change(generated.repo_name(), folder(word()), problem=problem)
    assert commit_page.instruction(change) == waits(commit_page.UNREAD.format(problem=problem))


def test_must_count_one_in_the_singular() -> None:
    single = picks.first(commit_page.FILE_WORDS)
    assert commit_page.counted(commit_page.ONE, commit_page.FILE_WORDS) == single.format(count=commit_page.ONE)


def test_control_several_are_counted_in_the_plural() -> None:
    count = generated.count()
    several = picks.last(commit_page.FILE_WORDS)
    assert commit_page.counted(count, commit_page.FILE_WORDS) == several.format(count=count)


def test_must_read_each_fact_of_a_changed_checkout() -> None:
    machine = Machine()
    machine.unpushed, machine.behind = generated.number(), generated.number()
    files = len(machine.files or [])
    expected = commit_page.Change(
        machine.repo,
        machine.path,
        files=files,
        unpushed=machine.unpushed,
        behind=machine.behind,
        covered=files,
        status={gate_status.STATUS_STATE: machine.state},
        message=machine.text,
    )
    assert commit_page.changes(machine.reads()) == [expected]


def test_control_a_clean_and_pushed_checkout_is_no_change() -> None:
    machine = Machine()
    machine.files = []
    assert commit_page.changes(machine.reads()) == []


def test_must_read_no_message_for_a_checkout_that_only_needs_a_push() -> None:
    machine = Machine()
    machine.files, machine.unpushed = [], generated.number()
    assert [change.message for change in commit_page.changes(machine.reads())] == [None]


def test_must_show_a_checkout_whose_files_git_could_not_list() -> None:
    machine = Machine()
    machine.files = None
    unread = commit_page.Change(machine.repo, machine.path, problem=commit_page.UNREADABLE_FILES)
    assert commit_page.changes(machine.reads()) == [unread]


def test_must_show_a_checkout_whose_commits_git_could_not_count() -> None:
    machine = Machine()
    machine.code = generated.number()
    problem = commit_page.UNREADABLE_COUNT.format(arguments=line(*commit_page.UNPUSHED), error=machine.error)
    unread = commit_page.Change(machine.repo, machine.path, problem=problem)
    assert commit_page.changes(machine.reads()) == [unread]


def test_must_give_a_queued_checkout_its_place() -> None:
    machine = Machine()
    place = machine.queued()
    assert [change.place for change in commit_page.changes(machine.reads())] == [place]


def test_must_give_a_checkout_queued_twice_its_first_place() -> None:
    machine = Machine()
    first = machine.queued()
    machine.queued()
    assert commit_page.places(machine.reads()) == {machine.path: first}


def test_must_count_a_queue_row_naming_no_repo_in_the_line_and_give_it_to_nobody() -> None:
    machine = Machine()
    machine.waiting = [{}]
    place = machine.queued()
    assert commit_page.places(machine.reads()) == {machine.path: place}


def test_must_list_what_the_operator_can_act_on_first() -> None:
    held, ready = uncommitted(message=None), uncommitted()
    assert commit_page.ordered([held, ready]) == [ready, held]


def test_must_list_changes_of_one_kind_by_their_repo() -> None:
    first, second = sorted((word(), word()))
    earlier, later = uncommitted(repo=first), uncommitted(repo=second.upper())
    assert commit_page.ordered([later, earlier]) == [earlier, later]


def test_must_say_no_gate_runs_while_the_slot_is_free() -> None:
    assert commit_page.line_texts(Machine().reads()) == [commit_page.LINE_FREE]


def test_must_name_the_repo_whose_gate_holds_the_slot_and_each_one_waiting() -> None:
    machine = Machine()
    place = machine.queued()
    machine.holder = {claude_temp.GATE_SLOT_OWNER: line(commit_page.OWNER_GATE, machine.repo, word())}
    running = commit_page.LINE_RUNNING.format(repo=machine.repo)
    waiting = commit_page.LINE_WAITING.format(repo=machine.repo, place=place)
    assert commit_page.line_texts(machine.reads()) == [running, waiting]


def test_control_a_slot_held_by_something_else_is_named_as_it_names_itself() -> None:
    owner = word()
    assert commit_page.holder_text({claude_temp.GATE_SLOT_OWNER: owner}) == commit_page.LINE_HELD.format(owner=owner)


def test_must_show_a_ready_change_with_its_message_escaped_and_a_copy_button() -> None:
    message = line(word(), MARKUP, word())
    shown = commit_page.card(uncommitted(message=message))
    markup = commit_page.MESSAGE.format(message=html.escape(message))
    assert (markup in shown, commit_page.COPY in shown, commit_page.READY_TONE in shown) == (True, True, True)


def test_control_a_change_that_waits_shows_its_message_with_no_copy_button() -> None:
    message = generated.text()
    shown = commit_page.card(uncommitted(message=message, editing=True))
    markup = commit_page.MESSAGE.format(message=message)
    assert (markup in shown, commit_page.COPY in shown, commit_page.WAITING_TONE in shown) == (True, False, True)


def test_must_count_only_what_a_change_holds() -> None:
    unpushed = generated.count()
    shown = commit_page.card(commit_page.Change(generated.repo_name(), folder(word()), unpushed=unpushed))
    absent = commit_page.counted(commit_page.NOTHING, commit_page.FILE_WORDS)
    assert (commit_page.counted(unpushed, commit_page.COMMIT_WORDS) in shown, absent in shown) == (True, False)


def template() -> str:
    return text_lines.LINE_END.join(
        (commit_page.PAGE_TITLE_SLOT, commit_page.READ_AT_SLOT, commit_page.LINE_SLOT, commit_page.CARDS_SLOT)
    )


def test_must_fill_the_page_with_the_machine_the_moment_the_line_and_each_change() -> None:
    machine, name, read_at = Machine(), generated.host(), generated.text()
    row = commit_page.LINE_ROW.format(text=commit_page.LINE_FREE)
    cards = [commit_page.card(change) for change in commit_page.changes(machine.reads())]
    expected = text_lines.LINE_END.join((name, read_at, row, *cards))
    assert commit_page.rendered(template(), name, read_at, machine.reads()) == expected


def test_must_say_so_when_nothing_is_left_to_commit_or_push() -> None:
    machine = Machine()
    machine.files = []
    page = commit_page.rendered(commit_page.CARDS_SLOT, generated.host(), generated.text(), machine.reads())
    assert page == commit_page.EMPTY_PAGE
