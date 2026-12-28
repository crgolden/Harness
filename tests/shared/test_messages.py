import json
import os
import re
import types

import pytest

from harness.shared import env_names, json_fields, messages, plain_words, session_home, text_lines, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters


def template(*names: str) -> str:
    return " ".join(generated.lowercase_token() + " {" + name + "}" for name in names)


def message(*names: str) -> messages.Message:
    return messages.Message(
        generated.lowercase_token() + messages.KEY_JOIN + generated.uppercase_token(), template(*names)
    )


def test_must_render_the_default_when_no_override_names_the_key() -> None:
    name, value = generated.lowercase_token(), generated.text()
    default = message(name)
    assert messages.render(messages.text(default, **{name: value}), {}) == str(default).format(**{name: value})


def test_must_render_the_override_for_the_messages_key() -> None:
    name, value = generated.lowercase_token(), generated.text()
    default, override = message(name), template(name)
    rendered = messages.render(messages.text(default, **{name: value}), {default.key: override})
    assert rendered == override.format(**{name: value})


def test_control_an_override_naming_other_placeholders_falls_back_to_the_default() -> None:
    name, value = generated.lowercase_token(), generated.text()
    default = message(name)
    catalog = {default.key: template(generated.uppercase_token())}
    assert messages.render(messages.text(default, **{name: value}), catalog) == str(default).format(**{name: value})


def test_must_read_a_texts_default_as_its_message_formatted() -> None:
    name, value = generated.lowercase_token(), generated.text()
    default = message(name)
    assert messages.text(default, **{name: value}) == str(default).format(**{name: value})


def test_must_render_a_text_held_as_a_value_through_the_catalog_too() -> None:
    outer_name, inner_name, value = generated.lowercase_token(), generated.uppercase_token(), generated.text()
    outer, inner, override = message(outer_name), message(inner_name), template(inner_name)
    held = messages.text(outer, **{outer_name: messages.text(inner, **{inner_name: value})})
    rendered = messages.render(held, {inner.key: override})
    assert rendered == str(outer).format(**{outer_name: override.format(**{inner_name: value})})


def test_must_render_every_joined_part_through_the_catalog_with_the_separator() -> None:
    first, second, separator = message(), message(), generated.blank()
    override = generated.text()
    held = messages.joined(separator, [messages.text(first), messages.text(second)])
    assert messages.render(held, {second.key: override}) == str(first) + separator + override


def test_must_read_a_joined_texts_default_as_its_parts_joined() -> None:
    first, second, separator = message(), message(), generated.blank()
    assert messages.joined(separator, [messages.text(first), messages.text(second)]) == (
        str(first) + separator + str(second)
    )


def fixed_message(*names: str) -> messages.Fixed:
    return messages.Fixed(
        generated.lowercase_token() + messages.KEY_JOIN + generated.uppercase_token(), template(*names)
    )


def test_must_render_a_fixed_message_as_its_default_whatever_the_catalog_holds() -> None:
    name, value = generated.lowercase_token(), generated.text()
    default = fixed_message(name)
    rendered = messages.render(messages.text(default, **{name: value}), {default.key: template(name)})
    assert rendered == str(default).format(**{name: value})


def test_must_name_an_override_of_a_fixed_message() -> None:
    default = fixed_message()
    assert messages.problems({default.key: str(default)}, {default.key: default}) == [
        messages.FIXED_KEY.format(key=default.key)
    ]


def test_control_the_exported_template_leaves_out_a_fixed_message() -> None:
    default, other = fixed_message(), message()
    exported = messages.parse_override(messages.template({default.key: default, other.key: other}))
    assert exported == {other.key: str(other)}


def test_must_find_a_message_held_anywhere_in_a_text() -> None:
    outer_name = generated.lowercase_token()
    outer, inner, first = message(outer_name), message(), message()
    held = messages.joined(
        generated.blank(), [messages.text(first), messages.text(outer, **{outer_name: messages.text(inner)})]
    )
    assert (messages.holds(held, inner), messages.holds(held, first), messages.holds(held, message())) == (
        True,
        True,
        False,
    )


def test_must_render_concatenated_parts_through_the_catalog_with_nothing_between() -> None:
    first, second, override = message(), message(), generated.text()
    held = messages.concatenated(messages.text(first), messages.text(second))
    assert messages.render(held, {second.key: override}) == str(first) + override


def test_must_leave_an_absent_part_out_of_a_concatenation() -> None:
    first, second = message(), message()
    parts = messages.concatenated(messages.text(first), None, messages.text(second)).parts
    assert tuple(part.message for part in parts) == (first, second)


def test_must_rebuild_a_persisted_concatenation_with_no_separator() -> None:
    first, second = message(), message()
    held = messages.concatenated(messages.text(first), messages.text(second))
    rebuilt = messages.from_data(json.loads(json.dumps(messages.as_data(held))), registry_of(first, second))
    assert (rebuilt, rebuilt is not None and rebuilt.separator) == (held, None)


def test_control_a_value_that_is_no_text_renders_as_given() -> None:
    name, value = generated.lowercase_token(), generated.number()
    default = message(name)
    assert messages.render(messages.text(default, **{name: value}), {}) == str(default).format(**{name: value})


def registry_of(*held: messages.Message) -> dict[str, messages.Message]:
    return {each.key: each for each in held}


def test_must_rebuild_a_persisted_text_that_still_renders_through_the_catalog() -> None:
    outer_name, inner_name, value = generated.lowercase_token(), generated.uppercase_token(), generated.text()
    outer, inner, override = message(outer_name), message(inner_name), template(inner_name)
    held = messages.text(outer, **{outer_name: messages.text(inner, **{inner_name: value})})
    rebuilt = messages.from_data(json.loads(json.dumps(messages.as_data(held))), registry_of(outer, inner))
    assert rebuilt is not None
    assert messages.render(rebuilt, {inner.key: override}) == messages.render(held, {inner.key: override})


def test_must_rebuild_a_persisted_joined_text_with_its_separator() -> None:
    first, second, separator = message(), message(), generated.blank()
    held = messages.joined(separator, [messages.text(first), messages.text(second)])
    rebuilt = messages.from_data(messages.as_data(held), registry_of(first, second))
    assert (rebuilt, rebuilt is not None and messages.holds(rebuilt, second)) == (held, True)


def test_must_rebuild_a_text_no_message_holds_as_its_plain_text() -> None:
    plain = messages.Text(generated.text())
    assert messages.from_data(messages.as_data(plain), {}) == plain


def test_must_keep_a_persisted_value_that_is_no_text_as_given() -> None:
    name, value = generated.lowercase_token(), generated.number()
    default = message(name)
    rebuilt = messages.from_data(messages.as_data(messages.text(default, **{name: value})), registry_of(default))
    assert rebuilt is not None
    assert rebuilt.values == {name: value}


def test_control_a_persisted_key_no_message_has_rebuilds_nothing() -> None:
    assert messages.from_data(messages.as_data(messages.text(message())), {}) is None


def test_must_rebuild_a_persisted_text_with_the_data_it_carries_beside_its_placeholders() -> None:
    name, carried, value, data = (
        generated.lowercase_token(),
        generated.uppercase_token(),
        generated.text(),
        generated.text(),
    )
    default = message(name)
    held = messages.text(default, **{name: value, carried: data})
    rebuilt = messages.from_data(json.loads(json.dumps(messages.as_data(held))), registry_of(default))
    assert rebuilt is not None
    assert (str(rebuilt), rebuilt.values) == (str(held), {name: value, carried: data})


def test_control_persisted_values_naming_other_placeholders_rebuild_nothing() -> None:
    name, other = generated.lowercase_token(), generated.uppercase_token()
    default = message(name)
    data = {messages.DATA_KEY: default.key, messages.DATA_VALUES: {other: {messages.DATA_DEFAULT: generated.text()}}}
    assert messages.from_data(data, registry_of(default)) is None


def test_control_a_nested_value_that_rebuilds_nothing_rebuilds_nothing() -> None:
    outer_name = generated.lowercase_token()
    outer, inner = message(outer_name), message()
    held = messages.text(outer, **{outer_name: messages.text(inner)})
    assert messages.from_data(messages.as_data(held), registry_of(outer)) is None


def test_control_persisted_parts_that_are_no_list_rebuild_nothing() -> None:
    data = {messages.DATA_PARTS: generated.text(), messages.DATA_SEPARATOR: generated.blank()}
    assert messages.from_data(data, {}) is None


def test_control_a_persisted_separator_that_is_no_text_rebuilds_nothing() -> None:
    part = messages.as_data(messages.Text(generated.text()))
    data = {messages.DATA_PARTS: [part], messages.DATA_SEPARATOR: generated.number()}
    assert messages.from_data(data, {}) is None


def test_control_persisted_data_that_is_no_object_rebuilds_nothing() -> None:
    assert messages.from_data(generated.text(), {}) is None


def test_must_read_the_overrides_template_unformatted() -> None:
    name = generated.lowercase_token()
    default, override = message(name), template(name)
    assert messages.template_text(default, {default.key: override}) == override


def test_control_an_invalid_override_reads_the_default_template() -> None:
    default = message(generated.lowercase_token())
    assert messages.template_text(default, {default.key: template(generated.uppercase_token())}) == str(default)


def test_control_an_override_that_is_not_text_falls_back_to_the_default() -> None:
    default = message()
    assert messages.render(messages.text(default), {default.key: generated.number()}) == str(default)


def test_control_an_override_that_is_no_template_falls_back_to_the_default() -> None:
    default = message()
    assert messages.render(messages.text(default), {default.key: generated.lowercase_token() + "{"}) == str(default)


def test_must_read_a_placeholders_root_before_an_attribute_or_an_index() -> None:
    root, attribute, index = generated.lowercase_token(), generated.lowercase_token(), generated.number()
    text = "{" + root + "." + attribute + "} {" + root + "[" + str(index) + "]}"
    assert messages.placeholders(text) == frozenset({root})


def test_must_read_no_placeholder_from_plain_text() -> None:
    assert messages.placeholders(generated.text()) == frozenset()


def test_must_name_an_override_key_no_message_has() -> None:
    key = generated.lowercase_token()
    assert messages.problems({key: generated.text()}, {}) == [messages.UNKNOWN_KEY.format(key=key)]


def test_must_name_an_override_that_is_not_text() -> None:
    default = message()
    assert messages.problems({default.key: generated.number()}, {default.key: default}) == [
        messages.NOT_TEXT.format(key=default.key)
    ]


def test_must_name_an_override_whose_placeholders_differ() -> None:
    kept, other = generated.lowercase_token(), generated.uppercase_token()
    default = message(kept)
    expected = messages.PLACEHOLDERS_DIFFER.format(key=default.key, found=other, expected=kept)
    assert messages.problems({default.key: template(other)}, {default.key: default}) == [expected]


def test_must_name_an_override_that_is_no_template() -> None:
    default, broken = message(), "{"
    with pytest.raises(ValueError, match=re.escape(broken)) as caught:
        messages.placeholders(broken)
    expected = messages.UNPARSABLE.format(key=default.key, error=caught.value)
    assert messages.problems({default.key: broken}, {default.key: default}) == [expected]


def test_control_a_valid_override_has_no_problem() -> None:
    name = generated.lowercase_token()
    default = message(name)
    assert messages.problems({default.key: template(name)}, {default.key: default}) == []


def test_must_register_every_message_a_module_holds_and_nothing_else() -> None:
    module = types.ModuleType(generated.lowercase_token())
    default = message()
    setattr(module, generated.uppercase_token(), default)
    setattr(module, generated.uppercase_token(), generated.text())
    assert messages.registered([module]) == {default.key: default}


def test_must_name_a_message_whose_key_is_not_its_module_and_name() -> None:
    module_name, name = generated.lowercase_token(), generated.uppercase_token()
    module = types.ModuleType(module_name)
    wrong = generated.lowercase_token()
    setattr(module, name, messages.Message(wrong, generated.text()))
    expected = messages.WRONG_KEY.format(
        module=module_name, name=name, key=wrong, expected=module_name + messages.KEY_JOIN + name
    )
    assert messages.key_problems([module]) == [expected]


def test_control_a_message_keyed_by_its_module_and_name_has_no_problem() -> None:
    package, module_name, name = generated.lowercase_token(), generated.lowercase_token(), generated.uppercase_token()
    module = types.ModuleType(package + messages.KEY_JOIN + module_name)
    setattr(module, name, messages.Message(module_name + messages.KEY_JOIN + name, generated.text()))
    assert messages.key_problems([module]) == []


def test_must_keep_a_messages_default_text_as_a_string() -> None:
    text = generated.text()
    assert messages.Message(generated.lowercase_token(), text) == text


def test_must_resolve_a_relative_override_against_the_workspace() -> None:
    workspace, named = generated.lowercase_token(), generated.lowercase_token()
    environ = {env_names.HARNESS_MESSAGES: named}
    assert messages.override_path(environ, lambda: workspace) == os.path.join(workspace, named)


def test_must_keep_an_absolute_override_as_named() -> None:
    named = os.path.abspath(generated.lowercase_token())
    assert messages.override_path({env_names.HARNESS_MESSAGES: named}, generated.lowercase_token) == named


def test_must_read_the_plugin_option_when_no_harness_setting_names_one() -> None:
    named = os.path.abspath(generated.lowercase_token())
    assert messages.override_path({env_names.PLUGIN_MESSAGES: named}, generated.lowercase_token) == named


def test_must_prefer_the_harness_setting_over_the_plugin_option() -> None:
    first, second = os.path.abspath(generated.lowercase_token()), os.path.abspath(generated.uppercase_token())
    environ = {env_names.HARNESS_MESSAGES: first, env_names.PLUGIN_MESSAGES: second}
    assert messages.override_path(environ, generated.lowercase_token) == first


def test_control_no_override_named_asks_no_workspace() -> None:
    def unknown() -> str:
        raise AssertionError

    assert messages.override_path({env_names.HARNESS_MESSAGES: generated.blank()}, unknown) is None


def test_must_strip_a_byte_order_mark_from_the_override() -> None:
    key, value = generated.lowercase_token(), generated.text()
    text = plain_words.BYTE_ORDER_MARK + '{"' + key + '": "' + value + '"}'
    assert messages.parse_override(text) == {key: value}


def test_must_leave_the_schema_reference_out_of_the_override() -> None:
    key, value = generated.lowercase_token(), generated.text()
    text = '{"' + json_fields.SCHEMA_KEY + '": "' + generated.text() + '", "' + key + '": "' + value + '"}'
    assert messages.parse_override(text) == {key: value}


def test_must_refuse_an_override_that_is_not_an_object() -> None:
    with pytest.raises(ValueError, match=messages.NOT_A_MAPPING):
        messages.parse_override("[]")


def test_must_load_the_named_override_through_the_files() -> None:
    files, workspace, named = FakeFiles(), os.path.abspath(generated.lowercase_token()), generated.lowercase_token()
    key, value = generated.lowercase_token(), generated.text()
    files.write_text(os.path.join(workspace, named), '{"' + key + '": "' + value + '"}')
    assert messages.load_catalog({env_names.HARNESS_MESSAGES: named}, lambda: workspace, files) == {key: value}


def test_control_no_override_named_loads_nothing() -> None:
    assert messages.load_catalog({}, generated.lowercase_token, FakeFiles()) == {}


def test_must_load_the_catalog_through_the_adapters_files_and_workspace() -> None:
    files, workspace, named = FakeFiles(), os.path.abspath(generated.lowercase_token()), generated.lowercase_token()
    key, value = generated.lowercase_token(), generated.text()
    files.write_text(os.path.join(workspace, named), '{"' + key + '": "' + value + '"}')
    environ = {env_names.HARNESS_MESSAGES: named, session_home.WORKSPACE_VARIABLE: workspace}
    assert messages.process_catalog(fake_adapters(files, environ=environ)) == {key: value}


def test_control_an_override_that_cannot_be_read_is_no_catalog() -> None:
    environ = {env_names.HARNESS_MESSAGES: os.path.abspath(generated.lowercase_token())}
    assert messages.process_catalog(fake_adapters(environ=environ)) == {}


def test_control_a_relative_override_with_no_workspace_is_no_catalog() -> None:
    environ = {env_names.HARNESS_MESSAGES: generated.lowercase_token()}
    assert messages.process_catalog(fake_adapters(environ=environ)) == {}


def keyed_module() -> tuple[types.ModuleType, messages.Message]:
    module_name, name = generated.lowercase_token(), generated.uppercase_token()
    module = types.ModuleType(module_name)
    default = messages.Message(module_name + messages.KEY_JOIN + name, template(generated.lowercase_token()))
    setattr(module, name, default)
    return module, default


def test_must_name_each_python_file_of_a_package_as_a_module_in_order() -> None:
    package, first = generated.lowercase_token(), generated.lowercase_token()
    second = first + generated.lowercase_token()
    names = [second + workspace_names.PYTHON_SUFFIX, first + workspace_names.PYTHON_SUFFIX]
    expected = [package + messages.KEY_JOIN + first, package + messages.KEY_JOIN + second]
    assert messages.module_names(package, names) == expected


def test_control_a_file_that_is_no_python_names_no_module() -> None:
    assert messages.module_names(generated.lowercase_token(), [generated.file_name(generated.lowercase_token())]) == []


def test_must_export_every_default_by_its_key() -> None:
    _, default = keyed_module()
    exported = messages.parse_override(messages.template({default.key: default}))
    assert exported == {default.key: str(default)}


def test_must_end_the_exported_template_with_a_line_end() -> None:
    _, default = keyed_module()
    assert messages.template({default.key: default}).endswith(text_lines.LINE_END)


def test_must_name_the_schema_first_in_an_export_that_names_one() -> None:
    _, default = keyed_module()
    schema = generated.file_name(messages.SCHEMA_FILE)
    exported = json.loads(messages.template({default.key: default}, schema))
    assert list(exported.items()) == [(json_fields.SCHEMA_KEY, schema), (default.key, str(default))]


def test_control_an_export_naming_a_schema_still_reads_as_an_override_of_the_defaults() -> None:
    _, default = keyed_module()
    exported = messages.template({default.key: default}, generated.file_name(messages.SCHEMA_FILE))
    assert messages.parse_override(exported) == {default.key: str(default)}


def test_control_a_shipped_export_equal_to_the_current_one_has_no_problem() -> None:
    expected = generated.text()
    assert messages.export_problems(expected, expected, generated.lowercase_token()) == []


def test_must_name_a_shipped_export_that_differs_from_the_current_one() -> None:
    path = generated.lowercase_token()
    found = messages.export_problems(generated.text(), generated.text(), path)
    assert found == [messages.STALE_EXPORT.format(path=path)]


def test_must_name_a_missing_shipped_export() -> None:
    path = generated.lowercase_token()
    assert messages.export_problems(None, generated.text(), path) == [messages.STALE_EXPORT.format(path=path)]


def test_must_check_an_override_against_the_modules_defaults() -> None:
    module, _ = keyed_module()
    key = generated.lowercase_token()
    text = '{"' + key + '": "' + generated.text() + '"}'
    assert messages.check(text, [module]) == [messages.UNKNOWN_KEY.format(key=key)]


def test_must_check_the_keys_alone_when_no_override_is_named() -> None:
    module_name, name, wrong = generated.lowercase_token(), generated.uppercase_token(), generated.lowercase_token()
    module = types.ModuleType(module_name)
    setattr(module, name, messages.Message(wrong, generated.text()))
    expected = messages.WRONG_KEY.format(
        module=module_name, name=name, key=wrong, expected=module_name + messages.KEY_JOIN + name
    )
    assert messages.check(None, [module]) == [expected]


def exported_text(*defaults: messages.Message) -> str:
    return messages.template({default.key: default for default in defaults})


def test_must_name_an_override_key_the_export_does_not_hold() -> None:
    _, default = keyed_module()
    key = generated.lowercase_token()
    override = json.dumps({key: generated.text()})
    found = messages.problems_against_export(override, exported_text(default))
    assert found == [messages.NOT_EXPORTED.format(key=key)]


def test_must_name_an_exported_message_whose_override_is_not_text() -> None:
    _, default = keyed_module()
    override = json.dumps({default.key: generated.number()})
    found = messages.problems_against_export(override, exported_text(default))
    assert found == [messages.NOT_TEXT.format(key=default.key)]


def test_must_name_an_override_of_an_export_that_is_not_an_object() -> None:
    _, default = keyed_module()
    override = json.dumps([generated.text()])
    assert messages.problems_against_export(override, exported_text(default)) == [messages.NOT_A_MAPPING]


def test_control_the_export_itself_is_an_override_with_no_problem() -> None:
    _, default = keyed_module()
    exported = exported_text(default)
    assert messages.problems_against_export(exported, exported) == []


def test_must_name_an_override_that_is_not_an_object() -> None:
    module, _ = keyed_module()
    assert messages.check("[]", [module]) == [messages.NOT_A_MAPPING]


def test_control_a_valid_override_checks_clean() -> None:
    module, default = keyed_module()
    text = messages.template({default.key: default})
    assert messages.check(text, [module]) == []
