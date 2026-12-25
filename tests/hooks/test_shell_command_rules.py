from collections.abc import Sequence

import pytest

from harness.hooks import shell_command_rules as rules
from harness.hooks import user_settings
from harness.shared import claude_code_protocol, claude_temp, git_args, plain_words, python_args, text_lines
from harness.testing import generated
from tests import picks
from tests.hooks.shell_bench import Bench, option, prefix_of, single_quoted
from tests.words import folder, line, quoted, word

SEMICOLON = ";"
PIPE = "|"
BACKTICK = "`"
AND_CHAIN = "&&"
OR_CHAIN = "||"
SUBEXPRESSION = "$("
CLOSE = ")"
CR = "\r"
CRLF = "\r\n"
REDIRECT = ">"
APPEND = ">>"
STREAM_MERGE = ">&"
QUERY = "?"
DOUBLED_BACKSLASH = "\\\\"
BACKSLASH = "\\"
OPEN_LIST = "["
CLOSE_LIST = "]"
COMMA = ","
HYPHEN = "-"


def approved(command: str) -> tuple[str, str, int]:
    return rules.ALLOW, rules.PREFIX_REASON.format(prefix=command), rules.PASSED


def handed_back() -> tuple[str, str | None, int]:
    return rules.DEFER, None, rules.PASSED


def refused(reason: str) -> tuple[str, str, int]:
    return rules.DENY, reason, rules.DENIED


def test_must_refuse_a_git_commit() -> None:
    assert Bench().decide(line(git_args.GIT, rules.COMMIT, word())) == refused(rules.COMMIT_REASON)


def test_must_refuse_a_git_push_after_a_directory_option() -> None:
    command = line(git_args.GIT, rules.DIRECTORY_OPTION, folder(word()), rules.PUSH, word())
    assert Bench().decide(command) == refused(rules.COMMIT_REASON)


def test_must_refuse_a_git_write_behind_a_config_override() -> None:
    command = line(git_args.GIT, git_args.CONFIG_OPTION, word() + "=" + word(), rules.COMMIT)
    assert Bench().decide(command) == refused(rules.COMMIT_REASON)


def test_must_refuse_a_git_write_behind_a_long_option_holding_a_quoted_path_with_a_space() -> None:
    value = quoted(folder(line(word(), word())))
    command = line(git_args.GIT, rules.DIRECTORY_OPTION, value, rules.GIT_DIR_OPTION + "=" + value, rules.COMMIT)
    assert Bench().decide(command) == refused(rules.COMMIT_REASON)


def test_must_refuse_a_git_write_behind_an_unterminated_quote() -> None:
    command = line(git_args.GIT, rules.DIRECTORY_OPTION, '"' + word(), rules.COMMIT)
    assert Bench().decide(command) == refused(rules.COMMIT_REASON)


def test_must_refuse_a_git_write_behind_a_quote_glued_to_more_text() -> None:
    command = line(git_args.GIT, rules.DIRECTORY_OPTION, quoted(word()) + word(), option() + '="' + word(), rules.PUSH)
    assert Bench().decide(command) == refused(rules.COMMIT_REASON)


def test_must_refuse_a_git_write_spelled_as_an_argument_list() -> None:
    command = word() + OPEN_LIST + COMMA.join([quoted(git_args.GIT), quoted(rules.COMMIT)]) + CLOSE_LIST
    assert Bench().decide(command) == refused(rules.COMMIT_REASON)


def test_control_quoted_option_values_before_no_git_write_end_in_linear_time() -> None:
    options = line(
        plain_words.SPACE + rules.DIRECTORY_OPTION,
        quoted(word()),
        git_args.CONFIG_OPTION,
        word(),
        option() + "=" + quoted(word()),
    )
    unterminated = line(
        plain_words.SPACE + rules.DIRECTORY_OPTION, '"' + word(), picks.first(rules.READONLY_SUBCOMMANDS)
    )
    assert rules.GIT_WRITE_PATTERN.search(git_args.GIT + options * generated.number() + unterminated) is None


def test_control_a_git_log_searching_for_the_word_commit_is_approved_read_only() -> None:
    command = line(git_args.GIT, picks.second(rules.READONLY_SUBCOMMANDS), option() + "=" + rules.COMMIT)
    assert Bench().decide(command) == (rules.ALLOW, rules.GIT_READONLY_REASON, rules.PASSED)


def test_must_refuse_a_command_naming_the_stop_hook_state_in_any_case() -> None:
    command = line(word(), folder(word(), claude_temp.CLAUDE_STOP_HOOK.upper()))
    assert Bench().decide(command) == refused(rules.STOP_HOOK_STATE_REASON)


def test_control_a_folder_sharing_only_a_word_with_the_stop_hook_state_is_not_refused() -> None:
    kept = claude_temp.CLAUDE_STOP_HOOK.removesuffix(picks.last(claude_temp.CLAUDE_STOP_HOOK))
    assert Bench().decide(line(word(), folder(word(), kept))) == handed_back()


def test_must_refuse_a_command_naming_the_transcript_store_in_any_case() -> None:
    command = line(word(), folder(word(), claude_temp.INDEX_STORES.upper()))
    assert Bench().decide(command) == refused(rules.TRANSCRIPT_STORE_REASON)


def test_must_refuse_the_transcript_store_named_as_a_quoted_path_part() -> None:
    command = line(word(), folder(word()), single_quoted(claude_temp.INDEX_STORES))
    assert Bench().decide(command) == refused(rules.TRANSCRIPT_STORE_REASON)


def test_control_an_argument_holding_the_transcript_store_name_inside_a_longer_hyphenated_word_is_not_refused() -> None:
    command = line(word(), HYPHEN.join([word(), claude_temp.INDEX_STORES, word()]))
    assert Bench().decide(command) == handed_back()


def test_control_a_folder_sharing_only_a_word_with_the_transcript_store_is_not_refused() -> None:
    kept = claude_temp.INDEX_STORES.removesuffix(picks.last(claude_temp.INDEX_STORES))
    assert Bench().decide(line(word(), folder(word(), kept))) == handed_back()


def test_must_refuse_a_cd_chained_with_and() -> None:
    command = line(rules.CD, folder(word()), AND_CHAIN, word())
    assert Bench().decide(command) == refused(rules.CD_CHAIN_REASON)


def test_must_refuse_a_set_location_chained_with_a_semicolon() -> None:
    command = line(rules.SET_LOCATION, folder(word()) + SEMICOLON, word())
    assert Bench().decide(command) == refused(rules.CD_CHAIN_REASON)


def test_control_a_standalone_set_location_is_approved_by_its_prefix() -> None:
    bench = Bench(prefixes=[prefix_of(rules.SET_LOCATION)])
    assert bench.decide(line(rules.SET_LOCATION, quoted(folder(word())))) == approved(rules.SET_LOCATION)


def test_must_refuse_a_push_location() -> None:
    command = line(picks.first(rules.LOCATION_PUSHES), folder(word()))
    assert Bench().decide(command) == refused(rules.PUSHD_REASON)


def test_must_refuse_a_popd_alias() -> None:
    assert Bench().decide(picks.last(rules.LOCATION_PUSHES)) == refused(rules.PUSHD_REASON)


def test_must_refuse_a_semicolon_after_an_allowed_prefix() -> None:
    bench = Bench(prefixes=[prefix_of(word())])
    command = line(picks.first(bench.prefixes).strip(), word() + SEMICOLON, word())
    assert bench.decide(command) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_pipe() -> None:
    assert Bench().decide(line(word(), PIPE, word())) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_backtick_escaped_semicolon() -> None:
    assert Bench().decide(line(word(), BACKTICK + SEMICOLON, word())) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_lone_backtick() -> None:
    assert Bench().decide(line(word(), BACKTICK + word())) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_subexpression() -> None:
    command = line(word(), SUBEXPRESSION + word() + CLOSE)
    assert Bench().decide(command) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_an_and_chain() -> None:
    assert Bench().decide(line(word(), AND_CHAIN, word())) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_an_or_chain() -> None:
    assert Bench().decide(line(word(), OR_CHAIN, word())) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_newline() -> None:
    assert Bench().decide(word() + text_lines.LINE_END + word()) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_lone_carriage_return() -> None:
    assert Bench().decide(word() + CR + word()) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_carriage_return_and_newline() -> None:
    assert Bench().decide(word() + CRLF + word()) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_bare_ampersand_between_commands() -> None:
    command = line(word(), rules.CALL_OPERATOR, word())
    assert Bench().decide(command) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_trailing_background_ampersand() -> None:
    assert Bench().decide(line(word(), rules.CALL_OPERATOR)) == refused(rules.SHELL_OPERATOR_REASON)


def test_must_refuse_a_semicolon_inside_a_quoted_argument() -> None:
    command = line(word(), quoted(word() + SEMICOLON + word()))
    assert Bench().decide(command) == refused(rules.SHELL_OPERATOR_REASON)


def test_control_an_ampersand_inside_a_quoted_query_is_no_operator() -> None:
    query = quoted(word() + QUERY + word() + "=" + word() + rules.CALL_OPERATOR + word() + "=" + word())
    assert Bench().decide(line(word(), query)) == handed_back()


def test_control_a_leading_call_operator_is_no_operator() -> None:
    command = line(rules.CALL_OPERATOR, quoted(folder(generated.file_name(rules.EXE))))
    assert Bench().decide(command) == handed_back()


def test_control_a_call_operator_glued_to_its_path_is_no_operator() -> None:
    command = rules.CALL_OPERATOR + quoted(folder(generated.file_name(rules.EXE)))
    assert Bench().decide(command) == handed_back()


def test_control_a_stream_merged_into_output_is_no_redirect() -> None:
    head = word()
    command = line(head, str(generated.number()) + STREAM_MERGE + str(generated.number()))
    assert Bench(prefixes=[prefix_of(head)]).decide(command) == approved(head)


def test_must_refuse_a_doubled_backslash() -> None:
    command = line(
        git_args.GIT,
        picks.second(rules.READONLY_SUBCOMMANDS),
        option() + "=" + quoted(word() + DOUBLED_BACKSLASH + word()),
    )
    assert Bench().decide(command) == refused(rules.DOUBLED_BACKSLASH_REASON)


def test_control_the_same_command_with_one_backslash_is_approved_read_only() -> None:
    command = line(
        git_args.GIT, picks.second(rules.READONLY_SUBCOMMANDS), option() + "=" + quoted(word() + BACKSLASH + word())
    )
    assert Bench().decide(command) == (rules.ALLOW, rules.GIT_READONLY_REASON, rules.PASSED)


def test_must_refuse_a_flag_before_file_on_pwsh() -> None:
    command = line(rules.PWSH, option(), rules.FILE_FLAG, quoted(folder(generated.file_name(rules.EXE))))
    assert Bench().decide(command) == refused(rules.PWSH_FLAGS_REASON)


def test_must_refuse_pwsh_spelled_with_its_extension() -> None:
    command = line(rules.PWSH + rules.EXE, rules.FILE_FLAG, quoted(folder(word())))
    assert Bench().decide(command) == refused(rules.PWSH_FLAGS_REASON)


def test_must_refuse_windows_powershell_running_a_file() -> None:
    command = line(rules.POWERSHELL, rules.FILE_FLAG, quoted(folder(word())))
    assert Bench().decide(command) == refused(rules.PWSH_FLAGS_REASON)


def test_must_refuse_pwsh_running_an_inline_command() -> None:
    assert Bench().decide(line(rules.PWSH, option(), word())) == refused(rules.PWSH_FLAGS_REASON)


def test_control_a_bare_pwsh_file_in_any_case_is_approved_by_its_prefix() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    command = line(rules.PWSH_FILE.upper(), quoted(folder(word())))
    assert bench.decide(command) == approved(rules.PWSH_FILE)


def test_must_refuse_python_inline_code() -> None:
    command = line(rules.PYTHON, python_args.INLINE_OPTION, quoted(word()))
    assert Bench().decide(command) == refused(rules.INLINE_CODE_REASON)


def test_must_refuse_node_inline_code() -> None:
    command = line(rules.NODE, picks.first(rules.NODE_EVAL_FLAGS), quoted(word()))
    assert Bench().decide(command) == refused(rules.INLINE_CODE_REASON)


def test_must_read_python_in_capitals_with_c_as_inline_code() -> None:
    assert rules.runs_inline_code(line(rules.PYTHON.upper(), python_args.INLINE_OPTION, word()))


def test_must_read_a_flag_cluster_before_c_as_inline_code() -> None:
    assert rules.runs_inline_code(
        line(rules.PYTHON, "-" + generated.uppercase_token(), python_args.INLINE_OPTION, word())
    )


def test_must_read_a_cluster_ending_in_c_as_inline_code() -> None:
    assert rules.runs_inline_code(
        line(rules.PYTHON, python_args.SHORT_OPTION_MARK + word() + python_args.INLINE_LETTER, word())
    )


def test_must_skip_the_value_of_a_warning_option_before_reading_c() -> None:
    command = line(
        rules.PYTHON, picks.first(rules.PYTHON_OPTIONS_WITH_VALUE), word(), python_args.INLINE_OPTION, word()
    )
    assert rules.runs_inline_code(command)


def test_must_skip_a_quoted_option_value_before_reading_c() -> None:
    value = quoted(line(word(), word()))
    command = line(rules.PYTHON, picks.first(rules.PYTHON_OPTIONS_WITH_VALUE), value, python_args.INLINE_OPTION, word())
    assert rules.runs_inline_code(command)


def test_must_skip_an_option_value_shaped_like_a_script_before_reading_c() -> None:
    script = generated.file_name(rules.EXE)
    command = line(
        rules.PYTHON, picks.second(rules.PYTHON_OPTIONS_WITH_VALUE), script, python_args.INLINE_OPTION, word()
    )
    assert rules.runs_inline_code(command)


@pytest.mark.parametrize("python_long_options_with_value", rules.PYTHON_LONG_OPTIONS_WITH_VALUE)
def test_must_skip_a_long_option_value_before_reading_c(python_long_options_with_value: str) -> None:
    long_option = python_long_options_with_value
    command = line(rules.PYTHON, long_option, word(), python_args.INLINE_OPTION, word())
    assert rules.runs_inline_code(command)


def test_must_read_c_glued_to_its_quoted_code_as_inline_code() -> None:
    assert rules.runs_inline_code(line(rules.PYTHON, python_args.INLINE_OPTION + quoted(word())))


def test_must_read_c_glued_to_its_code_as_inline_code() -> None:
    assert rules.runs_inline_code(line(rules.PYTHON, python_args.INLINE_OPTION + word()))


def test_must_read_pythonw_with_c_as_inline_code() -> None:
    assert rules.runs_inline_code(line(rules.PYTHONW, python_args.INLINE_OPTION, word()))


def test_must_read_the_py_launcher_with_c_as_inline_code() -> None:
    assert rules.runs_inline_code(line(rules.PY_LAUNCHER, python_args.INLINE_OPTION, word()))


def test_must_read_a_quoted_full_path_interpreter_with_c_as_inline_code() -> None:
    interpreter = quoted(folder(word(), rules.PYTHON + rules.EXE))
    assert rules.runs_inline_code(line(interpreter, python_args.INLINE_OPTION, word()))


def test_must_read_an_unbalanced_quote_after_an_interpreter_as_inline_code() -> None:
    assert rules.runs_inline_code(line(rules.PYTHON, python_args.INLINE_OPTION, '"' + word()))


def test_control_an_unbalanced_quote_after_another_command_is_no_inline_code() -> None:
    assert not rules.runs_inline_code(line(word(), python_args.INLINE_OPTION, '"' + word()))


def test_control_a_command_that_is_no_interpreter_holds_no_inline_code() -> None:
    assert not rules.runs_inline_code(line(word(), python_args.INLINE_OPTION, word()))


def test_control_c_after_a_script_is_the_scripts_argument() -> None:
    script = quoted(folder(line(word(), word()), generated.file_name(rules.EXE)))
    assert not rules.runs_inline_code(line(rules.PYTHON, script, python_args.INLINE_OPTION, word()))


def test_control_c_after_a_module_is_the_modules_argument() -> None:
    assert not rules.runs_inline_code(
        line(rules.PYTHON, python_args.MODULE_OPTION, word(), python_args.INLINE_OPTION, word())
    )


def test_control_a_glued_warning_value_holding_c_is_no_inline_flag() -> None:
    glued = picks.first(rules.PYTHON_OPTIONS_WITH_VALUE) + word() + python_args.INLINE_LETTER
    assert not rules.runs_inline_code(line(rules.PYTHON, glued, quoted(folder(word()))))


def test_control_a_flag_alone_holds_no_inline_code() -> None:
    assert not rules.runs_inline_code(line(rules.PYTHON, "-" + generated.uppercase_token()))


@pytest.mark.parametrize("node_eval_long_flag", rules.NODE_EVAL_LONG_FLAGS)
def test_must_read_node_eval_with_its_value_glued_as_inline_code(node_eval_long_flag: str) -> None:
    long_flag = node_eval_long_flag
    assert rules.runs_inline_code(line(rules.NODE, long_flag + rules.OPTION_VALUE_MARK + word()))


def test_must_read_a_node_cluster_holding_p_as_inline_code() -> None:
    assert rules.runs_inline_code(
        line(rules.NODE, picks.second(rules.NODE_EVAL_FLAGS) + picks.first(rules.NODE_EVAL_LETTERS), word())
    )


def test_must_read_node_eval_after_another_options_value_as_inline_code() -> None:
    command = line(
        rules.NODE, "-" + generated.upper_letter(), generated.file_name(rules.EXE), picks.first(rules.NODE_EVAL_FLAGS)
    )
    assert rules.runs_inline_code(command)


def test_must_read_node_eval_after_its_script_as_inline_code_to_fail_safe() -> None:
    command = line(rules.NODE, quoted(folder(generated.file_name(rules.EXE))), picks.first(rules.NODE_EVAL_FLAGS))
    assert rules.runs_inline_code(command)


def test_control_node_arguments_after_a_bare_double_dash_are_no_flags() -> None:
    assert not rules.runs_inline_code(
        line(rules.NODE, rules.END_OF_OPTIONS, picks.first(rules.NODE_EVAL_FLAGS), word())
    )


def test_control_node_running_a_script_is_no_inline_code() -> None:
    assert not rules.runs_inline_code(line(rules.NODE, generated.file_name(rules.EXE)))


def test_must_hand_a_file_redirect_to_claude_code_past_an_allowed_prefix() -> None:
    head = word()
    command = line(head, word(), REDIRECT, quoted(folder(word())))
    assert Bench(prefixes=[prefix_of(head)]).decide(command) == handed_back()


def test_must_hand_an_append_redirect_to_claude_code() -> None:
    head = word()
    command = line(head, word(), APPEND, folder(word()))
    assert Bench(prefixes=[prefix_of(head)]).decide(command) == handed_back()


def test_must_hand_a_pip_install_to_claude_code_past_an_allowed_prefix() -> None:
    command = line(rules.PYTHON, python_args.MODULE_OPTION, rules.PIP, rules.INSTALL, quoted(word()))
    assert Bench(prefixes=[prefix_of(rules.PYTHON)]).decide(command) == handed_back()


def test_control_install_words_inside_a_single_quoted_argument_are_approved() -> None:
    command = line(rules.PWSH_FILE, folder(word()), option(), single_quoted(line(rules.PIP, rules.INSTALL)))
    assert Bench(prefixes=[prefix_of(rules.PWSH_FILE)]).decide(command) == approved(rules.PWSH_FILE)


def test_control_a_redirect_sign_inside_a_double_quoted_argument_is_approved() -> None:
    command = line(rules.PWSH_FILE, folder(word()), option(), quoted(line(word(), REDIRECT, word())))
    assert Bench(prefixes=[prefix_of(rules.PWSH_FILE)]).decide(command) == approved(rules.PWSH_FILE)


def test_must_approve_a_read_only_git_command() -> None:
    command = line(git_args.GIT, picks.first(rules.READONLY_SUBCOMMANDS), option())
    assert Bench().decide(command) == (rules.ALLOW, rules.GIT_READONLY_REASON, rules.PASSED)


def test_must_approve_the_last_read_only_subcommand_in_a_quoted_directory() -> None:
    command = line(git_args.GIT, rules.DIRECTORY_OPTION, quoted(folder(word())), picks.last(rules.READONLY_SUBCOMMANDS))
    assert Bench().decide(command) == (rules.ALLOW, rules.GIT_READONLY_REASON, rules.PASSED)


def test_control_a_read_only_git_command_in_capitals_is_handed_back() -> None:
    command = line(git_args.GIT.upper(), picks.first(rules.READONLY_SUBCOMMANDS).upper())
    assert Bench().decide(command) == handed_back()


def test_control_a_config_override_before_a_read_is_handed_back() -> None:
    command = line(
        git_args.GIT,
        picks.first(rules.DANGEROUS_GIT_FLAGS),
        word() + "=" + word(),
        picks.second(rules.READONLY_SUBCOMMANDS),
    )
    assert Bench().decide(command) == handed_back()


def test_control_a_read_writing_its_output_to_a_file_is_handed_back() -> None:
    command = line(
        git_args.GIT,
        picks.second(rules.READONLY_SUBCOMMANDS),
        picks.last(rules.DANGEROUS_GIT_FLAGS) + "=" + quoted(folder(word())),
    )
    assert Bench().decide(command) == handed_back()


def test_control_an_exec_path_before_a_read_is_handed_back() -> None:
    command = line(
        git_args.GIT,
        picks.second(rules.DANGEROUS_GIT_FLAGS) + "=" + folder(word()),
        picks.second(rules.READONLY_SUBCOMMANDS),
    )
    assert Bench().decide(command) == handed_back()


def test_control_a_git_command_that_is_no_read_is_handed_back() -> None:
    assert Bench().decide(line(git_args.GIT, word(), word())) == handed_back()


def test_must_approve_an_allow_prefix_naming_it() -> None:
    head = word()
    assert Bench(prefixes=[prefix_of(head)]).decide(line(head, option())) == approved(head)


def test_must_approve_an_allow_prefix_in_any_case() -> None:
    head = word()
    assert Bench(prefixes=[prefix_of(head)]).decide(line(head.upper(), option())) == approved(head)


def test_control_a_word_that_only_starts_with_a_prefix_is_handed_back() -> None:
    head = word()
    assert Bench(prefixes=[prefix_of(head)]).decide(head + word()) == handed_back()


def test_must_hand_back_a_command_when_the_settings_name_no_prefix() -> None:
    assert rules.allow_tail(line(word(), word()), ()) == handed_back()


def unallowed(forms: Sequence[str]) -> tuple[str, str, int]:
    return refused(rules.UNALLOWED_REASON.format(forms=rules.FORM_JOIN.join(forms)))


def test_must_refuse_a_command_no_allowed_form_matches_and_name_the_forms() -> None:
    forms = [line(word(), rules.WILDCARD), line(word(), word())]
    assert Bench(allowed=forms).decide(line(word(), word())) == unallowed(forms)


def test_must_hand_back_a_command_no_form_matches_in_a_mode_that_prompts_for_nothing() -> None:
    forms = [line(word(), rules.WILDCARD)]
    assert Bench(allowed=forms).decide(line(word(), word()), mode=word()) == handed_back()


def test_control_a_command_no_form_matches_in_the_default_mode_is_refused() -> None:
    forms = [line(word(), rules.WILDCARD)]
    decided = Bench(allowed=forms).decide(line(word(), word()), mode=claude_code_protocol.DEFAULT_PERMISSION_MODE)
    assert decided == unallowed(forms)


def test_control_a_command_no_form_matches_in_the_mode_that_never_asks_is_refused() -> None:
    forms = [line(word(), rules.WILDCARD)]
    decided = Bench(allowed=forms).decide(line(word(), word()), mode=claude_code_protocol.DONT_ASK_PERMISSION_MODE)
    assert decided == unallowed(forms)


def test_control_an_empty_allow_list_hands_every_command_back() -> None:
    settings: dict[str, dict[str, list[str]]] = {user_settings.PERMISSIONS: {user_settings.ALLOW: []}}
    assert Bench(allowed=rules.allowed_forms(settings)).decide(line(word(), word())) == handed_back()


def test_control_a_command_an_exact_form_names_is_handed_back() -> None:
    exact = line(word(), word())
    assert Bench(allowed=[exact]).decide(exact) == handed_back()


def test_must_hand_back_a_command_an_exact_form_names_in_another_letter_case() -> None:
    exact = line(word(), word())
    assert Bench(allowed=[exact]).decide(exact.upper()) == handed_back()


def test_must_hand_back_a_command_a_prefix_form_names_in_another_letter_case() -> None:
    head = word()
    assert Bench(allowed=[line(head, rules.WILDCARD)]).decide(line(head.upper(), word())) == handed_back()


def test_control_a_command_a_prefix_form_judged_by_its_own_rule_matches_is_handed_back() -> None:
    form = line(git_args.GIT, rules.WILDCARD)
    assert Bench(allowed=[form]).decide(line(git_args.GIT, word(), word())) == handed_back()


def test_must_match_a_legacy_prefix_form_against_its_bare_head() -> None:
    head = word()
    assert Bench(allowed=[head + rules.LEGACY_PREFIX_WILDCARD]).decide(head) == handed_back()


def test_control_a_word_that_only_starts_with_a_prefix_form_is_refused() -> None:
    head = word()
    forms = [line(head, rules.WILDCARD)]
    assert Bench(allowed=forms).decide(head + word()) == unallowed(forms)


def test_must_match_a_wildcard_inside_a_form() -> None:
    head, tail = word(), word()
    form = line(head, rules.WILDCARD, tail)
    assert Bench(allowed=[form]).decide(line(head, word(), word(), tail)) == handed_back()


def test_control_a_bare_wildcard_form_hands_back_every_command() -> None:
    assert Bench(allowed=[rules.WILDCARD]).decide(line(word(), word())) == handed_back()


def test_control_a_redirect_no_form_matches_is_handed_back() -> None:
    command = line(word(), word(), REDIRECT, quoted(folder(word())))
    assert Bench(allowed=[line(word(), rules.WILDCARD)]).decide(command) == handed_back()


def test_must_read_every_shell_form_from_permissions_allow() -> None:
    prefix, exact = line(word(), rules.WILDCARD), line(word(), word())
    allowed = [
        f"{claude_code_protocol.POWERSHELL}({prefix})",
        f"{claude_code_protocol.POWERSHELL}({exact})",
        f"{generated.repo_name()}({word()} *)",
    ]
    settings = {user_settings.PERMISSIONS: {user_settings.ALLOW: allowed}}
    assert rules.allowed_forms(settings) == (prefix, exact)


def test_must_read_the_bare_shell_tool_as_a_wildcard_form() -> None:
    exact = line(word(), word())
    allowed = [claude_code_protocol.POWERSHELL, f"{claude_code_protocol.POWERSHELL}({exact})"]
    settings = {user_settings.PERMISSIONS: {user_settings.ALLOW: allowed}}
    assert rules.allowed_forms(settings) == (rules.WILDCARD, exact)


def test_must_hand_back_no_command() -> None:
    assert Bench().decide(None) == handed_back()


def test_must_hand_back_a_blank_command() -> None:
    assert Bench().decide(generated.blank()) == handed_back()


def test_must_read_the_prefix_rules_of_the_shell_tool_from_permissions_allow() -> None:
    first, second = word(), word()
    allowed = [
        f"{claude_code_protocol.POWERSHELL}({first} *)",
        f"{claude_code_protocol.POWERSHELL}({second}:*)",
        f"{generated.repo_name()}({word()} *)",
    ]
    settings = {user_settings.PERMISSIONS: {user_settings.ALLOW: allowed}}
    assert rules.allow_prefixes(settings) == (prefix_of(first), prefix_of(second))


def test_must_skip_the_git_rule_judged_by_its_own_read_only_rule() -> None:
    settings = {
        user_settings.PERMISSIONS: {user_settings.ALLOW: [f"{claude_code_protocol.POWERSHELL}({git_args.GIT} *)"]}
    }
    assert rules.allow_prefixes(settings) == ()


def test_must_skip_an_exact_rule() -> None:
    settings = {
        user_settings.PERMISSIONS: {user_settings.ALLOW: [f"{claude_code_protocol.POWERSHELL}({line(word(), word())})"]}
    }
    assert rules.allow_prefixes(settings) == ()


def test_must_skip_a_bare_wildcard_rule() -> None:
    settings = {user_settings.PERMISSIONS: {user_settings.ALLOW: [f"{claude_code_protocol.POWERSHELL}(*)"]}}
    assert rules.allow_prefixes(settings) == ()


def test_must_read_no_prefix_from_settings_with_no_permissions() -> None:
    assert rules.allow_prefixes({}) == ()


def test_must_read_no_prefix_from_settings_that_are_no_object() -> None:
    assert rules.allow_prefixes([]) == ()


def test_must_read_no_prefix_from_an_allow_that_is_no_list() -> None:
    settings = {user_settings.PERMISSIONS: {user_settings.ALLOW: f"{claude_code_protocol.POWERSHELL}({word()} *)"}}
    assert rules.allow_prefixes(settings) == ()


def test_control_a_command_an_intent_rule_refuses_reads_no_prefix() -> None:
    bench = Bench()
    bench.decide(line(git_args.GIT, rules.COMMIT))
    assert bench.prefix_reads == []


def test_control_a_command_a_shape_rule_refuses_reads_no_prefix() -> None:
    bench = Bench()
    bench.decide(line(word(), PIPE, word()))
    assert bench.prefix_reads == []


def test_must_read_the_prefixes_once_when_a_command_reaches_the_tail() -> None:
    bench = Bench()
    bench.decide(line(word(), word()))
    assert bench.prefix_reads == [bench.prefixes]


def test_control_a_command_that_removes_no_worktree_reads_no_audit_folder() -> None:
    bench = Bench()
    bench.decide(line(word(), word()), generated.session_id(), folder(word()))
    assert bench.audit_reads == []
