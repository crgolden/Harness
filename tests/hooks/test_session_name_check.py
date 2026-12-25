import json
import os

from harness.hooks import session_name_check as check
from harness.shared import claude_code_protocol, claude_temp, env_names, messages, session_home
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, narrowed
from tests.words import folder, line, word


class Registry:
    def __init__(self) -> None:
        self.workspace = folder(word())
        self.pattern = session_home.session_name_pattern(self.workspace)
        self.prefix = session_home.session_name_prefix(self.workspace)
        self.name = self.named(session_home.NAME_SUFFIX_LENGTH)
        self.first, self.second = generated.session_id(), generated.session_id()
        self.socket, self.host = word(), generated.host()
        self.folder = folder(word())
        pid_domain = check.PID_DOMAIN_SEPARATOR.join((word(), self.host))
        entries = [
            {
                claude_code_protocol.REGISTRY_SESSION_ID: self.first,
                claude_code_protocol.REGISTRY_NAME: self.name,
                claude_code_protocol.PID_DOMAIN: pid_domain,
                claude_code_protocol.REGISTRY_SOCKET: self.socket,
            },
            {
                claude_code_protocol.REGISTRY_SESSION_ID: self.second,
                claude_code_protocol.REGISTRY_NAME: self.name,
                claude_code_protocol.PID_DOMAIN: pid_domain,
            },
        ]
        texts = {self.entry_path(generated.file_name(session_home.JSON_SUFFIX)): json.dumps(entry) for entry in entries}
        texts[self.entry_path(generated.file_name(session_home.JSON_SUFFIX))] = generated.text()
        texts[self.entry_path(generated.file_name(session_home.JSON_SUFFIX + word()))] = json.dumps(
            picks.first(entries)
        )
        self.files = FakeFiles(texts)

    def named(self, length: int) -> str:
        return self.prefix + session_home.NAME_JOIN + generated.hex_token(length)

    def stranger(self) -> str:
        found = self.named(session_home.NAME_SUFFIX_LENGTH)
        return found if found != self.name else self.stranger()

    def entry_path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def judged(self, tool: str, tool_input: object) -> tuple[str, messages.Text | None]:
        return check.evaluate(tool, tool_input, self.folder, files=self.files, session_name=lambda: self.pattern)

    def send(self, recipient: str, message: str, summary: str | None = None) -> tuple[str, messages.Text | None]:
        tool_input = {
            check.RECIPIENT: recipient,
            claude_code_protocol.MESSAGE: message,
            check.SUMMARY: summary or generated.text(),
        }
        return self.judged(claude_code_protocol.SEND_MESSAGE, tool_input)

    def write(self, action: str, fields: dict[str, object]) -> tuple[str, messages.Text | None]:
        tool_input = {claude_code_protocol.ACTION: action, claude_code_protocol.ARTIFACT_URL: word()} | fields
        return self.judged(claude_code_protocol.ARTIFACT_DATA, tool_input)


def test_must_block_a_send_message_whose_text_names_a_session() -> None:
    registry = Registry()
    assert picks.first(registry.send(word(), line(registry.name, generated.text()))) == check.DENY


def test_must_block_a_send_message_addressed_to_a_session_name() -> None:
    registry = Registry()
    assert picks.first(registry.send(registry.name, generated.text())) == check.DENY


def test_must_block_a_name_only_in_the_summary() -> None:
    registry = Registry()
    assert picks.first(registry.send(word(), generated.text(), line(word(), registry.name))) == check.DENY


def test_must_block_a_name_in_capitals() -> None:
    registry = Registry()
    assert picks.first(registry.send(word(), registry.name.upper())) == check.DENY


def test_must_block_a_board_write_whose_data_names_a_session() -> None:
    registry = Registry()
    assert (
        picks.first(
            registry.write(
                claude_code_protocol.ARTIFACT_SET, {claude_code_protocol.DOCUMENT_DATA: {word(): registry.name}}
            )
        )
        == check.DENY
    )


def test_must_block_a_board_doc_id_opening_with_a_session_name() -> None:
    registry = Registry()
    doc_id = registry.name + session_home.NAME_JOIN + word()
    assert (
        picks.first(registry.write(claude_code_protocol.ARTIFACT_SET, {claude_code_protocol.DOC_ID: doc_id}))
        == check.DENY
    )


def test_must_block_an_update_naming_a_session() -> None:
    registry = Registry()
    assert (
        picks.first(
            registry.write(
                claude_code_protocol.ARTIFACT_UPDATE, {claude_code_protocol.DOCUMENT_DATA: {word(): registry.name}}
            )
        )
        == check.DENY
    )


def test_must_block_a_batch_write_naming_a_session() -> None:
    registry = Registry()
    writes = [{claude_code_protocol.DOCUMENT_DATA: {word(): line(word(), registry.name)}}]
    assert (
        picks.first(registry.write(claude_code_protocol.ARTIFACT_BATCH, {claude_code_protocol.WRITES: writes}))
        == check.DENY
    )


def test_must_block_a_str_replace_writing_a_session_name() -> None:
    registry = Registry()
    assert (
        picks.first(
            registry.write(
                claude_code_protocol.STR_REPLACE, {claude_code_protocol.NEW_STR: line(word(), registry.name)}
            )
        )
        == check.DENY
    )


def test_must_block_a_str_replace_matching_a_session_name() -> None:
    registry = Registry()
    assert picks.first(registry.write(claude_code_protocol.STR_REPLACE, {check.OLD_STR: registry.name})) == check.DENY


def test_must_block_a_push_naming_a_session() -> None:
    registry = Registry()
    push = {claude_code_protocol.MESSAGE: line(word(), registry.name)}
    assert picks.first(registry.judged(claude_code_protocol.PUSH_NOTIFICATION, push)) == check.DENY


def test_control_a_send_message_by_address_and_session_id_defers() -> None:
    registry = Registry()
    assert picks.first(registry.send(word(), registry.first)) == check.DEFER


def test_control_a_longer_suffix_is_no_session_name() -> None:
    registry = Registry()
    assert (
        picks.first(registry.send(word(), registry.named(session_home.NAME_SUFFIX_LENGTH + generated.count())))
        == check.DEFER
    )


def test_control_the_prefix_run_on_to_a_suffix_is_no_session_name() -> None:
    registry = Registry()
    assert (
        picks.first(registry.send(word(), registry.prefix + generated.hex_token(session_home.NAME_SUFFIX_LENGTH)))
        == check.DEFER
    )


def test_control_a_board_read_naming_a_session_defers() -> None:
    registry = Registry()
    assert (
        picks.first(
            registry.write(claude_code_protocol.ARTIFACT_QUERY, {claude_code_protocol.DOCUMENT_DATA: registry.name})
        )
        == check.DEFER
    )


def test_control_a_shell_command_naming_a_session_defers() -> None:
    registry = Registry()
    assert (
        picks.first(
            registry.judged(
                claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: line(word(), registry.name)}
            )
        )
        == check.DEFER
    )


def test_control_a_tool_the_check_does_not_judge_defers() -> None:
    registry = Registry()
    assert (
        picks.first(registry.judged(claude_code_protocol.READ, {claude_code_protocol.FILE_PATH: registry.name}))
        == check.DEFER
    )


def test_control_an_input_that_is_no_mapping_defers() -> None:
    registry = Registry()
    assert picks.first(registry.judged(claude_code_protocol.SEND_MESSAGE, registry.name)) == check.DEFER


def test_the_refusal_names_the_peer_address_its_registry_entry_records() -> None:
    registry = Registry()
    _, reason = registry.send(registry.name, generated.text())
    expected = check.ADDRESSED_ENTRY.format(session=registry.first, machine=registry.host, socket=registry.socket)
    assert expected in narrowed(reason, str)


def test_the_refusal_names_each_session_with_its_machine() -> None:
    registry = Registry()
    _, reason = registry.send(registry.name, generated.text())
    assert check.ENTRY.format(session=registry.second, machine=registry.host) in narrowed(reason, str)


def test_must_name_an_unknown_machine_for_an_entry_with_no_domain() -> None:
    session = generated.session_id()
    expected = check.ENTRY.format(session=session, machine=check.UNKNOWN_MACHINE)
    assert check.described({claude_code_protocol.REGISTRY_SESSION_ID: session}) == expected


def test_must_read_the_registry_under_home_when_no_profile_is_named() -> None:
    home = folder(word())
    expected = os.path.join(home, claude_temp.CLAUDE_FOLDER, claude_code_protocol.SESSIONS_FOLDER)
    assert check.registry_in({env_names.HOME: home}) == expected


def test_must_read_the_registry_under_claude_config_dir_when_it_is_set() -> None:
    config = folder(word())
    environ = {claude_code_protocol.CONFIG_DIR_ENV: config, env_names.HOME: folder(word())}
    assert check.registry_in(environ) == os.path.join(config, claude_code_protocol.SESSIONS_FOLDER)


def test_must_resolve_a_shared_name_to_every_parsable_json_entry_carrying_it() -> None:
    registry = Registry()
    found = check.registry_names(registry.folder, files=registry.files)
    assert sorted(found) == [registry.name.lower()]
    assert len(found[registry.name.lower()]) == len([registry.first, registry.second])


def test_control_a_missing_registry_folder_names_no_session() -> None:
    assert check.registry_names(folder(word()), files=FakeFiles()) == {}


def test_must_read_the_registry_under_the_profile_the_environment_names() -> None:
    profile = folder(word())
    expected = os.path.join(profile, claude_temp.CLAUDE_FOLDER, claude_code_protocol.SESSIONS_FOLDER)
    assert check.registry_in({env_names.USERPROFILE: profile}) == expected


def test_a_name_no_registry_entry_carries_is_reported_as_such() -> None:
    registry = Registry()
    stranger = registry.stranger()
    _, reason = registry.send(stranger, generated.text())
    assert check.RESOLVED.format(name=stranger.lower(), sessions=check.NO_LIVE_SESSION) in narrowed(reason, str)
