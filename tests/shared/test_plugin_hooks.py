import json
import os

from harness.shared import claude_code_protocol, env_names, plugin_hooks, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import folder, word


def handlers(event: str) -> list[dict[str, object]]:
    return plugin_hooks.document()[claude_code_protocol.HOOKS][event]


def launcher_files(root: str) -> dict[str, str]:
    return {os.path.join(root, *parts): generated.text() for _, parts, _, _ in plugin_hooks.LAUNCHERS}


def manifest_text(options: object) -> str:
    return json.dumps({plugin_hooks.USER_CONFIG: options})


def offered() -> str:
    return manifest_text({env_names.PLUGIN_MESSAGES_OPTION: {generated.lowercase_token(): generated.text()}})


def test_control_a_hooks_file_holding_what_the_table_writes_is_no_problem() -> None:
    path = folder(word())
    assert plugin_hooks.hooks_problems(path, FakeFiles({path: plugin_hooks.text()})) == []


def test_must_name_a_hooks_file_the_table_does_not_write() -> None:
    path = folder(word())
    found = plugin_hooks.hooks_problems(path, FakeFiles({path: plugin_hooks.text() + generated.text()}))
    assert found == [plugin_hooks.STALE.format(path=path)]


def test_must_name_a_missing_hooks_file() -> None:
    path = folder(word())
    assert plugin_hooks.hooks_problems(path, FakeFiles({})) == [plugin_hooks.STALE.format(path=path)]


def test_control_a_clone_holding_every_launcher_is_no_problem() -> None:
    root = folder(word())
    assert plugin_hooks.launcher_problems(root, FakeFiles(launcher_files(root))) == []


def test_must_name_a_launcher_the_clone_lacks_once() -> None:
    root = folder(word())
    held = launcher_files(root)
    gone = os.path.join(root, *plugin_hooks.DISPATCHER)
    del held[gone]
    assert plugin_hooks.launcher_problems(root, FakeFiles(held)) == [plugin_hooks.MISSING_LAUNCHER.format(path=gone)]


def test_control_a_manifest_offering_the_messages_option_is_no_problem() -> None:
    path = folder(word())
    assert plugin_hooks.manifest_problems(path, FakeFiles({path: offered()})) == []


def test_must_name_a_manifest_offering_no_messages_option() -> None:
    path = folder(word())
    found = plugin_hooks.manifest_problems(path, FakeFiles({path: manifest_text({word(): word()})}))
    assert found == [plugin_hooks.NO_MESSAGES_OPTION.format(path=path, option=env_names.PLUGIN_MESSAGES_OPTION)]


def test_must_name_a_manifest_whose_options_are_no_mapping() -> None:
    path = folder(word())
    found = plugin_hooks.manifest_problems(path, FakeFiles({path: manifest_text([env_names.PLUGIN_MESSAGES_OPTION])}))
    assert found == [plugin_hooks.NO_MESSAGES_OPTION.format(path=path, option=env_names.PLUGIN_MESSAGES_OPTION)]


def test_must_name_a_manifest_that_is_no_json() -> None:
    path = folder(word())
    found = plugin_hooks.manifest_problems(path, FakeFiles({path: word()}))
    assert found == [plugin_hooks.UNREADABLE_MANIFEST.format(path=path)]


def test_must_name_a_manifest_that_is_no_json_object() -> None:
    path = folder(word())
    found = plugin_hooks.manifest_problems(path, FakeFiles({path: json.dumps([word()])}))
    assert found == [plugin_hooks.UNREADABLE_MANIFEST.format(path=path)]


def test_must_name_a_missing_manifest() -> None:
    path = folder(word())
    assert plugin_hooks.manifest_problems(path, FakeFiles({})) == [plugin_hooks.UNREADABLE_MANIFEST.format(path=path)]


def test_must_report_every_kind_of_problem_in_order() -> None:
    root, hooks, manifest = folder(word()), folder(word()), folder(word())
    found = plugin_hooks.problems(root, hooks, manifest, FakeFiles({}))
    expected = (
        plugin_hooks.hooks_problems(hooks, FakeFiles({}))
        + plugin_hooks.launcher_problems(root, FakeFiles({}))
        + plugin_hooks.manifest_problems(manifest, FakeFiles({}))
    )
    assert found == expected


def test_must_register_one_entry_for_every_launcher_event() -> None:
    events = [event for event, _, _, _ in plugin_hooks.LAUNCHERS]
    assert list(plugin_hooks.document()[claude_code_protocol.HOOKS]) == events


def test_must_run_the_dispatcher_by_path_under_the_plugin_root_for_every_tool() -> None:
    expected = {
        claude_code_protocol.MATCHER: plugin_hooks.EVERY_TOOL,
        claude_code_protocol.HOOKS: [
            {
                claude_code_protocol.TYPE: plugin_hooks.COMMAND_TYPE,
                claude_code_protocol.COMMAND: plugin_hooks.PYTHON,
                plugin_hooks.ARGS: [plugin_hooks.launcher_path(plugin_hooks.DISPATCHER)],
            }
        ],
    }
    assert handlers(claude_code_protocol.PRE_TOOL_USE) == [expected]


def test_must_run_the_dispatcher_in_the_background_after_every_batch_of_tool_calls() -> None:
    expected = {
        claude_code_protocol.HOOKS: [
            {
                claude_code_protocol.TYPE: plugin_hooks.COMMAND_TYPE,
                claude_code_protocol.COMMAND: plugin_hooks.PYTHON,
                plugin_hooks.ARGS: [plugin_hooks.launcher_path(plugin_hooks.DISPATCHER)],
                claude_code_protocol.HANDLER_ASYNC: True,
            }
        ],
    }
    assert handlers(claude_code_protocol.POST_TOOL_BATCH) == [expected]


def test_control_a_foreground_handler_carries_no_async_flag() -> None:
    assert claude_code_protocol.HANDLER_ASYNC not in plugin_hooks.handler(plugin_hooks.DISPATCHER, False)


def test_control_an_event_with_no_tool_takes_no_matcher() -> None:
    assert claude_code_protocol.MATCHER not in picks.first(handlers(claude_code_protocol.STOP_EVENT))


def test_must_write_the_document_as_text_ending_with_a_line_end() -> None:
    text = plugin_hooks.text()
    assert (json.loads(text), text.endswith(text_lines.LINE_END)) == (plugin_hooks.document(), True)
