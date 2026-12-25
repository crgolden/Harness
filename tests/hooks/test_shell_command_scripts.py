import pytest

from harness.hooks import shell_command_rules as rules
from harness.shared import claude_temp, env_names, git_args, python_args, text_lines
from harness.testing import generated
from tests import picks
from tests.hooks.shell_bench import Bench, UnreadableFiles, option, prefix_of, single_quoted
from tests.words import folder, line, quoted, word

ASSIGN = " = "
OPEN_BLOCK = "{"
CLOSE_BLOCK = "}"
SEMICOLON = ";"
OPEN_LIST = "["
CLOSE_LIST = "]"
COMMA = ", "
VARIABLE = "$"
COMMENT = "#"


def run_ps1(path: str) -> str:
    return line(rules.PWSH_FILE, quoted(path))


def run_py(path: str, *options: str) -> str:
    return line(rules.PYTHON, *options, quoted(path))


def commit_line() -> str:
    return line(git_args.GIT, rules.DIRECTORY_OPTION, quoted(folder(word())), rules.COMMIT, word())


def body_refusal(reason: str, path: str) -> str:
    advice = rules.EXEMPT_ADVICE.format(variable=env_names.HARNESS_GIT_WRITE_DATA)
    return reason + rules.SCRIPT_FOUND.format(script=path) + advice


def install_line() -> str:
    return line(picks.first(rules.INSTALL_CMDLETS), option(), word())


def approved(prefix: str) -> tuple[str, str, int]:
    return rules.ALLOW, rules.PREFIX_REASON.format(prefix=prefix.strip()), rules.PASSED


def test_must_refuse_a_ps1_whose_body_commits_naming_the_script() -> None:
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [VARIABLE + word() + ASSIGN + word(), commit_line()])
    assert bench.decide(run_ps1(path)) == (rules.DENY, body_refusal(rules.COMMIT_REASON, path), rules.DENIED)


def test_must_refuse_a_py_whose_body_pushes_through_an_argument_list() -> None:
    bench = Bench()
    call = word() + OPEN_LIST + COMMA.join([quoted(git_args.GIT), quoted(rules.PUSH)]) + CLOSE_LIST
    path = bench.script(generated.file_name(rules.EXE), [call])
    assert bench.decide(run_py(path)) == (rules.DENY, body_refusal(rules.COMMIT_REASON, path), rules.DENIED)


def test_must_refuse_a_py_behind_a_flag_cluster() -> None:
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [commit_line()])
    command = run_py(path, "-" + generated.uppercase_token())
    assert picks.second(bench.decide(command)) == body_refusal(rules.COMMIT_REASON, path)


def test_must_refuse_a_py_behind_an_option_and_its_value() -> None:
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [commit_line()])
    command = run_py(path, picks.second(rules.PYTHON_OPTIONS_WITH_VALUE), word())
    assert picks.second(bench.decide(command)) == body_refusal(rules.COMMIT_REASON, path)


def test_must_refuse_a_py_behind_a_glued_option_value() -> None:
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [commit_line()])
    command = run_py(path, picks.first(rules.PYTHON_OPTIONS_WITH_VALUE) + word())
    assert picks.second(bench.decide(command)) == body_refusal(rules.COMMIT_REASON, path)


@pytest.mark.parametrize("python_long_options_with_value", rules.PYTHON_LONG_OPTIONS_WITH_VALUE)
def test_must_refuse_a_py_behind_a_long_option_and_its_value(python_long_options_with_value: str) -> None:
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [commit_line()])
    command = run_py(path, python_long_options_with_value, word())
    assert picks.second(bench.decide(command)) == body_refusal(rules.COMMIT_REASON, path)


def test_must_refuse_a_py_behind_two_flags() -> None:
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [commit_line()])
    command = run_py(path, "-" + generated.uppercase_token(), "-" + generated.uppercase_token())
    assert picks.second(bench.decide(command)) == body_refusal(rules.COMMIT_REASON, path)


def test_must_refuse_a_script_naming_the_stop_hook_state() -> None:
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [line(word(), folder(claude_temp.CLAUDE_STOP_HOOK))])
    assert picks.second(bench.decide(run_ps1(path))) == body_refusal(rules.STOP_HOOK_STATE_REASON, path)


def test_control_an_innocuous_py_behind_a_flag_is_approved() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PYTHON)])
    path = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    assert bench.decide(run_py(path, "-" + generated.uppercase_token())) == approved(rules.PYTHON)


def test_control_an_innocuous_ps1_reading_git_is_approved() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    read = line(
        git_args.GIT, rules.DIRECTORY_OPTION, single_quoted(folder(word())), picks.first(rules.READONLY_SUBCOMMANDS)
    )
    path = bench.script(generated.file_name(rules.EXE), [line(rules.SET_LOCATION, single_quoted(folder(word()))), read])
    assert bench.decide(run_ps1(path)) == approved(rules.PWSH_FILE)


def test_control_a_script_listed_as_test_data_is_approved() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    path = bench.script(generated.file_name(rules.EXE), [single_quoted(commit_line())])
    bench.data_paths.add(path)
    assert bench.decide(run_ps1(path)) == approved(rules.PWSH_FILE)


def test_must_refuse_the_same_body_when_the_script_is_not_listed() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    path = bench.script(generated.file_name(rules.EXE), [single_quoted(commit_line())])
    assert bench.decide(run_ps1(path)) == (rules.DENY, body_refusal(rules.COMMIT_REASON, path), rules.DENIED)


def test_must_refuse_an_unlisted_script_whatever_line_its_body_carries() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    path = bench.script(generated.file_name(rules.EXE), [line(COMMENT, word(), word()), commit_line()])
    assert picks.first(bench.decide(run_ps1(path))) == rules.DENY


def test_must_refuse_a_skill_call_whose_mapped_script_commits() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PYTHON)])
    mapped = bench.script(generated.file_name(rules.EXE), [commit_line()])
    bootstrap = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    bench.maps[bootstrap] = run_ps1(mapped)
    assert bench.decide(line(run_py(bootstrap), word())) == (
        rules.DENY,
        body_refusal(rules.COMMIT_REASON, mapped),
        rules.DENIED,
    )


def test_must_ask_the_map_for_the_called_script_and_its_arguments() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PYTHON)])
    bootstrap = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    action, argument = word(), word()
    bench.decide(line(run_py(bootstrap), action, quoted(argument)))
    assert bench.mapped_asks == [(bootstrap, (action, argument))]


def test_must_refuse_a_skill_call_mapped_to_a_git_write_itself() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PYTHON)])
    bootstrap = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    bench.maps[bootstrap] = commit_line()
    assert bench.decide(line(run_py(bootstrap), word())) == (rules.DENY, rules.COMMIT_REASON, rules.DENIED)


def test_control_a_skill_call_mapped_to_an_innocuous_script_is_judged_as_its_own_command() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PYTHON)])
    mapped = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    bootstrap = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    bench.maps[bootstrap] = run_ps1(mapped)
    assert bench.decide(line(run_py(bootstrap), word())) == approved(rules.PYTHON)


def test_control_a_skill_call_mapped_to_a_listed_script_is_approved() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PYTHON)])
    mapped = bench.script(generated.file_name(rules.EXE), [commit_line()])
    bootstrap = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    bench.maps[bootstrap] = run_ps1(mapped)
    bench.data_paths.add(mapped)
    assert bench.decide(line(run_py(bootstrap), word())) == approved(rules.PYTHON)


def test_must_never_map_a_mapped_command_again() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PYTHON)])
    second = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    first = bench.script(generated.file_name(rules.EXE), [line(word(), quoted(word()))])
    bench.maps[first] = line(run_py(second), word())
    bench.maps[second] = commit_line()
    bench.decide(line(run_py(first), word()))
    assert [path for path, _ in bench.mapped_asks] == [first]


def test_control_a_script_that_does_not_exist_is_judged_by_its_command_alone() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    path = folder(generated.file_name(rules.EXE))
    assert bench.decide(run_ps1(path)) == approved(rules.PWSH_FILE)


def test_must_record_a_script_it_cannot_read_and_judge_its_command_alone() -> None:
    files = UnreadableFiles()
    bench = Bench(files=files, prefixes=[prefix_of(rules.PWSH_FILE)])
    path = bench.script(generated.file_name(rules.EXE), [commit_line()])
    assert bench.decide(run_ps1(path)) == approved(rules.PWSH_FILE)
    assert [type(error) for error in bench.errors] == [PermissionError]


def test_must_refuse_a_sessions_own_script_installing_a_module() -> None:
    bench = Bench()
    installing = install_line()
    path = bench.script(generated.file_name(rules.EXE), [installing])
    reason = rules.SCRIPT_INSTALL_REASON.format(script=path, call=installing)
    assert bench.decide(run_ps1(path)) == (rules.DENY, reason, rules.DENIED)
    assert bench.asked == [path]


def test_control_a_reviewed_script_that_installs_is_approved() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    path = bench.script(generated.file_name(rules.EXE), [install_line()])
    bench.reviewed_paths.add(path)
    assert bench.decide(run_ps1(path)) == approved(rules.PWSH_FILE)


def test_control_a_script_naming_an_install_in_a_string_asks_nothing_and_is_approved() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    path = bench.script(generated.file_name(rules.EXE), [line(word(), single_quoted(install_line()))])
    assert bench.decide(run_ps1(path)) == approved(rules.PWSH_FILE)
    assert bench.asked == []


def test_must_refuse_a_sessions_own_py_installing_through_an_argument_list() -> None:
    bench = Bench()
    call = word() + OPEN_LIST + COMMA.join([single_quoted(rules.PIP), single_quoted(rules.INSTALL), quoted(word())])
    path = bench.script(generated.file_name(rules.EXE), [call + CLOSE_LIST])
    assert picks.first(bench.decide(run_py(path))) == rules.DENY


def test_must_refuse_a_script_line_writing_the_shared_stash_stack() -> None:
    session = generated.session_id()
    bench = Bench()
    path = bench.script(generated.file_name(rules.EXE), [line(git_args.GIT, rules.STASH)])
    found = rules.STACK_WRITE.format(words=rules.BARE_STASH)
    reason = rules.STASH_REASON.format(found=found, session=session) + rules.SCRIPT_FOUND.format(script=path)
    assert bench.decide(run_ps1(path), session) == (rules.DENY, reason, rules.DENIED)


def test_control_a_script_line_is_judged_by_the_stash_rule_only_for_a_known_session() -> None:
    bench = Bench(prefixes=[prefix_of(rules.PWSH_FILE)])
    path = bench.script(generated.file_name(rules.EXE), [line(git_args.GIT, rules.STASH)])
    assert bench.decide(run_ps1(path)) == approved(rules.PWSH_FILE)


def test_must_find_an_install_cmdlet_at_the_start_of_a_line() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(text_lines.LINE_END.join([word(), install_line()]))


def test_must_find_an_install_cmdlet_inside_a_block() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(line(word(), OPEN_BLOCK, install_line(), CLOSE_BLOCK))


def test_must_find_an_install_after_a_semicolon() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(VARIABLE + word() + ASSIGN + word() + SEMICOLON + " " + install_line())


def test_must_find_an_install_assigned() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(VARIABLE + word() + ASSIGN + line(picks.last(rules.INSTALL_CMDLETS), word()))


def test_must_find_a_pip_install_through_the_interpreter() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(
        line(rules.PYTHON, python_args.MODULE_OPTION, rules.PIP, rules.INSTALL, word())
    )


def test_must_find_a_global_npm_install() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(
        line(rules.NPM, picks.first(rules.NPM_INSTALLS), picks.first(rules.NPM_GLOBAL_FLAGS), word())
    )


def test_must_find_a_global_npm_install_spelled_short_and_long() -> None:
    command = line(rules.NPM, picks.second(rules.NPM_INSTALLS), word(), picks.second(rules.NPM_GLOBAL_FLAGS))
    assert rules.RE_SCRIPT_INSTALL.search(command)


def test_must_find_a_package_manager_install() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(line(picks.first(rules.PACKAGE_MANAGERS), rules.INSTALL, option(), word()))


def test_must_find_the_last_package_manager_install() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(line(picks.last(rules.PACKAGE_MANAGERS), rules.INSTALL, word()))


def test_control_a_local_npm_install_installs_nothing() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(line(rules.NPM, picks.first(rules.NPM_INSTALLS))) is None


def test_control_an_install_named_in_a_string_installs_nothing() -> None:
    assert rules.RE_SCRIPT_INSTALL.search(line(word(), single_quoted(install_line()))) is None
