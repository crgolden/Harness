import dataclasses
import json
import os
import posixpath
import socket
from collections.abc import Sequence
from typing import Any

import pytest

from harness.hooks import shell_command_rules
from harness.hooks import triage_check as gate
from harness.shared import (
    claude_code_protocol,
    exit_codes,
    git_args,
    plain_words,
    pwsh_args,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from tests import fakes, picks, words
from tests.fakes import narrowed
from tests.hooks import triage_bench
from tests.hooks.triage_bench import LinkedFiles, RecordFold

SCRIPT_SUFFIX = picks.second(os.path.splitext(workspace_names.GATE_PS1))
DEVICE_MARK = "?"
PARAMETER_MARK = "-"
VARIABLE_MARK = "$"
HOME_MARK = "~"
SINGLE_QUOTE = "'"
OPERATOR_MARK = ";"
PIPE_MARK = "|"
SUBEXPRESSION_OPEN = "$("
SUBEXPRESSION_CLOSE = ")"
LONG_MARK = "--"
VALUE_MARK = "="
CALL_MARK = "&"
GLOB_MARK = "*"
ANCESTOR_MARK = "~"
PARENT_MARK = "^"
LIST_MARK = ","
JMES_ALL = "[]."
SCHEME_MARK = "://"
REDIRECT_MARK = ">"
BRACKET_OPEN = "["
LABEL_MARK = ":"
WORD_JOIN = "_"
JSON_OPEN = "{"
ARRAY_OPEN = "@("
CREDENTIALS_MARK = "@"
NOT_ASCII = "é"


def subexpression(text: str) -> str:
    return SUBEXPRESSION_OPEN + text + SUBEXPRESSION_CLOSE


def new_name() -> str:
    return generated.lowercase_token()


@pytest.fixture
def files() -> LinkedFiles:
    return LinkedFiles()


@dataclasses.dataclass(frozen=True)
class Tree:
    root: str
    worktrees: str
    editable: str
    other_repo: str
    reads: str
    denied: str
    outside: str
    projects: str
    spill_dir: str
    denied_spill_dir: str
    script: str
    skill: str
    host: str
    config_path: str


def build_tree(root: str, files: LinkedFiles) -> Tree:
    worktrees, reads, projects = (
        os.path.join(root, new_name()),
        os.path.join(root, new_name()),
        os.path.join(root, new_name()),
    )
    project, session = new_name(), new_name()
    tree = Tree(
        root=root,
        worktrees=worktrees,
        editable=os.path.join(worktrees, new_name()),
        other_repo=os.path.join(worktrees, new_name()),
        reads=reads,
        denied=os.path.join(reads, new_name()),
        outside=os.path.join(root, new_name()),
        projects=projects,
        spill_dir=os.path.join(projects, project, session, gate.TOOL_RESULTS),
        denied_spill_dir=os.path.join(projects, project, new_name(), gate.TOOL_RESULTS),
        script=os.path.join(root, new_name(), generated.file_name(SCRIPT_SUFFIX)),
        skill=new_name() + claude_code_protocol.SKILL_NAMESPACE_MARK + new_name(),
        host=generated.host(),
        config_path=os.path.join(root, new_name()),
    )
    write_config(
        files,
        tree.config_path,
        {
            gate.WORKTREES_ROOT: worktrees,
            gate.READ_ROOTS: [worktrees, reads],
            gate.ALLOWED_SCRIPTS: [tree.script],
            gate.ALLOWED_SKILLS: [tree.skill],
            gate.ALLOWED_CLIS: list(gate.READ_CLIS),
            gate.DENIED_ROOTS: [tree.denied, os.path.dirname(tree.denied_spill_dir)],
            gate.EDITABLE_REPOS: [os.path.basename(tree.editable)],
            gate.GIT_REPOS: [os.path.basename(tree.editable), os.path.basename(tree.other_repo)],
            gate.CWD: worktrees,
            gate.TOOL_RESULTS_ROOT: projects,
            gate.WEB_FETCH_HOSTS: [tree.host],
        },
    )
    return tree


def write_config(files: LinkedFiles, path: str, raw: dict[str, Any]) -> str:
    return triage_bench.write_config(files, path, raw)


@pytest.fixture
def tree(files: LinkedFiles) -> Tree:
    return build_tree(triage_bench.new_root(), files)


@pytest.fixture
def triage(files: LinkedFiles, tree: Tree) -> gate.Triage:
    return triage_bench.triage_of(files, environ=triage_bench.environ_for(tree.root))


@pytest.fixture
def config(tree: Tree, triage: gate.Triage) -> gate.Config:
    return gate.load_config(tree.config_path, triage)


def test_load_config_lowercases_repo_names_and_keeps_only_named_skills_and_hosts(
    files: LinkedFiles, triage: gate.Triage
) -> None:
    root = triage_bench.new_root()
    worktrees, editable, git_repo, skill, host = root, new_name(), new_name(), new_name(), generated.host()
    path = write_config(
        files,
        os.path.join(root, new_name()),
        {
            gate.WORKTREES_ROOT: worktrees,
            gate.EDITABLE_REPOS: [editable.upper()],
            gate.GIT_REPOS: [git_repo.upper()],
            gate.ALLOWED_SKILLS: [skill, len(skill)],
            gate.ALLOWED_CLIS: [gate.GH.upper(), len(skill)],
            gate.WEB_FETCH_HOSTS: [host.upper() + picks.first(gate.DOT_PARTS), picks.first(gate.DOT_PARTS), len(host)],
        },
    )
    loaded = gate.load_config(path, triage)
    assert loaded[gate.ALLOWED_CLIS] == {gate.GH}
    assert (loaded[gate.EDITABLE_REPOS], loaded[gate.EDITABLE_NAMES]) == ({editable}, [editable.upper()])
    assert loaded[gate.GIT_REPOS] == {git_repo}
    assert loaded[gate.ALLOWED_SKILLS] == {skill}
    assert loaded[gate.WEB_FETCH_HOSTS] == [host]


def test_load_config_without_a_cwd_or_tool_results_root_works_in_the_worktrees_root(
    files: LinkedFiles, triage: gate.Triage
) -> None:
    root = triage_bench.new_root()
    loaded = gate.load_config(write_config(files, os.path.join(root, new_name()), {gate.WORKTREES_ROOT: root}), triage)
    assert (loaded[gate.CWD], loaded[gate.TOOL_RESULTS_ROOTS]) == (root, [])


def test_control_load_config_with_a_cwd_works_there(files: LinkedFiles, triage: gate.Triage) -> None:
    root = triage_bench.new_root()
    cwd = os.path.join(root, new_name())
    path = write_config(files, os.path.join(root, new_name()), {gate.WORKTREES_ROOT: root, gate.CWD: cwd})
    assert gate.load_config(path, triage)[gate.CWD] == cwd


def test_load_config_holds_the_triage_it_was_read_through(files: LinkedFiles, triage: gate.Triage, tree: Tree) -> None:
    assert gate.load_config(tree.config_path, triage)[gate.TRIAGE] is triage


def test_both_forms_keep_each_spelling_once(tree: Tree, files: LinkedFiles) -> None:
    forms = gate.both_forms([tree.editable, tree.editable], files)
    assert forms == gate.both_forms([tree.editable], files)
    assert gate.normalize(tree.editable) in forms
    assert gate.resolved(tree.editable, files) in forms


def test_must_keep_a_linked_folders_target_as_its_second_form(tree: Tree, files: LinkedFiles) -> None:
    files.link(tree.editable, tree.outside)
    assert gate.both_forms([tree.editable], files) == [gate.normalize(tree.editable), gate.normalize(tree.outside)]


def unc_path() -> str:
    return os.sep + os.sep + new_name() + os.sep + new_name()


def test_must_find_a_trailing_dot_hostile() -> None:
    assert gate.hostile_component(words.folder(new_name(), new_name() + gate.DOT)) is True


def test_must_find_a_trailing_space_hostile() -> None:
    assert gate.hostile_component(words.folder(new_name(), new_name() + words.SPACE)) is True


def test_must_find_a_data_stream_past_the_drive_hostile() -> None:
    stream = words.DRIVE_MARK + words.DRIVE_MARK + new_name()
    assert gate.hostile_component(words.folder(new_name(), new_name()) + stream) is True


def test_must_find_a_colon_in_a_relative_path_hostile() -> None:
    assert gate.hostile_component(new_name() + words.DRIVE_MARK + new_name()) is True


def test_control_a_plain_absolute_path_is_not_hostile() -> None:
    assert gate.hostile_component(words.folder(new_name(), new_name())) is False


def test_control_dot_and_dot_dot_components_are_not_hostile() -> None:
    path = words.folder(new_name(), gate.DOT_DOT, new_name(), gate.DOT, new_name())
    assert gate.hostile_component(path) is False


def test_control_a_plain_relative_path_is_not_hostile() -> None:
    assert gate.hostile_component(os.path.join(new_name(), new_name())) is False


def test_must_read_a_backslash_unc_path_as_unc() -> None:
    assert gate.is_unc(unc_path()) is True


def test_must_read_a_forward_slash_unc_path_as_unc() -> None:
    assert gate.is_unc(unc_path().replace(os.sep, posixpath.sep)) is True


def test_must_read_a_device_path_as_unc() -> None:
    assert gate.is_unc(os.sep + os.sep + DEVICE_MARK + os.sep + words.folder(new_name())) is True


def test_control_a_drive_path_is_not_unc() -> None:
    assert gate.is_unc(words.folder(new_name())) is False


def test_control_a_value_that_is_no_string_is_not_unc() -> None:
    assert gate.is_unc(None) is False


def test_must_not_resolve_a_unc_path(files: LinkedFiles) -> None:
    path = unc_path()
    assert gate.resolved(path, files) == gate.normalize(path)
    assert path not in files.resolved


def test_control_a_local_path_is_resolved(tree: Tree, files: LinkedFiles) -> None:
    gate.resolved(tree.editable, files)
    assert tree.editable in files.resolved


def test_must_hold_the_root_itself_under_it(tree: Tree) -> None:
    root = gate.normalize(tree.worktrees)
    assert gate.is_under(root, root) is True


def test_must_hold_a_path_below_the_root_under_it(tree: Tree) -> None:
    root = gate.normalize(tree.worktrees)
    assert gate.is_under(gate.normalize(os.path.join(root, new_name())), root) is True


def test_control_a_sibling_reached_through_dot_dot_is_not_under_the_root(tree: Tree) -> None:
    root = gate.normalize(tree.worktrees)
    assert gate.is_under(gate.normalize(os.path.join(root, gate.DOT_DOT, new_name())), root) is False


def test_control_a_sibling_sharing_the_roots_letters_is_not_under_it(tree: Tree) -> None:
    root = gate.normalize(tree.worktrees)
    assert not gate.is_under(root + new_name(), root)


def test_a_root_spelled_with_a_trailing_separator_still_holds_its_children(tree: Tree) -> None:
    root = gate.normalize(tree.worktrees)
    assert gate.is_under(os.path.join(root, new_name()), root + os.sep)


def allowed_path(path: str, config: gate.Config) -> bool:
    return gate.path_allowed(path, config[gate.READ_ROOTS], config[gate.DENIED_ROOTS], gate.files_of(config))


def test_must_refuse_a_path_under_a_denied_root_inside_an_allowed_one(tree: Tree, config: gate.Config) -> None:
    assert not allowed_path(os.path.join(tree.denied, new_name()), config)


def test_control_a_path_under_an_allowed_root_and_no_denied_one_passes(tree: Tree, config: gate.Config) -> None:
    assert allowed_path(os.path.join(tree.reads, new_name()), config)


def test_must_refuse_a_path_outside_every_allowed_root(tree: Tree, config: gate.Config) -> None:
    assert not allowed_path(os.path.join(tree.outside, new_name()), config)


def test_must_refuse_an_allowed_path_that_resolves_outside_every_allowed_root(
    tree: Tree, config: gate.Config, files: LinkedFiles
) -> None:
    link = os.path.join(tree.reads, new_name())
    files.link(link, tree.outside)
    assert not allowed_path(os.path.join(link, new_name()), config)


def test_must_refuse_a_unc_path_before_any_root_is_compared(config: gate.Config) -> None:
    assert not allowed_path(unc_path(), config)


def parameter(name: str) -> str:
    return PARAMETER_MARK + name


def test_path_tokens_unquote_and_take_the_value_of_a_colon_joined_parameter() -> None:
    spaced, single, bare, joined = words.line(new_name(), new_name()), new_name(), new_name(), new_name()
    colon = words.DRIVE_MARK
    arguments = words.line(
        words.quoted(spaced),
        SINGLE_QUOTE + single + SINGLE_QUOTE,
        bare,
        parameter(new_name()) + colon + joined,
        parameter(new_name()),
        parameter(new_name()) + colon,
    )
    assert list(gate.path_tokens(arguments)) == [spaced, single, bare, joined]


def test_must_refuse_a_variable_token(config: gate.Config) -> None:
    assert not gate.token_allowed(VARIABLE_MARK + new_name(), config)


def test_must_refuse_a_backslash_unc_token(config: gate.Config) -> None:
    assert not gate.token_allowed(unc_path(), config)


def test_must_refuse_a_forward_slash_unc_token(config: gate.Config) -> None:
    assert not gate.token_allowed(unc_path().replace(os.sep, posixpath.sep), config)


def test_must_refuse_a_home_relative_token(config: gate.Config) -> None:
    assert not gate.token_allowed(HOME_MARK + os.sep + new_name(), config)


def test_must_refuse_a_win32_trimmed_name_token(config: gate.Config) -> None:
    assert not gate.token_allowed(new_name() + gate.DOT, config)


def test_must_refuse_a_parent_component_token(config: gate.Config) -> None:
    assert not gate.token_allowed(os.path.join(new_name(), gate.DOT_DOT, new_name()), config)


def test_must_refuse_a_provider_drive_token(config: gate.Config) -> None:
    assert not gate.token_allowed(new_name() + words.DRIVE_MARK, config)


def test_must_refuse_a_provider_path_token(config: gate.Config) -> None:
    assert not gate.token_allowed(generated.uppercase_token() + words.DRIVE_MARK + os.sep + new_name(), config)


def test_must_refuse_a_bare_drive_token(config: gate.Config) -> None:
    assert not gate.token_allowed(words.drive().rstrip(os.sep), config)


def test_must_refuse_a_drive_relative_token(config: gate.Config) -> None:
    assert not gate.token_allowed(words.drive().rstrip(os.sep) + new_name(), config)


def test_must_refuse_a_root_relative_token(config: gate.Config) -> None:
    assert not gate.token_allowed(os.sep + new_name(), config)


def test_control_a_plain_word_token_is_allowed(config: gate.Config) -> None:
    assert gate.token_allowed(new_name(), config)


def test_control_a_relative_path_under_the_working_directory_is_allowed(tree: Tree, config: gate.Config) -> None:
    assert gate.token_allowed(os.path.join(os.path.basename(tree.editable), new_name(), new_name()), config)


def test_control_an_absolute_path_under_a_read_root_is_allowed(tree: Tree, config: gate.Config) -> None:
    assert gate.token_allowed(os.path.join(tree.reads, new_name()), config)


def test_must_refuse_an_absolute_token_outside_every_read_root(tree: Tree, config: gate.Config) -> None:
    assert not gate.token_allowed(os.path.join(tree.outside, new_name()), config)


def cmdlet_parameters(cmdlet: str) -> list[str]:
    return sorted(gate.READ_CMDLET_PARAMETERS[cmdlet.lower()])


@pytest.mark.parametrize("member", cmdlet_parameters(gate.CONTENT))
def test_must_refuse_an_unlisted_cmdlet(member: str) -> None:
    command = words.line(new_name(), parameter(member), new_name())
    assert gate.read_cmdlet_parameters_allowed(command) is False


def test_must_refuse_an_unlisted_parameter() -> None:
    assert gate.read_cmdlet_parameters_allowed(words.line(gate.CONTENT, parameter(new_name()), new_name())) is False


@pytest.mark.parametrize("member", cmdlet_parameters(gate.CONTENT))
def test_must_refuse_an_abbreviated_parameter(member: str) -> None:
    abbreviated = member.removesuffix(picks.last(member))
    assert gate.read_cmdlet_parameters_allowed(words.line(gate.CONTENT, parameter(abbreviated), new_name())) is False


CONTENT_ONLY_PARAMETERS = tuple(
    sorted(set(cmdlet_parameters(gate.CONTENT)) - set(cmdlet_parameters(gate.SELECT_STRING)))
)
LISTED_PARAMETERS = tuple((cmdlet, name) for cmdlet in gate.READ_CMDLETS for name in cmdlet_parameters(cmdlet))


@pytest.mark.parametrize("other", CONTENT_ONLY_PARAMETERS)
def test_must_refuse_a_parameter_listed_for_another_cmdlet_only(other: str) -> None:
    command = words.line(gate.SELECT_STRING, parameter(other), new_name())
    assert gate.read_cmdlet_parameters_allowed(command) is False


@pytest.mark.parametrize("read_cmdlet_member", gate.READ_CMDLETS)
def test_control_a_cmdlets_listed_parameters_pass(read_cmdlet_member: str) -> None:
    cmdlet = read_cmdlet_member
    listed = (parameter(name) for name in cmdlet_parameters(cmdlet))
    assert gate.read_cmdlet_parameters_allowed(words.line(cmdlet, *listed)) is True


@pytest.mark.parametrize(("cmdlet", "listed"), LISTED_PARAMETERS)
def test_control_listed_parameters_in_another_case_one_colon_joined_pass(cmdlet: str, listed: str) -> None:
    command = words.line(cmdlet.lower(), parameter(listed.upper()) + words.DRIVE_MARK + new_name())
    assert gate.read_cmdlet_parameters_allowed(command) is True


def read_cmdlet(path: str, member: str = picks.first(cmdlet_parameters(gate.CONTENT))) -> str:
    return words.line(gate.CONTENT, parameter(member), words.quoted(path))


def test_must_refuse_a_read_cmdlet_naming_a_path_outside_every_read_root(tree: Tree, config: gate.Config) -> None:
    assert not gate.read_cmdlet_allowed(read_cmdlet(os.path.join(tree.outside, new_name())), config)


@pytest.mark.parametrize("member", cmdlet_parameters(gate.CONTENT))
def test_control_a_read_cmdlet_naming_a_path_under_a_read_root_is_allowed(
    tree: Tree, config: gate.Config, member: str
) -> None:
    assert gate.read_cmdlet_allowed(read_cmdlet(os.path.join(tree.reads, new_name()), member=member), config)


def single_quoted(text: str) -> str:
    return SINGLE_QUOTE + text + SINGLE_QUOTE


def test_control_get_date_alone_passes() -> None:
    assert gate.get_date_allowed(gate.GET_DATE) is True


def test_control_get_date_as_utc_in_another_case_passes() -> None:
    assert gate.get_date_allowed(words.line(gate.GET_DATE.lower(), gate.AS_UTC.upper())) is True


def test_control_get_date_with_a_quoted_format_passes() -> None:
    command = words.line(gate.GET_DATE, gate.AS_UTC, gate.FORMAT, single_quoted(words.line(new_name(), new_name())))
    assert gate.get_date_allowed(command) is True


def test_must_refuse_get_date_format_with_no_value() -> None:
    assert gate.get_date_allowed(words.line(gate.GET_DATE, gate.FORMAT)) is False


def test_must_refuse_get_date_format_followed_by_a_parameter() -> None:
    assert gate.get_date_allowed(words.line(gate.GET_DATE, gate.FORMAT, gate.AS_UTC)) is False


def test_must_refuse_a_get_date_format_holding_a_character_off_its_list() -> None:
    value = single_quoted(new_name() + OPERATOR_MARK + new_name())
    assert gate.get_date_allowed(words.line(gate.GET_DATE, gate.FORMAT, value)) is False


def test_must_refuse_get_date_with_another_parameter() -> None:
    assert gate.get_date_allowed(words.line(gate.GET_DATE, parameter(new_name()), new_name())) is False


def test_must_refuse_another_cmdlet_as_get_date() -> None:
    assert gate.get_date_allowed(new_name()) is False


def test_must_refuse_a_blank_command_as_get_date() -> None:
    assert gate.get_date_allowed(generated.blank()) is False


def test_must_refuse_get_date_with_an_expression() -> None:
    assert gate.get_date_allowed(words.line(gate.GET_DATE, subexpression(new_name()))) is False


def test_literal_tokens_split_on_any_run_of_spaces() -> None:
    first, second = new_name(), new_name()
    spaced = generated.blank()
    assert gate.literal_tokens(spaced + first + spaced + words.SPACE + second + words.SPACE) == [first, second]


def test_literal_tokens_of_nothing_are_none_found() -> None:
    assert gate.literal_tokens(generated.blank()) == []


def test_must_refuse_literal_tokens_for_an_unclosed_double_quote() -> None:
    assert gate.literal_tokens(words.line(gate.GH, words.QUOTE + new_name())) is None


def test_must_refuse_literal_tokens_for_a_bare_pipe() -> None:
    assert gate.literal_tokens(words.line(gate.GH, new_name() + PIPE_MARK + new_name())) is None


def test_must_refuse_literal_tokens_for_a_bare_semicolon() -> None:
    assert gate.literal_tokens(words.line(gate.GH, new_name() + OPERATOR_MARK + new_name())) is None


def test_must_refuse_literal_tokens_for_an_unclosed_single_quote() -> None:
    assert gate.literal_tokens(words.line(gate.GCX, SINGLE_QUOTE + new_name())) is None


def test_must_refuse_literal_tokens_for_a_double_quoted_variable() -> None:
    assert gate.literal_tokens(words.line(gate.GH, words.quoted(new_name() + VARIABLE_MARK + new_name()))) is None


def test_must_refuse_literal_tokens_for_a_double_quoted_escape() -> None:
    quoted = words.quoted(new_name() + gate.POWERSHELL_ESCAPE + new_name())
    assert gate.literal_tokens(words.line(gate.GH, quoted)) is None


def test_must_refuse_literal_tokens_for_a_subexpression() -> None:
    assert gate.literal_tokens(words.line(gate.GH, subexpression(new_name()))) is None


def test_must_refuse_literal_tokens_for_an_array_expression() -> None:
    assert gate.literal_tokens(words.line(gate.GH, ARRAY_OPEN + new_name() + SUBEXPRESSION_CLOSE)) is None


def test_literal_tokens_join_adjacent_pieces_and_read_a_doubled_single_quote_as_one() -> None:
    first, second, third = new_name(), new_name(), new_name()
    fourth, flag, rest = new_name(), new_name(), new_name()
    arguments = words.line(
        gate.GCX,
        single_quoted(first + SINGLE_QUOTE + SINGLE_QUOTE + second),
        words.quoted(third) + fourth,
        LONG_MARK + flag + single_quoted(rest),
    )
    expected = [gate.GCX, first + SINGLE_QUOTE + second, third + fourth, LONG_MARK + flag + rest]
    assert gate.literal_tokens(arguments) == expected


def test_a_single_quoted_piece_reads_a_doubled_quote_as_one_and_ends_after_its_closing_quote() -> None:
    first, second = new_name(), new_name()
    piece = single_quoted(first + SINGLE_QUOTE + SINGLE_QUOTE + second)
    assert gate.single_quoted_piece(words.line(piece, new_name()), gate.ARGUMENTS_START) == (
        first + SINGLE_QUOTE + second,
        len(piece),
    )


def test_must_refuse_a_single_quoted_piece_that_is_never_closed() -> None:
    assert (
        gate.single_quoted_piece(SINGLE_QUOTE + new_name() + SINGLE_QUOTE + SINGLE_QUOTE, gate.ARGUMENTS_START) is None
    )


def test_a_bare_piece_ends_at_the_first_character_off_its_list() -> None:
    word = new_name()
    unlisted = subexpression(new_name()).removeprefix(picks.first(SUBEXPRESSION_OPEN))
    assert gate.literal_piece(word + unlisted, gate.ARGUMENTS_START) == (word, len(word))


def test_literal_arguments_is_whether_literal_tokens_found_any_reading() -> None:
    assert (gate.literal_arguments(new_name()), gate.literal_arguments(subexpression(new_name()))) == (True, False)


def gcx_query(
    *rest: str,
    gcx_query_group: str = picks.first(gate.GCX_QUERY_GROUPS),
    gcx_query_verb: str = picks.first(gate.GCX_QUERY_VERBS),
) -> list[str]:
    return [gate.GCX, gcx_query_group, gcx_query_verb, *rest]


LISTED_GCX_FLAGS = tuple(sorted(flag for flag in gate.GCX_FLAGS if flag not in (gate.OUTPUT, gate.OUTPUT_SHORT)))


@pytest.mark.parametrize("flag", LISTED_GCX_FLAGS)
def test_control_listed_gcx_flags_joined_and_separate_pass(flag: str) -> None:
    tokens = gcx_query(flag + VALUE_MARK + new_name(), flag, new_name())
    assert gate.gcx_flags_allowed(tokens) is True


@pytest.mark.parametrize("gcx_query_group", gate.GCX_QUERY_GROUPS)
@pytest.mark.parametrize("gcx_query_verb", gate.GCX_QUERY_VERBS)
def test_control_a_gcx_output_format_other_than_pprof_passes(gcx_query_group: str, gcx_query_verb: str) -> None:
    tokens = gcx_query(gate.OUTPUT_SHORT, new_name(), gcx_query_group=gcx_query_group, gcx_query_verb=gcx_query_verb)
    assert gate.gcx_flags_allowed(tokens) is True


def test_control_a_gcx_output_flag_with_no_value_passes() -> None:
    assert gate.gcx_flags_allowed(gcx_query(gate.OUTPUT_SHORT)) is True


def test_must_refuse_an_unlisted_gcx_flag() -> None:
    assert gate.gcx_flags_allowed(gcx_query(LONG_MARK + new_name())) is False


def test_must_refuse_gcx_output_pprof() -> None:
    assert gate.gcx_flags_allowed(gcx_query(gate.OUTPUT_SHORT, gate.GCX_PPROF)) is False


def test_must_refuse_gcx_output_pprof_joined_in_another_case() -> None:
    assert gate.gcx_flags_allowed(gcx_query(gate.OUTPUT + VALUE_MARK + gate.GCX_PPROF.upper())) is False


def run_id() -> str:
    return str(generated.number())


def listed_gh_flag(member: str = picks.first(sorted(gate.GH_FLAGS - {gate.GH_WORKFLOW_SHORT}))) -> str:
    return member


def test_must_refuse_gh_alone_as_a_flag_reading() -> None:
    assert gate.gh_flags_allowed([gate.GH]) is False


def test_must_refuse_another_program_as_a_gh_flag_reading() -> None:
    assert gate.gh_flags_allowed([new_name(), gate.GH_RUN, gate.LIST]) is False


def test_must_refuse_a_run_list_flag_on_gh_api() -> None:
    assert gate.gh_flags_allowed([gate.GH, gate.GH_API, new_name(), gate.LIMIT, run_id()]) is False


@pytest.mark.parametrize("gh_api_flag", sorted(gate.GH_API_FLAGS))
def test_control_a_gh_api_flag_joined_on_gh_api_passes(gh_api_flag: str) -> None:
    flag = gh_api_flag + VALUE_MARK + new_name()
    assert gate.gh_flags_allowed([gate.GH, gate.GH_API, new_name(), flag]) is True


def test_control_the_workflow_flag_on_gh_run_list_passes() -> None:
    tokens = [gate.GH, gate.GH_RUN, gate.LIST, gate.GH_WORKFLOW_SHORT, new_name()]
    assert gate.gh_flags_allowed(tokens) is True


def test_must_refuse_the_workflow_flag_on_a_view() -> None:
    assert gate.gh_flags_allowed([gate.GH, gate.GH_RUN, gate.GH_VIEW, run_id(), gate.GH_WORKFLOW_SHORT]) is False


@pytest.mark.parametrize("gh_read_group", gate.GH_READ_GROUPS)
def test_must_refuse_an_unlisted_flag_on_a_view(gh_read_group: str) -> None:
    group = gh_read_group
    assert gate.gh_flags_allowed([gate.GH, group, gate.GH_VIEW, run_id(), LONG_MARK + new_name()]) is False


@pytest.mark.parametrize("member", sorted(gate.GH_FLAGS - {gate.GH_WORKFLOW_SHORT}))
def test_control_a_listed_flag_on_a_view_passes(member: str) -> None:
    assert gate.gh_flags_allowed([gate.GH, gate.GH_RUN, gate.GH_VIEW, run_id(), listed_gh_flag(member=member)]) is True


def az_list(*rest: str, az_shown: str = picks.first(gate.AZ_SHOWN)) -> list[str]:
    return [gate.AZ, *az_shown.split(), gate.LIST, *rest]


def secret_query(az_secret_word: str = picks.first(gate.AZ_SECRET_WORDS)) -> str:
    return JMES_ALL + az_secret_word + new_name()


@pytest.mark.parametrize("az_shown", gate.AZ_SHOWN)
@pytest.mark.parametrize("az_secret_word", gate.AZ_SECRET_WORDS)
def test_must_find_a_separate_query_value_naming_a_secret(az_shown: str, az_secret_word: str) -> None:
    assert (
        gate.az_query_reads_secrets(az_list(gate.QUERY, secret_query(az_secret_word=az_secret_word), az_shown=az_shown))
        is True
    )


def test_must_find_a_joined_query_in_another_case_naming_a_secret() -> None:
    assert gate.az_query_reads_secrets(az_list(gate.QUERY.upper() + VALUE_MARK + secret_query())) is True


def test_control_a_query_naming_no_secret_reads_none() -> None:
    assert gate.az_query_reads_secrets(az_list(gate.QUERY + VALUE_MARK + JMES_ALL + generated.hex_token())) is False


def test_control_a_query_flag_with_no_value_reads_no_secret() -> None:
    assert gate.az_query_reads_secrets(az_list(gate.QUERY)) is False


def test_control_no_query_reads_no_secret() -> None:
    assert gate.az_query_reads_secrets(az_list(gate.OUTPUT, new_name())) is False


def called(script: str, *arguments: str) -> str:
    return words.line(CALL_MARK, script, *arguments)


def test_a_listed_wrapper_through_the_call_operator_with_literal_arguments_is_allowed(
    tree: Tree, config: gate.Config
) -> None:
    listed = single_quoted(new_name() + LIST_MARK + new_name())
    command = called(words.quoted(tree.script), parameter(new_name()), new_name(), parameter(new_name()), listed)
    assert gate.script_allowed(command, config)


def test_a_listed_wrapper_in_single_quotes_is_allowed(tree: Tree, config: gate.Config) -> None:
    assert gate.script_allowed(called(single_quoted(tree.script)), config)


def test_must_refuse_a_listed_wrapper_given_a_variable_argument(tree: Tree, config: gate.Config) -> None:
    variable = VARIABLE_MARK + new_name() + words.DRIVE_MARK + new_name()
    assert not gate.script_allowed(called(words.quoted(tree.script), parameter(new_name()), variable), config)


def test_must_refuse_a_listed_wrapper_given_an_expression_argument(tree: Tree, config: gate.Config) -> None:
    expression = subexpression(words.line(gate.CONTENT, new_name())).removeprefix(picks.first(SUBEXPRESSION_OPEN))
    assert not gate.script_allowed(called(words.quoted(tree.script), parameter(new_name()), expression), config)


def test_must_refuse_a_listed_wrapper_with_no_call_operator(tree: Tree, config: gate.Config) -> None:
    assert not gate.script_allowed(pwsh_args.FILE_COMMAND.format(tree.script), config)


def test_must_refuse_a_wrapper_by_a_relative_path(tree: Tree, config: gate.Config) -> None:
    assert not gate.script_allowed(called(os.path.basename(tree.script)), config)


def test_must_refuse_an_unlisted_script(tree: Tree, config: gate.Config) -> None:
    script = os.path.join(tree.outside, generated.file_name(SCRIPT_SUFFIX))
    assert not gate.script_allowed(called(words.quoted(script)), config)


def test_git_tokens_unquote_and_keep_backslashes() -> None:
    path = words.folder(words.line(new_name(), new_name()), new_name())
    tokens = [git_args.GIT, gate.LOCATED, path, gate.GIT_LOG]
    assert gate.git_tokens(words.line(git_args.GIT, gate.LOCATED, words.quoted(path), gate.GIT_LOG)) == tokens


def test_control_a_relative_git_path_passes() -> None:
    assert gate.git_path_allowed(posixpath.join(new_name(), generated.file_name(generated.extension()))) is True


def test_control_a_relative_git_glob_passes() -> None:
    assert gate.git_path_allowed(os.path.join(new_name(), GLOB_MARK + generated.extension())) is True


def test_must_refuse_a_rooted_forward_slash_git_path() -> None:
    assert gate.git_path_allowed(posixpath.sep + posixpath.join(new_name(), new_name())) is False


def test_must_refuse_a_rooted_backslash_git_path() -> None:
    assert gate.git_path_allowed(os.sep + new_name()) is False


def test_must_refuse_a_git_path_with_a_parent_component() -> None:
    assert gate.git_path_allowed(os.path.join(gate.DOT_DOT, new_name())) is False


def test_must_refuse_a_git_path_with_a_stream_or_drive_colon() -> None:
    assert gate.git_path_allowed(new_name() + words.DRIVE_MARK + new_name()) is False


def test_must_refuse_a_git_path_with_a_character_off_the_list() -> None:
    assert gate.git_path_allowed(new_name() + VARIABLE_MARK + new_name()) is False


def test_must_refuse_a_win32_trimmed_git_path() -> None:
    assert gate.git_path_allowed(new_name() + gate.DOT) is False


def origin_ref() -> str:
    return gate.GIT_ORIGIN + new_name()


def a_hash() -> str:
    return generated.hex_token(gate.GIT_SHORTEST_HASH)


def test_control_head_is_a_revision() -> None:
    assert gate.git_revision_allowed(gate.GIT_HEAD) is True


def test_control_ancestry_suffixes_are_a_revision() -> None:
    suffix = ANCESTOR_MARK + str(generated.number()) + PARENT_MARK + str(generated.number())
    assert gate.git_revision_allowed(gate.GIT_HEAD + suffix) is True


def test_control_a_hash_of_the_shortest_exact_length_is_a_revision() -> None:
    assert gate.git_revision_allowed(a_hash()) is True


def test_control_a_two_dot_range_against_origin_is_a_revision() -> None:
    assert gate.git_revision_allowed(origin_ref() + gate.DOT_DOT + gate.GIT_HEAD) is True


def test_control_a_three_dot_range_to_the_job_branch_is_a_revision() -> None:
    assert (
        gate.git_revision_allowed(origin_ref() + gate.DOT_DOT + gate.DOT + gate.GIT_TRIAGE_BRANCH + new_name()) is True
    )


def test_control_a_negated_origin_ref_is_a_revision() -> None:
    assert gate.git_revision_allowed(PARENT_MARK + origin_ref()) is True


def test_control_an_origin_ref_by_full_name_is_a_revision() -> None:
    assert gate.git_revision_allowed(gate.GIT_REMOTE_ORIGIN + new_name()) is True


def test_control_a_blob_path_is_a_revision() -> None:
    assert gate.git_revision_allowed(gate.GIT_HEAD + words.DRIVE_MARK + posixpath.join(new_name(), new_name())) is True


def test_must_refuse_an_empty_blob_path() -> None:
    assert gate.git_revision_allowed(gate.GIT_HEAD + words.DRIVE_MARK) is False


def test_must_refuse_a_blob_path_climbing_out() -> None:
    assert (
        gate.git_revision_allowed(gate.GIT_HEAD + words.DRIVE_MARK + posixpath.join(gate.DOT_DOT, new_name())) is False
    )


def local_branch() -> str:
    return posixpath.join(new_name(), new_name())


def test_must_refuse_a_local_branch_as_a_revision() -> None:
    assert gate.git_revision_allowed(local_branch()) is False


def test_must_refuse_a_three_part_range() -> None:
    assert gate.git_revision_allowed(gate.DOT_DOT.join((gate.GIT_HEAD, gate.GIT_HEAD, gate.GIT_HEAD))) is False


def test_must_refuse_a_hash_too_short_to_be_exact() -> None:
    assert gate.git_revision_allowed(generated.hex_token(generated.positive_below(gate.GIT_SHORTEST_HASH))) is False


def test_must_refuse_a_local_ref_by_full_name() -> None:
    assert gate.git_revision_allowed(posixpath.join(new_name(), new_name(), new_name())) is False


def pickaxe(git_pickaxe_letter: str = picks.first(gate.GIT_PICKAXE_LETTERS)) -> str:
    return PARAMETER_MARK + git_pickaxe_letter + new_name()


def listed_git_flag(git_flag_option: str = picks.first(gate.GIT_FLAG_OPTIONS)) -> str:
    return LONG_MARK + git_flag_option


def revision_subcommand_but_log(
    member: str = picks.first(sorted(gate.GIT_REVISION_SUBCOMMANDS - {gate.GIT_LOG})),
) -> str:
    return member


def test_must_refuse_git_arguments_with_no_subcommand() -> None:
    assert gate.git_arguments_allowed([]) is False


def test_must_refuse_a_git_subcommand_off_the_list() -> None:
    assert gate.git_arguments_allowed([new_name()]) is False


def test_control_git_status_with_a_pathspec_passes() -> None:
    assert gate.git_arguments_allowed([git_args.STATUS, git_args.PORCELAIN, new_name()]) is True


def test_control_a_log_pickaxe_before_the_paths_mark_passes() -> None:
    arguments = [gate.GIT_LOG, listed_git_flag(), pickaxe(), gate.GIT_PATHS_MARK, new_name()]
    assert gate.git_arguments_allowed(arguments) is True


@pytest.mark.parametrize("git_pickaxe_letter", gate.GIT_PICKAXE_LETTERS)
@pytest.mark.parametrize("member", sorted(gate.GIT_REVISION_SUBCOMMANDS - {gate.GIT_LOG}))
def test_must_refuse_a_pickaxe_on_another_subcommand(git_pickaxe_letter: str, member: str) -> None:
    assert (
        gate.git_arguments_allowed(
            [revision_subcommand_but_log(member=member), pickaxe(git_pickaxe_letter=git_pickaxe_letter), gate.GIT_HEAD]
        )
        is False
    )


def test_must_refuse_a_pickaxe_shaped_option_after_the_paths_mark() -> None:
    assert gate.git_arguments_allowed([gate.GIT_LOG, gate.GIT_PATHS_MARK, pickaxe()]) is False


def test_must_refuse_an_unlisted_git_option() -> None:
    assert gate.git_arguments_allowed([gate.GIT_LOG, LONG_MARK + new_name()]) is False


def test_must_refuse_a_local_branch_as_a_git_revision_argument() -> None:
    assert gate.git_arguments_allowed([gate.GIT_LOG, local_branch()]) is False


def test_control_a_revision_then_a_path_passes() -> None:
    arguments = [
        revision_subcommand_but_log(),
        gate.GIT_HEAD,
        gate.GIT_PATHS_MARK,
        posixpath.join(new_name(), new_name()),
    ]
    assert gate.git_arguments_allowed(arguments) is True


def test_control_ls_files_reads_a_revision_shaped_word_as_a_pathspec() -> None:
    assert gate.git_arguments_allowed([gate.LS_FILES, gate.GIT_HEAD]) is True


def test_must_refuse_a_pathspec_climbing_out() -> None:
    assert (
        gate.git_arguments_allowed([gate.GIT_LOG, gate.GIT_PATHS_MARK, posixpath.join(gate.DOT_DOT, new_name())])
        is False
    )


def located(folder: str, *rest: str) -> str:
    return words.line(git_args.GIT, gate.LOCATED, words.quoted(folder), *rest)


@pytest.mark.parametrize("git_flag_option", gate.GIT_FLAG_OPTIONS)
def test_control_git_in_an_editable_worktree_is_allowed(tree: Tree, config: gate.Config, git_flag_option: str) -> None:
    count = PARAMETER_MARK + str(generated.number())
    assert gate.git_target_allowed(
        located(tree.editable, gate.GIT_LOG, listed_git_flag(git_flag_option=git_flag_option), count), config
    )


def test_control_git_in_a_listed_worktree_that_is_not_editable_is_allowed(tree: Tree, config: gate.Config) -> None:
    assert gate.git_target_allowed(words.line(git_args.GIT, gate.LOCATED, tree.other_repo, git_args.STATUS), config)


def test_must_refuse_git_holding_an_unsafe_character(tree: Tree, config: gate.Config) -> None:
    command = located(tree.editable, gate.GIT_LOG + OPERATOR_MARK, new_name())
    assert not gate.git_target_allowed(command, config)


def test_must_refuse_git_with_no_subcommand(tree: Tree, config: gate.Config) -> None:
    assert not gate.git_target_allowed(located(tree.editable), config)


def test_must_refuse_git_whose_location_option_is_not_first(tree: Tree, config: gate.Config) -> None:
    command = words.line(git_args.GIT, gate.GIT_LOG, gate.LOCATED, words.quoted(tree.editable), gate.GIT_HEAD)
    assert not gate.git_target_allowed(command, config)


def test_must_refuse_git_with_an_unclosed_quote(tree: Tree, config: gate.Config) -> None:
    command = words.line(git_args.GIT, gate.LOCATED, words.QUOTE + tree.editable, gate.GIT_LOG)
    assert not gate.git_target_allowed(command, config)


def test_must_refuse_git_with_an_unlisted_option(tree: Tree, config: gate.Config) -> None:
    assert not gate.git_target_allowed(located(tree.editable, gate.GIT_LOG, LONG_MARK + new_name()), config)


def test_must_refuse_git_in_a_relative_target(tree: Tree, config: gate.Config) -> None:
    assert not gate.git_target_allowed(located(os.path.basename(tree.editable), git_args.STATUS), config)


def test_must_refuse_git_in_a_win32_trimmed_target(tree: Tree, config: gate.Config) -> None:
    assert not gate.git_target_allowed(located(tree.editable + gate.DOT, git_args.STATUS), config)


def test_must_refuse_git_in_a_target_outside(tree: Tree, config: gate.Config) -> None:
    assert not gate.git_target_allowed(located(tree.outside, git_args.STATUS), config)


def test_must_refuse_git_in_the_worktrees_root(tree: Tree, config: gate.Config) -> None:
    assert not gate.git_target_allowed(located(tree.worktrees, git_args.STATUS), config)


def test_must_refuse_git_in_an_unlisted_worktree(tree: Tree, config: gate.Config) -> None:
    assert not gate.git_target_allowed(located(os.path.join(tree.worktrees, new_name()), git_args.STATUS), config)


def test_the_tail_allows_read_only_git_in_a_listed_worktree(tree: Tree, config: gate.Config) -> None:
    assert gate.triage_tail(located(tree.editable, git_args.STATUS), config) == (
        gate.ALLOW,
        gate.triaged(gate.READ_ONLY_GIT_REASON),
    )


def test_must_deny_read_only_git_elsewhere_naming_the_git_rule(tree: Tree, config: gate.Config) -> None:
    assert gate.triage_tail(located(tree.outside, git_args.STATUS), config) == (
        gate.DENY,
        gate.triaged(gate.GIT_TARGET_REASON),
    )


def test_must_deny_read_only_git_with_a_dangerous_flag_as_off_the_list(tree: Tree, config: gate.Config) -> None:
    command = located(tree.editable, gate.GIT_LOG, gate.OUTPUT + VALUE_MARK + new_name())
    assert gate.triage_tail(command, config) == (gate.DENY, gate.triaged(gate.SHELL_DENY_REASON))


def gcx_read() -> str:
    return words.line(*gcx_query())


def gh_read(*rest: str) -> str:
    return words.line(gate.GH, gate.GH_RUN, gate.LIST, listed_gh_flag(), *rest)


def az_read(*rest: str) -> str:
    return words.line(*az_list(*rest))


def variable() -> str:
    return VARIABLE_MARK + new_name()


def quoted_pipe() -> str:
    return single_quoted(words.line(new_name(), PIPE_MARK, new_name()))


def denied() -> gate.Decision:
    return gate.DENY, gate.triaged(gate.SHELL_DENY_REASON)


def test_the_tail_allows_a_gcx_read_naming_its_rule(config: gate.Config) -> None:
    assert gate.triage_tail(gcx_read(), config) == (gate.ALLOW, gate.triaged(gate.GCX_REASON))


def test_the_tail_allows_a_gh_read_naming_its_rule(config: gate.Config) -> None:
    assert gate.triage_tail(gh_read(new_name()), config) == (gate.ALLOW, gate.triaged(gate.GH_REASON))


def test_the_tail_allows_an_az_read_naming_its_rule(config: gate.Config) -> None:
    command = az_read(LONG_MARK + new_name(), new_name())
    assert gate.triage_tail(command, config) == (gate.ALLOW, gate.triaged(gate.AZ_REASON))


def test_the_tail_allows_get_date_naming_its_rule(config: gate.Config) -> None:
    command = words.line(gate.GET_DATE, gate.AS_UTC)
    assert gate.triage_tail(command, config) == (gate.ALLOW, gate.triaged(gate.GET_DATE_REASON))


def test_the_tail_allows_a_read_cmdlet_under_a_read_root(tree: Tree, config: gate.Config) -> None:
    command = words.line(gate.CONTENT, words.quoted(os.path.join(tree.reads, new_name())))
    assert gate.triage_tail(command, config) == (gate.ALLOW, gate.triaged(gate.READ_CMDLET_REASON))


def test_the_tail_allows_a_listed_wrapper(tree: Tree, config: gate.Config) -> None:
    assert gate.triage_tail(called(words.quoted(tree.script)), config) == (gate.ALLOW, gate.triaged(gate.SCRIPT_REASON))


def test_must_deny_anything_else_at_the_tail(config: gate.Config) -> None:
    assert gate.triage_tail(words.line(new_name(), new_name()), config) == denied()


def test_must_give_no_cli_reason_for_a_gcx_read_with_a_variable() -> None:
    assert gate.cli_read_reason(words.line(gcx_read(), variable())) is None


def test_must_give_no_cli_reason_for_a_gh_read_with_a_variable() -> None:
    assert gate.cli_read_reason(gh_read(variable())) is None


def test_must_give_no_cli_reason_for_an_az_read_with_a_variable() -> None:
    assert gate.cli_read_reason(az_read(LONG_MARK + new_name(), variable())) is None


def test_control_a_quoted_gcx_query_is_its_familys_read() -> None:
    command = words.line(gcx_read(), quoted_pipe())
    assert gate.query_family_allowed(command) == (gate.ALLOW, gate.triaged(gate.GCX_REASON))


@pytest.mark.parametrize("gcx_target_option", gate.GCX_TARGET_OPTIONS)
def test_must_refuse_a_gcx_target_option_in_quotes(gcx_target_option: str) -> None:
    target = LONG_MARK + gcx_target_option + VALUE_MARK + new_name()
    assert gate.query_family_allowed(words.line(gcx_read(), single_quoted(target))) == denied()


def test_must_refuse_a_quoted_gcx_query_with_an_unlisted_flag() -> None:
    command = words.line(gcx_read(), LONG_MARK + new_name(), quoted_pipe())
    assert gate.query_family_allowed(command) == denied()


@pytest.mark.parametrize("gh_api_flag", sorted(gate.GH_API_FLAGS))
def test_control_a_gh_api_pipe_in_quotes_is_its_familys_read(gh_api_flag: str) -> None:
    flag = gh_api_flag
    command = words.line(gate.GH, gate.GH_API, new_name(), flag, quoted_pipe())
    assert gate.query_family_allowed(command) == (gate.ALLOW, gate.triaged(gate.GH_REASON))


def test_must_refuse_gh_api_to_a_quoted_absolute_url() -> None:
    url = gate.HTTP_SCHEME + SCHEME_MARK + generated.host()
    assert gate.query_family_allowed(words.line(gate.GH, gate.GH_API, single_quoted(url))) == denied()


@pytest.mark.parametrize("gh_short_write_letter", gate.GH_SHORT_WRITE_LETTERS)
def test_must_refuse_a_gh_write_option_in_quotes(gh_short_write_letter: str) -> None:
    write = PARAMETER_MARK + gh_short_write_letter + new_name()
    command = words.line(gate.GH, gate.GH_API, new_name(), single_quoted(write))
    assert gate.query_family_allowed(command) == denied()


def test_control_a_quoted_az_query_naming_no_secret_is_its_familys_read() -> None:
    command = az_read(gate.QUERY, single_quoted(JMES_ALL + generated.hex_token()))
    assert gate.query_family_allowed(command) == (gate.ALLOW, gate.triaged(gate.AZ_REASON))


def test_must_refuse_a_quoted_az_query_naming_a_secret() -> None:
    assert gate.query_family_allowed(az_read(gate.QUERY, single_quoted(secret_query()))) == denied()


@pytest.mark.parametrize("az_secret_option", gate.AZ_SECRET_OPTIONS)
def test_must_refuse_an_az_secret_option_in_quotes(az_secret_option: str) -> None:
    assert gate.query_family_allowed(az_read(single_quoted(az_secret_option))) == denied()


def test_control_a_query_with_an_expression_is_left_to_the_shell_gate() -> None:
    assert gate.query_family_allowed(words.line(gcx_read(), subexpression(new_name()))) is None


def test_control_a_command_of_no_query_family_is_left_to_the_shell_gate() -> None:
    assert gate.query_family_allowed(gate.GET_DATE) is None


def test_control_git_is_left_to_the_shell_gate() -> None:
    assert gate.query_family_allowed(words.line(git_args.GIT, git_args.STATUS)) is None


def test_must_deny_a_read_cli_the_gate_config_does_not_list(config: gate.Config) -> None:
    unlisted = {**config, gate.ALLOWED_CLIS: set()}
    command = words.line(gate.GCX.upper(), gate.GCX_VERSION)
    assert gate.evaluate_shell(command, unlisted) == (gate.DENY, gate.triaged(gate.UNLISTED_CLI_REASON, cli=gate.GCX))


def test_control_a_read_of_a_listed_cli_reaches_its_read_rules(config: gate.Config) -> None:
    listed = {**config, gate.ALLOWED_CLIS: {gate.GCX}}
    command = words.line(gate.GCX, gate.GCX_VERSION)
    assert gate.evaluate_shell(command, listed) == (gate.ALLOW, gate.triaged(gate.GCX_REASON))


def test_control_a_program_that_is_no_read_cli_is_never_judged_unlisted(config: gate.Config) -> None:
    command = words.line(new_name(), gate.GCX_VERSION)
    assert gate.unlisted_cli(command, {**config, gate.ALLOWED_CLIS: set()}) is None


def test_mask_quoted_replaces_each_quoted_argument_with_one_word() -> None:
    read = gcx_read()
    doubled = single_quoted(new_name() + SINGLE_QUOTE + SINGLE_QUOTE + new_name())
    command = words.line(read, quoted_pipe(), words.quoted(words.line(new_name(), PIPE_MARK)), doubled)
    assert gate.mask_quoted(command) == words.line(read, gate.QUOTED_MASK, gate.QUOTED_MASK, gate.QUOTED_MASK)


@dataclasses.dataclass
class ShellJudge:
    decision: str
    reason: str
    judged: list[str] = dataclasses.field(default_factory=list)
    shells: list[shell_command_rules.Shell] = dataclasses.field(default_factory=list)

    def __call__(self, cmd: str | None, *, shell: shell_command_rules.Shell) -> tuple[str, str, int]:
        self.judged.append(str(cmd))
        self.shells.append(shell)
        return self.decision, self.reason, shell_command_rules.PASSED


def judged_by(config: gate.Config, judge: ShellJudge) -> gate.Config:
    return {**config, gate.TRIAGE: dataclasses.replace(config[gate.TRIAGE], judge_shell=judge)}


def allowing() -> ShellJudge:
    return ShellJudge(shell_command_rules.ALLOW, new_name())


def denying() -> ShellJudge:
    return ShellJudge(shell_command_rules.DENY, new_name())


def test_must_deny_no_command_before_the_shell_gate(config: gate.Config) -> None:
    judge = allowing()
    assert gate.evaluate_shell(None, judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_must_deny_a_command_over_the_length_limit_before_the_shell_gate(config: gate.Config) -> None:
    judge = allowing()
    command = words.line(gcx_read(), single_quoted(generated.lowercase_token(gate.MAX_COMMAND_LENGTH)))
    assert gate.evaluate_shell(command, judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_must_deny_a_character_outside_printable_ascii_before_the_shell_gate(config: gate.Config) -> None:
    judge = allowing()
    assert gate.evaluate_shell(gcx_read() + NOT_ASCII, judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_a_quoted_query_the_shell_gate_passes_is_allowed_after_it_judges_the_masked_form(config: gate.Config) -> None:
    command = words.line(gcx_read(), quoted_pipe())
    judge = allowing()
    assert gate.evaluate_shell(command, judged_by(config, judge)) == (gate.ALLOW, gate.triaged(gate.GCX_REASON))
    assert judge.judged == [gate.mask_quoted(command)]


def test_must_deny_a_quoted_query_the_shell_gate_denies_with_its_reason(config: gate.Config) -> None:
    judge = denying()
    command = words.line(gcx_read(), single_quoted(new_name()))
    assert gate.evaluate_shell(command, judged_by(config, judge)) == (gate.DENY, judge.reason)


@pytest.mark.parametrize("gcx_target_option", gate.GCX_TARGET_OPTIONS)
def test_must_deny_a_quoted_query_its_own_family_refuses_without_asking_the_shell_gate(
    config: gate.Config, gcx_target_option: str
) -> None:
    judge = allowing()
    target = LONG_MARK + gcx_target_option + VALUE_MARK + new_name()
    assert gate.evaluate_shell(words.line(gcx_read(), single_quoted(target)), judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_a_listed_wrapper_is_allowed_without_asking_the_shell_gate(tree: Tree, config: gate.Config) -> None:
    judge = denying()
    listed = single_quoted(words.line(new_name(), OPERATOR_MARK, new_name()))
    command = called(words.quoted(tree.script), parameter(new_name()), listed)
    assert gate.evaluate_shell(command, judged_by(config, judge)) == (gate.ALLOW, gate.triaged(gate.SCRIPT_REASON))
    assert judge.judged == []


def test_must_deny_what_the_shell_gate_denies_with_its_reason(config: gate.Config) -> None:
    judge = denying()
    assert gate.evaluate_shell(gate.GET_DATE, judged_by(config, judge)) == (gate.DENY, judge.reason)


def test_the_shell_gate_is_handed_the_triage_shell(config: gate.Config) -> None:
    judge = allowing()
    gate.evaluate_shell(gate.GET_DATE, judged_by(config, judge))
    assert judge.shells == [config[gate.TRIAGE].shell]


def test_control_the_live_triage_judges_with_the_shell_check() -> None:
    assert gate.process_triage(fakes.fake_adapters()).judge_shell is shell_command_rules.evaluate


def test_must_deny_a_redirect_the_shell_gate_passes(config: gate.Config) -> None:
    command = words.line(gate.GET_DATE, REDIRECT_MARK, new_name())
    assert gate.evaluate_shell(command, judged_by(config, allowing())) == denied()


def test_must_deny_a_pip_install_the_shell_gate_passes(config: gate.Config) -> None:
    command = words.line(shell_command_rules.PIP, shell_command_rules.INSTALL, new_name())
    assert gate.evaluate_shell(command, judged_by(config, allowing())) == denied()


def test_control_a_command_the_shell_gate_passes_goes_to_the_triage_tail(config: gate.Config) -> None:
    command = words.line(gate.GET_DATE, gate.AS_UTC)
    decision = gate.evaluate_shell(command, judged_by(config, allowing()))
    assert decision == (gate.ALLOW, gate.triaged(gate.GET_DATE_REASON))


def source_file(*folders: str) -> str:
    return os.path.join(*folders, new_name(), generated.file_name(generated.extension()))


def result_file() -> str:
    return generated.file_name(gate.TOOL_RESULT_SUFFIX)


def edit_denied() -> gate.Decision:
    return gate.DENY, gate.triaged(gate.EDIT_DENY_REASON)


def test_control_an_edit_inside_an_editable_worktree_is_allowed(tree: Tree, config: gate.Config) -> None:
    assert gate.evaluate_edit(source_file(tree.editable), config) == (gate.ALLOW, gate.triaged(gate.EDIT_REASON))


@pytest.mark.parametrize("protected_segment", sorted(gate.PROTECTED_SEGMENTS))
def test_must_deny_an_edit_inside_a_folder_a_later_session_loads(
    tree: Tree, config: gate.Config, protected_segment: str
) -> None:
    folder = protected_segment
    assert gate.evaluate_edit(os.path.join(tree.editable, folder, new_name()), config) == edit_denied()


@pytest.mark.parametrize("protected_name", sorted(gate.PROTECTED_NAMES))
def test_must_deny_an_edit_of_a_file_a_later_session_loads_in_another_case(
    tree: Tree, config: gate.Config, protected_name: str
) -> None:
    name = protected_name.upper()
    assert gate.evaluate_edit(os.path.join(tree.editable, new_name(), name), config) == edit_denied()


def test_must_deny_an_edit_by_a_unc_path(config: gate.Config) -> None:
    assert gate.evaluate_edit(os.path.join(unc_path(), new_name()), config) == edit_denied()


def test_must_deny_an_edit_by_a_relative_path(config: gate.Config) -> None:
    assert gate.evaluate_edit(os.path.join(new_name(), new_name()), config) == edit_denied()


def test_must_deny_an_edit_of_a_win32_trimmed_name(tree: Tree, config: gate.Config) -> None:
    assert gate.evaluate_edit(os.path.join(tree.editable, new_name() + gate.DOT), config) == edit_denied()


def test_must_deny_an_edit_through_a_parent_component(tree: Tree, config: gate.Config) -> None:
    path = os.path.join(tree.editable, new_name(), gate.DOT_DOT, new_name())
    assert gate.evaluate_edit(path, config) == edit_denied()


def test_must_deny_an_edit_naming_no_path(config: gate.Config) -> None:
    assert gate.evaluate_edit(None, config) == edit_denied()


def test_must_deny_an_edit_at_the_worktrees_root(tree: Tree, config: gate.Config) -> None:
    assert gate.evaluate_edit(os.path.join(tree.worktrees, new_name()), config) == edit_denied()


def test_must_deny_an_edit_in_a_worktree_the_config_does_not_list_as_editable(tree: Tree, config: gate.Config) -> None:
    assert gate.evaluate_edit(os.path.join(tree.worktrees, new_name(), new_name()), config) == edit_denied()


def test_must_deny_an_edit_in_a_worktree_not_prepared_for_this_job(tree: Tree, config: gate.Config) -> None:
    assert gate.evaluate_edit(source_file(tree.other_repo), config) == edit_denied()


def test_must_deny_an_edit_outside_the_worktrees(tree: Tree, config: gate.Config) -> None:
    assert gate.evaluate_edit(os.path.join(tree.outside, new_name()), config) == edit_denied()


def test_repo_relative_parts_split_a_path_below_a_root(tree: Tree) -> None:
    name, leaf = new_name(), new_name()
    path = os.path.join(tree.worktrees, name, leaf)
    assert gate.repo_relative_parts(path, [tree.outside, tree.worktrees]) == [name, leaf]


def test_control_repo_relative_parts_of_the_root_itself_are_none(tree: Tree) -> None:
    assert gate.repo_relative_parts(tree.worktrees, [tree.worktrees]) is None


def test_control_repo_relative_parts_of_a_path_under_no_root_are_none(tree: Tree) -> None:
    assert gate.repo_relative_parts(os.path.join(tree.outside, new_name()), [tree.worktrees]) is None


def test_must_refuse_a_read_path_that_is_no_string(config: gate.Config) -> None:
    assert not gate.read_path_allowed(None, config)


def test_must_refuse_a_blank_read_path(config: gate.Config) -> None:
    assert not gate.read_path_allowed(generated.blank(), config)


def test_must_refuse_a_win32_trimmed_read_path(config: gate.Config) -> None:
    assert not gate.read_path_allowed(new_name() + gate.DOT, config)


def test_must_refuse_a_backslash_unc_read_path(config: gate.Config) -> None:
    assert not gate.read_path_allowed(unc_path(), config)


def test_must_refuse_a_forward_slash_unc_read_path(config: gate.Config) -> None:
    assert not gate.read_path_allowed(unc_path().replace(os.sep, posixpath.sep), config)


def test_control_a_relative_read_path_lands_under_the_working_directory(tree: Tree, config: gate.Config) -> None:
    assert gate.read_path_allowed(source_file(os.path.basename(tree.editable)), config)


def test_must_refuse_a_read_path_under_a_denied_root(tree: Tree, config: gate.Config) -> None:
    assert not gate.read_path_allowed(os.path.join(tree.denied, new_name()), config)


def test_control_a_spilled_tool_result_file_is_readable(tree: Tree, config: gate.Config) -> None:
    assert gate.tool_result_path_allowed(os.path.join(tree.spill_dir, result_file()), config, True)


def test_control_grep_may_name_the_tool_results_folder_itself(tree: Tree, config: gate.Config) -> None:
    assert gate.tool_result_path_allowed(tree.spill_dir, config, False)


def test_must_refuse_read_naming_the_tool_results_folder_itself(tree: Tree, config: gate.Config) -> None:
    assert not gate.tool_result_path_allowed(tree.spill_dir, config, True)


def test_must_refuse_a_tool_result_file_of_another_kind(tree: Tree, config: gate.Config) -> None:
    assert not gate.tool_result_path_allowed(os.path.join(tree.spill_dir, new_name()), config, True)


def test_must_refuse_a_tool_result_path_through_a_parent_component(tree: Tree, config: gate.Config) -> None:
    path = os.path.join(tree.spill_dir, gate.DOT_DOT, result_file())
    assert not gate.tool_result_path_allowed(path, config, True)


def test_must_refuse_a_win32_trimmed_tool_result_name(tree: Tree, config: gate.Config) -> None:
    assert not gate.tool_result_path_allowed(os.path.join(tree.spill_dir, result_file() + gate.DOT), config, True)


def test_must_refuse_a_tool_result_under_a_denied_root(tree: Tree, config: gate.Config) -> None:
    assert not gate.tool_result_path_allowed(os.path.join(tree.denied_spill_dir, result_file()), config, True)


def test_must_refuse_a_result_file_in_a_session_folder_not_named_tool_results(tree: Tree, config: gate.Config) -> None:
    session = os.path.dirname(tree.spill_dir)
    assert not gate.tool_result_path_allowed(os.path.join(session, new_name(), result_file()), config, True)


def test_must_refuse_a_tool_result_path_that_is_no_string(config: gate.Config) -> None:
    assert not gate.tool_result_path_allowed(None, config, True)


def test_must_refuse_a_relative_tool_result_path(config: gate.Config) -> None:
    assert not gate.tool_result_path_allowed(result_file(), config, True)


def test_must_refuse_a_unc_tool_result_path(config: gate.Config) -> None:
    assert not gate.tool_result_path_allowed(os.path.join(unc_path(), result_file()), config, True)


def test_must_refuse_every_tool_result_path_when_no_tool_results_root_is_configured(
    tree: Tree, files: LinkedFiles, triage: gate.Triage
) -> None:
    path = write_config(files, tree.config_path, {gate.WORKTREES_ROOT: tree.worktrees})
    loaded = gate.load_config(path, triage)
    assert not gate.tool_result_path_allowed(os.path.join(tree.spill_dir, result_file()), loaded, True)


def read_input(path: str) -> dict[str, Any]:
    return {claude_code_protocol.FILE_PATH: path}


def search_input(pattern: object) -> dict[str, Any]:
    return {claude_code_protocol.PATTERN: pattern}


def test_read_allows_a_spilled_tool_result(tree: Tree, config: gate.Config) -> None:
    decision = gate.evaluate_read(
        claude_code_protocol.READ, read_input(os.path.join(tree.spill_dir, result_file())), config
    )
    assert decision == (gate.ALLOW, gate.triaged(gate.READ_TOOL_REASON))


def test_must_deny_glob_in_the_tool_results_folder(tree: Tree, config: gate.Config) -> None:
    tool_input = {**search_input(GLOB_MARK + gate.TOOL_RESULT_SUFFIX), claude_code_protocol.SEARCH_PATH: tree.spill_dir}
    decision = gate.evaluate_read(claude_code_protocol.GLOB, tool_input, config)
    assert decision == (gate.DENY, gate.triaged(gate.READ_TOOL_DENY_REASON))


def test_control_grep_in_the_tool_results_folder_is_allowed(tree: Tree, config: gate.Config) -> None:
    tool_input = {**search_input(new_name()), claude_code_protocol.SEARCH_PATH: tree.spill_dir}
    assert picks.first(gate.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == gate.ALLOW


def test_must_deny_a_grep_glob_that_is_no_string(config: gate.Config) -> None:
    tool_input = {**search_input(new_name()), gate.GLOB_FIELD: generated.number()}
    assert picks.first(gate.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == gate.DENY


def test_must_deny_a_grep_glob_stepping_to_a_parent(config: gate.Config) -> None:
    glob = posixpath.join(gate.DOT_DOT, GLOB_MARK + generated.extension())
    tool_input = {**search_input(new_name()), gate.GLOB_FIELD: glob}
    assert picks.first(gate.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == gate.DENY


def test_control_a_grep_glob_inside_the_tree_is_allowed(config: gate.Config) -> None:
    tool_input = {**search_input(new_name()), gate.GLOB_FIELD: GLOB_MARK + generated.extension()}
    assert picks.first(gate.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == gate.ALLOW


def test_must_deny_a_glob_pattern_that_is_no_string(config: gate.Config) -> None:
    assert (
        picks.first(gate.evaluate_read(claude_code_protocol.GLOB, search_input(generated.number()), config))
        == gate.DENY
    )


def test_must_deny_a_glob_pattern_climbing_out(config: gate.Config) -> None:
    tool_input = search_input(os.path.join(gate.DOT_DOT, GLOB_MARK))
    assert picks.first(gate.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == gate.DENY


def test_must_deny_a_glob_whose_literal_prefix_lands_outside(tree: Tree, config: gate.Config) -> None:
    tool_input = search_input(os.path.join(tree.outside, GLOB_MARK))
    assert picks.first(gate.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == gate.DENY


def test_control_a_glob_with_no_literal_prefix_searches_the_working_directory(config: gate.Config) -> None:
    tool_input = search_input(posixpath.join(GLOB_MARK + GLOB_MARK, GLOB_MARK + generated.extension()))
    assert picks.first(gate.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == gate.ALLOW


def test_control_a_glob_prefix_joins_the_path_it_names(tree: Tree, config: gate.Config) -> None:
    pattern = posixpath.join(new_name(), GLOB_MARK + generated.extension())
    tool_input = {**search_input(pattern), claude_code_protocol.SEARCH_PATH: tree.editable}
    assert picks.first(gate.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == gate.ALLOW


def payload(tool_name: object, tool_input: object) -> dict[str, Any]:
    return {claude_code_protocol.TOOL_NAME: tool_name, claude_code_protocol.TOOL_INPUT: tool_input}


def shell_denied() -> gate.Decision:
    return gate.DENY, gate.triaged(gate.SHELL_DENY_REASON)


def test_must_deny_a_shell_call_with_no_input(config: gate.Config) -> None:
    assert gate.evaluate(payload(claude_code_protocol.POWERSHELL, None), config) == shell_denied()


def test_must_deny_a_shell_call_whose_input_is_no_object(config: gate.Config) -> None:
    assert gate.evaluate(payload(claude_code_protocol.POWERSHELL, gate.GET_DATE), config) == shell_denied()


def test_must_deny_a_shell_call_whose_command_is_no_string(config: gate.Config) -> None:
    tool_input = {gate.COMMAND: generated.number()}
    assert gate.evaluate(payload(claude_code_protocol.POWERSHELL, tool_input), config) == shell_denied()


def test_an_edit_goes_to_the_edit_rule(tree: Tree, config: gate.Config) -> None:
    decision = gate.evaluate(payload(claude_code_protocol.EDIT, read_input(source_file(tree.editable))), config)
    assert decision == (gate.ALLOW, gate.triaged(gate.EDIT_REASON))


def test_a_write_goes_to_the_edit_rule(tree: Tree, config: gate.Config) -> None:
    decision = gate.evaluate(payload(claude_code_protocol.WRITE, read_input(source_file(tree.editable))), config)
    assert decision == (gate.ALLOW, gate.triaged(gate.EDIT_REASON))


def test_a_read_tool_goes_to_the_read_rule(tree: Tree, config: gate.Config) -> None:
    tool_input = read_input(os.path.join(tree.reads, new_name()))
    decision = gate.evaluate(payload(claude_code_protocol.READ, tool_input), config)
    assert decision == (gate.ALLOW, gate.triaged(gate.READ_TOOL_REASON))


def test_web_search_is_allowed(config: gate.Config) -> None:
    decision = gate.evaluate(payload(claude_code_protocol.WEB_SEARCH, {}), config)
    assert decision == (gate.ALLOW, gate.triaged(gate.WEB_REASON))


def public_answer(host: str, port: None) -> list[tuple[int, int, int, str, tuple[str, int]]]:
    return [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, host, (generated.public_address(), generated.number()))
    ]


def resolving_publicly(config: gate.Config) -> gate.Config:
    return {**config, gate.TRIAGE: dataclasses.replace(config[gate.TRIAGE], resolve=public_answer)}


def https_url(host: str) -> str:
    return gate.HTTPS_SCHEME + SCHEME_MARK + host + posixpath.sep + new_name()


def fetch(url: str) -> dict[str, Any]:
    return payload(claude_code_protocol.WEB_FETCH, {gate.URL_FIELD: url})


def test_web_fetch_of_a_listed_host_resolving_publicly_is_allowed(tree: Tree, config: gate.Config) -> None:
    decision = gate.evaluate(fetch(https_url(tree.host)), resolving_publicly(config))
    assert decision == (gate.ALLOW, gate.triaged(gate.WEB_REASON))


def test_must_deny_web_fetch_of_a_listed_host_the_triage_lookup_cannot_resolve(tree: Tree, config: gate.Config) -> None:
    decision = gate.evaluate(fetch(https_url(tree.host)), config)
    assert decision == (gate.DENY, gate.triaged(gate.WEB_FETCH_DENY_REASON))


def test_must_deny_web_fetch_of_an_unlisted_host(config: gate.Config) -> None:
    decision = gate.evaluate(fetch(https_url(generated.host())), resolving_publicly(config))
    assert decision == (gate.DENY, gate.triaged(gate.WEB_FETCH_DENY_REASON))


def skill_call(skill: object) -> dict[str, Any]:
    return payload(claude_code_protocol.SKILL, {claude_code_protocol.SKILL_FIELD: skill})


def test_must_deny_a_skill_name_that_is_no_string(config: gate.Config) -> None:
    assert gate.evaluate(skill_call(generated.number()), config) == (gate.DENY, gate.triaged(gate.SKILL_DENY_REASON))


def test_must_deny_an_unlisted_skill(config: gate.Config) -> None:
    assert gate.evaluate(skill_call(new_name()), config) == (gate.DENY, gate.triaged(gate.SKILL_DENY_REASON))


def test_must_deny_an_unlisted_tool(config: gate.Config) -> None:
    decision = gate.evaluate(payload(claude_code_protocol.AGENT, {}), config)
    assert decision == (gate.DENY, gate.triaged(gate.UNLISTED_TOOL_REASON))


def test_must_deny_a_call_with_no_tool_name(config: gate.Config) -> None:
    assert gate.evaluate(payload(None, {}), config) == (gate.DENY, gate.triaged(gate.UNLISTED_TOOL_REASON))


def test_control_a_listed_skill_is_allowed(tree: Tree, config: gate.Config) -> None:
    assert gate.evaluate(skill_call(tree.skill), config) == (gate.ALLOW, gate.triaged(gate.SKILL_REASON))


def test_control_tool_search_is_allowed(config: gate.Config) -> None:
    decision = gate.evaluate(payload(claude_code_protocol.TOOL_SEARCH, {}), config)
    assert decision == (gate.ALLOW, gate.triaged(gate.SESSION_TOOL_REASON))


def test_control_a_global_unicast_address_is_public() -> None:
    assert gate.public_address(generated.public_address()) is True


def test_must_find_a_private_address_not_public() -> None:
    assert gate.public_address(generated.private_address()) is False


def test_must_find_a_multicast_address_not_public() -> None:
    assert gate.public_address(generated.multicast_address()) is False


def test_must_find_a_scoped_link_local_address_not_public() -> None:
    assert gate.public_address(generated.link_local_address()) is False


def test_must_find_no_address_at_all_not_public() -> None:
    assert gate.public_address(new_name()) is False


def raises_unicode_error(host: str, port: None) -> list[Any]:
    raise UnicodeError(host)


def test_must_block_web_fetch_of_a_url_holding_a_character_outside_printable_ascii() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(https_url(NOT_ASCII + host), [host], public_answer)


def test_must_block_web_fetch_of_a_url_urlsplit_cannot_read() -> None:
    url = gate.HTTP_SCHEME + SCHEME_MARK + BRACKET_OPEN + new_name() + posixpath.sep
    assert not gate.web_fetch_allowed(url, [generated.host()], public_answer)


def test_must_block_web_fetch_of_a_name_whose_lookup_fails_to_encode() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(https_url(host), [host], raises_unicode_error)


def test_control_web_fetch_of_the_same_name_resolving_publicly_passes() -> None:
    host = generated.host()
    assert gate.web_fetch_allowed(https_url(host), [host], public_answer)


def private_answer(host: str, port: None) -> list[tuple[int, int, int, str, tuple[str, int]]]:
    return [
        (
            socket.AF_INET,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            host,
            (generated.private_address(), generated.number()),
        )
    ]


def mixed_answer(host: str, port: None) -> list[tuple[int, int, int, str, tuple[str, int]]]:
    return [*public_answer(host, port), *private_answer(host, port)]


def no_answer(host: str, port: None) -> list[tuple[int, int, int, str, tuple[str, int]]]:
    return []


def test_must_block_web_fetch_of_no_url() -> None:
    assert not gate.web_fetch_allowed(None, [generated.host()], public_answer)


def test_must_block_web_fetch_of_a_url_with_no_host() -> None:
    host = generated.host()
    url = gate.HTTPS_SCHEME + SCHEME_MARK + posixpath.sep + new_name()
    assert not gate.web_fetch_allowed(url, [host], public_answer)


def test_must_block_web_fetch_over_another_scheme() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(new_name() + SCHEME_MARK + host, [host], public_answer)


def test_must_block_web_fetch_of_a_url_carrying_credentials() -> None:
    host = generated.host()
    credentials = new_name() + LABEL_MARK + new_name() + CREDENTIALS_MARK
    assert not gate.web_fetch_allowed(https_url(credentials + host), [host], public_answer)


def test_must_block_web_fetch_of_a_single_label_name() -> None:
    host = new_name()
    assert not gate.web_fetch_allowed(https_url(host), [host], public_answer)


def test_must_block_web_fetch_of_the_loopback_name() -> None:
    assert not gate.web_fetch_allowed(https_url(gate.LOCALHOST), [gate.LOCALHOST], public_answer)


@pytest.mark.parametrize("local_suffix", gate.LOCAL_SUFFIXES)
def test_must_block_web_fetch_of_a_local_network_name(local_suffix: str) -> None:
    host = new_name() + local_suffix
    assert not gate.web_fetch_allowed(https_url(host), [host], public_answer)


def test_must_block_web_fetch_of_a_listed_name_as_the_prefix_of_another_domain() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(https_url(host + gate.DOT + generated.host()), [host], public_answer)


def test_must_block_web_fetch_of_a_host_ending_in_a_listed_names_letters() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(https_url(new_name() + host), [host], public_answer)


def test_must_block_web_fetch_of_an_ip_literal() -> None:
    address = generated.public_address()
    assert not gate.web_fetch_allowed(https_url(address), [address], public_answer)


def test_must_block_web_fetch_of_a_name_resolving_to_a_private_address() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(https_url(host), [host], private_answer)


def test_must_block_web_fetch_of_a_name_with_a_private_address_among_its_answers() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(https_url(host), [host], mixed_answer)


def test_must_block_web_fetch_of_a_name_resolving_to_nothing() -> None:
    host = generated.host()
    assert not gate.web_fetch_allowed(https_url(host), [host], no_answer)


def test_control_web_fetch_of_a_subdomain_of_a_listed_host_passes() -> None:
    host = generated.host()
    assert gate.web_fetch_allowed(https_url(new_name() + gate.DOT + host), [host], public_answer)


def test_control_web_fetch_over_plain_http_passes() -> None:
    host = generated.host()
    url = gate.HTTP_SCHEME + SCHEME_MARK + host + posixpath.sep + new_name()
    assert gate.web_fetch_allowed(url, [host], public_answer)


def test_control_web_fetch_of_a_name_with_a_trailing_dot_passes() -> None:
    host = generated.host()
    assert gate.web_fetch_allowed(https_url(host + gate.DOT), [host], public_answer)


def reason_words(count: int) -> str:
    return words.phrase(count)


def test_control_a_no_draft_reason_of_enough_words_says_why() -> None:
    report = words.line(
        new_name(), gate.NO_DRAFT.capitalize() + plain_words.FULL_STOP, reason_words(gate.NO_DRAFT_REASON_WORDS)
    )
    assert gate.says_why_no_draft(report) is True


def test_control_a_no_draft_in_lower_case_with_a_colon_says_why() -> None:
    report = words.line(new_name(), gate.NO_DRAFT + LABEL_MARK, reason_words(gate.NO_DRAFT_REASON_WORDS))
    assert gate.says_why_no_draft(report) is True


def test_must_find_a_reason_one_word_short_says_nothing() -> None:
    report = words.line(
        gate.NO_DRAFT + plain_words.FULL_STOP, reason_words(generated.positive_below(gate.NO_DRAFT_REASON_WORDS))
    )
    assert gate.says_why_no_draft(report) is False


def test_must_find_nothing_after_no_draft_says_nothing() -> None:
    assert gate.says_why_no_draft(words.line(new_name(), gate.NO_DRAFT)) is False


def test_must_find_a_word_character_joined_to_no_draft_says_nothing() -> None:
    report = words.line(gate.NO_DRAFT + WORD_JOIN + new_name(), reason_words(gate.NO_DRAFT_REASON_WORDS))
    assert gate.says_why_no_draft(report) is False


def test_must_find_a_report_never_saying_no_draft_says_nothing() -> None:
    assert gate.says_why_no_draft(reason_words(gate.NO_DRAFT_REASON_WORDS)) is False


@dataclasses.dataclass(frozen=True)
class StatusRun:
    returncode: int | None
    stdout: str
    stderr: str


class StatusRuns:
    def __init__(self, returncode: int | None, stdout: str) -> None:
        self.answer = StatusRun(returncode, stdout, generated.blank())
        self.calls: list[tuple[list[str], float | None]] = []

    def run(self, arguments: Sequence[str], *, timeout: float | None = None) -> StatusRun:
        self.calls.append((list(arguments), timeout))
        return self.answer


def changed_status() -> str:
    return words.line(generated.upper_letter(), new_name()) + text_lines.LINE_END


def test_worktree_has_changes_runs_status_porcelain_in_the_worktree_within_its_timeout() -> None:
    worktree = new_name()
    runs = StatusRuns(exit_codes.SUCCEEDED, changed_status())
    assert gate.worktree_has_changes(worktree, runs) is True
    assert runs.calls == [(gate.status_arguments(worktree), gate.GIT_STATUS_TIMEOUT_SECONDS)]


def test_status_arguments_run_status_porcelain_in_the_worktree_safely() -> None:
    worktree = new_name()
    expected = [git_args.GIT, gate.LOCATED, worktree, *gate.GIT_SAFE, git_args.STATUS, git_args.PORCELAIN]
    assert gate.status_arguments(worktree) == expected


def test_control_a_clean_worktree_has_no_changes() -> None:
    assert gate.worktree_has_changes(new_name(), StatusRuns(exit_codes.SUCCEEDED, text_lines.LINE_END)) is False


def test_must_answer_none_when_git_exits_non_zero() -> None:
    assert gate.worktree_has_changes(new_name(), StatusRuns(generated.number(), changed_status())) is None


def test_must_answer_none_when_git_never_ran_or_timed_out() -> None:
    assert gate.worktree_has_changes(new_name(), StatusRuns(None, generated.blank())) is None


def series_entry(**fields: object) -> dict[str, object]:
    entry: dict[str, object] = {
        gate.FINGERPRINT: new_name(),
        gate.CAUSE: None,
        gate.ISSUE_ID: None,
        gate.DRAFT_ADDRESSES: False,
    }
    entry.update(fields)
    return entry


def series_entry_without(field: str) -> dict[str, object]:
    return {name: value for name, value in series_entry().items() if name != field}


def test_must_find_a_problem_with_a_series_that_is_no_list() -> None:
    assert gate.report_series_problem(None) is not None


def test_must_find_a_problem_with_a_series_entry_that_is_no_object() -> None:
    assert gate.report_series_problem([new_name()]) is not None


def test_must_find_a_problem_with_a_series_entry_with_no_fingerprint() -> None:
    assert gate.report_series_problem([series_entry_without(gate.FINGERPRINT)]) is not None


def test_must_find_a_problem_with_a_series_cause_that_is_no_string() -> None:
    assert gate.report_series_problem([series_entry(**{gate.CAUSE: generated.number()})]) is not None


def test_must_find_a_problem_with_a_series_entry_with_no_cause() -> None:
    assert gate.report_series_problem([series_entry_without(gate.CAUSE)]) is not None


def test_must_find_a_problem_with_draft_addresses_that_is_no_bool() -> None:
    assert gate.report_series_problem([series_entry(**{gate.DRAFT_ADDRESSES: new_name()})]) is not None


def test_control_a_well_formed_series_has_no_problem() -> None:
    entries = [series_entry(), series_entry(**{gate.CAUSE: new_name(), gate.DRAFT_ADDRESSES: True})]
    assert gate.report_series_problem(entries) is None


def test_control_an_empty_series_has_no_problem() -> None:
    assert gate.report_series_problem([]) is None


def fields_without(missing: str) -> dict[str, object]:
    return {name: None for name in gate.REPORT_FIELDS if name != missing}


@pytest.mark.parametrize("field", gate.REPORT_FIELDS, ids=gate.REPORT_FIELDS)
def test_must_name_a_report_field_that_is_missing(field: str) -> None:
    problem = gate.report_fields_problem(fields_without(field))
    assert problem is not None
    assert field in problem


def test_must_name_a_report_field_that_is_neither_a_string_nor_null() -> None:
    problem = gate.report_fields_problem({gate.DRAFT_REPO: None, gate.CAUSE: [new_name()], gate.ISSUE_ID: None})
    assert problem is not None
    assert gate.CAUSE in problem


def test_control_report_fields_that_are_strings_or_null_have_no_problem() -> None:
    fields = {gate.DRAFT_REPO: new_name(), gate.CAUSE: None, gate.ISSUE_ID: new_name()}
    assert gate.report_fields_problem(fields) is None


def test_must_name_a_draft_repo_that_was_not_editable_and_the_ones_that_were() -> None:
    draft, editable = new_name(), new_name()
    asked: list[str] = []
    problem = gate.draft_problem(draft, [editable], asked.append)
    assert problem is not None
    assert draft in problem
    assert editable in problem
    assert asked == []


def test_must_find_a_problem_with_a_draft_repo_when_no_repo_was_editable() -> None:
    assert gate.draft_problem(new_name(), [], lambda repo: True) is not None


def test_a_draft_repo_matches_its_editable_name_in_any_case_and_asks_git_by_that_name() -> None:
    editable = new_name().upper()
    asked: list[str] = []

    def has_changes(repo: str) -> bool:
        asked.append(repo)
        return True

    assert gate.draft_problem(editable.lower(), [editable], has_changes) is None
    assert asked == [editable]


def test_must_find_a_problem_with_a_draft_repo_git_says_is_clean() -> None:
    editable = new_name()
    assert gate.draft_problem(editable, [editable], lambda repo: False) is not None


def test_control_a_draft_repo_git_cannot_answer_for_stands() -> None:
    editable = new_name()
    assert gate.draft_problem(editable, [editable], lambda repo: None) is None


def report_output(**fields: object) -> dict[str, Any]:
    output: dict[str, Any] = {
        gate.REPORT: words.line(gate.NO_DRAFT + plain_words.FULL_STOP, reason_words(gate.NO_DRAFT_REASON_WORDS)),
        gate.DRAFT_REPO: None,
        gate.CAUSE: None,
        gate.ISSUE_ID: None,
        gate.SERIES: [],
    }
    output.update(fields)
    return output


def any_repo_changed(repo: str) -> bool:
    return True


def no_repo_changed(repo: str) -> bool:
    return False


def test_must_find_a_problem_with_a_report_with_no_report() -> None:
    assert gate.report_problem(report_output(**{gate.REPORT: None}), [], any_repo_changed) is not None


def test_must_find_a_problem_with_a_blank_report() -> None:
    assert gate.report_problem(report_output(**{gate.REPORT: generated.blank()}), [], any_repo_changed) is not None


def test_must_find_a_problem_with_a_report_field_that_is_no_string() -> None:
    output = report_output(**{gate.CAUSE: generated.number()})
    assert gate.report_problem(output, [], any_repo_changed) is not None


def test_must_find_a_problem_with_a_report_with_no_series() -> None:
    assert gate.report_problem(report_output(**{gate.SERIES: None}), [], any_repo_changed) is not None


def test_must_name_every_editable_repo_when_no_draft_gives_no_reason() -> None:
    editable = [new_name(), new_name()]
    problem = gate.report_problem(report_output(**{gate.REPORT: new_name()}), editable, any_repo_changed)
    assert problem is not None
    assert gate.REPO_JOIN.join(editable) in problem


def test_a_named_draft_repo_is_judged_by_the_draft_rule() -> None:
    editable = new_name()
    output = report_output(**{gate.DRAFT_REPO: editable})
    assert gate.report_problem(output, [editable], no_repo_changed) is not None


def test_control_a_blank_draft_repo_is_no_draft() -> None:
    output = report_output(**{gate.DRAFT_REPO: generated.blank()})
    assert gate.report_problem(output, [new_name()], no_repo_changed) is None


def assistant_line(*blocks: object) -> str:
    return json.dumps(assistant_record(*blocks))


def report_call(tool_use_id: str) -> dict[str, str]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        gate.BLOCK_NAME: claude_code_protocol.STRUCTURED_OUTPUT,
        claude_code_protocol.BLOCK_ID: tool_use_id,
    }


def assistant_record(*blocks: object) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: list(blocks)},
    }


def test_control_a_user_record_adds_no_report_call() -> None:
    ids = [new_name()]
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [report_call(new_name())]},
    }
    assert gate.report_call_ids(ids, record) == ids


def test_control_an_assistant_record_with_no_message_adds_no_report_call() -> None:
    ids = [new_name()]
    assert (
        gate.report_call_ids(
            ids, {claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT, claude_code_protocol.MESSAGE: None}
        )
        == ids
    )


def test_control_content_that_is_no_list_adds_no_report_call() -> None:
    ids = [new_name()]
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: new_name()},
    }
    assert gate.report_call_ids(ids, record) == ids


def test_control_blocks_that_are_no_report_call_add_none() -> None:
    ids = [new_name()]
    other = {claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE, gate.BLOCK_NAME: claude_code_protocol.READ}
    assert (
        gate.report_call_ids(ids, assistant_record(new_name(), {claude_code_protocol.TYPE: new_name()}, other)) == ids
    )


def test_a_record_adds_the_id_of_every_report_call_it_makes() -> None:
    ids, first, second = [new_name()], new_name(), new_name()
    assert gate.report_call_ids(ids, assistant_record(report_call(first), report_call(second))) == [*ids, first, second]


def write_transcript(files: LinkedFiles, lines: list[str]) -> str:
    path = os.path.join(triage_bench.new_root(), generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX))
    files.write_text(path, "".join(line + text_lines.LINE_END for line in lines))
    return path


def test_earlier_report_calls_count_every_report_call_but_this_one(files: LinkedFiles, triage: gate.Triage) -> None:
    current, others = new_name(), [new_name(), new_name()]
    lines = [
        assistant_line(report_call(picks.first(others))),
        new_name(),
        assistant_line(report_call(current), report_call(picks.second(others))),
    ]
    transcript = write_transcript(files, lines)
    assert gate.earlier_report_calls(transcript, current, triage) == len(others)


def test_earlier_report_calls_fold_the_transcript_under_their_own_kind(files: LinkedFiles, triage: gate.Triage) -> None:
    transcript = write_transcript(files, [])
    gate.earlier_report_calls(transcript, new_name(), triage)
    assert narrowed(triage.fold, RecordFold).asked == [(transcript, gate.REPORT_CALLS_KIND)]


def test_control_no_transcript_path_counts_nothing(triage: gate.Triage) -> None:
    assert gate.earlier_report_calls(None, new_name(), triage) is None


def test_control_a_transcript_path_that_is_no_string_counts_nothing(triage: gate.Triage) -> None:
    assert gate.earlier_report_calls(generated.number(), new_name(), triage) is None


def test_control_a_missing_transcript_counts_nothing(triage: gate.Triage) -> None:
    assert gate.earlier_report_calls(os.path.join(new_name(), new_name()), new_name(), triage) is None


def report_payload(transcript: str, output: dict[str, Any], tool_use_id: str) -> dict[str, Any]:
    return {
        claude_code_protocol.TOOL_NAME: claude_code_protocol.STRUCTURED_OUTPUT,
        claude_code_protocol.TOOL_INPUT: output,
        claude_code_protocol.TOOL_USE_ID: tool_use_id,
        claude_code_protocol.TRANSCRIPT_PATH: transcript,
    }


def earlier_reports(count: int) -> list[str]:
    return [assistant_line(report_call(new_name())) for _ in range(count)]


@pytest.fixture
def clean_git(config: gate.Config) -> tuple[gate.Config, StatusRuns]:
    runs = StatusRuns(exit_codes.SUCCEEDED, text_lines.LINE_END)
    return {**config, gate.TRIAGE: dataclasses.replace(config[gate.TRIAGE], runs=runs)}, runs


def test_must_deny_a_report_naming_a_clean_draft_under_the_marker(
    tree: Tree, files: LinkedFiles, clean_git: tuple[gate.Config, StatusRuns]
) -> None:
    config, runs = clean_git
    editable, current = os.path.basename(tree.editable), new_name()
    transcript = write_transcript(files, [assistant_line(report_call(current))])
    output = report_output(**{gate.DRAFT_REPO: editable})
    decision, reason = gate.evaluate(report_payload(transcript, output, current), config)
    assert decision == gate.DENY
    assert reason.startswith(gate.REPORT_MARKER)
    assert [arguments for arguments, _ in runs.calls] == [gate.status_arguments(os.path.join(tree.worktrees, editable))]


def test_control_the_same_report_stands_after_the_denial_cap(
    tree: Tree, files: LinkedFiles, clean_git: tuple[gate.Config, StatusRuns]
) -> None:
    config, runs = clean_git
    transcript = write_transcript(files, earlier_reports(gate.MAX_REPORT_DENIALS))
    output = report_output(**{gate.DRAFT_REPO: os.path.basename(tree.editable)})
    decision = gate.evaluate(report_payload(transcript, output, new_name()), config)
    assert decision == (gate.ALLOW, gate.triaged(gate.SESSION_TOOL_REASON))
    assert runs.calls == []


def test_control_a_report_with_no_problem_stands(files: LinkedFiles, clean_git: tuple[gate.Config, StatusRuns]) -> None:
    config, _ = clean_git
    transcript = write_transcript(files, [])
    decision = gate.evaluate(report_payload(transcript, report_output(), new_name()), config)
    assert decision == (gate.ALLOW, gate.triaged(gate.SESSION_TOOL_REASON))


def shell_payload(command: str) -> str:
    return json.dumps(payload(claude_code_protocol.POWERSHELL, {gate.COMMAND: command}))


def read_payload(tree: Tree) -> str:
    return json.dumps(payload(claude_code_protocol.READ, read_input(os.path.join(tree.reads, new_name()))))


def unparsable_payload() -> str:
    return JSON_OPEN + new_name()


def test_decide_judges_the_call_with_the_config_under_the_triage_root(tree: Tree, triage: gate.Triage) -> None:
    decision = gate.decide(read_payload(tree), tree.config_path, triage=triage)
    assert decision == (gate.ALLOW, gate.triaged(gate.READ_TOOL_REASON))


class Recorder:
    def __init__(self) -> None:
        self.summary = generated.text()
        self.errors: list[BaseException] = []

    def __call__(self, error: BaseException) -> str:
        self.errors.append(error)
        return self.summary


def recorded_denial(recorder: Recorder) -> tuple[str, str]:
    return gate.DENY, gate.triaged(gate.FAILURE_REASON) + gate.FAILED_ON.format(error=recorder.summary)


def recording(triage: gate.Triage, recorder: Recorder) -> gate.Triage:
    return dataclasses.replace(triage, record=recorder)


def test_must_deny_a_payload_that_is_not_json_and_record_why(tree: Tree, triage: gate.Triage) -> None:
    recorder = Recorder()
    denial = gate.decide(unparsable_payload(), tree.config_path, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [json.JSONDecodeError])


def test_control_a_recorder_returning_no_text_names_the_error_itself(tree: Tree, triage: gate.Triage) -> None:
    silent = dataclasses.replace(triage, record=lambda error: None)
    decision, reason = gate.decide(unparsable_payload(), tree.config_path, triage=silent)
    opens = reason.startswith(gate.triaged(gate.FAILURE_REASON))
    assert (decision, opens, json.JSONDecodeError.__name__ in reason) == (gate.DENY, True, True)


def failed() -> gate.Decision:
    return gate.DENY, gate.triaged(gate.FAILURE_REASON)


def test_must_deny_a_payload_that_is_a_list(tree: Tree, triage: gate.Triage) -> None:
    assert gate.decide(json.dumps([]), tree.config_path, triage=triage) == failed()


def test_must_deny_a_payload_that_is_null(tree: Tree, triage: gate.Triage) -> None:
    assert gate.decide(json.dumps(None), tree.config_path, triage=triage) == failed()


def test_must_deny_when_the_config_is_outside_the_triage_root(tree: Tree, triage: gate.Triage) -> None:
    elsewhere = dataclasses.replace(triage, environ=triage_bench.environ_for(triage_bench.new_root()))
    assert gate.decide(shell_payload(gate.GET_DATE), tree.config_path, triage=elsewhere) == failed()


def test_must_deny_when_the_config_resolves_outside_the_triage_root(
    tree: Tree, files: LinkedFiles, triage: gate.Triage
) -> None:
    elsewhere = os.path.join(triage_bench.new_root(), new_name())
    files.write_text(elsewhere, files.read_text(tree.config_path))
    files.link(tree.config_path, elsewhere)
    assert gate.decide(shell_payload(gate.GET_DATE), tree.config_path, triage=triage) == failed()


def test_must_deny_when_there_is_no_triage_root(tree: Tree, triage: gate.Triage) -> None:
    rootless = dataclasses.replace(triage, environ={})
    assert gate.decide(shell_payload(gate.GET_DATE), tree.config_path, triage=rootless) == failed()


def test_must_deny_when_the_config_names_no_worktrees_root_and_record_why(
    tree: Tree, files: LinkedFiles, triage: gate.Triage
) -> None:
    write_config(files, tree.config_path, {gate.READ_ROOTS: [tree.reads]})
    recorder = Recorder()
    denial = gate.decide(shell_payload(gate.GET_DATE), tree.config_path, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [KeyError])


def test_must_deny_when_no_config_path_is_given(triage: gate.Triage) -> None:
    assert gate.decide(shell_payload(gate.GET_DATE), generated.blank(), triage=triage) == failed()


def test_must_deny_every_tool_when_the_config_is_missing(tree: Tree, triage: gate.Triage) -> None:
    missing, recorder = os.path.join(tree.root, new_name()), Recorder()
    denial = gate.decide(shell_payload(gate.GET_DATE), missing, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [FileNotFoundError])


def test_must_deny_every_tool_when_the_config_is_garbled(tree: Tree, files: LinkedFiles, triage: gate.Triage) -> None:
    files.write_text(tree.config_path, JSON_OPEN + words.quoted(gate.WORKTREES_ROOT) + LABEL_MARK)
    recorder = Recorder()
    denial = gate.decide(shell_payload(gate.GET_DATE), tree.config_path, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [json.JSONDecodeError])


def unresolved_after(files: LinkedFiles, judged: gate.Decision) -> tuple[str, list[str]]:
    return picks.first(judged), [path for path in files.resolved if gate.is_unc(path)]


def test_must_block_an_edit_of_a_unc_path_without_resolving_it(files: LinkedFiles, config: gate.Config) -> None:
    judged = gate.evaluate(payload(claude_code_protocol.EDIT, read_input(os.path.join(unc_path(), new_name()))), config)
    assert unresolved_after(files, judged) == (gate.DENY, [])


def test_must_block_a_write_of_a_device_path_without_resolving_it(files: LinkedFiles, config: gate.Config) -> None:
    device = os.sep + os.sep + DEVICE_MARK + os.sep + new_name() + os.sep + new_name()
    judged = gate.evaluate(payload(claude_code_protocol.WRITE, read_input(device)), config)
    assert unresolved_after(files, judged) == (gate.DENY, [])


def test_must_block_a_read_shaped_like_a_spilled_result_on_a_unc_path_without_resolving_it(
    files: LinkedFiles, config: gate.Config
) -> None:
    spilled = os.path.join(unc_path(), new_name(), new_name(), gate.TOOL_RESULTS, result_file())
    judged = gate.evaluate(payload(claude_code_protocol.READ, read_input(spilled)), config)
    assert unresolved_after(files, judged) == (gate.DENY, [])


def test_must_block_a_grep_of_a_unc_folder_without_resolving_it(files: LinkedFiles, config: gate.Config) -> None:
    tool_input = {**search_input(new_name()), claude_code_protocol.SEARCH_PATH: unc_path()}
    judged = gate.evaluate(payload(claude_code_protocol.GREP, tool_input), config)
    assert unresolved_after(files, judged) == (gate.DENY, [])


def hook_output(text: str) -> dict[str, Any]:
    return narrowed(json.loads(text)[claude_code_protocol.HOOK_SPECIFIC_OUTPUT], dict)


def test_respond_writes_the_decision_as_pre_tool_use_hook_json(tree: Tree, triage: gate.Triage) -> None:
    assert hook_output(gate.respond(read_payload(tree), [new_name(), tree.config_path], triage)) == {
        claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.PRE_TOOL_USE,
        gate.PERMISSIONDECISION: gate.ALLOW,
        claude_code_protocol.PERMISSION_DECISION_REASON: gate.triaged(gate.READ_TOOL_REASON),
    }


def test_must_deny_through_respond_when_no_config_argument_is_given(triage: gate.Triage) -> None:
    output = hook_output(gate.respond(shell_payload(gate.GET_DATE), [new_name()], triage))
    reason = output[claude_code_protocol.PERMISSION_DECISION_REASON]
    actual = (output[gate.PERMISSIONDECISION], reason)
    assert actual == failed()


def test_must_render_the_reason_through_the_messages_override_behind_the_fixed_head(triage: gate.Triage) -> None:
    override = new_name()
    overridden = dataclasses.replace(triage, catalog=lambda: {gate.FAILURE_REASON.key: override})
    output = hook_output(gate.respond(shell_payload(gate.GET_DATE), [new_name()], overridden))
    assert output[claude_code_protocol.PERMISSION_DECISION_REASON] == gate.TRIAGE_HEAD + override


def test_control_a_catalog_that_cannot_be_read_renders_the_default_and_is_recorded(triage: gate.Triage) -> None:
    recorder = Recorder()
    broken = dataclasses.replace(triage, catalog=raising_catalog, record=recorder)
    output = hook_output(gate.respond(shell_payload(gate.GET_DATE), [new_name()], broken))
    reason = output[claude_code_protocol.PERMISSION_DECISION_REASON]
    assert (reason, list(map(type, recorder.errors))) == (gate.triaged(gate.FAILURE_REASON), [OSError])


def raising_catalog() -> dict[str, object]:
    raise OSError(new_name())
