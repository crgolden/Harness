import os

from harness.shared import data_scripts, session_home, workspace_names
from harness.testing import generated
from tests.words import folder, word


def setting(*names: str) -> str:
    return os.pathsep.join(names)


def listing(variable: str, *names: str) -> dict[str, str]:
    return {session_home.WORKSPACE_VARIABLE: folder(word()), variable: setting(*names)}


def test_must_hold_a_script_the_setting_names_relative_to_the_workspace() -> None:
    variable = generated.uppercase_token()
    relative = os.path.join(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX))
    environ = listing(variable, relative)
    path = os.path.join(environ[session_home.WORKSPACE_VARIABLE], relative)
    assert data_scripts.holds(environ, variable, path) is True


def test_must_hold_a_script_named_by_its_relative_path_too() -> None:
    variable, relative = generated.uppercase_token(), os.path.join(word(), word())
    assert data_scripts.holds(listing(variable, word(), relative), variable, relative) is True


def test_control_a_script_whose_name_only_extends_a_listed_one_is_not_held() -> None:
    variable, relative = generated.uppercase_token(), os.path.join(word(), word())
    assert data_scripts.holds(listing(variable, relative), variable, relative + word()) is False


def test_control_a_script_the_setting_does_not_name_is_not_held() -> None:
    variable = generated.uppercase_token()
    assert data_scripts.holds(listing(variable, word()), variable, word()) is False


def test_control_no_setting_holds_nothing() -> None:
    environ = {session_home.WORKSPACE_VARIABLE: folder(word())}
    assert data_scripts.holds(environ, generated.uppercase_token(), word()) is False


def test_control_an_unknown_workspace_holds_nothing() -> None:
    variable, relative = generated.uppercase_token(), word()
    environ = {variable: relative}
    assert data_scripts.holds(environ, variable, relative) is False


def test_must_skip_blank_names_in_the_setting() -> None:
    variable, relative = generated.uppercase_token(), word()
    environ = listing(variable, generated.blank(), relative)
    workspace = environ[session_home.WORKSPACE_VARIABLE]
    assert data_scripts.listed_in(environ, variable, workspace) == {
        data_scripts.spelled(os.path.join(workspace, relative))
    }


def test_must_read_a_name_with_spaces_around_it() -> None:
    variable, relative = generated.uppercase_token(), word()
    environ = listing(variable, generated.blank() + relative + generated.blank())
    assert data_scripts.holds(environ, variable, relative) is True
