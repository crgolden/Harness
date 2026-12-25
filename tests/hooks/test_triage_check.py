import dataclasses
import json
import os
import posixpath
import socket
from collections.abc import Sequence
from typing import Any

import pytest

from harness.hooks import shell_command_rules
from harness.hooks import triage_check as check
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
from harness.transcripts import handle
from tests import fakes, picks, words
from tests.fakes import narrowed
from tests.hooks import triage_bench
from tests.hooks.triage_bench import LinkedFiles
from tests.transcripts import transcript_fixtures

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
        spill_dir=os.path.join(projects, project, session, check.TOOL_RESULTS),
        denied_spill_dir=os.path.join(projects, project, new_name(), check.TOOL_RESULTS),
        script=os.path.join(root, new_name(), generated.file_name(SCRIPT_SUFFIX)),
        skill=new_name() + claude_code_protocol.SKILL_NAMESPACE_MARK + new_name(),
        host=generated.host(),
        config_path=os.path.join(root, new_name()),
    )
    write_config(
        files,
        tree.config_path,
        {
            check.WORKTREES_ROOT: worktrees,
            check.READ_ROOTS: [worktrees, reads],
            check.ALLOWED_SCRIPTS: [tree.script],
            check.ALLOWED_SKILLS: [tree.skill],
            check.ALLOWED_CLIS: list(check.READ_CLIS),
            check.DENIED_ROOTS: [tree.denied, os.path.dirname(tree.denied_spill_dir)],
            check.EDITABLE_REPOS: [os.path.basename(tree.editable)],
            check.GIT_REPOS: [os.path.basename(tree.editable), os.path.basename(tree.other_repo)],
            check.CWD: worktrees,
            check.TOOL_RESULTS_ROOT: projects,
            check.WEB_FETCH_HOSTS: [tree.host],
        },
    )
    return tree


def write_config(files: LinkedFiles, path: str, raw: dict[str, Any]) -> str:
    return triage_bench.write_config(files, path, raw)


@pytest.fixture
def tree(files: LinkedFiles) -> Tree:
    return build_tree(triage_bench.new_root(), files)


@pytest.fixture
def triage(files: LinkedFiles, tree: Tree) -> check.Triage:
    return triage_bench.triage_of(files, environ=triage_bench.environ_for(tree.root))


@pytest.fixture
def config(tree: Tree, triage: check.Triage) -> check.Config:
    return check.load_config(tree.config_path, triage)


def test_load_config_lowercases_repo_names_and_keeps_only_named_skills_and_hosts(
    files: LinkedFiles, triage: check.Triage
) -> None:
    root = triage_bench.new_root()
    worktrees, editable, git_repo, skill, host = root, new_name(), new_name(), new_name(), generated.host()
    path = write_config(
        files,
        os.path.join(root, new_name()),
        {
            check.WORKTREES_ROOT: worktrees,
            check.EDITABLE_REPOS: [editable.upper()],
            check.GIT_REPOS: [git_repo.upper()],
            check.ALLOWED_SKILLS: [skill, len(skill)],
            check.ALLOWED_CLIS: [check.GH.upper(), len(skill)],
            check.WEB_FETCH_HOSTS: [
                host.upper() + picks.first(check.DOT_PARTS),
                picks.first(check.DOT_PARTS),
                len(host),
            ],
        },
    )
    loaded = check.load_config(path, triage)
    assert loaded[check.ALLOWED_CLIS] == {check.GH}
    assert (loaded[check.EDITABLE_REPOS], loaded[check.EDITABLE_NAMES]) == ({editable}, [editable.upper()])
    assert loaded[check.GIT_REPOS] == {git_repo}
    assert loaded[check.ALLOWED_SKILLS] == {skill}
    assert loaded[check.WEB_FETCH_HOSTS] == [host]


def test_load_config_without_a_cwd_or_tool_results_root_works_in_the_worktrees_root(
    files: LinkedFiles, triage: check.Triage
) -> None:
    root = triage_bench.new_root()
    loaded = check.load_config(
        write_config(files, os.path.join(root, new_name()), {check.WORKTREES_ROOT: root}), triage
    )
    assert (loaded[check.CWD], loaded[check.TOOL_RESULTS_ROOTS]) == (root, [])


def test_control_load_config_with_a_cwd_works_there(files: LinkedFiles, triage: check.Triage) -> None:
    root = triage_bench.new_root()
    cwd = os.path.join(root, new_name())
    path = write_config(files, os.path.join(root, new_name()), {check.WORKTREES_ROOT: root, check.CWD: cwd})
    assert check.load_config(path, triage)[check.CWD] == cwd


def test_load_config_holds_the_triage_it_was_read_through(files: LinkedFiles, triage: check.Triage, tree: Tree) -> None:
    assert check.load_config(tree.config_path, triage)[check.TRIAGE] is triage


def test_both_forms_keep_each_spelling_once(tree: Tree, files: LinkedFiles) -> None:
    forms = check.both_forms([tree.editable, tree.editable], files)
    assert forms == check.both_forms([tree.editable], files)
    assert check.normalize(tree.editable) in forms
    assert check.resolved(tree.editable, files) in forms


def test_must_keep_a_linked_folders_target_as_its_second_form(tree: Tree, files: LinkedFiles) -> None:
    files.link(tree.editable, tree.outside)
    assert check.both_forms([tree.editable], files) == [check.normalize(tree.editable), check.normalize(tree.outside)]


def unc_path() -> str:
    return os.sep + os.sep + new_name() + os.sep + new_name()


def test_must_find_a_trailing_dot_hostile() -> None:
    assert check.hostile_component(words.folder(new_name(), new_name() + check.DOT)) is True


def test_must_find_a_trailing_space_hostile() -> None:
    assert check.hostile_component(words.folder(new_name(), new_name() + plain_words.SPACE)) is True


def test_must_find_a_data_stream_past_the_drive_hostile() -> None:
    stream = words.DRIVE_MARK + words.DRIVE_MARK + new_name()
    assert check.hostile_component(words.folder(new_name(), new_name()) + stream) is True


def test_must_find_a_colon_in_a_relative_path_hostile() -> None:
    assert check.hostile_component(new_name() + words.DRIVE_MARK + new_name()) is True


def test_control_a_plain_absolute_path_is_not_hostile() -> None:
    assert check.hostile_component(words.folder(new_name(), new_name())) is False


def test_control_dot_and_dot_dot_components_are_not_hostile() -> None:
    path = words.folder(new_name(), check.DOT_DOT, new_name(), check.DOT, new_name())
    assert check.hostile_component(path) is False


def test_control_a_plain_relative_path_is_not_hostile() -> None:
    assert check.hostile_component(os.path.join(new_name(), new_name())) is False


def test_must_read_a_backslash_unc_path_as_unc() -> None:
    assert check.is_unc(unc_path()) is True


def test_must_read_a_forward_slash_unc_path_as_unc() -> None:
    assert check.is_unc(unc_path().replace(os.sep, posixpath.sep)) is True


def test_must_read_a_device_path_as_unc() -> None:
    assert check.is_unc(os.sep + os.sep + DEVICE_MARK + os.sep + words.folder(new_name())) is True


def test_control_a_drive_path_is_not_unc() -> None:
    assert check.is_unc(words.folder(new_name())) is False


def test_control_a_value_that_is_no_string_is_not_unc() -> None:
    assert check.is_unc(None) is False


def test_must_not_resolve_a_unc_path(files: LinkedFiles) -> None:
    path = unc_path()
    assert check.resolved(path, files) == check.normalize(path)
    assert path not in files.resolved


def test_control_a_local_path_is_resolved(tree: Tree, files: LinkedFiles) -> None:
    check.resolved(tree.editable, files)
    assert tree.editable in files.resolved


def test_control_a_sibling_reached_through_dot_dot_is_not_under_the_root(tree: Tree) -> None:
    root = check.normalize(tree.worktrees)
    assert check.under_any(check.normalize(os.path.join(root, check.DOT_DOT, new_name())), [root]) is False


def allowed_path(path: str, config: check.Config) -> bool:
    return check.path_allowed(path, config[check.READ_ROOTS], config[check.DENIED_ROOTS], check.files_of(config))


def test_must_refuse_a_path_under_a_denied_root_inside_an_allowed_one(tree: Tree, config: check.Config) -> None:
    assert not allowed_path(os.path.join(tree.denied, new_name()), config)


def test_control_a_path_under_an_allowed_root_and_no_denied_one_passes(tree: Tree, config: check.Config) -> None:
    assert allowed_path(os.path.join(tree.reads, new_name()), config)


def test_must_refuse_a_path_outside_every_allowed_root(tree: Tree, config: check.Config) -> None:
    assert not allowed_path(os.path.join(tree.outside, new_name()), config)


def test_must_refuse_an_allowed_path_that_resolves_outside_every_allowed_root(
    tree: Tree, config: check.Config, files: LinkedFiles
) -> None:
    link = os.path.join(tree.reads, new_name())
    files.link(link, tree.outside)
    assert not allowed_path(os.path.join(link, new_name()), config)


def test_must_refuse_a_unc_path_before_any_root_is_compared(config: check.Config) -> None:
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
    assert list(check.path_tokens(arguments)) == [spaced, single, bare, joined]


def test_must_refuse_a_variable_token(config: check.Config) -> None:
    assert not check.token_allowed(VARIABLE_MARK + new_name(), config)


def test_must_refuse_a_backslash_unc_token(config: check.Config) -> None:
    assert not check.token_allowed(unc_path(), config)


def test_must_refuse_a_forward_slash_unc_token(config: check.Config) -> None:
    assert not check.token_allowed(unc_path().replace(os.sep, posixpath.sep), config)


def test_must_refuse_a_home_relative_token(config: check.Config) -> None:
    assert not check.token_allowed(HOME_MARK + os.sep + new_name(), config)


def test_must_refuse_a_win32_trimmed_name_token(config: check.Config) -> None:
    assert not check.token_allowed(new_name() + check.DOT, config)


def test_must_refuse_a_parent_component_token(config: check.Config) -> None:
    assert not check.token_allowed(os.path.join(new_name(), check.DOT_DOT, new_name()), config)


def test_must_refuse_a_provider_drive_token(config: check.Config) -> None:
    assert not check.token_allowed(new_name() + words.DRIVE_MARK, config)


def test_must_refuse_a_provider_path_token(config: check.Config) -> None:
    assert not check.token_allowed(generated.uppercase_token() + words.DRIVE_MARK + os.sep + new_name(), config)


def test_must_refuse_a_bare_drive_token(config: check.Config) -> None:
    assert not check.token_allowed(words.drive().rstrip(os.sep), config)


def test_must_refuse_a_drive_relative_token(config: check.Config) -> None:
    assert not check.token_allowed(words.drive().rstrip(os.sep) + new_name(), config)


def test_must_refuse_a_root_relative_token(config: check.Config) -> None:
    assert not check.token_allowed(os.sep + new_name(), config)


def test_control_a_plain_word_token_is_allowed(config: check.Config) -> None:
    assert check.token_allowed(new_name(), config)


def test_control_a_relative_path_under_the_working_directory_is_allowed(tree: Tree, config: check.Config) -> None:
    assert check.token_allowed(os.path.join(os.path.basename(tree.editable), new_name(), new_name()), config)


def test_control_an_absolute_path_under_a_read_root_is_allowed(tree: Tree, config: check.Config) -> None:
    assert check.token_allowed(os.path.join(tree.reads, new_name()), config)


def test_must_refuse_an_absolute_token_outside_every_read_root(tree: Tree, config: check.Config) -> None:
    assert not check.token_allowed(os.path.join(tree.outside, new_name()), config)


def cmdlet_parameters(cmdlet: str) -> list[str]:
    return sorted(check.READ_CMDLET_PARAMETERS[cmdlet.lower()])


@pytest.mark.parametrize("member", cmdlet_parameters(check.CONTENT))
def test_must_refuse_an_unlisted_cmdlet(member: str) -> None:
    command = words.line(new_name(), parameter(member), new_name())
    assert check.read_cmdlet_parameters_allowed(command) is False


def test_must_refuse_an_unlisted_parameter() -> None:
    assert check.read_cmdlet_parameters_allowed(words.line(check.CONTENT, parameter(new_name()), new_name())) is False


@pytest.mark.parametrize("member", cmdlet_parameters(check.CONTENT))
def test_must_refuse_an_abbreviated_parameter(member: str) -> None:
    abbreviated = member.removesuffix(picks.last(member))
    assert check.read_cmdlet_parameters_allowed(words.line(check.CONTENT, parameter(abbreviated), new_name())) is False


CONTENT_ONLY_PARAMETERS = tuple(
    sorted(set(cmdlet_parameters(check.CONTENT)) - set(cmdlet_parameters(check.SELECT_STRING)))
)
LISTED_PARAMETERS = tuple((cmdlet, name) for cmdlet in check.READ_CMDLETS for name in cmdlet_parameters(cmdlet))


@pytest.mark.parametrize("other", CONTENT_ONLY_PARAMETERS)
def test_must_refuse_a_parameter_listed_for_another_cmdlet_only(other: str) -> None:
    command = words.line(check.SELECT_STRING, parameter(other), new_name())
    assert check.read_cmdlet_parameters_allowed(command) is False


@pytest.mark.parametrize("read_cmdlet_member", check.READ_CMDLETS)
def test_control_a_cmdlets_listed_parameters_pass(read_cmdlet_member: str) -> None:
    cmdlet = read_cmdlet_member
    listed = (parameter(name) for name in cmdlet_parameters(cmdlet))
    assert check.read_cmdlet_parameters_allowed(words.line(cmdlet, *listed)) is True


@pytest.mark.parametrize(("cmdlet", "listed"), LISTED_PARAMETERS)
def test_control_listed_parameters_in_another_case_one_colon_joined_pass(cmdlet: str, listed: str) -> None:
    command = words.line(cmdlet.lower(), parameter(listed.upper()) + words.DRIVE_MARK + new_name())
    assert check.read_cmdlet_parameters_allowed(command) is True


def read_cmdlet(path: str, member: str = picks.first(cmdlet_parameters(check.CONTENT))) -> str:
    return words.line(check.CONTENT, parameter(member), words.quoted(path))


def test_must_refuse_a_read_cmdlet_naming_a_path_outside_every_read_root(tree: Tree, config: check.Config) -> None:
    assert not check.read_cmdlet_allowed(read_cmdlet(os.path.join(tree.outside, new_name())), config)


@pytest.mark.parametrize("member", cmdlet_parameters(check.CONTENT))
def test_control_a_read_cmdlet_naming_a_path_under_a_read_root_is_allowed(
    tree: Tree, config: check.Config, member: str
) -> None:
    assert check.read_cmdlet_allowed(read_cmdlet(os.path.join(tree.reads, new_name()), member=member), config)


def single_quoted(text: str) -> str:
    return SINGLE_QUOTE + text + SINGLE_QUOTE


def test_control_get_date_alone_passes() -> None:
    assert check.get_date_allowed(check.GET_DATE) is True


def test_control_get_date_as_utc_in_another_case_passes() -> None:
    assert check.get_date_allowed(words.line(check.GET_DATE.lower(), check.AS_UTC.upper())) is True


def test_control_get_date_with_a_quoted_format_passes() -> None:
    command = words.line(check.GET_DATE, check.AS_UTC, check.FORMAT, single_quoted(words.line(new_name(), new_name())))
    assert check.get_date_allowed(command) is True


def test_must_refuse_get_date_format_with_no_value() -> None:
    assert check.get_date_allowed(words.line(check.GET_DATE, check.FORMAT)) is False


def test_must_refuse_get_date_format_followed_by_a_parameter() -> None:
    assert check.get_date_allowed(words.line(check.GET_DATE, check.FORMAT, check.AS_UTC)) is False


def test_must_refuse_a_get_date_format_holding_a_character_off_its_list() -> None:
    value = single_quoted(new_name() + OPERATOR_MARK + new_name())
    assert check.get_date_allowed(words.line(check.GET_DATE, check.FORMAT, value)) is False


def test_must_refuse_get_date_with_another_parameter() -> None:
    assert check.get_date_allowed(words.line(check.GET_DATE, parameter(new_name()), new_name())) is False


def test_must_refuse_another_cmdlet_as_get_date() -> None:
    assert check.get_date_allowed(new_name()) is False


def test_must_refuse_a_blank_command_as_get_date() -> None:
    assert check.get_date_allowed(generated.blank()) is False


def test_must_refuse_get_date_with_an_expression() -> None:
    assert check.get_date_allowed(words.line(check.GET_DATE, subexpression(new_name()))) is False


def test_literal_tokens_split_on_any_run_of_spaces() -> None:
    first, second = new_name(), new_name()
    spaced = generated.blank()
    assert check.literal_tokens(spaced + first + spaced + plain_words.SPACE + second + plain_words.SPACE) == [
        first,
        second,
    ]


def test_literal_tokens_of_nothing_are_none_found() -> None:
    assert check.literal_tokens(generated.blank()) == []


def test_must_refuse_literal_tokens_for_an_unclosed_double_quote() -> None:
    assert check.literal_tokens(words.line(check.GH, words.QUOTE + new_name())) is None


def test_must_refuse_literal_tokens_for_a_bare_pipe() -> None:
    assert check.literal_tokens(words.line(check.GH, new_name() + PIPE_MARK + new_name())) is None


def test_must_refuse_literal_tokens_for_a_bare_semicolon() -> None:
    assert check.literal_tokens(words.line(check.GH, new_name() + OPERATOR_MARK + new_name())) is None


def test_must_refuse_literal_tokens_for_an_unclosed_single_quote() -> None:
    assert check.literal_tokens(words.line(check.GCX, SINGLE_QUOTE + new_name())) is None


def test_must_refuse_literal_tokens_for_a_double_quoted_variable() -> None:
    assert check.literal_tokens(words.line(check.GH, words.quoted(new_name() + VARIABLE_MARK + new_name()))) is None


def test_must_refuse_literal_tokens_for_a_double_quoted_escape() -> None:
    quoted = words.quoted(new_name() + check.POWERSHELL_ESCAPE + new_name())
    assert check.literal_tokens(words.line(check.GH, quoted)) is None


def test_must_refuse_literal_tokens_for_a_subexpression() -> None:
    assert check.literal_tokens(words.line(check.GH, subexpression(new_name()))) is None


def test_must_refuse_literal_tokens_for_an_array_expression() -> None:
    assert check.literal_tokens(words.line(check.GH, ARRAY_OPEN + new_name() + SUBEXPRESSION_CLOSE)) is None


def test_literal_tokens_join_adjacent_pieces_and_read_a_doubled_single_quote_as_one() -> None:
    first, second, third = new_name(), new_name(), new_name()
    fourth, flag, rest = new_name(), new_name(), new_name()
    arguments = words.line(
        check.GCX,
        single_quoted(first + SINGLE_QUOTE + SINGLE_QUOTE + second),
        words.quoted(third) + fourth,
        LONG_MARK + flag + single_quoted(rest),
    )
    expected = [check.GCX, first + SINGLE_QUOTE + second, third + fourth, LONG_MARK + flag + rest]
    assert check.literal_tokens(arguments) == expected


def test_a_single_quoted_piece_reads_a_doubled_quote_as_one_and_ends_after_its_closing_quote() -> None:
    first, second = new_name(), new_name()
    piece = single_quoted(first + SINGLE_QUOTE + SINGLE_QUOTE + second)
    assert check.single_quoted_piece(words.line(piece, new_name()), check.ARGUMENTS_START) == (
        first + SINGLE_QUOTE + second,
        len(piece),
    )


def test_must_refuse_a_single_quoted_piece_that_is_never_closed() -> None:
    assert (
        check.single_quoted_piece(SINGLE_QUOTE + new_name() + SINGLE_QUOTE + SINGLE_QUOTE, check.ARGUMENTS_START)
        is None
    )


def test_a_bare_piece_ends_at_the_first_character_off_its_list() -> None:
    word = new_name()
    unlisted = subexpression(new_name()).removeprefix(picks.first(SUBEXPRESSION_OPEN))
    assert check.literal_piece(word + unlisted, check.ARGUMENTS_START) == (word, len(word))


def test_literal_arguments_is_whether_literal_tokens_found_any_reading() -> None:
    assert (check.literal_arguments(new_name()), check.literal_arguments(subexpression(new_name()))) == (True, False)


def gcx_query(
    *rest: str,
    gcx_query_group: str = picks.first(check.GCX_QUERY_GROUPS),
    gcx_query_verb: str = picks.first(check.GCX_QUERY_VERBS),
) -> list[str]:
    return [check.GCX, gcx_query_group, gcx_query_verb, *rest]


LISTED_GCX_FLAGS = tuple(sorted(flag for flag in check.GCX_FLAGS if flag not in (check.OUTPUT, check.OUTPUT_SHORT)))


@pytest.mark.parametrize("flag", LISTED_GCX_FLAGS)
def test_control_listed_gcx_flags_joined_and_separate_pass(flag: str) -> None:
    tokens = gcx_query(flag + VALUE_MARK + new_name(), flag, new_name())
    assert check.gcx_flags_allowed(tokens) is True


@pytest.mark.parametrize("gcx_query_group", check.GCX_QUERY_GROUPS)
@pytest.mark.parametrize("gcx_query_verb", check.GCX_QUERY_VERBS)
def test_control_a_gcx_output_format_other_than_pprof_passes(gcx_query_group: str, gcx_query_verb: str) -> None:
    tokens = gcx_query(check.OUTPUT_SHORT, new_name(), gcx_query_group=gcx_query_group, gcx_query_verb=gcx_query_verb)
    assert check.gcx_flags_allowed(tokens) is True


def test_control_a_gcx_output_flag_with_no_value_passes() -> None:
    assert check.gcx_flags_allowed(gcx_query(check.OUTPUT_SHORT)) is True


def test_must_refuse_an_unlisted_gcx_flag() -> None:
    assert check.gcx_flags_allowed(gcx_query(LONG_MARK + new_name())) is False


def test_must_refuse_gcx_output_pprof() -> None:
    assert check.gcx_flags_allowed(gcx_query(check.OUTPUT_SHORT, check.GCX_PPROF)) is False


def test_must_refuse_gcx_output_pprof_joined_in_another_case() -> None:
    assert check.gcx_flags_allowed(gcx_query(check.OUTPUT + VALUE_MARK + check.GCX_PPROF.upper())) is False


def run_id() -> str:
    return str(generated.number())


def listed_gh_flag(member: str = picks.first(sorted(check.GH_FLAGS - {check.GH_WORKFLOW_SHORT}))) -> str:
    return member


def test_must_refuse_gh_alone_as_a_flag_reading() -> None:
    assert check.gh_flags_allowed([check.GH]) is False


def test_must_refuse_another_program_as_a_gh_flag_reading() -> None:
    assert check.gh_flags_allowed([new_name(), check.GH_RUN, check.LIST]) is False


def test_must_refuse_a_run_list_flag_on_gh_api() -> None:
    assert check.gh_flags_allowed([check.GH, check.GH_API, new_name(), check.LIMIT, run_id()]) is False


@pytest.mark.parametrize("gh_api_flag", sorted(check.GH_API_FLAGS))
def test_control_a_gh_api_flag_joined_on_gh_api_passes(gh_api_flag: str) -> None:
    flag = gh_api_flag + VALUE_MARK + new_name()
    assert check.gh_flags_allowed([check.GH, check.GH_API, new_name(), flag]) is True


def test_control_the_workflow_flag_on_gh_run_list_passes() -> None:
    tokens = [check.GH, check.GH_RUN, check.LIST, check.GH_WORKFLOW_SHORT, new_name()]
    assert check.gh_flags_allowed(tokens) is True


def test_must_refuse_the_workflow_flag_on_a_view() -> None:
    assert check.gh_flags_allowed([check.GH, check.GH_RUN, check.GH_VIEW, run_id(), check.GH_WORKFLOW_SHORT]) is False


@pytest.mark.parametrize("gh_read_group", check.GH_READ_GROUPS)
def test_must_refuse_an_unlisted_flag_on_a_view(gh_read_group: str) -> None:
    group = gh_read_group
    assert check.gh_flags_allowed([check.GH, group, check.GH_VIEW, run_id(), LONG_MARK + new_name()]) is False


@pytest.mark.parametrize("member", sorted(check.GH_FLAGS - {check.GH_WORKFLOW_SHORT}))
def test_control_a_listed_flag_on_a_view_passes(member: str) -> None:
    assert (
        check.gh_flags_allowed([check.GH, check.GH_RUN, check.GH_VIEW, run_id(), listed_gh_flag(member=member)]) is True
    )


def az_list(*rest: str, az_shown: str = picks.first(check.AZ_SHOWN)) -> list[str]:
    return [check.AZ, *az_shown.split(), check.LIST, *rest]


def secret_query(az_secret_word: str = picks.first(check.AZ_SECRET_WORDS)) -> str:
    return JMES_ALL + az_secret_word + new_name()


@pytest.mark.parametrize("az_shown", check.AZ_SHOWN)
@pytest.mark.parametrize("az_secret_word", check.AZ_SECRET_WORDS)
def test_must_find_a_separate_query_value_naming_a_secret(az_shown: str, az_secret_word: str) -> None:
    assert (
        check.az_query_reads_secrets(
            az_list(check.QUERY, secret_query(az_secret_word=az_secret_word), az_shown=az_shown)
        )
        is True
    )


def test_must_find_a_joined_query_in_another_case_naming_a_secret() -> None:
    assert check.az_query_reads_secrets(az_list(check.QUERY.upper() + VALUE_MARK + secret_query())) is True


def test_control_a_query_naming_no_secret_reads_none() -> None:
    assert check.az_query_reads_secrets(az_list(check.QUERY + VALUE_MARK + JMES_ALL + generated.hex_token())) is False


def test_control_a_query_flag_with_no_value_reads_no_secret() -> None:
    assert check.az_query_reads_secrets(az_list(check.QUERY)) is False


def test_control_no_query_reads_no_secret() -> None:
    assert check.az_query_reads_secrets(az_list(check.OUTPUT, new_name())) is False


def called(script: str, *arguments: str) -> str:
    return words.line(CALL_MARK, script, *arguments)


def test_a_listed_wrapper_through_the_call_operator_with_literal_arguments_is_allowed(
    tree: Tree, config: check.Config
) -> None:
    listed = single_quoted(new_name() + LIST_MARK + new_name())
    command = called(words.quoted(tree.script), parameter(new_name()), new_name(), parameter(new_name()), listed)
    assert check.script_allowed(command, config)


def test_a_listed_wrapper_in_single_quotes_is_allowed(tree: Tree, config: check.Config) -> None:
    assert check.script_allowed(called(single_quoted(tree.script)), config)


def test_must_refuse_a_listed_wrapper_given_a_variable_argument(tree: Tree, config: check.Config) -> None:
    variable = VARIABLE_MARK + new_name() + words.DRIVE_MARK + new_name()
    assert not check.script_allowed(called(words.quoted(tree.script), parameter(new_name()), variable), config)


def test_must_refuse_a_listed_wrapper_given_an_expression_argument(tree: Tree, config: check.Config) -> None:
    expression = subexpression(words.line(check.CONTENT, new_name())).removeprefix(picks.first(SUBEXPRESSION_OPEN))
    assert not check.script_allowed(called(words.quoted(tree.script), parameter(new_name()), expression), config)


def test_must_refuse_a_listed_wrapper_with_no_call_operator(tree: Tree, config: check.Config) -> None:
    assert not check.script_allowed(pwsh_args.FILE_COMMAND.format(tree.script), config)


def test_must_refuse_a_wrapper_by_a_relative_path(tree: Tree, config: check.Config) -> None:
    assert not check.script_allowed(called(os.path.basename(tree.script)), config)


def test_must_refuse_an_unlisted_script(tree: Tree, config: check.Config) -> None:
    script = os.path.join(tree.outside, generated.file_name(SCRIPT_SUFFIX))
    assert not check.script_allowed(called(words.quoted(script)), config)


def test_git_tokens_unquote_and_keep_backslashes() -> None:
    path = words.folder(words.line(new_name(), new_name()), new_name())
    tokens = [git_args.GIT, check.LOCATED, path, check.GIT_LOG]
    assert check.git_tokens(words.line(git_args.GIT, check.LOCATED, words.quoted(path), check.GIT_LOG)) == tokens


def test_control_a_relative_git_path_passes() -> None:
    assert check.git_path_allowed(posixpath.join(new_name(), generated.file_name(generated.extension()))) is True


def test_control_a_relative_git_glob_passes() -> None:
    assert check.git_path_allowed(os.path.join(new_name(), GLOB_MARK + generated.extension())) is True


def test_must_refuse_a_rooted_forward_slash_git_path() -> None:
    assert check.git_path_allowed(posixpath.sep + posixpath.join(new_name(), new_name())) is False


def test_must_refuse_a_rooted_backslash_git_path() -> None:
    assert check.git_path_allowed(os.sep + new_name()) is False


def test_must_refuse_a_git_path_with_a_parent_component() -> None:
    assert check.git_path_allowed(os.path.join(check.DOT_DOT, new_name())) is False


def test_must_refuse_a_git_path_with_a_stream_or_drive_colon() -> None:
    assert check.git_path_allowed(new_name() + words.DRIVE_MARK + new_name()) is False


def test_must_refuse_a_git_path_with_a_character_off_the_list() -> None:
    assert check.git_path_allowed(new_name() + VARIABLE_MARK + new_name()) is False


def test_must_refuse_a_win32_trimmed_git_path() -> None:
    assert check.git_path_allowed(new_name() + check.DOT) is False


def origin_ref() -> str:
    return check.GIT_ORIGIN + new_name()


def a_hash() -> str:
    return generated.hex_token(check.GIT_SHORTEST_HASH)


def test_control_head_is_a_revision() -> None:
    assert check.git_revision_allowed(check.GIT_HEAD) is True


def test_control_ancestry_suffixes_are_a_revision() -> None:
    suffix = ANCESTOR_MARK + str(generated.number()) + PARENT_MARK + str(generated.number())
    assert check.git_revision_allowed(check.GIT_HEAD + suffix) is True


def test_control_a_hash_of_the_shortest_exact_length_is_a_revision() -> None:
    assert check.git_revision_allowed(a_hash()) is True


def test_control_a_two_dot_range_against_origin_is_a_revision() -> None:
    assert check.git_revision_allowed(origin_ref() + check.DOT_DOT + check.GIT_HEAD) is True


def test_control_a_three_dot_range_to_the_job_branch_is_a_revision() -> None:
    assert (
        check.git_revision_allowed(origin_ref() + check.DOT_DOT + check.DOT + check.GIT_TRIAGE_BRANCH + new_name())
        is True
    )


def test_control_a_negated_origin_ref_is_a_revision() -> None:
    assert check.git_revision_allowed(PARENT_MARK + origin_ref()) is True


def test_control_an_origin_ref_by_full_name_is_a_revision() -> None:
    assert check.git_revision_allowed(check.GIT_REMOTE_ORIGIN + new_name()) is True


def test_control_a_blob_path_is_a_revision() -> None:
    assert (
        check.git_revision_allowed(check.GIT_HEAD + words.DRIVE_MARK + posixpath.join(new_name(), new_name())) is True
    )


def test_must_refuse_an_empty_blob_path() -> None:
    assert check.git_revision_allowed(check.GIT_HEAD + words.DRIVE_MARK) is False


def test_must_refuse_a_blob_path_climbing_out() -> None:
    assert (
        check.git_revision_allowed(check.GIT_HEAD + words.DRIVE_MARK + posixpath.join(check.DOT_DOT, new_name()))
        is False
    )


def local_branch() -> str:
    return posixpath.join(new_name(), new_name())


def test_must_refuse_a_local_branch_as_a_revision() -> None:
    assert check.git_revision_allowed(local_branch()) is False


def test_must_refuse_a_three_part_range() -> None:
    assert check.git_revision_allowed(check.DOT_DOT.join((check.GIT_HEAD, check.GIT_HEAD, check.GIT_HEAD))) is False


def test_must_refuse_a_hash_too_short_to_be_exact() -> None:
    assert check.git_revision_allowed(generated.hex_token(generated.positive_below(check.GIT_SHORTEST_HASH))) is False


def test_must_refuse_a_local_ref_by_full_name() -> None:
    assert check.git_revision_allowed(posixpath.join(new_name(), new_name(), new_name())) is False


def pickaxe(git_pickaxe_letter: str = picks.first(check.GIT_PICKAXE_LETTERS)) -> str:
    return PARAMETER_MARK + git_pickaxe_letter + new_name()


def listed_git_flag(git_flag_option: str = picks.first(check.GIT_FLAG_OPTIONS)) -> str:
    return LONG_MARK + git_flag_option


def revision_subcommand_but_log(
    member: str = picks.first(sorted(check.GIT_REVISION_SUBCOMMANDS - {check.GIT_LOG})),
) -> str:
    return member


def test_must_refuse_git_arguments_with_no_subcommand() -> None:
    assert check.git_arguments_allowed([]) is False


def test_must_refuse_a_git_subcommand_off_the_list() -> None:
    assert check.git_arguments_allowed([new_name()]) is False


def test_control_git_status_with_a_pathspec_passes() -> None:
    assert check.git_arguments_allowed([git_args.STATUS, git_args.PORCELAIN, new_name()]) is True


def test_control_a_log_pickaxe_before_the_paths_mark_passes() -> None:
    arguments = [check.GIT_LOG, listed_git_flag(), pickaxe(), check.GIT_PATHS_MARK, new_name()]
    assert check.git_arguments_allowed(arguments) is True


@pytest.mark.parametrize("git_pickaxe_letter", check.GIT_PICKAXE_LETTERS)
@pytest.mark.parametrize("member", sorted(check.GIT_REVISION_SUBCOMMANDS - {check.GIT_LOG}))
def test_must_refuse_a_pickaxe_on_another_subcommand(git_pickaxe_letter: str, member: str) -> None:
    assert (
        check.git_arguments_allowed(
            [revision_subcommand_but_log(member=member), pickaxe(git_pickaxe_letter=git_pickaxe_letter), check.GIT_HEAD]
        )
        is False
    )


def test_must_refuse_a_pickaxe_shaped_option_after_the_paths_mark() -> None:
    assert check.git_arguments_allowed([check.GIT_LOG, check.GIT_PATHS_MARK, pickaxe()]) is False


def test_must_refuse_an_unlisted_git_option() -> None:
    assert check.git_arguments_allowed([check.GIT_LOG, LONG_MARK + new_name()]) is False


def test_must_refuse_a_local_branch_as_a_git_revision_argument() -> None:
    assert check.git_arguments_allowed([check.GIT_LOG, local_branch()]) is False


def test_control_a_revision_then_a_path_passes() -> None:
    arguments = [
        revision_subcommand_but_log(),
        check.GIT_HEAD,
        check.GIT_PATHS_MARK,
        posixpath.join(new_name(), new_name()),
    ]
    assert check.git_arguments_allowed(arguments) is True


def test_control_ls_files_reads_a_revision_shaped_word_as_a_pathspec() -> None:
    assert check.git_arguments_allowed([check.LS_FILES, check.GIT_HEAD]) is True


def test_must_refuse_a_pathspec_climbing_out() -> None:
    assert (
        check.git_arguments_allowed([check.GIT_LOG, check.GIT_PATHS_MARK, posixpath.join(check.DOT_DOT, new_name())])
        is False
    )


def located(folder: str, *rest: str) -> str:
    return words.line(git_args.GIT, check.LOCATED, words.quoted(folder), *rest)


@pytest.mark.parametrize("git_flag_option", check.GIT_FLAG_OPTIONS)
def test_control_git_in_an_editable_worktree_is_allowed(tree: Tree, config: check.Config, git_flag_option: str) -> None:
    count = PARAMETER_MARK + str(generated.number())
    assert check.git_target_allowed(
        located(tree.editable, check.GIT_LOG, listed_git_flag(git_flag_option=git_flag_option), count), config
    )


def test_control_git_in_a_listed_worktree_that_is_not_editable_is_allowed(tree: Tree, config: check.Config) -> None:
    assert check.git_target_allowed(words.line(git_args.GIT, check.LOCATED, tree.other_repo, git_args.STATUS), config)


def test_must_refuse_git_holding_an_unsafe_character(tree: Tree, config: check.Config) -> None:
    command = located(tree.editable, check.GIT_LOG + OPERATOR_MARK, new_name())
    assert not check.git_target_allowed(command, config)


def test_must_refuse_git_with_no_subcommand(tree: Tree, config: check.Config) -> None:
    assert not check.git_target_allowed(located(tree.editable), config)


def test_must_refuse_git_whose_location_option_is_not_first(tree: Tree, config: check.Config) -> None:
    command = words.line(git_args.GIT, check.GIT_LOG, check.LOCATED, words.quoted(tree.editable), check.GIT_HEAD)
    assert not check.git_target_allowed(command, config)


def test_must_refuse_git_with_an_unclosed_quote(tree: Tree, config: check.Config) -> None:
    command = words.line(git_args.GIT, check.LOCATED, words.QUOTE + tree.editable, check.GIT_LOG)
    assert not check.git_target_allowed(command, config)


def test_must_refuse_git_with_an_unlisted_option(tree: Tree, config: check.Config) -> None:
    assert not check.git_target_allowed(located(tree.editable, check.GIT_LOG, LONG_MARK + new_name()), config)


def test_must_refuse_git_in_a_relative_target(tree: Tree, config: check.Config) -> None:
    assert not check.git_target_allowed(located(os.path.basename(tree.editable), git_args.STATUS), config)


def test_must_refuse_git_in_a_win32_trimmed_target(tree: Tree, config: check.Config) -> None:
    assert not check.git_target_allowed(located(tree.editable + check.DOT, git_args.STATUS), config)


def test_must_refuse_git_in_a_target_outside(tree: Tree, config: check.Config) -> None:
    assert not check.git_target_allowed(located(tree.outside, git_args.STATUS), config)


def test_must_refuse_git_in_the_worktrees_root(tree: Tree, config: check.Config) -> None:
    assert not check.git_target_allowed(located(tree.worktrees, git_args.STATUS), config)


def test_must_refuse_git_in_an_unlisted_worktree(tree: Tree, config: check.Config) -> None:
    assert not check.git_target_allowed(located(os.path.join(tree.worktrees, new_name()), git_args.STATUS), config)


def test_the_tail_allows_read_only_git_in_a_listed_worktree(tree: Tree, config: check.Config) -> None:
    assert check.triage_tail(located(tree.editable, git_args.STATUS), config) == (
        check.ALLOW,
        check.triaged(check.READ_ONLY_GIT_REASON),
    )


def test_must_deny_read_only_git_elsewhere_naming_the_git_rule(tree: Tree, config: check.Config) -> None:
    assert check.triage_tail(located(tree.outside, git_args.STATUS), config) == (
        check.DENY,
        check.triaged(check.GIT_TARGET_REASON),
    )


def test_must_deny_read_only_git_with_a_dangerous_flag_as_off_the_list(tree: Tree, config: check.Config) -> None:
    command = located(tree.editable, check.GIT_LOG, check.OUTPUT + VALUE_MARK + new_name())
    assert check.triage_tail(command, config) == (check.DENY, check.triaged(check.SHELL_DENY_REASON))


def gcx_read() -> str:
    return words.line(*gcx_query())


def gh_read(*rest: str) -> str:
    return words.line(check.GH, check.GH_RUN, check.LIST, listed_gh_flag(), *rest)


def az_read(*rest: str) -> str:
    return words.line(*az_list(*rest))


def variable() -> str:
    return VARIABLE_MARK + new_name()


def quoted_pipe() -> str:
    return single_quoted(words.line(new_name(), PIPE_MARK, new_name()))


def denied() -> check.Decision:
    return check.DENY, check.triaged(check.SHELL_DENY_REASON)


def test_the_tail_allows_a_gcx_read_naming_its_rule(config: check.Config) -> None:
    assert check.triage_tail(gcx_read(), config) == (check.ALLOW, check.triaged(check.GCX_REASON))


def test_the_tail_allows_a_gh_read_naming_its_rule(config: check.Config) -> None:
    assert check.triage_tail(gh_read(new_name()), config) == (check.ALLOW, check.triaged(check.GH_REASON))


def test_the_tail_allows_an_az_read_naming_its_rule(config: check.Config) -> None:
    command = az_read(LONG_MARK + new_name(), new_name())
    assert check.triage_tail(command, config) == (check.ALLOW, check.triaged(check.AZ_REASON))


def test_the_tail_allows_get_date_naming_its_rule(config: check.Config) -> None:
    command = words.line(check.GET_DATE, check.AS_UTC)
    assert check.triage_tail(command, config) == (check.ALLOW, check.triaged(check.GET_DATE_REASON))


def test_the_tail_allows_a_read_cmdlet_under_a_read_root(tree: Tree, config: check.Config) -> None:
    command = words.line(check.CONTENT, words.quoted(os.path.join(tree.reads, new_name())))
    assert check.triage_tail(command, config) == (check.ALLOW, check.triaged(check.READ_CMDLET_REASON))


def test_the_tail_allows_a_listed_wrapper(tree: Tree, config: check.Config) -> None:
    assert check.triage_tail(called(words.quoted(tree.script)), config) == (
        check.ALLOW,
        check.triaged(check.SCRIPT_REASON),
    )


def test_must_deny_anything_else_at_the_tail(config: check.Config) -> None:
    assert check.triage_tail(words.line(new_name(), new_name()), config) == denied()


def test_must_give_no_cli_reason_for_a_gcx_read_with_a_variable() -> None:
    assert check.cli_read_reason(words.line(gcx_read(), variable())) is None


def test_must_give_no_cli_reason_for_a_gh_read_with_a_variable() -> None:
    assert check.cli_read_reason(gh_read(variable())) is None


def test_must_give_no_cli_reason_for_an_az_read_with_a_variable() -> None:
    assert check.cli_read_reason(az_read(LONG_MARK + new_name(), variable())) is None


def test_control_a_quoted_gcx_query_is_its_familys_read() -> None:
    command = words.line(gcx_read(), quoted_pipe())
    assert check.query_family_allowed(command) == (check.ALLOW, check.triaged(check.GCX_REASON))


@pytest.mark.parametrize("gcx_target_option", check.GCX_TARGET_OPTIONS)
def test_must_refuse_a_gcx_target_option_in_quotes(gcx_target_option: str) -> None:
    target = LONG_MARK + gcx_target_option + VALUE_MARK + new_name()
    assert check.query_family_allowed(words.line(gcx_read(), single_quoted(target))) == denied()


def test_must_refuse_a_quoted_gcx_query_with_an_unlisted_flag() -> None:
    command = words.line(gcx_read(), LONG_MARK + new_name(), quoted_pipe())
    assert check.query_family_allowed(command) == denied()


@pytest.mark.parametrize("gh_api_flag", sorted(check.GH_API_FLAGS))
def test_control_a_gh_api_pipe_in_quotes_is_its_familys_read(gh_api_flag: str) -> None:
    flag = gh_api_flag
    command = words.line(check.GH, check.GH_API, new_name(), flag, quoted_pipe())
    assert check.query_family_allowed(command) == (check.ALLOW, check.triaged(check.GH_REASON))


def test_must_refuse_gh_api_to_a_quoted_absolute_url() -> None:
    url = check.HTTP_SCHEME + SCHEME_MARK + generated.host()
    assert check.query_family_allowed(words.line(check.GH, check.GH_API, single_quoted(url))) == denied()


@pytest.mark.parametrize("gh_short_write_letter", check.GH_SHORT_WRITE_LETTERS)
def test_must_refuse_a_gh_write_option_in_quotes(gh_short_write_letter: str) -> None:
    write = PARAMETER_MARK + gh_short_write_letter + new_name()
    command = words.line(check.GH, check.GH_API, new_name(), single_quoted(write))
    assert check.query_family_allowed(command) == denied()


def test_control_a_quoted_az_query_naming_no_secret_is_its_familys_read() -> None:
    command = az_read(check.QUERY, single_quoted(JMES_ALL + generated.hex_token()))
    assert check.query_family_allowed(command) == (check.ALLOW, check.triaged(check.AZ_REASON))


def test_must_refuse_a_quoted_az_query_naming_a_secret() -> None:
    assert check.query_family_allowed(az_read(check.QUERY, single_quoted(secret_query()))) == denied()


@pytest.mark.parametrize("az_secret_option", check.AZ_SECRET_OPTIONS)
def test_must_refuse_an_az_secret_option_in_quotes(az_secret_option: str) -> None:
    assert check.query_family_allowed(az_read(single_quoted(az_secret_option))) == denied()


def test_control_a_query_with_an_expression_is_left_to_the_shell_check() -> None:
    assert check.query_family_allowed(words.line(gcx_read(), subexpression(new_name()))) is None


def test_control_a_command_of_no_query_family_is_left_to_the_shell_check() -> None:
    assert check.query_family_allowed(check.GET_DATE) is None


def test_control_git_is_left_to_the_shell_check() -> None:
    assert check.query_family_allowed(words.line(git_args.GIT, git_args.STATUS)) is None


def test_must_deny_a_read_cli_the_hook_config_does_not_list(config: check.Config) -> None:
    unlisted = {**config, check.ALLOWED_CLIS: set()}
    command = words.line(check.GCX.upper(), check.GCX_VERSION)
    assert check.evaluate_shell(command, unlisted) == (
        check.DENY,
        check.triaged(check.UNLISTED_CLI_REASON, cli=check.GCX),
    )


def test_control_a_read_of_a_listed_cli_reaches_its_read_rules(config: check.Config) -> None:
    listed = {**config, check.ALLOWED_CLIS: {check.GCX}}
    command = words.line(check.GCX, check.GCX_VERSION)
    assert check.evaluate_shell(command, listed) == (check.ALLOW, check.triaged(check.GCX_REASON))


def test_control_a_program_that_is_no_read_cli_is_never_judged_unlisted(config: check.Config) -> None:
    command = words.line(new_name(), check.GCX_VERSION)
    assert check.unlisted_cli(command, {**config, check.ALLOWED_CLIS: set()}) is None


def test_mask_quoted_replaces_each_quoted_argument_with_one_word() -> None:
    read = gcx_read()
    doubled = single_quoted(new_name() + SINGLE_QUOTE + SINGLE_QUOTE + new_name())
    command = words.line(read, quoted_pipe(), words.quoted(words.line(new_name(), PIPE_MARK)), doubled)
    assert check.mask_quoted(command) == words.line(read, check.QUOTED_MASK, check.QUOTED_MASK, check.QUOTED_MASK)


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


def judged_by(config: check.Config, judge: ShellJudge) -> check.Config:
    return {**config, check.TRIAGE: dataclasses.replace(config[check.TRIAGE], judge_shell=judge)}


def allowing() -> ShellJudge:
    return ShellJudge(shell_command_rules.ALLOW, new_name())


def denying() -> ShellJudge:
    return ShellJudge(shell_command_rules.DENY, new_name())


def test_must_deny_no_command_before_the_shell_check(config: check.Config) -> None:
    judge = allowing()
    assert check.evaluate_shell(None, judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_must_deny_a_command_over_the_length_limit_before_the_shell_check(config: check.Config) -> None:
    judge = allowing()
    command = words.line(gcx_read(), single_quoted(generated.lowercase_token(check.MAX_COMMAND_LENGTH)))
    assert check.evaluate_shell(command, judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_must_deny_a_character_outside_printable_ascii_before_the_shell_check(config: check.Config) -> None:
    judge = allowing()
    assert check.evaluate_shell(gcx_read() + NOT_ASCII, judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_a_quoted_query_the_shell_check_passes_is_allowed_after_it_judges_the_masked_form(config: check.Config) -> None:
    command = words.line(gcx_read(), quoted_pipe())
    judge = allowing()
    assert check.evaluate_shell(command, judged_by(config, judge)) == (check.ALLOW, check.triaged(check.GCX_REASON))
    assert judge.judged == [check.mask_quoted(command)]


def test_must_deny_a_quoted_query_the_shell_check_denies_with_its_reason(config: check.Config) -> None:
    judge = denying()
    command = words.line(gcx_read(), single_quoted(new_name()))
    assert check.evaluate_shell(command, judged_by(config, judge)) == (check.DENY, judge.reason)


@pytest.mark.parametrize("gcx_target_option", check.GCX_TARGET_OPTIONS)
def test_must_deny_a_quoted_query_its_own_family_refuses_without_asking_the_shell_check(
    config: check.Config, gcx_target_option: str
) -> None:
    judge = allowing()
    target = LONG_MARK + gcx_target_option + VALUE_MARK + new_name()
    assert check.evaluate_shell(words.line(gcx_read(), single_quoted(target)), judged_by(config, judge)) == denied()
    assert judge.judged == []


def test_a_listed_wrapper_is_allowed_without_asking_the_shell_check(tree: Tree, config: check.Config) -> None:
    judge = denying()
    listed = single_quoted(words.line(new_name(), OPERATOR_MARK, new_name()))
    command = called(words.quoted(tree.script), parameter(new_name()), listed)
    assert check.evaluate_shell(command, judged_by(config, judge)) == (check.ALLOW, check.triaged(check.SCRIPT_REASON))
    assert judge.judged == []


def test_must_deny_what_the_shell_check_denies_with_its_reason(config: check.Config) -> None:
    judge = denying()
    assert check.evaluate_shell(check.GET_DATE, judged_by(config, judge)) == (check.DENY, judge.reason)


def test_the_shell_check_is_handed_the_triage_shell(config: check.Config) -> None:
    judge = allowing()
    check.evaluate_shell(check.GET_DATE, judged_by(config, judge))
    assert judge.shells == [config[check.TRIAGE].shell]


def test_control_the_live_triage_judges_with_the_shell_check() -> None:
    assert check.process_triage(fakes.fake_adapters()).judge_shell is shell_command_rules.evaluate


def test_must_deny_a_redirect_the_shell_check_passes(config: check.Config) -> None:
    command = words.line(check.GET_DATE, REDIRECT_MARK, new_name())
    assert check.evaluate_shell(command, judged_by(config, allowing())) == denied()


def test_must_deny_a_pip_install_the_shell_check_passes(config: check.Config) -> None:
    command = words.line(shell_command_rules.PIP, shell_command_rules.INSTALL, new_name())
    assert check.evaluate_shell(command, judged_by(config, allowing())) == denied()


def test_control_a_command_the_shell_check_passes_goes_to_the_triage_tail(config: check.Config) -> None:
    command = words.line(check.GET_DATE, check.AS_UTC)
    decision = check.evaluate_shell(command, judged_by(config, allowing()))
    assert decision == (check.ALLOW, check.triaged(check.GET_DATE_REASON))


def source_file(*folders: str) -> str:
    return os.path.join(*folders, new_name(), generated.file_name(generated.extension()))


def result_file() -> str:
    return generated.file_name(check.TOOL_RESULT_SUFFIX)


def edit_denied() -> check.Decision:
    return check.DENY, check.triaged(check.EDIT_DENY_REASON)


def test_control_an_edit_inside_an_editable_worktree_is_allowed(tree: Tree, config: check.Config) -> None:
    assert check.evaluate_edit(source_file(tree.editable), config) == (check.ALLOW, check.triaged(check.EDIT_REASON))


@pytest.mark.parametrize("protected_segment", sorted(check.PROTECTED_SEGMENTS))
def test_must_deny_an_edit_inside_a_folder_a_later_session_loads(
    tree: Tree, config: check.Config, protected_segment: str
) -> None:
    folder = protected_segment
    assert check.evaluate_edit(os.path.join(tree.editable, folder, new_name()), config) == edit_denied()


@pytest.mark.parametrize("protected_name", sorted(check.PROTECTED_NAMES))
def test_must_deny_an_edit_of_a_file_a_later_session_loads_in_another_case(
    tree: Tree, config: check.Config, protected_name: str
) -> None:
    name = protected_name.upper()
    assert check.evaluate_edit(os.path.join(tree.editable, new_name(), name), config) == edit_denied()


def test_must_deny_an_edit_by_a_unc_path(config: check.Config) -> None:
    assert check.evaluate_edit(os.path.join(unc_path(), new_name()), config) == edit_denied()


def test_must_deny_an_edit_by_a_relative_path(config: check.Config) -> None:
    assert check.evaluate_edit(os.path.join(new_name(), new_name()), config) == edit_denied()


def test_must_deny_an_edit_of_a_win32_trimmed_name(tree: Tree, config: check.Config) -> None:
    assert check.evaluate_edit(os.path.join(tree.editable, new_name() + check.DOT), config) == edit_denied()


def test_must_deny_an_edit_through_a_parent_component(tree: Tree, config: check.Config) -> None:
    path = os.path.join(tree.editable, new_name(), check.DOT_DOT, new_name())
    assert check.evaluate_edit(path, config) == edit_denied()


def test_must_deny_an_edit_naming_no_path(config: check.Config) -> None:
    assert check.evaluate_edit(None, config) == edit_denied()


def test_must_deny_an_edit_at_the_worktrees_root(tree: Tree, config: check.Config) -> None:
    assert check.evaluate_edit(os.path.join(tree.worktrees, new_name()), config) == edit_denied()


def test_must_deny_an_edit_in_a_worktree_the_config_does_not_list_as_editable(tree: Tree, config: check.Config) -> None:
    assert check.evaluate_edit(os.path.join(tree.worktrees, new_name(), new_name()), config) == edit_denied()


def test_must_deny_an_edit_in_a_worktree_not_prepared_for_this_job(tree: Tree, config: check.Config) -> None:
    assert check.evaluate_edit(source_file(tree.other_repo), config) == edit_denied()


def test_must_deny_an_edit_outside_the_worktrees(tree: Tree, config: check.Config) -> None:
    assert check.evaluate_edit(os.path.join(tree.outside, new_name()), config) == edit_denied()


def test_repo_relative_parts_split_a_path_below_a_root(tree: Tree) -> None:
    name, leaf = new_name(), new_name()
    path = os.path.join(tree.worktrees, name, leaf)
    assert check.repo_relative_parts(path, [tree.outside, tree.worktrees]) == [name, leaf]


def test_control_repo_relative_parts_of_the_root_itself_are_none(tree: Tree) -> None:
    assert check.repo_relative_parts(tree.worktrees, [tree.worktrees]) is None


def test_control_repo_relative_parts_of_a_path_under_no_root_are_none(tree: Tree) -> None:
    assert check.repo_relative_parts(os.path.join(tree.outside, new_name()), [tree.worktrees]) is None


def test_must_refuse_a_read_path_that_is_no_string(config: check.Config) -> None:
    assert not check.read_path_allowed(None, config)


def test_must_refuse_a_blank_read_path(config: check.Config) -> None:
    assert not check.read_path_allowed(generated.blank(), config)


def test_must_refuse_a_win32_trimmed_read_path(config: check.Config) -> None:
    assert not check.read_path_allowed(new_name() + check.DOT, config)


def test_must_refuse_a_backslash_unc_read_path(config: check.Config) -> None:
    assert not check.read_path_allowed(unc_path(), config)


def test_must_refuse_a_forward_slash_unc_read_path(config: check.Config) -> None:
    assert not check.read_path_allowed(unc_path().replace(os.sep, posixpath.sep), config)


def test_control_a_relative_read_path_lands_under_the_working_directory(tree: Tree, config: check.Config) -> None:
    assert check.read_path_allowed(source_file(os.path.basename(tree.editable)), config)


def test_must_refuse_a_read_path_under_a_denied_root(tree: Tree, config: check.Config) -> None:
    assert not check.read_path_allowed(os.path.join(tree.denied, new_name()), config)


def test_control_a_spilled_tool_result_file_is_readable(tree: Tree, config: check.Config) -> None:
    assert check.tool_result_path_allowed(os.path.join(tree.spill_dir, result_file()), config, True)


def test_control_grep_may_name_the_tool_results_folder_itself(tree: Tree, config: check.Config) -> None:
    assert check.tool_result_path_allowed(tree.spill_dir, config, False)


def test_must_refuse_read_naming_the_tool_results_folder_itself(tree: Tree, config: check.Config) -> None:
    assert not check.tool_result_path_allowed(tree.spill_dir, config, True)


def test_must_refuse_a_tool_result_file_of_another_kind(tree: Tree, config: check.Config) -> None:
    assert not check.tool_result_path_allowed(os.path.join(tree.spill_dir, new_name()), config, True)


def test_must_refuse_a_tool_result_path_through_a_parent_component(tree: Tree, config: check.Config) -> None:
    path = os.path.join(tree.spill_dir, check.DOT_DOT, result_file())
    assert not check.tool_result_path_allowed(path, config, True)


def test_must_refuse_a_win32_trimmed_tool_result_name(tree: Tree, config: check.Config) -> None:
    assert not check.tool_result_path_allowed(os.path.join(tree.spill_dir, result_file() + check.DOT), config, True)


def test_must_refuse_a_tool_result_under_a_denied_root(tree: Tree, config: check.Config) -> None:
    assert not check.tool_result_path_allowed(os.path.join(tree.denied_spill_dir, result_file()), config, True)


def test_must_refuse_a_result_file_in_a_session_folder_not_named_tool_results(tree: Tree, config: check.Config) -> None:
    session = os.path.dirname(tree.spill_dir)
    assert not check.tool_result_path_allowed(os.path.join(session, new_name(), result_file()), config, True)


def test_must_refuse_a_tool_result_path_that_is_no_string(config: check.Config) -> None:
    assert not check.tool_result_path_allowed(None, config, True)


def test_must_refuse_a_relative_tool_result_path(config: check.Config) -> None:
    assert not check.tool_result_path_allowed(result_file(), config, True)


def test_must_refuse_a_unc_tool_result_path(config: check.Config) -> None:
    assert not check.tool_result_path_allowed(os.path.join(unc_path(), result_file()), config, True)


def test_must_refuse_every_tool_result_path_when_no_tool_results_root_is_configured(
    tree: Tree, files: LinkedFiles, triage: check.Triage
) -> None:
    path = write_config(files, tree.config_path, {check.WORKTREES_ROOT: tree.worktrees})
    loaded = check.load_config(path, triage)
    assert not check.tool_result_path_allowed(os.path.join(tree.spill_dir, result_file()), loaded, True)


def read_input(path: str) -> dict[str, Any]:
    return {claude_code_protocol.FILE_PATH: path}


def search_input(pattern: object) -> dict[str, Any]:
    return {claude_code_protocol.PATTERN: pattern}


def test_read_allows_a_spilled_tool_result(tree: Tree, config: check.Config) -> None:
    decision = check.evaluate_read(
        claude_code_protocol.READ, read_input(os.path.join(tree.spill_dir, result_file())), config
    )
    assert decision == (check.ALLOW, check.triaged(check.READ_TOOL_REASON))


def test_must_deny_glob_in_the_tool_results_folder(tree: Tree, config: check.Config) -> None:
    tool_input = {
        **search_input(GLOB_MARK + check.TOOL_RESULT_SUFFIX),
        claude_code_protocol.SEARCH_PATH: tree.spill_dir,
    }
    decision = check.evaluate_read(claude_code_protocol.GLOB, tool_input, config)
    assert decision == (check.DENY, check.triaged(check.READ_TOOL_DENY_REASON))


def test_control_grep_in_the_tool_results_folder_is_allowed(tree: Tree, config: check.Config) -> None:
    tool_input = {**search_input(new_name()), claude_code_protocol.SEARCH_PATH: tree.spill_dir}
    assert picks.first(check.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == check.ALLOW


def test_must_deny_a_grep_glob_that_is_no_string(config: check.Config) -> None:
    tool_input = {**search_input(new_name()), check.GLOB_FIELD: generated.number()}
    assert picks.first(check.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == check.DENY


def test_must_deny_a_grep_glob_stepping_to_a_parent(config: check.Config) -> None:
    glob = posixpath.join(check.DOT_DOT, GLOB_MARK + generated.extension())
    tool_input = {**search_input(new_name()), check.GLOB_FIELD: glob}
    assert picks.first(check.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == check.DENY


def test_control_a_grep_glob_inside_the_tree_is_allowed(config: check.Config) -> None:
    tool_input = {**search_input(new_name()), check.GLOB_FIELD: GLOB_MARK + generated.extension()}
    assert picks.first(check.evaluate_read(claude_code_protocol.GREP, tool_input, config)) == check.ALLOW


def test_must_deny_a_glob_pattern_that_is_no_string(config: check.Config) -> None:
    assert (
        picks.first(check.evaluate_read(claude_code_protocol.GLOB, search_input(generated.number()), config))
        == check.DENY
    )


def test_must_deny_a_glob_pattern_climbing_out(config: check.Config) -> None:
    tool_input = search_input(os.path.join(check.DOT_DOT, GLOB_MARK))
    assert picks.first(check.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == check.DENY


def test_must_deny_a_glob_whose_literal_prefix_lands_outside(tree: Tree, config: check.Config) -> None:
    tool_input = search_input(os.path.join(tree.outside, GLOB_MARK))
    assert picks.first(check.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == check.DENY


def test_control_a_glob_with_no_literal_prefix_searches_the_working_directory(config: check.Config) -> None:
    tool_input = search_input(posixpath.join(GLOB_MARK + GLOB_MARK, GLOB_MARK + generated.extension()))
    assert picks.first(check.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == check.ALLOW


def test_control_a_glob_prefix_joins_the_path_it_names(tree: Tree, config: check.Config) -> None:
    pattern = posixpath.join(new_name(), GLOB_MARK + generated.extension())
    tool_input = {**search_input(pattern), claude_code_protocol.SEARCH_PATH: tree.editable}
    assert picks.first(check.evaluate_read(claude_code_protocol.GLOB, tool_input, config)) == check.ALLOW


def payload(tool_name: object, tool_input: object) -> dict[str, Any]:
    return {claude_code_protocol.TOOL_NAME: tool_name, claude_code_protocol.TOOL_INPUT: tool_input}


def shell_denied() -> check.Decision:
    return check.DENY, check.triaged(check.SHELL_DENY_REASON)


def test_must_deny_a_shell_call_with_no_input(config: check.Config) -> None:
    assert check.evaluate(payload(claude_code_protocol.POWERSHELL, None), config) == shell_denied()


def test_must_deny_a_shell_call_whose_input_is_no_object(config: check.Config) -> None:
    assert check.evaluate(payload(claude_code_protocol.POWERSHELL, check.GET_DATE), config) == shell_denied()


def test_must_deny_a_shell_call_whose_command_is_no_string(config: check.Config) -> None:
    tool_input = {check.COMMAND: generated.number()}
    assert check.evaluate(payload(claude_code_protocol.POWERSHELL, tool_input), config) == shell_denied()


def test_an_edit_goes_to_the_edit_rule(tree: Tree, config: check.Config) -> None:
    decision = check.evaluate(payload(claude_code_protocol.EDIT, read_input(source_file(tree.editable))), config)
    assert decision == (check.ALLOW, check.triaged(check.EDIT_REASON))


def test_a_write_goes_to_the_edit_rule(tree: Tree, config: check.Config) -> None:
    decision = check.evaluate(payload(claude_code_protocol.WRITE, read_input(source_file(tree.editable))), config)
    assert decision == (check.ALLOW, check.triaged(check.EDIT_REASON))


def test_a_read_tool_goes_to_the_read_rule(tree: Tree, config: check.Config) -> None:
    tool_input = read_input(os.path.join(tree.reads, new_name()))
    decision = check.evaluate(payload(claude_code_protocol.READ, tool_input), config)
    assert decision == (check.ALLOW, check.triaged(check.READ_TOOL_REASON))


def test_web_search_is_allowed(config: check.Config) -> None:
    decision = check.evaluate(payload(claude_code_protocol.WEB_SEARCH, {}), config)
    assert decision == (check.ALLOW, check.triaged(check.WEB_REASON))


def public_answer(host: str, port: None) -> list[tuple[int, int, int, str, tuple[str, int]]]:
    return [
        (socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, host, (generated.public_address(), generated.number()))
    ]


def resolving_publicly(config: check.Config) -> check.Config:
    return {**config, check.TRIAGE: dataclasses.replace(config[check.TRIAGE], resolve=public_answer)}


def https_url(host: str) -> str:
    return check.HTTPS_SCHEME + SCHEME_MARK + host + posixpath.sep + new_name()


def fetch(url: str) -> dict[str, Any]:
    return payload(claude_code_protocol.WEB_FETCH, {check.URL_FIELD: url})


def test_web_fetch_of_a_listed_host_resolving_publicly_is_allowed(tree: Tree, config: check.Config) -> None:
    decision = check.evaluate(fetch(https_url(tree.host)), resolving_publicly(config))
    assert decision == (check.ALLOW, check.triaged(check.WEB_REASON))


def test_must_deny_web_fetch_of_a_listed_host_the_triage_lookup_cannot_resolve(
    tree: Tree, config: check.Config
) -> None:
    decision = check.evaluate(fetch(https_url(tree.host)), config)
    assert decision == (check.DENY, check.triaged(check.WEB_FETCH_DENY_REASON))


def test_must_deny_web_fetch_of_an_unlisted_host(config: check.Config) -> None:
    decision = check.evaluate(fetch(https_url(generated.host())), resolving_publicly(config))
    assert decision == (check.DENY, check.triaged(check.WEB_FETCH_DENY_REASON))


def skill_call(skill: object) -> dict[str, Any]:
    return payload(claude_code_protocol.SKILL, {claude_code_protocol.SKILL_FIELD: skill})


def test_must_deny_a_skill_name_that_is_no_string(config: check.Config) -> None:
    assert check.evaluate(skill_call(generated.number()), config) == (
        check.DENY,
        check.triaged(check.SKILL_DENY_REASON),
    )


def test_must_deny_an_unlisted_skill(config: check.Config) -> None:
    assert check.evaluate(skill_call(new_name()), config) == (check.DENY, check.triaged(check.SKILL_DENY_REASON))


def test_must_deny_an_unlisted_tool(config: check.Config) -> None:
    decision = check.evaluate(payload(claude_code_protocol.AGENT, {}), config)
    assert decision == (check.DENY, check.triaged(check.UNLISTED_TOOL_REASON))


def test_must_deny_a_call_with_no_tool_name(config: check.Config) -> None:
    assert check.evaluate(payload(None, {}), config) == (check.DENY, check.triaged(check.UNLISTED_TOOL_REASON))


def test_control_a_listed_skill_is_allowed(tree: Tree, config: check.Config) -> None:
    assert check.evaluate(skill_call(tree.skill), config) == (check.ALLOW, check.triaged(check.SKILL_REASON))


def test_control_tool_search_is_allowed(config: check.Config) -> None:
    decision = check.evaluate(payload(claude_code_protocol.TOOL_SEARCH, {}), config)
    assert decision == (check.ALLOW, check.triaged(check.SESSION_TOOL_REASON))


def test_control_a_global_unicast_address_is_public() -> None:
    assert check.public_address(generated.public_address()) is True


def test_must_find_a_private_address_not_public() -> None:
    assert check.public_address(generated.private_address()) is False


def test_must_find_a_multicast_address_not_public() -> None:
    assert check.public_address(generated.multicast_address()) is False


def test_must_find_a_scoped_link_local_address_not_public() -> None:
    assert check.public_address(generated.link_local_address()) is False


def test_must_find_no_address_at_all_not_public() -> None:
    assert check.public_address(new_name()) is False


def raises_unicode_error(host: str, port: None) -> list[Any]:
    raise UnicodeError(host)


def test_must_block_web_fetch_of_a_url_holding_a_character_outside_printable_ascii() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(https_url(NOT_ASCII + host), [host], public_answer)


def test_must_block_web_fetch_of_a_url_urlsplit_cannot_read() -> None:
    url = check.HTTP_SCHEME + SCHEME_MARK + BRACKET_OPEN + new_name() + posixpath.sep
    assert not check.web_fetch_allowed(url, [generated.host()], public_answer)


def test_must_block_web_fetch_of_a_name_whose_lookup_fails_to_encode() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(https_url(host), [host], raises_unicode_error)


def test_control_web_fetch_of_the_same_name_resolving_publicly_passes() -> None:
    host = generated.host()
    assert check.web_fetch_allowed(https_url(host), [host], public_answer)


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
    assert not check.web_fetch_allowed(None, [generated.host()], public_answer)


def test_must_block_web_fetch_of_a_url_with_no_host() -> None:
    host = generated.host()
    url = check.HTTPS_SCHEME + SCHEME_MARK + posixpath.sep + new_name()
    assert not check.web_fetch_allowed(url, [host], public_answer)


def test_must_block_web_fetch_over_another_scheme() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(new_name() + SCHEME_MARK + host, [host], public_answer)


def test_must_block_web_fetch_of_a_url_carrying_credentials() -> None:
    host = generated.host()
    credentials = new_name() + LABEL_MARK + new_name() + CREDENTIALS_MARK
    assert not check.web_fetch_allowed(https_url(credentials + host), [host], public_answer)


def test_must_block_web_fetch_of_a_single_label_name() -> None:
    host = new_name()
    assert not check.web_fetch_allowed(https_url(host), [host], public_answer)


def test_must_block_web_fetch_of_the_loopback_name() -> None:
    assert not check.web_fetch_allowed(https_url(check.LOCALHOST), [check.LOCALHOST], public_answer)


@pytest.mark.parametrize("local_suffix", check.LOCAL_SUFFIXES)
def test_must_block_web_fetch_of_a_local_network_name(local_suffix: str) -> None:
    host = new_name() + local_suffix
    assert not check.web_fetch_allowed(https_url(host), [host], public_answer)


def test_must_block_web_fetch_of_a_listed_name_as_the_prefix_of_another_domain() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(https_url(host + check.DOT + generated.host()), [host], public_answer)


def test_must_block_web_fetch_of_a_host_ending_in_a_listed_names_letters() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(https_url(new_name() + host), [host], public_answer)


def test_must_block_web_fetch_of_an_ip_literal() -> None:
    address = generated.public_address()
    assert not check.web_fetch_allowed(https_url(address), [address], public_answer)


def test_must_block_web_fetch_of_a_name_resolving_to_a_private_address() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(https_url(host), [host], private_answer)


def test_must_block_web_fetch_of_a_name_with_a_private_address_among_its_answers() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(https_url(host), [host], mixed_answer)


def test_must_block_web_fetch_of_a_name_resolving_to_nothing() -> None:
    host = generated.host()
    assert not check.web_fetch_allowed(https_url(host), [host], no_answer)


def test_control_web_fetch_of_a_subdomain_of_a_listed_host_passes() -> None:
    host = generated.host()
    assert check.web_fetch_allowed(https_url(new_name() + check.DOT + host), [host], public_answer)


def test_control_web_fetch_over_plain_http_passes() -> None:
    host = generated.host()
    url = check.HTTP_SCHEME + SCHEME_MARK + host + posixpath.sep + new_name()
    assert check.web_fetch_allowed(url, [host], public_answer)


def test_control_web_fetch_of_a_name_with_a_trailing_dot_passes() -> None:
    host = generated.host()
    assert check.web_fetch_allowed(https_url(host + check.DOT), [host], public_answer)


def reason_words(count: int) -> str:
    return words.phrase(count)


def test_control_a_no_draft_reason_of_enough_words_says_why() -> None:
    report = words.line(
        new_name(), check.NO_DRAFT.capitalize() + plain_words.FULL_STOP, reason_words(check.NO_DRAFT_REASON_WORDS)
    )
    assert check.says_why_no_draft(report) is True


def test_control_a_no_draft_in_lower_case_with_a_colon_says_why() -> None:
    report = words.line(new_name(), check.NO_DRAFT + LABEL_MARK, reason_words(check.NO_DRAFT_REASON_WORDS))
    assert check.says_why_no_draft(report) is True


def test_must_find_a_reason_one_word_short_says_nothing() -> None:
    report = words.line(
        check.NO_DRAFT + plain_words.FULL_STOP, reason_words(generated.positive_below(check.NO_DRAFT_REASON_WORDS))
    )
    assert check.says_why_no_draft(report) is False


def test_must_find_nothing_after_no_draft_says_nothing() -> None:
    assert check.says_why_no_draft(words.line(new_name(), check.NO_DRAFT)) is False


def test_must_find_a_word_character_joined_to_no_draft_says_nothing() -> None:
    report = words.line(check.NO_DRAFT + WORD_JOIN + new_name(), reason_words(check.NO_DRAFT_REASON_WORDS))
    assert check.says_why_no_draft(report) is False


def test_must_find_a_report_never_saying_no_draft_says_nothing() -> None:
    assert check.says_why_no_draft(reason_words(check.NO_DRAFT_REASON_WORDS)) is False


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
    assert check.worktree_has_changes(worktree, runs) is True
    assert runs.calls == [(check.status_arguments(worktree), check.GIT_STATUS_TIMEOUT_SECONDS)]


def test_status_arguments_run_status_porcelain_in_the_worktree_safely() -> None:
    worktree = new_name()
    expected = [git_args.GIT, check.LOCATED, worktree, *check.GIT_SAFE, git_args.STATUS, git_args.PORCELAIN]
    assert check.status_arguments(worktree) == expected


def test_control_a_clean_worktree_has_no_changes() -> None:
    assert check.worktree_has_changes(new_name(), StatusRuns(exit_codes.SUCCEEDED, text_lines.LINE_END)) is False


def test_must_answer_none_when_git_exits_non_zero() -> None:
    assert check.worktree_has_changes(new_name(), StatusRuns(generated.number(), changed_status())) is None


def test_must_answer_none_when_git_never_ran_or_timed_out() -> None:
    assert check.worktree_has_changes(new_name(), StatusRuns(None, generated.blank())) is None


def series_entry(**fields: object) -> dict[str, object]:
    entry: dict[str, object] = {
        check.FINGERPRINT: new_name(),
        check.CAUSE: None,
        check.ISSUE_ID: None,
        check.DRAFT_ADDRESSES: False,
    }
    entry.update(fields)
    return entry


def series_entry_without(field: str) -> dict[str, object]:
    return {name: value for name, value in series_entry().items() if name != field}


def test_must_find_a_problem_with_a_series_that_is_no_list() -> None:
    assert check.report_series_problem(None) is not None


def test_must_find_a_problem_with_a_series_entry_that_is_no_object() -> None:
    assert check.report_series_problem([new_name()]) is not None


def test_must_find_a_problem_with_a_series_entry_with_no_fingerprint() -> None:
    assert check.report_series_problem([series_entry_without(check.FINGERPRINT)]) is not None


def test_must_find_a_problem_with_a_series_cause_that_is_no_string() -> None:
    assert check.report_series_problem([series_entry(**{check.CAUSE: generated.number()})]) is not None


def test_must_find_a_problem_with_a_series_entry_with_no_cause() -> None:
    assert check.report_series_problem([series_entry_without(check.CAUSE)]) is not None


def test_must_find_a_problem_with_draft_addresses_that_is_no_bool() -> None:
    assert check.report_series_problem([series_entry(**{check.DRAFT_ADDRESSES: new_name()})]) is not None


def test_control_a_well_formed_series_has_no_problem() -> None:
    entries = [series_entry(), series_entry(**{check.CAUSE: new_name(), check.DRAFT_ADDRESSES: True})]
    assert check.report_series_problem(entries) is None


def test_control_an_empty_series_has_no_problem() -> None:
    assert check.report_series_problem([]) is None


def fields_without(missing: str) -> dict[str, object]:
    return {name: None for name in check.REPORT_FIELDS if name != missing}


@pytest.mark.parametrize("field", check.REPORT_FIELDS, ids=check.REPORT_FIELDS)
def test_must_name_a_report_field_that_is_missing(field: str) -> None:
    problem = check.report_fields_problem(fields_without(field))
    assert problem is not None
    assert field in problem


def test_must_name_a_report_field_that_is_neither_a_string_nor_null() -> None:
    problem = check.report_fields_problem({check.DRAFT_REPO: None, check.CAUSE: [new_name()], check.ISSUE_ID: None})
    assert problem is not None
    assert check.CAUSE in problem


def test_control_report_fields_that_are_strings_or_null_have_no_problem() -> None:
    fields = {check.DRAFT_REPO: new_name(), check.CAUSE: None, check.ISSUE_ID: new_name()}
    assert check.report_fields_problem(fields) is None


def test_must_name_a_draft_repo_that_was_not_editable_and_the_ones_that_were() -> None:
    draft, editable = new_name(), new_name()
    asked: list[str] = []
    problem = check.draft_problem(draft, [editable], asked.append)
    assert problem is not None
    assert draft in problem
    assert editable in problem
    assert asked == []


def test_must_find_a_problem_with_a_draft_repo_when_no_repo_was_editable() -> None:
    assert check.draft_problem(new_name(), [], lambda repo: True) is not None


def test_a_draft_repo_matches_its_editable_name_in_any_case_and_asks_git_by_that_name() -> None:
    editable = new_name().upper()
    asked: list[str] = []

    def has_changes(repo: str) -> bool:
        asked.append(repo)
        return True

    assert check.draft_problem(editable.lower(), [editable], has_changes) is None
    assert asked == [editable]


def test_must_find_a_problem_with_a_draft_repo_git_says_is_clean() -> None:
    editable = new_name()
    assert check.draft_problem(editable, [editable], lambda repo: False) is not None


def test_control_a_draft_repo_git_cannot_answer_for_stands() -> None:
    editable = new_name()
    assert check.draft_problem(editable, [editable], lambda repo: None) is None


def report_output(**fields: object) -> dict[str, Any]:
    output: dict[str, Any] = {
        check.REPORT: words.line(check.NO_DRAFT + plain_words.FULL_STOP, reason_words(check.NO_DRAFT_REASON_WORDS)),
        check.DRAFT_REPO: None,
        check.CAUSE: None,
        check.ISSUE_ID: None,
        check.SERIES: [],
    }
    output.update(fields)
    return output


def any_repo_changed(repo: str) -> bool:
    return True


def no_repo_changed(repo: str) -> bool:
    return False


def test_must_find_a_problem_with_a_report_with_no_report() -> None:
    assert check.report_problem(report_output(**{check.REPORT: None}), [], any_repo_changed) is not None


def test_must_find_a_problem_with_a_blank_report() -> None:
    assert check.report_problem(report_output(**{check.REPORT: generated.blank()}), [], any_repo_changed) is not None


def test_must_find_a_problem_with_a_report_field_that_is_no_string() -> None:
    output = report_output(**{check.CAUSE: generated.number()})
    assert check.report_problem(output, [], any_repo_changed) is not None


def test_must_find_a_problem_with_a_report_with_no_series() -> None:
    assert check.report_problem(report_output(**{check.SERIES: None}), [], any_repo_changed) is not None


def test_must_name_every_editable_repo_when_no_draft_gives_no_reason() -> None:
    editable = [new_name(), new_name()]
    problem = check.report_problem(report_output(**{check.REPORT: new_name()}), editable, any_repo_changed)
    assert problem is not None
    assert check.REPO_JOIN.join(editable) in problem


def test_a_named_draft_repo_is_judged_by_the_draft_rule() -> None:
    editable = new_name()
    output = report_output(**{check.DRAFT_REPO: editable})
    assert check.report_problem(output, [editable], no_repo_changed) is not None


def test_control_a_blank_draft_repo_is_no_draft() -> None:
    output = report_output(**{check.DRAFT_REPO: generated.blank()})
    assert check.report_problem(output, [new_name()], no_repo_changed) is None


def assistant_line(*blocks: object) -> str:
    return json.dumps(assistant_record(*blocks))


def report_call(tool_use_id: str) -> dict[str, str]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.STRUCTURED_OUTPUT,
        claude_code_protocol.BLOCK_ID: tool_use_id,
    }


def assistant_record(*blocks: object) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: list(blocks)},
    }


def write_transcript(files: LinkedFiles, lines: list[str]) -> handle.Session:
    text = "".join(line + text_lines.LINE_END for line in lines)
    return transcript_fixtures.written(files, triage_bench.new_root(), text)


def test_earlier_report_calls_count_every_report_call_but_this_one(files: LinkedFiles, triage: check.Triage) -> None:
    current, others = new_name(), [new_name(), new_name()]
    lines = [
        assistant_line(report_call(picks.first(others))),
        new_name(),
        assistant_line(report_call(current), report_call(picks.second(others))),
    ]
    transcript = write_transcript(files, lines)
    assert check.earlier_report_calls(transcript, current, triage) == len(others)


def test_control_no_transcript_counts_nothing(triage: check.Triage) -> None:
    assert check.earlier_report_calls(handle.EMPTY, new_name(), triage) is None


def test_control_a_missing_transcript_counts_nothing(triage: check.Triage) -> None:
    assert check.earlier_report_calls(transcript_fixtures.placed(new_name()), new_name(), triage) is None


def report_payload(transcript: handle.Session, output: dict[str, Any], tool_use_id: str) -> dict[str, Any]:
    return transcript_fixtures.carrying(
        transcript,
        {
            claude_code_protocol.TOOL_NAME: claude_code_protocol.STRUCTURED_OUTPUT,
            claude_code_protocol.TOOL_INPUT: output,
            claude_code_protocol.TOOL_USE_ID: tool_use_id,
        },
    )


def earlier_reports(count: int) -> list[str]:
    return [assistant_line(report_call(new_name())) for _ in range(count)]


@pytest.fixture
def clean_git(config: check.Config) -> tuple[check.Config, StatusRuns]:
    runs = StatusRuns(exit_codes.SUCCEEDED, text_lines.LINE_END)
    return {**config, check.TRIAGE: dataclasses.replace(config[check.TRIAGE], runs=runs)}, runs


def test_must_deny_a_report_naming_a_clean_draft_under_the_marker(
    tree: Tree, files: LinkedFiles, clean_git: tuple[check.Config, StatusRuns]
) -> None:
    config, runs = clean_git
    editable, current = os.path.basename(tree.editable), new_name()
    transcript = write_transcript(files, [assistant_line(report_call(current))])
    output = report_output(**{check.DRAFT_REPO: editable})
    decision, reason = check.evaluate(report_payload(transcript, output, current), config)
    assert decision == check.DENY
    assert reason.startswith(check.REPORT_MARKER)
    assert [arguments for arguments, _ in runs.calls] == [
        check.status_arguments(os.path.join(tree.worktrees, editable))
    ]


def test_control_the_same_report_stands_after_the_denial_cap(
    tree: Tree, files: LinkedFiles, clean_git: tuple[check.Config, StatusRuns]
) -> None:
    config, runs = clean_git
    transcript = write_transcript(files, earlier_reports(check.MAX_REPORT_DENIALS))
    output = report_output(**{check.DRAFT_REPO: os.path.basename(tree.editable)})
    decision = check.evaluate(report_payload(transcript, output, new_name()), config)
    assert decision == (check.ALLOW, check.triaged(check.SESSION_TOOL_REASON))
    assert runs.calls == []


def test_control_a_report_with_no_problem_stands(
    files: LinkedFiles, clean_git: tuple[check.Config, StatusRuns]
) -> None:
    config, _ = clean_git
    transcript = write_transcript(files, [])
    decision = check.evaluate(report_payload(transcript, report_output(), new_name()), config)
    assert decision == (check.ALLOW, check.triaged(check.SESSION_TOOL_REASON))


def shell_payload(command: str) -> str:
    return json.dumps(payload(claude_code_protocol.POWERSHELL, {check.COMMAND: command}))


def read_payload(tree: Tree) -> str:
    return json.dumps(payload(claude_code_protocol.READ, read_input(os.path.join(tree.reads, new_name()))))


def unparsable_payload() -> str:
    return JSON_OPEN + new_name()


def test_decide_judges_the_call_with_the_config_under_the_triage_root(tree: Tree, triage: check.Triage) -> None:
    decision = check.decide(read_payload(tree), tree.config_path, triage=triage)
    assert decision == (check.ALLOW, check.triaged(check.READ_TOOL_REASON))


class Recorder:
    def __init__(self) -> None:
        self.summary = generated.text()
        self.errors: list[BaseException] = []

    def __call__(self, error: BaseException) -> str:
        self.errors.append(error)
        return self.summary


def recorded_denial(recorder: Recorder) -> tuple[str, str]:
    return check.DENY, check.triaged(check.FAILURE_REASON) + check.FAILED_ON.format(error=recorder.summary)


def recording(triage: check.Triage, recorder: Recorder) -> check.Triage:
    return dataclasses.replace(triage, record=recorder)


def test_must_deny_a_payload_that_is_not_json_and_record_why(tree: Tree, triage: check.Triage) -> None:
    recorder = Recorder()
    denial = check.decide(unparsable_payload(), tree.config_path, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [json.JSONDecodeError])


def test_control_a_recorder_returning_no_text_names_the_error_itself(tree: Tree, triage: check.Triage) -> None:
    silent = dataclasses.replace(triage, record=lambda error: None)
    decision, reason = check.decide(unparsable_payload(), tree.config_path, triage=silent)
    opens = reason.startswith(check.triaged(check.FAILURE_REASON))
    assert (decision, opens, json.JSONDecodeError.__name__ in reason) == (check.DENY, True, True)


def failed() -> check.Decision:
    return check.DENY, check.triaged(check.FAILURE_REASON)


def test_must_deny_a_payload_that_is_a_list(tree: Tree, triage: check.Triage) -> None:
    assert check.decide(json.dumps([]), tree.config_path, triage=triage) == failed()


def test_must_deny_a_payload_that_is_null(tree: Tree, triage: check.Triage) -> None:
    assert check.decide(json.dumps(None), tree.config_path, triage=triage) == failed()


def test_must_deny_when_the_config_is_outside_the_triage_root(tree: Tree, triage: check.Triage) -> None:
    elsewhere = dataclasses.replace(triage, environ=triage_bench.environ_for(triage_bench.new_root()))
    assert check.decide(shell_payload(check.GET_DATE), tree.config_path, triage=elsewhere) == failed()


def test_must_deny_when_the_config_resolves_outside_the_triage_root(
    tree: Tree, files: LinkedFiles, triage: check.Triage
) -> None:
    elsewhere = os.path.join(triage_bench.new_root(), new_name())
    files.write_text(elsewhere, files.read_text(tree.config_path))
    files.link(tree.config_path, elsewhere)
    assert check.decide(shell_payload(check.GET_DATE), tree.config_path, triage=triage) == failed()


def test_must_deny_when_there_is_no_triage_root(tree: Tree, triage: check.Triage) -> None:
    rootless = dataclasses.replace(triage, environ={})
    assert check.decide(shell_payload(check.GET_DATE), tree.config_path, triage=rootless) == failed()


def test_must_deny_when_the_config_names_no_worktrees_root_and_record_why(
    tree: Tree, files: LinkedFiles, triage: check.Triage
) -> None:
    write_config(files, tree.config_path, {check.READ_ROOTS: [tree.reads]})
    recorder = Recorder()
    denial = check.decide(shell_payload(check.GET_DATE), tree.config_path, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [KeyError])


def test_must_deny_when_no_config_path_is_given(triage: check.Triage) -> None:
    assert check.decide(shell_payload(check.GET_DATE), generated.blank(), triage=triage) == failed()


def test_must_deny_every_tool_when_the_config_is_missing(tree: Tree, triage: check.Triage) -> None:
    missing, recorder = os.path.join(tree.root, new_name()), Recorder()
    denial = check.decide(shell_payload(check.GET_DATE), missing, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [FileNotFoundError])


def test_must_deny_every_tool_when_the_config_is_garbled(tree: Tree, files: LinkedFiles, triage: check.Triage) -> None:
    files.write_text(tree.config_path, JSON_OPEN + words.quoted(check.WORKTREES_ROOT) + LABEL_MARK)
    recorder = Recorder()
    denial = check.decide(shell_payload(check.GET_DATE), tree.config_path, triage=recording(triage, recorder))
    assert (denial, [type(error) for error in recorder.errors]) == (recorded_denial(recorder), [json.JSONDecodeError])


def unresolved_after(files: LinkedFiles, judged: check.Decision) -> tuple[str, list[str]]:
    return picks.first(judged), [path for path in files.resolved if check.is_unc(path)]


def test_must_block_an_edit_of_a_unc_path_without_resolving_it(files: LinkedFiles, config: check.Config) -> None:
    judged = check.evaluate(
        payload(claude_code_protocol.EDIT, read_input(os.path.join(unc_path(), new_name()))), config
    )
    assert unresolved_after(files, judged) == (check.DENY, [])


def test_must_block_a_write_of_a_device_path_without_resolving_it(files: LinkedFiles, config: check.Config) -> None:
    device = os.sep + os.sep + DEVICE_MARK + os.sep + new_name() + os.sep + new_name()
    judged = check.evaluate(payload(claude_code_protocol.WRITE, read_input(device)), config)
    assert unresolved_after(files, judged) == (check.DENY, [])


def test_must_block_a_read_shaped_like_a_spilled_result_on_a_unc_path_without_resolving_it(
    files: LinkedFiles, config: check.Config
) -> None:
    spilled = os.path.join(unc_path(), new_name(), new_name(), check.TOOL_RESULTS, result_file())
    judged = check.evaluate(payload(claude_code_protocol.READ, read_input(spilled)), config)
    assert unresolved_after(files, judged) == (check.DENY, [])


def test_must_block_a_grep_of_a_unc_folder_without_resolving_it(files: LinkedFiles, config: check.Config) -> None:
    tool_input = {**search_input(new_name()), claude_code_protocol.SEARCH_PATH: unc_path()}
    judged = check.evaluate(payload(claude_code_protocol.GREP, tool_input), config)
    assert unresolved_after(files, judged) == (check.DENY, [])


def hook_output(text: str) -> dict[str, Any]:
    return narrowed(json.loads(text)[claude_code_protocol.HOOK_SPECIFIC_OUTPUT], dict)


def test_respond_writes_the_decision_as_pre_tool_use_hook_json(tree: Tree, triage: check.Triage) -> None:
    assert hook_output(check.respond(read_payload(tree), [new_name(), tree.config_path], triage)) == {
        claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.PRE_TOOL_USE,
        check.PERMISSIONDECISION: check.ALLOW,
        claude_code_protocol.PERMISSION_DECISION_REASON: check.triaged(check.READ_TOOL_REASON),
    }


def test_must_deny_through_respond_when_no_config_argument_is_given(triage: check.Triage) -> None:
    output = hook_output(check.respond(shell_payload(check.GET_DATE), [new_name()], triage))
    reason = output[claude_code_protocol.PERMISSION_DECISION_REASON]
    actual = (output[check.PERMISSIONDECISION], reason)
    assert actual == failed()


def test_must_render_the_reason_through_the_messages_override_behind_the_fixed_head(triage: check.Triage) -> None:
    override = new_name()
    overridden = dataclasses.replace(triage, catalog=lambda: {check.FAILURE_REASON.key: override})
    output = hook_output(check.respond(shell_payload(check.GET_DATE), [new_name()], overridden))
    assert output[claude_code_protocol.PERMISSION_DECISION_REASON] == check.TRIAGE_HEAD + override


def test_control_a_catalog_that_cannot_be_read_renders_the_default_and_is_recorded(triage: check.Triage) -> None:
    recorder = Recorder()
    broken = dataclasses.replace(triage, catalog=raising_catalog, record=recorder)
    output = hook_output(check.respond(shell_payload(check.GET_DATE), [new_name()], broken))
    reason = output[claude_code_protocol.PERMISSION_DECISION_REASON]
    assert (reason, list(map(type, recorder.errors))) == (check.triaged(check.FAILURE_REASON), [OSError])


def raising_catalog() -> dict[str, object]:
    raise OSError(new_name())
