import json
import os
from collections import defaultdict
from collections.abc import Iterator
from typing import NamedTuple

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.config_audit import find_config_readers as readers
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

WORKFLOW = os.path.join(workspace_names.GITHUB_FOLDER, workspace_names.WORKFLOWS_FOLDER)
WORKFLOW_ENV_BLOCK = """jobs:
  {job}:
    env:
      {key}: {value}"""
WORKFLOW_WITH_BLOCK = """    with:
      {key}: {value}"""
ASSIGN, STATEMENT_END, MEMBER, ARGUMENT_JOIN = " = ", ";", ".", ", "
OPEN_CALL, CLOSE_CALL, OPEN_KEY, CLOSE_KEY, OPEN_TYPE, CLOSE_TYPE = "(", ")", "[", "]", "<", ">"
OPEN_OBJECT, EXPRESSION_OPEN, EXPRESSION_CLOSE, EMPTY_TEST, NAME_JOIN = "{", " ${{ ", " }}", " != ''", "_"
WORKFLOW_STEP_ITEM = "- "
MAPPING_SEPARATOR = ": "
KEYWORD = "="
OR = " || "


def single(text: str) -> str:
    return plain_words.APOSTROPHE + text + plain_words.APOSTROPHE


def double(text: str) -> str:
    return plain_words.DOUBLE_QUOTE + text + plain_words.DOUBLE_QUOTE


def called(function: str, *arguments: str) -> str:
    return function + OPEN_CALL + ARGUMENT_JOIN.join(arguments) + CLOSE_CALL


def member(*names: str) -> str:
    return MEMBER.join(names)


def configuration_index(name: str, key: str) -> str:
    return name + ASSIGN + readers.CONFIGURATION + OPEN_KEY + double(key) + CLOSE_KEY + STATEMENT_END


def get_value(name: str, key: str) -> str:
    generic = readers.GET_VALUE + OPEN_TYPE + token() + CLOSE_TYPE
    return name + ASSIGN + member(token(), called(generic, double(key))) + STATEMENT_END


def bind_configuration(bound: str, key: str) -> str:
    options = called(token() + OPEN_TYPE + bound + CLOSE_TYPE)
    return member(token(), options, called(readers.BIND_CONFIGURATION, double(key))) + STATEMENT_END


def section_binding(name: str, key: str) -> str:
    return name + ASSIGN + called(readers.SECTION_BINDING + OPEN_TYPE + key + CLOSE_TYPE, token()) + STATEMENT_END


def trigger_connection(queue: str, key: str) -> str:
    return OPEN_KEY + called(token(), double(queue), readers.CONNECTION + ASSIGN + double(key)) + CLOSE_KEY


def environment_read(name: str, key: str) -> str:
    return name + ASSIGN + called(readers.GET_ENVIRONMENT_VARIABLE, double(key)) + STATEMENT_END


def process_env(name: str, key: str) -> str:
    return name + ASSIGN + member(readers.PROCESS_ENV, key) + STATEMENT_END


def os_environ_get(name: str, key: str) -> str:
    return name + ASSIGN + called(readers.OS_ENVIRON_GET, single(key))


def powershell_set(key: str, value: str) -> str:
    return readers.POWERSHELL_ENV + key + ASSIGN + single(value)


def shell_export(key: str, value: int) -> str:
    return readers.SHELL_EXPORT + plain_words.SPACE + key + KEYWORD + str(value)


def workflow_secret_run(key: str) -> str:
    expression = EXPRESSION_OPEN + member(readers.WORKFLOW_SECRETS, key) + EXPRESSION_CLOSE
    return plain_words.SPACE * indent() + token() + MAPPING_SEPARATOR + token() + expression


def workflow_variable_operand(given: str, key: str) -> str:
    operands = member(token(), given) + OR + member(readers.WORKFLOW_VARS, key)
    return (
        plain_words.SPACE * indent()
        + token()
        + MAPPING_SEPARATOR
        + token()
        + EXPRESSION_OPEN
        + operands
        + EXPRESSION_CLOSE
    )


def workflow_secret_condition(key: str) -> str:
    return WORKFLOW_STEP_ITEM + token() + MAPPING_SEPARATOR + member(readers.WORKFLOW_SECRETS, key) + EMPTY_TEST


def secrets_member(name: str, key: str) -> str:
    return name + ASSIGN + member(token(), readers.WORKFLOW_SECRETS, key) + STATEMENT_END


def const_string(name: str, key: str) -> str:
    words = plain_words.SPACE.join((token(), readers.CONST_WORD, readers.STRING_WORD, name))
    return words + ASSIGN + double(key) + STATEMENT_END


def keys_object_open(name: str) -> str:
    return name + ASSIGN + OPEN_OBJECT


def keys_object_entry(name: str, key: str) -> str:
    return name + MAPPING_SEPARATOR + single(key) + ARGUMENT_JOIN


def keys_object_one_line(name: str, entry: str, key: str) -> str:
    return keys_object_open(name) + plain_words.SPACE + entry + MAPPING_SEPARATOR + single(key) + readers.OBJECT_CLOSE


def python_constant(name: str, key: str) -> str:
    return name + ASSIGN + double(key)


def python_env_names(name: str, first: str, second: str) -> str:
    named = NAME_JOIN + name + NAME_JOIN + readers.ENV_NAMES_SUFFIX
    return named + ASSIGN + OPEN_CALL + ARGUMENT_JOIN.join((double(first), double(second))) + CLOSE_CALL


def python_assignment(name: str, value: str) -> str:
    return name + ASSIGN + single(value)


def key() -> str:
    return generated.uppercase_token()


def token() -> str:
    return generated.lowercase_token()


def tree(rel: str, *lines: str) -> tuple[str, FakeFiles]:
    root = token()
    return root, FakeFiles({os.path.join(root, rel): text_lines.LINE_END.join(lines) + text_lines.LINE_END})


def scanned(rel: str, *lines: str) -> readers.Hits:
    return readers.scan(*tree(rel, *lines))


def at(rel: str, line: int = text_lines.FIRST_LINE) -> str:
    return readers.WHERE.format(path=rel, line=line)


def named(extension: str) -> str:
    return generated.file_name(extension)


def workflow_file() -> str:
    return os.path.join(WORKFLOW, named(readers.YAML))


def test_must_find_an_iconfiguration_index() -> None:
    wanted, rel = key(), named(readers.CSHARP)
    hits = scanned(rel, configuration_index(name=token(), key=wanted))
    assert (readers.DOTNET_CONFIG, at(rel)) in hits[wanted]


def test_must_find_a_get_value_read() -> None:
    wanted, rel = key(), named(readers.CSHARP)
    assert (readers.DOTNET_CONFIG, at(rel)) in scanned(rel, get_value(name=token(), key=wanted))[wanted]


def test_must_find_a_bind_configuration_section() -> None:
    wanted, rel = key(), named(readers.CSHARP)
    hits = scanned(rel, bind_configuration(bound=generated.repo_name(), key=wanted))
    assert (readers.DOTNET_CONFIG, at(rel)) in hits[wanted]


def test_must_find_a_section_binding_by_its_type_name() -> None:
    wanted, rel = generated.repo_name(), named(readers.CSHARP)
    hits = scanned(rel, section_binding(name=token(), key=wanted))
    assert (readers.DOTNET_CONFIG, at(rel)) in hits[wanted]


def test_must_find_a_trigger_connection() -> None:
    wanted, rel = key(), named(readers.CSHARP)
    hits = scanned(rel, trigger_connection(queue=token(), key=wanted))
    assert (readers.TRIGGER_CONNECTION, at(rel)) in hits[wanted]


def test_must_find_a_raw_environment_variable() -> None:
    wanted, rel = key(), named(readers.CSHARP)
    hits = scanned(rel, environment_read(name=token(), key=wanted))
    assert (readers.ENV_VAR, at(rel)) in hits[wanted]


def test_control_platform_plumbing_is_no_consumed_key() -> None:
    plumbing = picks.first(sorted(readers.PLATFORM_NOISE))
    assert plumbing not in scanned(named(readers.CSHARP), environment_read(name=token(), key=plumbing))


def test_must_find_a_process_env_read() -> None:
    wanted, rel = key(), named(readers.TYPESCRIPT)
    assert (readers.ENV_VAR, at(rel)) in scanned(rel, process_env(name=token(), key=wanted))[wanted]


def test_must_find_an_os_environ_get_read() -> None:
    wanted, rel = key(), named(workspace_names.PYTHON_SUFFIX)
    assert (readers.ENV_VAR, at(rel)) in scanned(rel, os_environ_get(name=token(), key=wanted))[wanted]


def test_must_find_a_powershell_script_setting_a_key() -> None:
    wanted, rel = key(), named(workspace_names.POWERSHELL_SUFFIX)
    hits = scanned(rel, powershell_set(key=wanted, value=token()))
    assert (readers.PS_SCRIPT_SETS, at(rel)) in hits[wanted]


def test_control_a_powershell_assignment_outside_a_powershell_script_is_no_key() -> None:
    wanted = key()
    assert wanted not in scanned(named(workspace_names.PYTHON_SUFFIX), powershell_set(key=wanted, value=token()))


def test_must_find_a_shell_export() -> None:
    wanted, rel = key(), named(readers.SHELL)
    hits = scanned(rel, shell_export(key=wanted, value=generated.number()))
    assert (readers.SHELL_SCRIPT_SETS, at(rel)) in hits[wanted]


def test_must_read_a_first_line_past_its_byte_order_mark() -> None:
    wanted, rel = key(), named(readers.SHELL)
    hits = scanned(rel, plain_words.BYTE_ORDER_MARK + shell_export(key=wanted, value=generated.number()))
    assert (readers.SHELL_SCRIPT_SETS, at(rel)) in hits[wanted]


def test_must_find_a_workflow_secret() -> None:
    wanted, rel = key(), workflow_file()
    hits = scanned(rel, workflow_secret_run(key=wanted))
    assert (readers.WORKFLOW_SECRET, at(rel)) in hits[wanted]


def test_must_find_a_workflow_variable_that_is_one_operand_of_an_expression() -> None:
    wanted, rel = key(), workflow_file()
    hits = scanned(rel, workflow_variable_operand(given=token(), key=wanted))
    assert (readers.WORKFLOW_VAR, at(rel)) in hits[wanted]


def test_must_find_a_workflow_secret_in_a_bare_if_condition() -> None:
    wanted, rel = key(), workflow_file()
    assert (readers.WORKFLOW_SECRET, at(rel)) in scanned(rel, workflow_secret_condition(key=wanted))[wanted]


def test_control_a_secrets_member_outside_a_workflow_is_no_key() -> None:
    wanted = key()
    assert wanted not in scanned(named(readers.CSHARP), secrets_member(name=token(), key=wanted))


def test_must_find_a_key_a_workflow_env_block_injects() -> None:
    wanted, rel = key(), workflow_file()
    lines = WORKFLOW_ENV_BLOCK.format(job=token(), key=wanted, value=token()).splitlines()
    assert (readers.WORKFLOW_ENV_INJECTED, at(rel, len(lines))) in scanned(rel, *lines)[wanted]


def test_control_a_with_block_action_input_is_no_key() -> None:
    wanted = token()
    assert wanted not in scanned(workflow_file(), WORKFLOW_WITH_BLOCK.format(key=wanted, value=token()))


def holder(extension: str) -> str:
    return generated.repo_name() + picks.first(readers.KEY_HOLDER_NAMES) + extension


def test_must_find_a_const_string_in_a_key_holder_class() -> None:
    wanted, rel = generated.repo_name(), holder(readers.CSHARP)
    hits = scanned(rel, const_string(name=generated.repo_name(), key=wanted))
    assert (readers.CONST_STRING_KEY, at(rel)) in hits[wanted]


def test_must_find_a_const_string_whose_identifier_names_a_key() -> None:
    wanted, rel = generated.repo_name(), named(readers.CSHARP)
    identifier = generated.repo_name() + picks.first(readers.KEYISH_WORDS).capitalize()
    hits = scanned(rel, const_string(name=identifier, key=wanted))
    assert (readers.CONST_STRING_KEY, at(rel)) in hits[wanted]


def test_control_a_const_string_in_a_class_that_holds_no_keys_is_no_key() -> None:
    wanted = token()
    assert wanted not in scanned(named(readers.CSHARP), const_string(name=generated.repo_name(), key=wanted))


def test_must_find_an_entry_of_a_script_setting_keys_object() -> None:
    wanted, rel = generated.repo_name(), named(readers.TYPESCRIPT)
    name = generated.repo_name() + picks.first(readers.KEY_HOLDER_NAMES)
    head = (keys_object_open(name=name), keys_object_entry(name=generated.repo_name(), key=wanted))
    hits = scanned(rel, *head, readers.OBJECT_CLOSE)
    assert (readers.CONST_STRING_KEY, at(rel, len(head))) in hits[wanted]


def test_control_an_entry_of_a_script_object_that_holds_no_keys_is_no_key() -> None:
    wanted = token()
    hits = scanned(
        named(readers.TYPESCRIPT),
        keys_object_open(name=generated.repo_name()),
        keys_object_entry(name=generated.repo_name(), key=wanted),
        readers.OBJECT_CLOSE,
    )
    assert wanted not in hits


def test_must_find_a_python_settings_module_constant() -> None:
    wanted, rel = generated.repo_name(), picks.first(readers.PY_SETTINGS_FILES)
    hits = scanned(rel, python_constant(name=generated.uppercase_token(), key=wanted))
    assert (readers.CONST_STRING_KEY, at(rel)) in hits[wanted]


def test_must_find_every_name_in_a_python_env_names_tuple() -> None:
    first, second, rel = generated.repo_name(), generated.repo_name(), picks.first(readers.PY_SETTINGS_FILES)
    hits = scanned(rel, python_env_names(name=generated.uppercase_token(), first=first, second=second))
    found = {(readers.CONST_STRING_KEY, at(rel))}
    assert (hits[first], hits[second]) == (found, found)


def test_control_a_constant_in_a_python_module_that_is_no_settings_module_is_no_key() -> None:
    wanted = token()
    source = python_constant(name=generated.uppercase_token(), key=wanted)
    assert wanted not in scanned(named(workspace_names.PYTHON_SUFFIX), source)


def os_getenv(wanted: str) -> str:
    return called(readers.OS_GETENV, single(wanted))


def test_control_a_file_under_a_skipped_folder_is_not_read() -> None:
    wanted = key()
    assert wanted not in scanned(
        os.path.join(picks.first(sorted(readers.SKIP_DIRS)), named(workspace_names.PYTHON_SUFFIX)), os_getenv(wanted)
    )


def test_control_a_file_under_a_versioned_copy_folder_is_not_read() -> None:
    wanted = key()
    folder = workspace_names.SYNC_VERSIONS + token()
    assert wanted not in scanned(os.path.join(folder, named(workspace_names.PYTHON_SUFFIX)), os_getenv(wanted))


def test_control_a_file_with_a_skipped_suffix_is_not_read() -> None:
    wanted = key()
    assert wanted not in scanned(named(picks.first(readers.SKIP_FILE_SUFFIXES)), os_getenv(wanted))


def test_control_a_file_whose_extension_is_not_text_is_not_read() -> None:
    wanted = key()
    assert wanted not in scanned(named(generated.extension()), os_getenv(wanted))


def test_must_read_a_text_file() -> None:
    wanted = key()
    assert wanted in scanned(named(workspace_names.PYTHON_SUFFIX), os_getenv(wanted))


class UnreadableFiles(FakeFiles):
    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]:
        raise OSError(path)


def test_must_skip_a_file_that_cannot_be_read() -> None:
    root = token()
    files = UnreadableFiles({os.path.join(root, named(workspace_names.PYTHON_SUFFIX)): os_getenv(key())})
    assert readers.scan(root, files) == {}


def test_must_close_a_key_holder_object_opened_and_closed_on_one_line() -> None:
    wanted, where = generated.repo_name(), token()
    const_keys: readers.ConstKeys = defaultdict(set)
    name = generated.repo_name() + picks.first(readers.KEY_HOLDER_NAMES)
    line = keys_object_one_line(name=name, entry=generated.repo_name(), key=wanted)
    still_open = readers.keys_object_step(line, False, where, const_keys)
    assert (still_open, dict(const_keys)) == (False, {wanted: {where}})


def test_control_a_key_holder_object_stays_open_past_its_opening_line() -> None:
    name = generated.repo_name() + picks.first(readers.KEY_HOLDER_NAMES)
    opened = readers.keys_object_step(keys_object_open(name=name), False, token(), defaultdict(set))
    assert opened is True


def indent() -> int:
    return generated.number(generated.SMALLEST_NUMBER, generated.TOKEN_LENGTH)


def assignment(spaces: int, name: str) -> str:
    return plain_words.SPACE * spaces + name + MAPPING_SEPARATOR + token()


def test_a_dedented_line_closes_the_workflow_env_block() -> None:
    block = indent()
    line = assignment(generated.natural_below(block), token())
    assert readers.workflow_env_step(line, block, token(), {}) is None


def test_a_blank_line_keeps_the_workflow_env_block_open() -> None:
    block = indent()
    assert readers.workflow_env_step(generated.blank(), block, token(), {}) == block


def test_an_indented_line_keeps_the_workflow_env_block_open() -> None:
    block = indent()
    line = plain_words.SPACE * (block + generated.count()) + WORKFLOW_STEP_ITEM + token()
    assert readers.workflow_env_step(line, block, token(), {}) == block


def test_must_not_record_a_platform_key_a_workflow_env_block_injects() -> None:
    block = indent()
    hits: readers.Hits = {}
    line = assignment(block + generated.count(), picks.first(readers.PLATFORM_NOISE_PREFIXES) + key())
    readers.workflow_env_step(line, block, token(), hits)
    assert hits == {}


def test_control_must_record_an_app_key_a_workflow_env_block_injects() -> None:
    block, wanted = indent(), key()
    hits: readers.Hits = defaultdict(set)
    readers.workflow_env_step(assignment(block + generated.count(), wanted), block, token(), hits)
    assert wanted in hits


def test_control_a_line_that_is_no_constant_is_no_python_setting() -> None:
    const_keys: readers.ConstKeys = defaultdict(set)
    readers.add_python_setting_keys(python_assignment(name=token(), value=token()), token(), const_keys)
    assert dict(const_keys) == {}


def test_must_add_a_key_shaped_constant_as_an_indirect_read() -> None:
    wanted, where = generated.repo_name(), generated.lowercase_token()
    hits: readers.Hits = defaultdict(set)
    readers.add_const_indirection(hits, {wanted: {where}})
    assert hits[wanted] == {(readers.CONST_STRING_KEY, where)}


def test_control_a_platform_constant_is_no_indirect_read() -> None:
    plumbing = picks.first(sorted(readers.PLATFORM_NOISE))
    hits: readers.Hits = defaultdict(set)
    readers.add_const_indirection(hits, {plumbing: {generated.lowercase_token()}})
    assert plumbing not in hits


def test_control_a_value_that_is_not_key_shaped_is_no_indirect_read() -> None:
    value = generated.text()
    hits: readers.Hits = defaultdict(set)
    readers.add_const_indirection(hits, {value: {generated.lowercase_token()}})
    assert value not in hits


def test_control_a_key_already_read_literally_gets_no_indirect_read() -> None:
    wanted, where = generated.repo_name(), generated.lowercase_token()
    hits: readers.Hits = defaultdict(set, {wanted: {(readers.ENV_VAR, where)}})
    readers.add_const_indirection(hits, {wanted: {generated.lowercase_token()}})
    assert hits[wanted] == {(readers.ENV_VAR, where)}


class OneHit(NamedTuple):
    wanted: str
    where: str
    hits: readers.Hits


def one_hit(mechanism: str) -> OneHit:
    wanted, where = key(), generated.lowercase_token()
    return OneHit(wanted, where, {wanted: {(mechanism, where)}})


def test_keys_only_prints_one_key_per_line() -> None:
    first, second = sorted([key(), key()])
    hits = {name: {(readers.ENV_VAR, generated.lowercase_token())} for name in (second, first)}
    assert readers.report(hits, as_json=False, keys_only=True).splitlines() == [first, second]


def test_json_names_each_key_with_its_mechanisms_and_locations() -> None:
    wanted, where, hits = one_hit(readers.DOTNET_CONFIG)
    assert json.loads(readers.report(hits, as_json=True, keys_only=False)) == {
        wanted: {
            readers.MECHANISMS: [readers.DOTNET_CONFIG],
            readers.LOCATIONS: [readers.LOCATION.format(mechanism=readers.DOTNET_CONFIG, where=where)],
        }
    }


def test_must_list_a_key_consumed_without_iconfiguration_binding() -> None:
    found = one_hit(readers.ENV_VAR)
    wanted, hits = found.wanted, found.hits
    printed = readers.report(hits, as_json=False, keys_only=False)
    assert printed.endswith(readers.UNBOUND + "\n" + readers.UNBOUND_KEY.format(key=wanted))


def test_control_a_key_bound_through_iconfiguration_is_not_listed_unbound() -> None:
    hits = one_hit(readers.DOTNET_CONFIG).hits
    assert readers.UNBOUND not in readers.report(hits, as_json=False, keys_only=False)


def test_the_block_report_names_each_location_and_the_count() -> None:
    wanted, where, hits = one_hit(readers.DOTNET_CONFIG)
    block = "\n".join(
        [
            wanted,
            readers.MECHANISMS_LINE.format(mechanisms=readers.DOTNET_CONFIG),
            readers.LOCATION_LINE.format(mechanism=readers.DOTNET_CONFIG, where=where),
        ]
    )
    assert readers.report(hits, as_json=False, keys_only=False) == block + "\n\n" + readers.CONSUMED.format(
        count=len(hits)
    )


def test_must_refuse_a_path_that_is_not_a_folder() -> None:
    root = generated.lowercase_token()
    assert readers.run(root, False, False, FakeFiles()) == (
        readers.USAGE_EXIT,
        readers.NOT_A_DIRECTORY.format(root=root),
    )


def test_control_a_folder_is_reported() -> None:
    wanted = key()
    root, files = tree(named(workspace_names.PYTHON_SUFFIX), os_getenv(wanted))
    assert readers.run(root, False, True, files) == (exit_codes.SUCCEEDED, wanted)
