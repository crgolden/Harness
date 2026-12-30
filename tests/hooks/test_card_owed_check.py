import json
import os
from typing import Any

import pytest

from harness.hooks import (
    card_owed,
    card_owed_check,
    command_history,
    gate_turn,
    master_session,
    parking_lot_commits,
    parking_lot_fields,
)
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    gate_status,
    git_args,
    messages,
    pwsh_args,
    text_lines,
    tool_work,
    workspace_names,
)
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, bound, fake_adapters, generated_environ
from tests.hooks.card_bench import Bench
from tests.words import QUOTE, folder, line, word


class Owner:
    def __init__(self, bench: Bench, master: bool = False, page: str | None = None) -> None:
        self.bench = bench
        self.master = master
        self.page = page
        self.scratch_root = folder(word())
        self.pages_asked: list[str] = []
        self.errors: list[BaseException] = []
        self.launch_reason: messages.Text | None = None
        self.launches_asked: list[tuple[str, handle.Session]] = []

    def own_page(self, session: str) -> str | None:
        self.pages_asked.append(session)
        return self.page

    def launch_refused(self, checkout: str, transcript: handle.Session) -> messages.Text | None:
        self.launches_asked.append((checkout, transcript))
        return self.launch_reason

    def owing(self) -> card_owed_check.Owing:
        return card_owed_check.Owing(
            cards=self.bench.cards(),
            master=self.master,
            own_page=self.own_page,
            scratch_root=self.scratch_root,
            record=self.errors.append,
            launch_refused=self.launch_refused,
        )

    def scratch_file(self) -> str:
        return os.path.join(self.scratch_root, word(), word(), claude_code_protocol.SCRATCHPAD_FOLDER, word())


class Raising(Owner):
    def own_page(self, session: str) -> str | None:
        raise OSError(word())


def absolute_bench() -> Bench:
    bench = Bench()
    bench.checkout = folder(word())
    return bench


def owed_card(bench: Bench) -> messages.Text:
    bench.record(gate_status.VERDICT_PASSED, generated.lowercase_token())
    bench.card(gate_status.VERDICT_FAILED, generated.lowercase_token())
    return messages.text(card_owed.STALE_LINE, key=bench.repo, refresh=bench.refresh())


def ready_card(bench: Bench, **extra: Any) -> None:
    completed = generated.lowercase_token()
    bench.record(gate_status.VERDICT_PASSED, completed)
    bench.card(gate_status.VERDICT_PASSED, completed, extra={parking_lot_commits.READY: True, **extra})


def shell(*words: str) -> dict[str, str]:
    return {claude_code_protocol.COMMAND: line(*words)}


def git(*words: str) -> dict[str, str]:
    return shell(git_args.GIT, tool_work.GIT_DIRECTORY_OPTION, folder(word()), *words)


def edit(path: str) -> dict[str, str]:
    return {claude_code_protocol.FILE_PATH: path}


def gate_launch(checkout: str) -> dict[str, str]:
    return {
        claude_code_protocol.COMMAND: pwsh_args.FILE_COMMAND.format(os.path.join(checkout, workspace_names.GATE_PS1))
    }


def judged(
    owner: Owner, tool: str, tool_input: object, turns: gate_turn.Turns | None = None
) -> tuple[str, messages.Text] | None:
    return card_owed_check.evaluate(
        tool, tool_input, owner.bench.session, handle.named(folder(word())), turns=turns, owing=owner.owing()
    )


def refused(*lines: messages.Text) -> tuple[str, messages.Text]:
    return card_owed_check.refusal(list(lines))


class OwedHandover:
    def __init__(self, session: str) -> None:
        self.files = FakeFiles()
        self.slot_root = folder(word())
        self.peers = [(generated.session_id(), word()), (generated.session_id(), word())]
        owner = {claude_temp.GATE_SLOT_OWNER: session, claude_temp.GATE_SLOT_ACQUIRED_AT: word()}
        self.files.write_text(os.path.join(self.slot_root, claude_temp.GATE_SLOT_RECORD), json.dumps(owner))

    def turns(self) -> gate_turn.Turns:
        return gate_turn.Turns(
            files=self.files,
            slot_root=self.slot_root,
            latch_root=folder(word()),
            released=lambda session, transcript, directory: None,
            killed=lambda session, transcript, directory: self.peers,
            expired=lambda session, transcript, directory: None,
            ahead=lambda transcript, directory: None,
            held=lambda directory: False,
            launched=lambda transcript: False,
            record=lambda error: None,
        )


def carded_write(target: Any) -> bool:
    bench = absolute_bench()
    ready_card(bench)
    return card_owed_check.writes_into_a_card(target(bench), bench.session, owing=Owner(bench).owing())


def test_must_find_a_write_into_a_checkout_the_session_holds_a_card_for() -> None:
    assert carded_write(lambda bench: edit(os.path.join(bench.checkout, word())))


def test_must_find_a_notebook_write_into_a_checkout_the_session_holds_a_card_for() -> None:
    assert carded_write(lambda bench: {claude_code_protocol.NOTEBOOK_PATH: os.path.join(bench.checkout, word())})


def test_control_a_write_outside_every_carded_checkout_holds_no_card() -> None:
    assert not carded_write(lambda bench: edit(folder(word())))


@pytest.mark.parametrize("discharging_tool", card_owed_check.DISCHARGING_TOOLS)
def test_must_let_every_discharging_tool_through(discharging_tool: str) -> None:
    owner = Owner(Bench())
    assert card_owed_check.discharges(discharging_tool, {}, owner.scratch_root)


@pytest.mark.parametrize("discharging_command", card_owed_check.DISCHARGING_COMMANDS)
def test_must_let_a_command_running_a_discharging_script_through(discharging_command: str) -> None:
    command = shell(word(), folder(word(), discharging_command), word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


@pytest.mark.parametrize("discharging_command", card_owed_check.DISCHARGING_COMMANDS)
def test_control_a_discharging_command_run_by_another_tool_discharges_nothing(discharging_command: str) -> None:
    command = shell(discharging_command)
    assert not card_owed_check.discharges(claude_code_protocol.EDIT, command, folder(word()))


@pytest.mark.parametrize("catch_up_verb", card_owed_check.CATCH_UP_VERBS)
def test_must_let_the_git_catch_up_a_behind_checkout_needs_through(catch_up_verb: str) -> None:
    command = git(catch_up_verb, word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_restore_through() -> None:
    command = git(card_owed_check.RESTORE, word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_checkout_of_paths_through() -> None:
    command = git(card_owed_check.CHECKOUT, card_owed_check.PATHS_SEPARATOR, word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_checkout_of_paths_from_head_through() -> None:
    command = git(card_owed_check.CHECKOUT, card_owed_check.HEAD_REVISION, card_owed_check.PATHS_SEPARATOR, word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def card_write(checkout: str, state: str) -> dict[str, Any]:
    return {
        claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_SET,
        claude_code_protocol.COLLECTION: parking_lot_fields.COMMITS,
        claude_code_protocol.DOC_ID: word(),
        claude_code_protocol.DOCUMENT_DATA: {
            parking_lot_commits.CHECKOUT: checkout,
            parking_lot_commits.GATESTATE: state,
        },
    }


def starting(owner: Owner, tool_input: dict[str, Any], transcript: handle.Session) -> object:
    return card_owed_check.starting_card_refusal(
        claude_code_protocol.ARTIFACT_DATA, tool_input, transcript, owner.owing()
    )


def test_must_refuse_a_starting_card_while_the_launch_check_refuses_its_launch() -> None:
    owner, checkout, reason = Owner(Bench()), folder(word()), messages.Text(word())
    transcript = handle.named(folder(word()))
    owner.launch_reason = reason
    expected = (
        card_owed_check.DENY,
        messages.text(card_owed_check.STARTING_CARD_REFUSED, checkout=checkout, reason=reason),
    )
    actual = starting(owner, card_write(checkout, parking_lot_commits.RUNNING), transcript)
    assert (actual, owner.launches_asked) == (expected, [(checkout, transcript)])


def test_control_a_starting_card_whose_launch_is_allowed_passes() -> None:
    owner = Owner(Bench())
    write = card_write(folder(word()), parking_lot_commits.RUNNING)
    assert starting(owner, write, handle.named(folder(word()))) is None


def test_control_a_card_showing_no_gate_starting_asks_no_launch_check() -> None:
    owner = Owner(Bench())
    owner.launch_reason = messages.Text(word())
    result = starting(owner, card_write(folder(word()), parking_lot_commits.STOPPED), handle.named(folder(word())))
    assert (result, owner.launches_asked) == (None, [])


def test_control_a_starting_card_with_no_transcript_asks_no_launch_check() -> None:
    owner = Owner(Bench())
    owner.launch_reason = messages.Text(word())
    result = starting(owner, card_write(folder(word()), parking_lot_commits.RUNNING), handle.EMPTY)
    assert (result, owner.launches_asked) == (None, [])


def test_must_ask_the_launch_check_about_the_checkouts_own_gate_script() -> None:
    checkout = folder(word())
    command = card_owed_check.launch_command(checkout)
    assert command == pwsh_args.FILE_COMMAND.format(os.path.join(checkout, workspace_names.GATE_PS1))


def test_control_a_checkout_of_a_branch_discharges_nothing() -> None:
    command = git(card_owed_check.CHECKOUT, word())
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


@pytest.mark.parametrize("set_aside_whole", card_owed_check.SET_ASIDE_WHOLE)
def test_must_let_each_whole_set_aside_command_through(set_aside_whole: str) -> None:
    command = git(set_aside_whole)
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


@pytest.mark.parametrize("set_aside_whole", card_owed_check.SET_ASIDE_WHOLE)
def test_control_a_set_aside_command_with_more_after_it_discharges_nothing(set_aside_whole: str) -> None:
    command = git(set_aside_whole, word())
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_set_aside_patch_applied_three_way_through() -> None:
    command = git(card_owed_check.APPLY_THREE_WAY, folder(word()))
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_control_a_three_way_apply_naming_no_patch_discharges_nothing() -> None:
    command = git(card_owed_check.APPLY_THREE_WAY)
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_control_a_patch_applied_without_three_way_discharges_nothing() -> None:
    command = git(card_owed_check.APPLY, folder(word()))
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_session_ref_update_through() -> None:
    command = git(card_owed_check.UPDATE_REF, card_owed_check.SESSION_REFS + word(), generated.hex_token())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_session_ref_deletion_through() -> None:
    command = git(card_owed_check.UPDATE_REF, card_owed_check.DELETE_OPTION, card_owed_check.SESSION_REFS + word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_set_aside_stash_applied_from_a_session_ref_through() -> None:
    command = git(card_owed_check.STASH_APPLY, card_owed_check.SESSION_REFS + word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_a_set_aside_stash_applied_with_its_index_from_a_session_ref_through() -> None:
    command = git(card_owed_check.STASH_APPLY, card_owed_check.INDEX_OPTION, card_owed_check.SESSION_REFS + word())
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_control_a_stash_applied_from_another_ref_discharges_nothing() -> None:
    command = git(card_owed_check.STASH_APPLY, git_args.HEADS_PREFIX + word())
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_control_an_update_of_another_ref_discharges_nothing() -> None:
    command = git(card_owed_check.UPDATE_REF, git_args.HEADS_PREFIX + word(), generated.hex_token())
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


@pytest.mark.parametrize("read_only_git_verb", tool_work.READ_ONLY_GIT_VERBS)
def test_must_let_a_read_only_git_command_through_while_a_card_is_owed(read_only_git_verb: str) -> None:
    command = git(read_only_git_verb)
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_the_ruff_format_a_refused_launch_names_through() -> None:
    command = shell(command_history.RUFF, command_history.FORMAT_WORD, folder(word(), word()))
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_must_let_the_ruff_import_fix_a_refused_launch_names_through() -> None:
    rules = command_history.IMPORT_SORT_RULE + command_history.RULE_SEPARATOR + command_history.UNUSED_IMPORT_RULE
    command = shell(
        command_history.RUFF,
        command_history.CHECK_WORD,
        command_history.FIX_OPTION,
        command_history.SELECT_OPTION,
        rules,
        folder(word(), word()),
    )
    assert card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_control_a_ruff_lint_run_discharges_nothing() -> None:
    command = shell(command_history.RUFF, command_history.CHECK_WORD, folder(word(), word()))
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, command, folder(word()))


def test_control_a_changing_git_command_discharges_nothing() -> None:
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, git(git_args.COMMIT), folder(word()))


def test_must_let_a_write_into_a_scratchpad_under_the_scratch_root_through() -> None:
    owner = Owner(Bench())
    write = {claude_code_protocol.FILE_PATH: owner.scratch_file()}
    assert card_owed_check.discharges(claude_code_protocol.WRITE, write, owner.scratch_root)


def test_control_a_write_under_the_scratch_root_outside_any_scratchpad_discharges_nothing() -> None:
    owner = Owner(Bench())
    write = {claude_code_protocol.FILE_PATH: os.path.join(owner.scratch_root, word(), word())}
    assert not card_owed_check.discharges(claude_code_protocol.WRITE, write, owner.scratch_root)


def test_control_a_scratchpad_folder_outside_the_scratch_root_discharges_nothing() -> None:
    path = folder(word(), claude_code_protocol.SCRATCHPAD_FOLDER, word())
    assert not card_owed_check.discharges(claude_code_protocol.WRITE, edit(path), folder(word()))


def test_must_read_a_publish_of_the_recorded_page_as_its_own() -> None:
    page = word()
    publish = {claude_code_protocol.FILE_PATH: word(), claude_code_protocol.ARTIFACT_URL: page}
    assert card_owed_check.own_page_publish(claude_code_protocol.ARTIFACT, publish, page)


def test_must_read_a_named_publish_action_of_the_recorded_page_as_its_own() -> None:
    page = word()
    publish = {claude_code_protocol.ACTION: card_owed_check.PUBLISH_ACTION, claude_code_protocol.ARTIFACT_URL: page}
    assert card_owed_check.own_page_publish(claude_code_protocol.ARTIFACT, publish, page)


def test_control_a_publish_of_another_artifact_is_not_the_page() -> None:
    publish = {claude_code_protocol.FILE_PATH: word(), claude_code_protocol.ARTIFACT_URL: word()}
    assert not card_owed_check.own_page_publish(claude_code_protocol.ARTIFACT, publish, word())


def test_control_another_action_on_the_recorded_page_is_not_a_publish() -> None:
    page = word()
    action = {claude_code_protocol.ACTION: word(), claude_code_protocol.ARTIFACT_URL: page}
    assert not card_owed_check.own_page_publish(claude_code_protocol.ARTIFACT, action, page)


def test_control_an_asset_upload_to_the_recorded_page_is_not_a_publish() -> None:
    page = word()
    upload = {claude_code_protocol.ARTIFACT_ASSET: True, claude_code_protocol.ARTIFACT_URL: page}
    assert not card_owed_check.own_page_publish(claude_code_protocol.ARTIFACT, upload, page)


def test_control_no_recorded_page_reads_no_publish_as_its_own() -> None:
    publish = {claude_code_protocol.ARTIFACT_URL: word()}
    assert not card_owed_check.own_page_publish(claude_code_protocol.ARTIFACT, publish, None)


def test_control_another_tool_naming_the_recorded_page_is_not_a_publish() -> None:
    page = word()
    assert not card_owed_check.own_page_publish(
        claude_code_protocol.ARTIFACT_DATA, {claude_code_protocol.ARTIFACT_URL: page}, page
    )


def test_must_read_an_edit_outside_every_checkout_as_elsewhere() -> None:
    checkout = folder(word())
    assert card_owed_check.elsewhere(claude_code_protocol.EDIT, edit(folder(word(), word())), [checkout])


def test_control_an_edit_inside_a_checkout_is_not_elsewhere() -> None:
    checkout = folder(word())
    assert not card_owed_check.elsewhere(claude_code_protocol.EDIT, edit(os.path.join(checkout, word())), [checkout])


def test_must_read_a_command_naming_only_paths_outside_every_checkout_as_elsewhere() -> None:
    command = shell(word(), QUOTE + folder(word(), word()) + QUOTE)
    assert card_owed_check.elsewhere(claude_code_protocol.POWERSHELL, command, [folder(word())])


def test_control_a_command_naming_one_path_inside_a_checkout_is_not_elsewhere() -> None:
    checkout = folder(word())
    command = shell(word(), folder(word(), word()), os.path.join(checkout, word()))
    assert not card_owed_check.elsewhere(claude_code_protocol.POWERSHELL, command, [checkout])


def test_control_a_command_naming_no_absolute_path_is_not_elsewhere() -> None:
    assert not card_owed_check.elsewhere(claude_code_protocol.POWERSHELL, shell(word(), word()), [folder(word())])


def test_control_an_edit_naming_a_relative_path_is_not_elsewhere() -> None:
    assert not card_owed_check.elsewhere(claude_code_protocol.EDIT, edit(word()), [folder(word())])


def test_control_another_tool_is_never_elsewhere() -> None:
    assert not card_owed_check.elsewhere(claude_code_protocol.READ, edit(folder(word())), [folder(word())])


def test_must_read_a_shell_check_launch_as_its_checkout() -> None:
    checkout = folder(word())
    assert card_owed_check.launched_checkout(claude_code_protocol.POWERSHELL, gate_launch(checkout)) == checkout


def test_control_another_tool_launches_nothing() -> None:
    assert card_owed_check.launched_checkout(claude_code_protocol.EDIT, gate_launch(folder(word()))) is None


def test_must_judge_nothing_for_a_call_with_no_session() -> None:
    owner = Owner(absolute_bench())
    owed_card(owner.bench)
    assert card_owed_check.evaluate(claude_code_protocol.EDIT, {}, None, handle.EMPTY, owing=owner.owing()) is None


def test_must_judge_nothing_for_the_master() -> None:
    owner = Owner(absolute_bench(), master=True)
    owed_card(owner.bench)
    assert judged(owner, claude_code_protocol.EDIT, edit(os.path.join(owner.bench.checkout, word()))) is None


def test_must_refuse_a_gate_launch_the_page_does_not_show_starting() -> None:
    owner = Owner(absolute_bench())
    ready_card(owner.bench)
    bench = owner.bench
    reason = card_owed.LAUNCH_REFUSAL.format(key=bench.repo, repo=bench.repo, checkout=bench.checkout)
    assert judged(owner, claude_code_protocol.POWERSHELL, gate_launch(bench.checkout)) == (card_owed_check.DENY, reason)


def test_must_refuse_an_edit_into_a_checkout_whose_card_reads_ready() -> None:
    owner = Owner(absolute_bench())
    ready_card(owner.bench)
    bench = owner.bench
    reason = card_owed.EDIT_REFUSAL.format(key=bench.repo, repo=bench.repo, checkout=bench.checkout)
    target = edit(os.path.join(bench.checkout, word()))
    assert judged(owner, claude_code_protocol.EDIT, target) == (card_owed_check.DENY, reason)


def test_control_a_scratchpad_write_is_never_an_edit_of_a_ready_checkout() -> None:
    owner = Owner(absolute_bench())
    ready_card(owner.bench)
    owner.scratch_root = owner.bench.checkout
    assert judged(owner, claude_code_protocol.WRITE, edit(owner.scratch_file())) is None


@pytest.mark.parametrize("discharging_tool", card_owed_check.DISCHARGING_TOOLS)
def test_must_let_a_discharging_call_through_while_a_card_is_owed(discharging_tool: str) -> None:
    owner = Owner(absolute_bench())
    owed_card(owner.bench)
    assert judged(owner, discharging_tool, {}) is None


def test_must_let_a_publish_of_the_sessions_own_page_through_while_a_card_is_owed() -> None:
    page = word()
    owner = Owner(absolute_bench(), page=page)
    owed_card(owner.bench)
    assert judged(owner, claude_code_protocol.ARTIFACT, {claude_code_protocol.ARTIFACT_URL: page}) is None


def test_must_ask_for_the_page_this_session_recorded() -> None:
    owner = Owner(absolute_bench())
    owed_card(owner.bench)
    judged(owner, claude_code_protocol.ARTIFACT, {claude_code_protocol.ARTIFACT_URL: word()})
    assert owner.pages_asked == [owner.bench.session]


def test_control_no_page_is_asked_for_any_other_tool() -> None:
    owner = Owner(absolute_bench())
    owed_card(owner.bench)
    judged(owner, claude_code_protocol.EDIT, edit(os.path.join(owner.bench.checkout, word())))
    assert owner.pages_asked == []


def test_must_judge_nothing_owed_as_no_refusal() -> None:
    owner = Owner(absolute_bench())
    completed = generated.lowercase_token()
    owner.bench.record(gate_status.VERDICT_PASSED, completed)
    owner.bench.card(gate_status.VERDICT_PASSED, completed)
    assert judged(owner, claude_code_protocol.EDIT, edit(os.path.join(owner.bench.checkout, word()))) is None


def test_must_refuse_an_edit_inside_an_owed_cards_checkout_naming_every_owed_line() -> None:
    owner = Owner(absolute_bench())
    owed = owed_card(owner.bench)
    target = edit(os.path.join(owner.bench.checkout, word()))
    assert judged(owner, claude_code_protocol.EDIT, target) == refused(owed)


def test_must_let_an_edit_outside_every_owed_cards_checkout_through() -> None:
    owner = Owner(absolute_bench())
    owed_card(owner.bench)
    assert judged(owner, claude_code_protocol.EDIT, edit(folder(word(), word()))) is None


def told_owed(owner: Owner) -> messages.Text:
    bench, completed = owner.bench, generated.lowercase_token()
    bench.passed(completed)
    return bench.verdict_line(bench.waiter(), completed)


def test_must_refuse_an_edit_outside_the_gated_checkout_while_a_waiter_is_owed_its_verdict() -> None:
    owner = Owner(absolute_bench())
    owed = told_owed(owner)
    assert judged(owner, claude_code_protocol.EDIT, edit(folder(word(), word()))) == refused(owed)


def test_must_refuse_an_edit_inside_the_gated_checkout_while_a_waiter_is_owed_its_verdict() -> None:
    owner = Owner(absolute_bench())
    owed = told_owed(owner)
    target = edit(os.path.join(owner.bench.checkout, word()))
    assert judged(owner, claude_code_protocol.EDIT, target) == refused(owed)


def test_must_let_the_message_that_pays_a_waiter_through() -> None:
    owner = Owner(absolute_bench())
    told_owed(owner)
    assert judged(owner, claude_code_protocol.SEND_MESSAGE, {}) is None


def test_must_refuse_the_next_gate_launch_while_a_waiter_is_owed_the_last_verdict() -> None:
    owner = Owner(absolute_bench())
    owed = told_owed(owner)
    assert judged(owner, claude_code_protocol.POWERSHELL, gate_launch(folder(word()))) == refused(owed)


def test_control_a_gate_launch_with_every_waiter_told_goes_through() -> None:
    owner, completed = Owner(absolute_bench()), generated.lowercase_token()
    owner.bench.passed(completed)
    owner.bench.told({owner.bench.waiter(): completed})
    assert judged(owner, claude_code_protocol.POWERSHELL, gate_launch(folder(word()))) is None


def test_control_a_gate_launch_that_reruns_a_drifted_gate_goes_through() -> None:
    owner = Owner(absolute_bench())
    drifted(owner)
    assert judged(owner, claude_code_protocol.POWERSHELL, gate_launch(folder(word()))) is None


def drifted(owner: Owner) -> messages.Text:
    bench, completed = owner.bench, generated.lowercase_token()
    bench.record(gate_status.VERDICT_DRIFTED, completed)
    bench.card(gate_status.VERDICT_DRIFTED, completed)
    return messages.text(card_owed.DRIFTED_LINE, repo=bench.repo, at=completed)


def test_must_let_an_edit_outside_a_drifted_gates_checkout_through() -> None:
    owner = Owner(absolute_bench())
    drifted(owner)
    assert judged(owner, claude_code_protocol.EDIT, edit(folder(word(), word()))) is None


def test_control_a_drifted_gate_refuses_an_edit_inside_its_checkout() -> None:
    owner = Owner(absolute_bench())
    owed = drifted(owner)
    target = edit(os.path.join(owner.bench.checkout, word()))
    assert judged(owner, claude_code_protocol.EDIT, target) == refused(owed)


def test_must_refuse_every_tool_while_a_stopped_gate_owes_every_running_session_a_message() -> None:
    owner = Owner(absolute_bench())
    handover = OwedHandover(owner.bench.session)
    (first_session, first_address), (second_session, second_address) = handover.peers
    first = messages.text(gate_turn.HANDOVER_LINE, session=first_session, address=first_address)
    second = messages.text(gate_turn.HANDOVER_LINE, session=second_session, address=second_address)
    found = judged(owner, claude_code_protocol.EDIT, edit(folder(word())), turns=handover.turns())
    assert found == refused(first, second)


def test_control_a_send_message_discharges_the_owed_handover() -> None:
    owner = Owner(absolute_bench())
    handover = OwedHandover(owner.bench.session)
    assert judged(owner, claude_code_protocol.SEND_MESSAGE, {}, turns=handover.turns()) is None


def test_must_judge_nothing_and_record_the_error_when_a_read_raises() -> None:
    owner = Raising(absolute_bench())
    owed_card(owner.bench)
    assert judged(owner, claude_code_protocol.ARTIFACT, {claude_code_protocol.ARTIFACT_URL: word()}) is None
    assert [type(error) for error in owner.errors] == [OSError]


def test_must_join_every_owed_line_into_the_refusal_one_per_line() -> None:
    first, second = messages.Text(word()), messages.Text(word())
    listed = (
        card_owed_check.OWED_LINE.format(line=first)
        + text_lines.LINE_END
        + card_owed_check.OWED_LINE.format(line=second)
    )
    reason = card_owed_check.REFUSAL.format(lines=listed)
    assert card_owed_check.refusal([first, second]) == (card_owed_check.DENY, reason)


def test_control_a_shell_call_with_no_command_discharges_nothing() -> None:
    assert not card_owed_check.discharges(claude_code_protocol.POWERSHELL, {}, folder(word()))


def live_owing(master_value: str) -> card_owed_check.Owing:
    files = FakeFiles()
    environ = {**generated_environ(files), master_session.MASTER_SESSION_VARIABLE: master_value}
    return card_owed_check.process_owing(fake_adapters(files, environ=environ))


def test_must_bind_the_launch_check_to_the_live_adapters() -> None:
    files = FakeFiles()
    adapters = fake_adapters(files, environ=generated_environ(files))
    owing = card_owed_check.process_owing(adapters)
    assert bound(owing.launch_refused) == (card_owed_check.launch_refusal_for_card, dict(adapters=adapters))


def test_must_read_the_master_role_from_the_master_variable_set() -> None:
    assert live_owing(master_session.SET).master is True


def test_control_a_master_variable_holding_another_value_is_no_master() -> None:
    assert live_owing(word()).master is False
