import io
import json
import os

import pytest

from harness.hooks import main_checkout_check as gate
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    harness_root,
    messages,
    session_home,
    workspace_names,
)
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, generated_environ, narrowed
from tests.words import folder, line, word

DOUBLE = '"'
SINGLE = "'"
SLASH = "/"
SIBLING_JOIN = "-"
OPEN_CALL, CLOSE_CALL, MEMBER, ARGUMENT_JOIN, ASSIGN = "(", ")", ".", ", ", " = "


def unparsable(text: str) -> str:
    return text.removesuffix(picks.last(text))


class Desk:
    def __init__(self) -> None:
        self.base = folder(word())
        self.settings = os.path.join(self.base, workspace_names.SETTINGS_JSON)
        self.text = json.dumps({word(): {word(): word()}, gate.HOOKS_KEY: {word(): word()}}, indent=generated.count())
        self.files = FakeFiles({self.settings: self.text})
        self.environ = {**generated_environ(self.files), env_names.USERPROFILE: folder(word())}
        account = claude_temp.account_root_in(self.environ, self.files)
        self.quarantine = claude_temp.quarantine_under(account)
        self.state = claude_temp.stop_gate_state_under(account)
        self.records = claude_temp.gate_records_under_root(claude_temp.gate_slot_root_in(self.environ, self.files))
        self.store = claude_temp.index_stores_under(account)
        self.checkout = os.path.join(self.base, generated.repo_name())
        self.files.make_dirs(self.checkout)

    def inside(self) -> str:
        return os.path.join(self.checkout, word(), generated.file_name(workspace_names.PYTHON_SUFFIX))

    def changed(self, tool: str, tool_input: object) -> str | None:
        return gate.gate_change(tool, tool_input, self.settings, files=self.files, environ=self.environ)

    def judged(self, tool: str, tool_input: object) -> tuple[str, messages.Text | None]:
        return gate.evaluate(
            tool, tool_input, checkout=self.checkout, settings=self.settings, files=self.files, environ=self.environ
        )


@pytest.fixture
def desk() -> Desk:
    return Desk()


def edit_input(old: object, new: object, **more: object) -> dict[str, object]:
    return {claude_code_protocol.OLD_STRING: old, claude_code_protocol.NEW_STRING: new, **more}


def test_must_read_the_hooks_object_of_a_settings_document() -> None:
    hooks = {word(): [word()]}
    assert gate.hooks_block(json.dumps({gate.HOOKS_KEY: hooks})) == hooks


def test_must_mark_broken_json_unparsable() -> None:
    assert gate.hooks_block(unparsable(json.dumps({word(): word()}))) is gate.UNPARSABLE


def test_must_mark_a_document_that_is_no_object_unparsable() -> None:
    assert gate.hooks_block(json.dumps([word()])) is gate.UNPARSABLE


def test_must_mark_no_text_unparsable() -> None:
    assert gate.hooks_block(None) is gate.UNPARSABLE


def test_must_read_a_writes_content_as_the_settings_after_it(desk: Desk) -> None:
    content = generated.text()
    assert (
        gate.settings_after(
            claude_code_protocol.WRITE, {claude_code_protocol.CONTENT: content}, desk.settings, files=desk.files
        )
        == content
    )


def test_control_a_write_whose_content_is_no_text_leaves_the_settings_after_it_unknown(desk: Desk) -> None:
    assert (
        gate.settings_after(
            claude_code_protocol.WRITE,
            {claude_code_protocol.CONTENT: generated.number()},
            desk.settings,
            files=desk.files,
        )
        is None
    )


def test_must_replace_only_the_first_match_of_an_edit(desk: Desk) -> None:
    after = gate.settings_after(claude_code_protocol.EDIT, edit_input(DOUBLE, SINGLE), desk.settings, files=desk.files)
    before, quote, after_quote = desk.text.partition(DOUBLE)
    assert (quote, after) == (DOUBLE, before + SINGLE + after_quote)


def test_must_replace_every_match_of_a_replace_all_edit(desk: Desk) -> None:
    tool_input = edit_input(DOUBLE, SINGLE, **{gate.REPLACE_ALL: True})
    assert gate.settings_after(
        claude_code_protocol.EDIT, tool_input, desk.settings, files=desk.files
    ) == desk.text.replace(DOUBLE, SINGLE)


def test_control_an_old_string_the_file_lacks_leaves_the_settings_after_it_unknown(desk: Desk) -> None:
    tool_input = edit_input(generated.lowercase_token(), word())
    assert gate.settings_after(claude_code_protocol.EDIT, tool_input, desk.settings, files=desk.files) is None


def test_control_an_old_string_that_is_no_text_leaves_the_settings_after_it_unknown(desk: Desk) -> None:
    tool_input = edit_input(generated.number(), word())
    assert gate.settings_after(claude_code_protocol.EDIT, tool_input, desk.settings, files=desk.files) is None


def test_control_an_unreadable_settings_file_leaves_the_settings_after_it_unknown(desk: Desk) -> None:
    missing = os.path.join(desk.base, generated.file_name(session_home.JSON_SUFFIX))
    assert gate.settings_after(claude_code_protocol.EDIT, edit_input(DOUBLE, SINGLE), missing, files=desk.files) is None


def write_under(desk: Desk, root: str) -> str | None:
    target = os.path.join(root, generated.file_name(session_home.JSON_SUFFIX))
    tool_input = {claude_code_protocol.FILE_PATH: target, claude_code_protocol.CONTENT: generated.text()}
    return desk.changed(claude_code_protocol.WRITE, tool_input)


def test_must_name_a_write_to_a_quarantine_record(desk: Desk) -> None:
    found = write_under(desk, desk.quarantine)
    assert found is not None
    assert desk.quarantine in found


def test_must_name_a_write_to_the_stop_gates_state(desk: Desk) -> None:
    found = write_under(desk, desk.state)
    assert found is not None
    assert desk.state in found


def test_must_name_a_write_to_a_gate_record(desk: Desk) -> None:
    found = write_under(desk, desk.records)
    assert found is not None
    assert desk.records in found


def test_must_name_a_write_to_the_transcript_store(desk: Desk) -> None:
    found = write_under(desk, desk.store)
    assert found is not None
    assert desk.store in found


def test_control_a_write_beside_a_gates_root_is_no_gate_change(desk: Desk) -> None:
    sibling = desk.quarantine + SIBLING_JOIN + word()
    tool_input = {claude_code_protocol.FILE_PATH: os.path.join(sibling, generated.file_name(session_home.JSON_SUFFIX))}
    assert desk.changed(claude_code_protocol.WRITE, tool_input) is None


def profile_settings(desk: Desk) -> str:
    return os.path.join(desk.environ[env_names.USERPROFILE], claude_temp.CLAUDE_FOLDER, workspace_names.SETTINGS_JSON)


def test_must_name_the_settings_under_the_environment_s_profile(desk: Desk) -> None:
    assert gate.settings_in(desk.environ) == profile_settings(desk)


def test_control_an_environment_with_no_profile_names_no_settings() -> None:
    assert gate.settings_in({}) is None


def without_profile(environ: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in environ.items() if key != env_names.USERPROFILE}


def test_control_with_no_settings_named_a_write_is_no_gate_change(desk: Desk) -> None:
    tool_input = {claude_code_protocol.FILE_PATH: profile_settings(desk), claude_code_protocol.CONTENT: desk.text}
    found = gate.gate_change(
        claude_code_protocol.WRITE, tool_input, files=desk.files, environ=without_profile(desk.environ)
    )
    assert found is None


def test_must_read_the_settings_from_the_environment_s_profile_when_none_is_named(desk: Desk) -> None:
    settings = profile_settings(desk)
    desk.files.write_text(settings, desk.text)
    tool_input = {claude_code_protocol.FILE_PATH: settings, claude_code_protocol.CONTENT: unparsable(desk.text)}
    found = gate.gate_change(claude_code_protocol.WRITE, tool_input, files=desk.files, environ=desk.environ)
    assert found == messages.text(gate.MADE_UNPARSABLE)


def test_control_a_read_is_no_gate_change(desk: Desk) -> None:
    tool_input = {claude_code_protocol.FILE_PATH: desk.settings}
    assert desk.changed(claude_code_protocol.READ, tool_input) is None


def test_control_a_write_naming_no_file_is_no_gate_change(desk: Desk) -> None:
    assert desk.changed(claude_code_protocol.EDIT, {}) is None


def test_control_an_input_that_is_no_object_is_no_gate_change(desk: Desk) -> None:
    assert desk.changed(claude_code_protocol.EDIT, generated.text()) is None


def test_must_hold_a_folder_under_itself(desk: Desk) -> None:
    assert gate.under(desk.checkout, desk.checkout, files=desk.files)


def test_must_hold_a_file_inside_a_folder_under_it(desk: Desk) -> None:
    assert gate.under(desk.inside(), desk.checkout, files=desk.files)


def test_control_a_sibling_whose_name_starts_the_same_is_not_under_it(desk: Desk) -> None:
    assert not gate.under(desk.checkout + SIBLING_JOIN + word(), desk.checkout, files=desk.files)


def test_must_spell_the_checkout_from_the_profile_in_each_form() -> None:
    profile, repo = folder(word()), generated.repo_name()
    spellings = gate.checkout_spellings(os.path.join(profile, repo), {env_names.USERPROFILE: profile})
    back, forward = os.sep + repo.lower(), SLASH + repo.lower()
    expected = {spelling + rest for spelling in gate.PROFILE_SPELLINGS for rest in (back, forward)}
    assert expected <= set(spellings)


def test_control_with_no_profile_the_checkout_is_spelled_by_its_own_path_alone() -> None:
    checkout = os.path.join(folder(word()), generated.repo_name())
    full = os.path.normcase(os.path.abspath(checkout)).lower()
    assert set(gate.checkout_spellings(checkout, {})) == {full, full.replace(os.sep, SLASH)}


@pytest.mark.parametrize("copy_verb", gate.COPY_VERBS)
def test_must_find_a_copy_whose_last_word_lands_in_the_checkout(copy_verb: str) -> None:
    checkout = folder(word())
    statement = line(copy_verb, word(), os.path.join(checkout, word()))
    assert gate.statement_writes(statement, spelling(checkout), python=False)


@pytest.mark.parametrize("copy_verb", gate.COPY_VERBS)
def test_control_a_copy_naming_nothing_writes_nothing(copy_verb: str) -> None:
    checkout = folder(word())
    assert not gate.statement_writes(copy_verb, spelling(checkout), python=False)


def spelling(path: str) -> list[str]:
    return [os.path.normcase(path).lower()]


def test_must_find_a_path_inside_the_checkout() -> None:
    checkout = folder(word())
    assert gate.names_checkout(os.path.join(checkout, word()), spelling(checkout))


def test_must_find_the_checkout_quoted() -> None:
    checkout = folder(word())
    assert gate.names_checkout(SINGLE + checkout + SINGLE, spelling(checkout))


def test_must_find_the_checkout_alone() -> None:
    checkout = folder(word())
    assert gate.names_checkout(checkout, spelling(checkout))


def test_control_a_sibling_that_only_starts_the_same_names_no_checkout() -> None:
    checkout = folder(word())
    assert not gate.names_checkout(checkout + SIBLING_JOIN + word(), spelling(checkout))


def test_must_deny_a_file_tool_write_in_the_checkout_naming_the_worktree_to_use(desk: Desk) -> None:
    decision, reason = desk.judged(claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: desk.inside()})
    repo = os.path.basename(desk.checkout)
    worktrees = session_home.worktrees_in(desk.environ)
    worktree = gate.WORKTREE_ADD.format(checkout=desk.checkout, worktrees=worktrees, repo=repo)
    assert (decision, worktree in narrowed(reason, str)) == (gate.DENY, True)


def test_must_deny_a_gate_change_naming_why(desk: Desk) -> None:
    tool_input = {
        claude_code_protocol.FILE_PATH: desk.settings,
        claude_code_protocol.CONTENT: unparsable(desk.text),
    }
    decision, reason = desk.judged(claude_code_protocol.WRITE, tool_input)
    assert (decision, gate.MADE_UNPARSABLE in narrowed(reason, str)) == (gate.DENY, True)


def test_must_guard_this_clone_s_main_checkout_when_none_is_named(desk: Desk) -> None:
    main = session_home.main_checkout_with(harness_root.ROOT, desk.files)
    tool_input = {
        claude_code_protocol.FILE_PATH: os.path.join(main, generated.file_name(workspace_names.PYTHON_SUFFIX))
    }
    found = gate.evaluate(claude_code_protocol.EDIT, tool_input, files=desk.files, environ=desk.environ)
    assert picks.first(found) == gate.DENY


def test_control_a_write_outside_the_checkout_is_deferred(desk: Desk) -> None:
    tool_input = {claude_code_protocol.FILE_PATH: os.path.join(desk.base, generated.file_name(generated.extension()))}
    assert desk.judged(claude_code_protocol.WRITE, tool_input) == (gate.DEFER, None)


def test_control_a_tool_that_writes_nothing_is_deferred(desk: Desk) -> None:
    tool_input = {claude_code_protocol.FILE_PATH: desk.checkout}
    assert desk.judged(claude_code_protocol.READ, tool_input) == (gate.DEFER, None)


def called(function: str, *arguments: str) -> str:
    return function + OPEN_CALL + ARGUMENT_JOIN.join(arguments) + CLOSE_CALL


def member(owner: str, name: str) -> str:
    return owner + MEMBER + name


def path_replace(source: str, target: str) -> str:
    return called(member(called(member(gate.PATHLIB_MODULE, gate.PATH_CLASS), source), gate.PY_REPLACE), target)


def string_replace(name: str, text: str, old: str, new: str) -> str:
    return name + ASSIGN + called(member(text, gate.PY_REPLACE), old, new)


def quoted_path(path: str) -> str:
    return DOUBLE + path + DOUBLE


def checkout_file(checkout: str) -> str:
    return os.path.join(checkout, generated.file_name(workspace_names.MARKDOWN_SUFFIX))


def test_must_block_pathlibs_replace_onto_a_checkout_path() -> None:
    checkout = folder(word())
    source, target = quoted_path(checkout_file(checkout)), quoted_path(checkout_file(checkout))
    assert gate.writing_statement(path_replace(source, target), spelling(checkout), python=True)


def test_must_block_pathlibs_replace_onto_a_joined_path() -> None:
    checkout = folder(word())
    text = path_replace(quoted_path(checkout_file(checkout)), called(gate.OS_PATH_JOIN, word(), quoted_path(word())))
    assert gate.writing_statement(text, spelling(checkout), python=True)


def test_must_block_os_replace_onto_a_checkout_path() -> None:
    checkout = folder(word())
    source, target = quoted_path(checkout_file(checkout)), quoted_path(checkout_file(checkout))
    assert gate.writing_statement(
        called(member(gate.OS_MODULE, gate.PY_REPLACE), source, target), spelling(checkout), python=True
    )


def test_control_a_string_replace_on_a_checkout_path_writes_nothing() -> None:
    checkout = folder(word())
    text = string_replace(word(), quoted_path(checkout_file(checkout)), quoted_path(word()), quoted_path(word()))
    assert gate.writing_statement(text, spelling(checkout), python=True) is None


def test_control_a_string_replace_on_text_read_from_a_checkout_path_writes_nothing() -> None:
    checkout = folder(word())
    read = called(member(called(gate.PY_OPEN, quoted_path(checkout_file(checkout))), io.TextIOBase.read.__name__))
    text = string_replace(word(), read, quoted_path(word()), quoted_path(word()))
    assert gate.writing_statement(text, spelling(checkout), python=True) is None


@pytest.mark.parametrize("file_write_command", gate.FILE_WRITE_COMMANDS)
def test_must_block_a_shell_write_word_outside_quotes_naming_a_checkout_path(file_write_command: str) -> None:
    checkout = folder(word())
    first, second = quoted_path(checkout_file(checkout)), quoted_path(checkout_file(checkout))
    assert gate.writing_statement(line(file_write_command, first, second), spelling(checkout))


@pytest.mark.parametrize("file_write_command", gate.FILE_WRITE_COMMANDS)
@pytest.mark.parametrize("python_program", gate.PYTHON_PROGRAMS)
def test_control_a_write_word_inside_a_quoted_argument_is_data(file_write_command: str, python_program: str) -> None:
    checkout = folder(word())
    script = quoted_path(os.path.join(checkout, generated.file_name(workspace_names.PYTHON_SUFFIX)))
    data = quoted_path(line(file_write_command, word()))
    command = line(python_program, script, word(), data)
    assert gate.writing_statement(command, spelling(checkout)) is None
