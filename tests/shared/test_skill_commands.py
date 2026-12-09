import json
import os

from harness.shared import env_names, plain_words, session_home, skill_commands, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles


class Map:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.workspace = self.files.temp
        self.relative = generated.file_name(session_home.JSON_SUFFIX)
        self.skill, self.action = generated.lowercase_token(), generated.lowercase_token()
        self.command = [generated.lowercase_token(), generated.lowercase_token()]
        self.environ = {
            session_home.WORKSPACE_VARIABLE: self.workspace,
            env_names.HARNESS_SKILL_COMMANDS: self.relative,
        }

    def write_text(self, text: str) -> None:
        self.files.write_text(os.path.join(self.workspace, self.relative), text)

    def write(self, document: object) -> None:
        self.write_text(json.dumps(document))

    def resolve(self, *arguments: str) -> skill_commands.Resolved:
        return skill_commands.resolve(self.skill, self.action, arguments, self.environ, self.files)

    def not_configured(self) -> skill_commands.Refused:
        return skill_commands.Refused(
            skill_commands.NOT_CONFIGURED.format(
                skill=self.skill, action=self.action, variable=env_names.HARNESS_SKILL_COMMANDS
            )
        )


def test_must_run_the_mapped_command_with_the_skills_arguments_in_the_workspace() -> None:
    mapped = Map()
    mapped.write({mapped.skill: {mapped.action: mapped.command}})
    argument = generated.lowercase_token()
    assert mapped.resolve(argument) == skill_commands.Runnable([*mapped.command, argument], mapped.workspace)


def test_must_read_a_map_opening_with_a_byte_order_mark() -> None:
    mapped = Map()
    mapped.write_text(plain_words.BYTE_ORDER_MARK + json.dumps({mapped.skill: {mapped.action: mapped.command}}))
    assert mapped.resolve() == skill_commands.Runnable(mapped.command, mapped.workspace)


def test_must_refuse_when_no_map_is_named() -> None:
    mapped = Map()
    del mapped.environ[env_names.HARNESS_SKILL_COMMANDS]
    assert mapped.resolve() == mapped.not_configured()


def test_must_refuse_an_action_the_map_lacks() -> None:
    mapped = Map()
    mapped.write({mapped.skill: {generated.lowercase_token(): mapped.command}})
    assert mapped.resolve() == mapped.not_configured()


def test_must_refuse_a_skill_the_map_lacks() -> None:
    mapped = Map()
    mapped.write({generated.lowercase_token(): {mapped.action: mapped.command}})
    assert mapped.resolve() == mapped.not_configured()


def test_must_refuse_a_map_that_cannot_be_read() -> None:
    mapped = Map()
    assert isinstance(mapped.resolve(), skill_commands.Refused)


def test_must_refuse_a_map_that_is_no_json() -> None:
    mapped = Map()
    mapped.write_text(generated.text())
    assert isinstance(mapped.resolve(), skill_commands.Refused)


def test_must_refuse_a_command_that_is_no_list_of_words() -> None:
    mapped = Map()
    value = generated.text()
    mapped.write({mapped.skill: {mapped.action: value}})
    path = os.path.join(mapped.workspace, mapped.relative)
    expected = skill_commands.NOT_A_COMMAND.format(
        path=path, skill=mapped.skill, action=mapped.action, value=json.dumps(value)
    )
    assert mapped.resolve() == skill_commands.Refused(expected)


def test_must_refuse_a_command_holding_a_blank_word() -> None:
    mapped = Map()
    mapped.write({mapped.skill: {mapped.action: [*mapped.command, generated.blank()]}})
    assert isinstance(mapped.resolve(), skill_commands.Refused)


def test_must_refuse_an_empty_command() -> None:
    mapped = Map()
    mapped.write({mapped.skill: {mapped.action: []}})
    assert isinstance(mapped.resolve(), skill_commands.Refused)


def test_must_refuse_when_the_workspace_is_unknown() -> None:
    mapped = Map()
    del mapped.environ[session_home.WORKSPACE_VARIABLE]
    assert isinstance(mapped.resolve(), skill_commands.Refused)


def bootstrap_of(skill: str, *, scripts: str = workspace_names.SCRIPTS_FOLDER) -> str:
    return os.path.join(
        generated.lowercase_token(), workspace_names.SKILLS_FOLDER, skill, scripts, skill_commands.BOOTSTRAP
    )


def test_must_name_the_skill_a_bootstrap_runs() -> None:
    skill = generated.lowercase_token()
    assert skill_commands.bootstrap_skill(bootstrap_of(skill)) == skill


def test_control_a_bootstrap_outside_a_scripts_folder_names_no_skill() -> None:
    skill, folder = generated.lowercase_token(), generated.lowercase_token()
    assert skill_commands.bootstrap_skill(bootstrap_of(skill, scripts=folder)) is None


def test_control_a_bootstrap_outside_a_skills_folder_names_no_skill() -> None:
    path = os.path.join(
        generated.lowercase_token(),
        generated.lowercase_token(),
        generated.lowercase_token(),
        workspace_names.SCRIPTS_FOLDER,
        skill_commands.BOOTSTRAP,
    )
    assert skill_commands.bootstrap_skill(path) is None


def test_control_another_script_in_a_skills_scripts_folder_names_no_skill() -> None:
    folder = os.path.dirname(bootstrap_of(generated.lowercase_token()))
    path = os.path.join(folder, generated.file_name(workspace_names.PYTHON_SUFFIX))
    assert skill_commands.bootstrap_skill(path) is None


def test_must_anchor_a_relative_script_word_in_the_workspace() -> None:
    workspace, script = generated.lowercase_token(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)
    assert skill_commands.anchored(script, workspace) == os.path.join(workspace, script)


def test_control_a_word_that_names_no_script_is_kept() -> None:
    word = generated.lowercase_token()
    assert skill_commands.anchored(word, generated.lowercase_token()) == word


def test_must_quote_a_word_holding_whitespace() -> None:
    word = generated.lowercase_token() + plain_words.SPACE + generated.lowercase_token()
    assert skill_commands.quoted(word) == skill_commands.QUOTE + word + skill_commands.QUOTE


def test_must_give_the_command_a_skill_call_maps_to_with_its_script_in_the_workspace() -> None:
    mapped = Map()
    script = generated.file_name(workspace_names.PYTHON_SUFFIX)
    mapped.write({mapped.skill: {mapped.action: [*mapped.command, script]}})
    argument = generated.lowercase_token()
    found = skill_commands.mapped_command(
        bootstrap_of(mapped.skill), [mapped.action, argument], mapped.environ, mapped.files
    )
    words = [*mapped.command, os.path.join(mapped.workspace, script), argument]
    assert found == skill_commands.WORD_JOIN.join(words)


def test_control_a_skill_call_with_no_action_maps_to_nothing() -> None:
    mapped = Map()
    mapped.write({mapped.skill: {mapped.action: mapped.command}})
    assert skill_commands.mapped_command(bootstrap_of(mapped.skill), [], mapped.environ, mapped.files) is None


def test_control_a_refused_skill_call_maps_to_nothing() -> None:
    mapped = Map()
    found = skill_commands.mapped_command(bootstrap_of(mapped.skill), [mapped.action], mapped.environ, mapped.files)
    assert found is None


def test_control_a_script_that_is_no_bootstrap_maps_to_nothing() -> None:
    mapped = Map()
    mapped.write({mapped.skill: {mapped.action: mapped.command}})
    path = generated.file_name(workspace_names.PYTHON_SUFFIX)
    assert skill_commands.mapped_command(path, [mapped.action], mapped.environ, mapped.files) is None
