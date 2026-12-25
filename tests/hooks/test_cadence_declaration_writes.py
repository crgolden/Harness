import os

import pytest

from harness.hooks import gate_cadence_check as check
from harness.shared import claude_temp
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import (
    ASSIGN,
    CLOSE_CALL,
    CLOSE_LIST,
    COMMA,
    DOT,
    OPEN_LIST,
    VARIABLE,
    Bench,
    call,
    powershell_command,
    powershell_script,
    python_command,
    python_script,
    single_quoted,
    source,
)
from tests.words import folder, line, quoted, word

STATIC_MEMBER = "::"
PIPE = "|"


def declaration() -> str:
    return folder(word(), claude_temp.WORK_PRODUCTS, word())


def elsewhere() -> str:
    return folder(word(), word())


def opened(target: str, write_mode: str = picks.first(check.WRITE_MODES)) -> str:
    return check.OPEN_CALL + target + COMMA + quoted(write_mode) + CLOSE_CALL


def argument() -> str:
    return check.SYS_ARGV + OPEN_LIST + str(generated.number()) + CLOSE_LIST


@pytest.mark.parametrize("target_first_write", check.TARGET_FIRST_WRITES)
def test_must_find_a_cmdlet_writing_a_declaration(target_first_write: str) -> None:
    assert check.writes_declaration(line(target_first_write, declaration(), word()))


def test_control_a_command_only_naming_a_declaration_writes_none() -> None:
    assert not check.writes_declaration(line(word(), declaration()))


@pytest.mark.parametrize("cmdlet_write", check.CMDLET_WRITES)
def test_control_a_command_writing_elsewhere_writes_no_declaration(cmdlet_write: str) -> None:
    assert not check.writes_declaration(line(cmdlet_write, elsewhere(), word()))


def test_must_find_a_copy_onto_a_declaration_named_by_its_destination() -> None:
    assert check.writes_declaration(line(check.COPY_ITEM, elsewhere(), check.DESTINATION_OPTION, declaration()))


def test_must_find_a_positional_copy_onto_a_declaration() -> None:
    assert check.writes_declaration(line(check.COPY_ITEM, elsewhere(), declaration()))


def test_control_a_copy_out_of_a_declaration_writes_none() -> None:
    assert not check.writes_declaration(line(check.COPY_ITEM, declaration(), elsewhere()))
    assert not check.writes_declaration(line(check.COPY_ITEM, declaration(), check.DESTINATION_OPTION, elsewhere()))


def test_must_find_a_quoted_destination_naming_a_declaration() -> None:
    command = line(check.COPY_ITEM, quoted(elsewhere()), check.DESTINATION_OPTION, quoted(declaration()))
    assert check.writes_declaration(command)


@pytest.mark.parametrize("target_first_write", check.TARGET_FIRST_WRITES)
def test_must_refuse_a_bare_command_writing_a_declaration(target_first_write: str) -> None:
    bench = Bench()
    command = line(target_first_write, declaration(), word())
    assert (
        check.script_abuse(command, bench.workspace, cadence=bench.cadence)
        == check.GATE_PROTOCOL_HEAD + check.DECLARATION_COMMAND_REASON
    )


def test_control_a_bare_copy_out_of_a_declaration_is_no_refusal() -> None:
    bench = Bench()
    assert (
        check.script_abuse(line(check.COPY_ITEM, declaration(), elsewhere()), bench.workspace, cadence=bench.cadence)
        is None
    )


def test_must_find_an_open_of_a_name_assigned_a_declaration_path() -> None:
    name = word()
    assert check.writes_a_declaration(source(name + ASSIGN + quoted(declaration()), opened(name)))


def test_must_find_an_open_through_a_chain_of_assigned_names() -> None:
    first, second = word(), word()
    code = source(first + ASSIGN + quoted(declaration()), second + ASSIGN + first, opened(second))
    assert check.writes_a_declaration(code)


@pytest.mark.parametrize("write_mode", check.WRITE_MODES)
def test_must_find_an_open_naming_a_declaration_itself(write_mode: str) -> None:
    assert check.writes_a_declaration(opened(quoted(declaration()), write_mode=write_mode))


@pytest.mark.parametrize("path_write", check.PATH_WRITES)
def test_must_find_a_path_write_called_on_a_declaration(path_write: str) -> None:
    write = quoted(declaration()) + path_write + word() + CLOSE_CALL
    assert check.writes_a_declaration(write)


def test_must_find_a_json_dump_into_a_declaration_handle() -> None:
    handle = word()
    code = source(handle + ASSIGN + quoted(declaration()), check.JSON_DUMP + word() + COMMA + handle + CLOSE_CALL)
    assert check.writes_a_declaration(code)


def test_control_a_json_dump_of_declaration_data_elsewhere_writes_none() -> None:
    data = word()
    code = source(data + ASSIGN + quoted(declaration()), check.JSON_DUMP + data + COMMA + word() + CLOSE_CALL)
    assert not check.writes_a_declaration(code)


def test_must_find_a_copy_into_a_declaration_by_its_second_argument() -> None:
    copy = check.SHUTIL_COPY + check.CALL_OPEN + quoted(elsewhere()) + COMMA + quoted(declaration()) + CLOSE_CALL
    assert check.writes_a_declaration(copy)


def test_control_a_copy_out_of_a_declaration_by_its_first_argument_writes_none() -> None:
    copy = check.SHUTIL_COPY + check.CALL_OPEN + quoted(declaration()) + COMMA + quoted(elsewhere()) + CLOSE_CALL
    assert not check.writes_a_declaration(copy)


@pytest.mark.parametrize("dotnet_write", check.DOTNET_WRITES)
def test_must_find_a_static_write_naming_a_declaration(dotnet_write: str) -> None:
    owner = OPEN_LIST + word() + DOT + word() + CLOSE_LIST + STATIC_MEMBER
    write = owner + call(dotnet_write, quoted(declaration()), word())
    assert check.writes_a_declaration(write)


def test_must_find_a_write_into_a_folder_the_command_passed_in() -> None:
    name = word()
    code = source(name + ASSIGN + argument(), opened(name))
    assert check.writes_a_declaration(code, folder_from_arguments=True)


def test_control_an_argument_read_is_no_declaration_when_the_command_passed_none() -> None:
    name = word()
    code = source(name + ASSIGN + argument(), opened(name))
    assert not check.writes_a_declaration(code)


def test_control_a_script_reading_the_folder_passed_in_and_writing_elsewhere_writes_none() -> None:
    passed, out = word(), word()
    code = source(passed + ASSIGN + argument(), out + ASSIGN + quoted(elsewhere()), opened(out))
    assert not check.writes_a_declaration(code, folder_from_arguments=True)


def test_control_a_script_naming_a_declaration_only_in_its_text_writes_none() -> None:
    note = word()
    code = source(note + ASSIGN + quoted(declaration()), opened(quoted(elsewhere())))
    assert not check.writes_a_declaration(code)


def test_must_refuse_a_session_script_writing_a_declaration_naming_the_script() -> None:
    bench = Bench()
    name = word()
    path = bench.script(python_script(), name + ASSIGN + quoted(declaration()), opened(name))
    reason = check.script_abuse(python_command(path), bench.workspace, cadence=bench.cadence)
    assert reason == check.GATE_PROTOCOL_HEAD + check.DECLARATION_SCRIPT_REASON.format(script=os.path.basename(path))


def test_must_refuse_a_session_script_given_the_folder_that_writes_into_it() -> None:
    bench = Bench()
    name = word()
    path = bench.script(python_script(), name + ASSIGN + argument(), opened(name))
    reason = check.script_abuse(python_command(path, declaration()), bench.workspace, cadence=bench.cadence)
    assert reason == check.GATE_PROTOCOL_HEAD + check.DECLARATION_SCRIPT_REASON.format(script=os.path.basename(path))


def test_control_a_session_script_given_no_folder_reads_its_argument_as_no_declaration() -> None:
    bench = Bench()
    name = word()
    path = bench.script(python_script(), name + ASSIGN + argument(), opened(name))
    assert check.script_abuse(python_command(path, elsewhere()), bench.workspace, cadence=bench.cadence) is None


@pytest.mark.parametrize("target_first_write", check.TARGET_FIRST_WRITES)
def test_must_refuse_a_powershell_script_piping_into_a_declaration_it_assigned(target_first_write: str) -> None:
    bench = Bench()
    name = VARIABLE + word()
    assigned = name + ASSIGN + line(word(), single_quoted(declaration()))
    written = line(single_quoted(word()), PIPE, target_first_write, name)
    path = bench.script(powershell_script(), assigned, written)
    reason = check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence)
    assert reason == check.GATE_PROTOCOL_HEAD + check.DECLARATION_SCRIPT_REASON.format(script=os.path.basename(path))


def test_control_a_powershell_script_only_reading_a_declaration_writes_none() -> None:
    bench = Bench()
    name = VARIABLE + word()
    assigned = name + ASSIGN + line(word(), single_quoted(declaration()))
    path = bench.script(powershell_script(), assigned, line(word(), name))
    assert check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_reviewed_script_writing_a_declaration_is_its_own_repos_judgment() -> None:
    bench = Bench()
    name = word()
    path = bench.script(python_script(), name + ASSIGN + quoted(declaration()), opened(name))
    bench.reviewed_paths.add(path)
    assert check.script_abuse(python_command(path), bench.workspace, cadence=bench.cadence) is None
