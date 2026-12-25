import os
import re
from dataclasses import dataclass, field
from typing import Any

import pytest

from harness.hooks import main_checkout_check as check
from harness.hooks import shell_command_rules
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    git_args,
    messages,
    session_home,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, generated_environ, narrowed
from tests.words import folder, line, quoted, word

APOSTROPHE = "'"
SLASH = "/"
DOLLAR = "$"
DASH = "-"
LONG_DASH = "--"
ASSIGN = " = "
PIPE = "|"
REDIRECT = ">"
STREAM_FOLD = ">&"
TARGET_SEPARATOR = "--"
PLACEHOLDER = re.compile(r"<[^>]+>")
PYTHON_WRITER = """{name} = r{path}
with open({name}, {mode}) as {handle}:
    {handle}.write({name})
"""
PYTHON_READER = """{name} = r{path}
with open({name}) as {handle}:
    {handle}.read()
"""
PARAMETER_SCRIPT = """param([string]${name})
{writer} {option} ${name} {value} {word}
"""


class LinkedFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.targets: dict[str, str] = {}

    def real_path(self, path: str) -> str:
        normal = os.path.normpath(path)
        for link, target in self.targets.items():
            if os.path.normcase(normal) == os.path.normcase(link) or os.path.normcase(normal).startswith(
                os.path.normcase(link) + os.sep
            ):
                return target + normal[len(link) :]
        return normal


@dataclass
class Place:
    files: LinkedFiles = field(default_factory=LinkedFiles)
    checkout: str = field(default_factory=lambda: folder(word(), generated.repo_name()))
    worktree: str = field(default_factory=lambda: folder(word(), generated.repo_name()))
    settings: str = field(default_factory=lambda: folder(word(), workspace_names.SETTINGS_JSON))
    scripts: str = field(default_factory=lambda: folder(word()))
    environ: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.environ = {**generated_environ(self.files), env_names.USERPROFILE: folder(word()), **self.environ}

    @property
    def account(self) -> str:
        return claude_temp.account_root_in(self.environ, self.files)

    @property
    def records(self) -> str:
        return claude_temp.gate_records_under_root(claude_temp.gate_slot_root_in(self.environ, self.files))

    def inside(self) -> str:
        return os.path.join(self.checkout, word(), word() + workspace_names.PYTHON_SUFFIX)

    def in_worktree(self) -> str:
        return os.path.join(self.worktree, word(), word() + workspace_names.PYTHON_SUFFIX)

    def script(self, body: str, suffix: str = workspace_names.POWERSHELL_SUFFIX) -> str:
        path = os.path.join(self.scripts, word() + suffix)
        self.files.write_text(path, body)
        return path

    def judged(self, tool: str, tool_input: dict[str, Any]) -> tuple[str, messages.Text | None]:
        return check.evaluate(tool, tool_input, self.checkout, self.settings, files=self.files, environ=self.environ)

    def shell(self, command: str) -> str:
        decision, _ = self.judged(claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: command})
        return decision

    def worktree_named(self, reason: str) -> bool:
        repo = os.path.basename(os.path.normpath(self.checkout))
        return (
            check.WORKTREE_ADD.format(
                checkout=self.checkout, worktrees=session_home.worktrees_in(self.environ), repo=repo
            )
            in reason
        )

    def changed(self, target: str, tool: str = claude_code_protocol.WRITE) -> str | None:
        tool_input = {claude_code_protocol.FILE_PATH: target, claude_code_protocol.CONTENT: word()}
        return check.hook_change(tool, tool_input, self.settings, files=self.files, environ=self.environ)


def written(path: str) -> dict[str, str]:
    return {claude_code_protocol.FILE_PATH: path, claude_code_protocol.CONTENT: word()}


def ps_file(path: str) -> str:
    return line(check.PWSH_PROGRAM, check.FILE_OPTION, quoted(path))


def single(path: str) -> str:
    return APOSTROPHE + path + APOSTROPHE


def option() -> str:
    return DASH + word()


def long_option() -> str:
    return LONG_DASH + word()


def variable() -> str:
    return DOLLAR + word()


def python(python_program: str = picks.first(check.PYTHON_PROGRAMS)) -> str:
    return python_program


def test_must_deny_an_edit_inside_the_main_checkout_naming_the_worktree_to_make() -> None:
    place = Place()
    decision, reason = place.judged(claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: place.inside()})
    assert (decision, place.worktree_named(narrowed(reason, str))) == (check.DENY, True)


def test_must_deny_a_write_at_the_main_checkout_root() -> None:
    place = Place()
    target = os.path.join(place.checkout, workspace_names.AGENTS_MD)
    assert picks.first(place.judged(claude_code_protocol.WRITE, written(target))) == check.DENY


def test_must_deny_a_notebook_edit_inside_the_main_checkout() -> None:
    place = Place()
    tool_input = {claude_code_protocol.NOTEBOOK_PATH: place.inside()}
    assert picks.first(place.judged(claude_code_protocol.NOTEBOOK_EDIT, tool_input)) == check.DENY


def test_must_deny_a_forward_slash_spelling_of_a_main_checkout_file() -> None:
    place = Place()
    target = place.checkout.replace(os.sep, SLASH) + SLASH + word() + workspace_names.PYTHON_SUFFIX
    assert picks.first(place.judged(claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: target})) == check.DENY


def test_must_deny_a_main_checkout_file_reached_through_a_junction() -> None:
    place = Place()
    link = folder(word(), word())
    place.files.targets[link] = os.path.join(place.checkout, word())
    target = os.path.join(link, workspace_names.SKILL_MD)
    assert picks.first(place.judged(claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: target})) == check.DENY


def test_control_the_same_edit_in_a_worktree_defers() -> None:
    place = Place()
    tool_input = {claude_code_protocol.FILE_PATH: place.in_worktree()}
    assert place.judged(claude_code_protocol.EDIT, tool_input) == (check.DEFER, None)


def test_control_a_sibling_whose_name_starts_with_the_checkout_defers() -> None:
    place = Place()
    target = os.path.join(place.checkout + word(), word() + workspace_names.PYTHON_SUFFIX)
    assert picks.first(place.judged(claude_code_protocol.WRITE, written(target))) == check.DEFER


def test_control_a_read_of_a_main_checkout_file_defers() -> None:
    place = Place()
    tool_input = {claude_code_protocol.FILE_PATH: place.inside()}
    assert picks.first(place.judged(claude_code_protocol.READ, tool_input)) == check.DEFER


def test_control_running_a_main_checkout_script_defers() -> None:
    place = Place()
    assert place.shell(line(python(), quoted(place.inside()))) == check.DEFER


def test_must_deny_a_script_writing_a_main_checkout_file_through_a_variable() -> None:
    place, name = Place(), variable()
    body = "".join(
        text + text_lines.LINE_END
        for text in (name + ASSIGN + single(place.inside()), line(check.SET_CONTENT, name, option(), word()))
    )
    assert place.shell(ps_file(place.script(body))) == check.DENY


def test_must_deny_a_relative_write_after_the_script_moves_into_the_checkout() -> None:
    place = Place()
    body = text_lines.LINE_END.join(
        [
            line(check.SET_LOCATION, single(place.checkout)),
            line(check.SET_CONTENT, os.path.join(word(), word()), option(), word()),
        ]
    )
    assert place.shell(ps_file(place.script(body))) == check.DENY


def test_control_a_relative_write_after_the_script_moves_on_to_a_worktree_defers() -> None:
    place = Place()
    body = text_lines.LINE_END.join(
        [
            line(check.SET_LOCATION, single(place.checkout)),
            line(check.SET_LOCATION, single(place.worktree)),
            line(check.SET_CONTENT, os.path.join(word(), word()), option(), word()),
        ]
    )
    assert place.shell(ps_file(place.script(body))) == check.DEFER


def test_control_a_variable_holding_command_output_writes_nothing_into_the_checkout() -> None:
    place, name = Place(), variable()
    body = text_lines.LINE_END.join(
        [
            name + ASSIGN + line(git_args.GIT, git_args.CHECKOUT_OPTION, single(place.checkout), git_args.STATUS),
            line(name, PIPE, check.OUT_FILE, single(place.in_worktree())),
        ]
    )
    assert place.shell(ps_file(place.script(body))) == check.DEFER


def test_must_deny_tee_object_into_the_main_checkout() -> None:
    place = Place()
    command = line(word(), word(), PIPE, check.TEE_OBJECT, option(), quoted(place.inside()))
    assert place.shell(command) == check.DENY


def test_must_deny_a_download_saved_into_the_main_checkout() -> None:
    place = Place()
    command = line(word(), option(), generated.host(), check.OUT_FILE_OPTION, quoted(place.inside()))
    assert place.shell(command) == check.DENY


def test_must_deny_export_csv_into_the_main_checkout() -> None:
    place = Place()
    command = line(word(), PIPE, check.EXPORT_COMMAND_PREFIX + word(), option(), quoted(place.inside()))
    assert place.shell(command) == check.DENY


def test_control_export_csv_into_a_worktree_defers() -> None:
    place = Place()
    command = line(word(), PIPE, check.EXPORT_COMMAND_PREFIX + word(), option(), quoted(place.in_worktree()))
    assert place.shell(command) == check.DEFER


def python_writer(path: str, write_mode: str = picks.first(check.WRITE_MODES)) -> str:
    mode = APOSTROPHE + write_mode + APOSTROPHE
    return PYTHON_WRITER.format(name=word(), path=single(path), mode=mode, handle=word())


@pytest.mark.parametrize("python_program", check.PYTHON_PROGRAMS)
@pytest.mark.parametrize("write_mode", check.WRITE_MODES)
def test_must_deny_a_python_script_that_opens_a_main_checkout_file_for_writing(
    python_program: str, write_mode: str
) -> None:
    place = Place()
    script = place.script(python_writer(place.inside(), write_mode=write_mode), workspace_names.PYTHON_SUFFIX)
    assert place.shell(line(python(python_program=python_program), quoted(script))) == check.DENY


def test_control_the_same_python_write_into_a_worktree_defers() -> None:
    place = Place()
    script = place.script(python_writer(place.in_worktree()), workspace_names.PYTHON_SUFFIX)
    assert place.shell(line(python(), quoted(script))) == check.DEFER


def test_control_a_python_script_that_only_reads_a_main_checkout_file_defers() -> None:
    place = Place()
    body = PYTHON_READER.format(name=word(), path=single(place.inside()), handle=word())
    script = place.script(body, workspace_names.PYTHON_SUFFIX)
    assert place.shell(line(python(), quoted(script))) == check.DEFER


def git_in(place: Place, *arguments: str) -> str:
    return line(git_args.GIT, git_args.CHECKOUT_OPTION, quoted(place.checkout), *arguments)


WRITE_VERBS = tuple(verb for verb in check.GIT_WRITE_VERBS if verb not in check.FAST_FORWARD_VERBS)


@pytest.mark.parametrize("write_verb", WRITE_VERBS)
def test_must_deny_a_git_write_into_the_main_checkout(write_verb: str) -> None:
    place = Place()
    assert place.shell(git_in(place, write_verb, word() + generated.extension())) == check.DENY


@pytest.mark.parametrize("write_verb", WRITE_VERBS)
def test_must_deny_a_git_checkout_of_a_ref_over_a_main_checkout_path(write_verb: str) -> None:
    place = Place()
    assert place.shell(git_in(place, write_verb, git_args.ORIGIN_MAIN, TARGET_SEPARATOR, word())) == check.DENY


def test_must_deny_set_content_of_a_main_checkout_file() -> None:
    place = Place()
    assert place.shell(line(check.SET_CONTENT, option(), quoted(place.inside()), option(), word())) == check.DENY


def test_must_deny_a_forward_slash_new_item_into_the_main_checkout() -> None:
    place = Place()
    target = place.checkout.replace(os.sep, SLASH) + SLASH + word() + workspace_names.PYTHON_SUFFIX
    assert place.shell(line(check.NEW_ITEM, option(), word(), option(), quoted(target))) == check.DENY


def test_must_deny_a_redirection_into_the_main_checkout() -> None:
    place = Place()
    assert place.shell(line(word(), word(), REDIRECT, quoted(place.inside()))) == check.DENY


def test_must_deny_a_copy_whose_destination_is_the_main_checkout() -> None:
    place = Place()
    command = line(
        check.COPY_ITEM, option(), quoted(place.in_worktree()), check.DESTINATION_OPTION, quoted(place.inside())
    )
    assert place.shell(command) == check.DENY


def test_control_a_copy_from_the_main_checkout_into_a_worktree_defers() -> None:
    place = Place()
    command = line(
        check.COPY_ITEM, option(), quoted(place.inside()), check.DESTINATION_OPTION, quoted(place.in_worktree())
    )
    assert place.shell(command) == check.DEFER


def test_control_the_same_set_content_in_a_worktree_defers() -> None:
    place = Place()
    assert place.shell(line(check.SET_CONTENT, option(), quoted(place.in_worktree()), option(), word())) == check.DEFER


def test_control_git_status_of_the_main_checkout_defers() -> None:
    place = Place()
    assert place.shell(git_in(place, git_args.STATUS, long_option())) == check.DEFER


@pytest.mark.parametrize("stash_read", check.STASH_READS)
def test_must_pass_a_stash_read_of_the_main_checkout(stash_read: str) -> None:
    place = Place()
    read = stash_read
    assert place.shell(git_in(place, check.STASH_VERB, read, option())) == check.DEFER


def test_control_a_stash_write_in_the_main_checkout_is_denied() -> None:
    place = Place()
    assert place.shell(git_in(place, check.STASH_VERB, word(), option(), word())) == check.DENY


@pytest.mark.parametrize("fast_forward_verb", check.FAST_FORWARD_VERBS)
def test_control_a_fast_forward_of_the_main_checkout_defers(fast_forward_verb: str) -> None:
    place = Place()
    verb = fast_forward_verb
    assert place.shell(git_in(place, verb, check.FAST_FORWARD_OPTION, word(), word())) == check.DEFER


def test_control_a_read_with_its_error_stream_folded_in_defers() -> None:
    place = Place()
    folded = generated.digit() + STREAM_FOLD + generated.digit()
    assert place.shell(git_in(place, word(), long_option(), folded)) == check.DEFER


def test_control_a_script_that_only_reads_the_main_checkout_defers() -> None:
    place = Place()
    body = "".join(
        text + text_lines.LINE_END
        for text in (line(word(), option(), quoted(place.inside())), git_in(place, git_args.STATUS, long_option()))
    )
    assert place.shell(ps_file(place.script(body))) == check.DEFER


def test_limit_a_path_handed_to_a_script_as_an_argument_is_not_seen() -> None:
    place, name = Place(), word()
    body = PARAMETER_SCRIPT.format(name=name, writer=check.SET_CONTENT, option=option(), value=option(), word=word())
    assert place.shell(line(ps_file(place.script(body)), DASH + name, quoted(place.inside()))) == check.DEFER


def test_must_deny_and_eject_a_write_to_a_quarantine_record() -> None:
    place = Place()
    target = os.path.join(claude_temp.quarantine_under(place.account), word())
    assert (picks.first(place.judged(claude_code_protocol.WRITE, written(target))), bool(place.changed(target))) == (
        check.DENY,
        True,
    )


def test_must_eject_a_write_to_the_stop_hook_state() -> None:
    place = Place()
    assert place.changed(os.path.join(claude_temp.stop_hook_state_under(place.account), claude_temp.DECISIONS_LOG))


def test_must_eject_a_forged_gate_record() -> None:
    place = Place()
    assert place.changed(
        os.path.join(place.records, claude_temp.checkout_key_with(place.checkout, place.files), word())
    )


def test_must_eject_a_write_to_the_transcript_store() -> None:
    place = Place()
    assert place.changed(os.path.join(claude_temp.index_stores_under(place.account), word()))


def test_control_a_sibling_of_the_stop_hook_state_is_no_hook_change() -> None:
    place = Place()
    assert place.changed(os.path.join(claude_temp.stop_hook_state_under(place.account) + word(), word())) is None


def test_control_a_file_beside_the_gate_records_is_no_hook_change() -> None:
    place = Place()
    assert place.changed(os.path.join(claude_temp.gate_slot_root_in(place.environ, place.files), word())) is None


def test_control_a_sibling_of_the_transcript_store_is_no_hook_change() -> None:
    place = Place()
    assert place.changed(os.path.join(claude_temp.index_stores_under(place.account) + word(), word())) is None


def test_must_eject_a_quarantine_write_through_a_junction_to_it() -> None:
    place = Place()
    link = folder(word(), word())
    place.files.targets[link] = claude_temp.quarantine_under(place.account)
    assert place.changed(os.path.join(link, word()))


def test_must_eject_a_quarantine_write_in_a_short_spelling() -> None:
    place = Place()
    short = folder(word())
    place.files.make_dirs(short)
    place.files.long_names[os.path.normpath(short)] = claude_temp.quarantine_under(place.account)
    assert place.changed(os.path.join(short, word()))


def test_must_keep_the_hooks_state_under_the_account_root() -> None:
    place = Place()
    roots = (
        claude_temp.stop_hook_state_under(place.account),
        claude_temp.quarantine_under(place.account),
        claude_temp.index_stores_under(place.account),
    )
    assert [check.under(root, place.account, files=place.files) for root in roots] == [True] * len(roots)


def test_control_the_hooks_state_is_never_under_the_gate_records() -> None:
    place = Place()
    assert not check.under(claude_temp.stop_hook_state_under(place.account), place.records, files=place.files)


def test_control_a_main_checkout_edit_is_denied_but_never_ejects() -> None:
    place = Place()
    assert place.changed(place.inside(), claude_code_protocol.EDIT) is None


def test_must_fill_in_a_worktree_command_that_passes_the_branch_naming_rule() -> None:
    place, session = Place(), generated.session_id()
    repo = os.path.basename(os.path.normpath(place.checkout))
    worktrees = session_home.worktrees_in(place.environ)
    command = check.WORKTREE_ADD.format(checkout=place.checkout, worktrees=worktrees, repo=repo)
    profile = place.environ[env_names.USERPROFILE]
    filled = PLACEHOLDER.sub(session, command)
    assert shell_command_rules.session_branch_violation(filled, session, profile) is None
