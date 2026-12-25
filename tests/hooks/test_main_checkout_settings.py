import json
import os

from harness.hooks import main_checkout_check as check
from harness.shared import claude_code_protocol, session_home, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, generated_environ
from tests.words import drive


class Settings:
    def __init__(self) -> None:
        folder = os.path.join(drive(), generated.lowercase_token())
        self.path = os.path.join(folder, workspace_names.SETTINGS_JSON)
        self.section, self.value, self.command = (
            generated.lowercase_token(),
            generated.lowercase_token(),
            generated.text(),
        )
        self.env = {generated.uppercase_token(): self.value}
        hook = {generated.lowercase_token(): self.command}
        hooks = {generated.repo_name(): [hook]}
        self.text = json.dumps({self.section: self.env, check.HOOKS_KEY: hooks})
        self.files = FakeFiles({self.path: self.text})
        self.environ = generated_environ(self.files)

    def edit(self, old: str, new: str, path: str | None = None) -> str | None:
        tool_input = {
            claude_code_protocol.FILE_PATH: path or self.path,
            claude_code_protocol.OLD_STRING: old,
            claude_code_protocol.NEW_STRING: new,
        }
        return check.hook_change(
            claude_code_protocol.EDIT, tool_input, self.path, files=self.files, environ=self.environ
        )

    def write(self, content: str) -> str | None:
        tool_input = {claude_code_protocol.FILE_PATH: self.path, claude_code_protocol.CONTENT: content}
        return check.hook_change(
            claude_code_protocol.WRITE, tool_input, self.path, files=self.files, environ=self.environ
        )


def test_must_block_an_edit_that_changes_the_hooks_block() -> None:
    settings = Settings()
    found = settings.edit(json.dumps(settings.command), json.dumps(generated.text()))
    assert found == check.CHANGED_THE_HOOKS_BLOCK_OF_SETTINGS_JSON


def test_must_block_a_write_that_removes_the_hooks_block() -> None:
    settings = Settings()
    assert (
        settings.write(json.dumps({settings.section: settings.env})) == check.CHANGED_THE_HOOKS_BLOCK_OF_SETTINGS_JSON
    )


def test_must_block_a_write_that_leaves_settings_json_unparsable() -> None:
    settings = Settings()
    assert settings.write(settings.text.removesuffix(picks.last(settings.text))) == check.MADE_UNPARSABLE


def test_control_an_edit_that_leaves_the_hooks_block_alone_is_no_change() -> None:
    settings = Settings()
    assert settings.edit(json.dumps(settings.value), json.dumps(generated.lowercase_token())) is None


def test_control_the_same_hooks_edit_to_another_file_is_no_change() -> None:
    settings = Settings()
    other = os.path.join(os.path.dirname(settings.path), generated.file_name(session_home.JSON_SUFFIX))
    assert settings.edit(json.dumps(settings.command), json.dumps(generated.text()), other) is None
