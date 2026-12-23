import os
from typing import Any

import pytest

from harness.hooks import doc_state_check
from harness.hooks import invoke_comment_reminder as added
from harness.hooks import invoke_doc_prose_reminder as hook
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, plain_words, text_lines, workspace_names
from harness.skills.docs_audit import prose_lint
from harness.testing import generated
from tests import picks
from tests.fakes import fake_adapters

DRIVE = generated.upper_letter() + ":" + os.sep


class Scanner:
    def __init__(self, hits: list[tuple[str, str]] | None = None) -> None:
        self.hits = hits or []
        self.lines: list[str] = []

    def __call__(self, line: str) -> list[tuple[str, str]]:
        self.lines.append(line)
        return self.hits


STATUS_DOC = generated.file_name(workspace_names.MARKDOWN_SUFFIX)


def place() -> tuple[hook.Prose, str]:
    root = os.path.join(DRIVE, generated.lowercase_token())
    doc = os.path.join(DRIVE, generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    return hook.Prose(transient=(root,), status_docs=frozenset({STATUS_DOC})), doc


def edit(file_path: str, new: str, old: str | None = None) -> dict[str, Any]:
    return {
        protocol.TOOL_NAME: protocol.EDIT,
        added.TOOL_RESPONSE: {},
        protocol.TOOL_INPUT: {
            protocol.FILE_PATH: file_path,
            protocol.OLD_STRING: old or generated.blank(),
            protocol.NEW_STRING: new,
        },
    }


def write(file_path: str, content: str, response_type: str | None = None) -> dict[str, Any]:
    return {
        protocol.TOOL_NAME: protocol.WRITE,
        protocol.TOOL_INPUT: {protocol.FILE_PATH: file_path, protocol.CONTENT: content},
        added.TOOL_RESPONSE: {added.RESPONSE_TYPE: response_type, added.STRUCTUREDPATCH: []},
    }


def patched(file_path: str, lines: list[str]) -> dict[str, Any]:
    return {
        protocol.TOOL_NAME: protocol.EDIT,
        protocol.TOOL_INPUT: {
            protocol.FILE_PATH: file_path,
            protocol.OLD_STRING: generated.lowercase_token(),
            protocol.NEW_STRING: generated.lowercase_token(),
        },
        added.TOOL_RESPONSE: {added.STRUCTUREDPATCH: [{added.PATCH_LINES: lines}]},
    }


def reminded(file_path: str, prose_lines: list[str]) -> str:
    return hook.REMINDER.format(count=len(prose_lines), file=file_path, rule=hook.RULE_FILE)


def test_must_remind_an_edit_adding_a_prose_line_to_a_permanent_doc() -> None:
    prose, doc, line = *place(), generated.text()
    assert hook.reminder(edit(doc, line), None, prose) == reminded(doc, [line])


def test_must_count_every_added_prose_line() -> None:
    prose, doc = place()
    lines = [generated.text(), generated.text()]
    assert hook.reminder(edit(doc, text_lines.LINE_END.join(lines)), None, prose) == reminded(doc, lines)


def test_control_a_line_the_edit_already_held_is_not_added() -> None:
    prose, doc = place()
    kept, new = generated.text(), generated.text()
    assert hook.reminder(edit(doc, kept + text_lines.LINE_END + new, kept), None, prose) == reminded(doc, [new])


def test_control_blank_added_lines_are_not_prose() -> None:
    prose, doc = place()
    lines = [generated.text(), generated.text()]
    new = (text_lines.LINE_END + text_lines.LINE_END).join(lines)
    assert hook.reminder(edit(doc, new), None, prose) == reminded(doc, lines)


def test_must_quote_each_tell_the_scanner_finds() -> None:
    prose, doc = place()
    line, label, found = generated.text(), generated.lowercase_token(), generated.lowercase_token()
    tells = hook.TELLS_HEADER.format(tells=hook.TELL_ROW.format(label=label, found=found, line=line))
    assert hook.reminder(edit(doc, line), Scanner([(label, found)]), prose) == reminded(doc, [line]) + tells


def test_must_hand_the_scanner_every_added_prose_line() -> None:
    prose, doc = place()
    first, second = generated.text(), generated.text()
    scanner = Scanner()
    hook.reminder(edit(doc, first + text_lines.LINE_END + second), scanner, prose)
    assert scanner.lines == [first, second]


def test_must_quote_at_most_the_tell_limit() -> None:
    prose, doc = place()
    line, label, found = generated.text(), generated.lowercase_token(), generated.lowercase_token()
    row = hook.TELL_ROW.format(label=label, found=found, line=line)
    scanner = Scanner([(label, found)] * (hook.TELL_LIMIT + generated.count()))
    expected = reminded(doc, [line]) + hook.TELLS_HEADER.format(tells=text_lines.LINE_END.join([row] * hook.TELL_LIMIT))
    assert hook.reminder(edit(doc, line), scanner, prose) == expected


def test_control_a_scanner_finding_nothing_adds_no_tells_section() -> None:
    prose, doc, line = *place(), generated.text()
    assert hook.reminder(edit(doc, line), Scanner(), prose) == reminded(doc, [line])


def test_must_cut_a_quoted_line_past_the_limit_to_the_limit() -> None:
    clipped = hook.clip(generated.lowercase_token(hook.LINE_LIMIT + generated.count()))
    assert len(clipped) == hook.LINE_LIMIT
    assert clipped.endswith(hook.ELLIPSIS)


def test_control_a_quoted_line_at_the_limit_is_kept_whole() -> None:
    line = generated.lowercase_token(hook.LINE_LIMIT)
    assert hook.clip(line) == line


def test_must_quote_the_added_line_stripped() -> None:
    prose, doc = place()
    line, label, found = generated.text(), generated.lowercase_token(), generated.lowercase_token()
    expected = reminded(doc, [line]) + hook.TELLS_HEADER.format(
        tells=hook.TELL_ROW.format(label=label, found=found, line=line)
    )
    padded = generated.blank() + line + generated.blank()
    assert hook.reminder(edit(doc, padded), Scanner([(label, found)]), prose) == expected


def test_must_remind_the_added_lines_of_a_structured_patch() -> None:
    prose, doc = place()
    added_line = generated.text()
    lines = [generated.text(), added.ADDED_MARK + added_line]
    assert hook.reminder(patched(doc, lines), None, prose) == reminded(doc, [added_line])


def test_control_a_patch_adding_no_prose_is_silent() -> None:
    prose, doc = place()
    assert hook.reminder(patched(doc, [generated.text(), added.ADDED_MARK]), None, prose) is None


def test_must_remind_a_write_of_a_new_doc() -> None:
    prose, doc = place()
    lines = [generated.text(), generated.text()]
    assert hook.reminder(write(doc, text_lines.LINE_END.join(lines)), None, prose) == reminded(doc, lines)


def test_control_a_write_that_updated_the_doc_with_no_patch_is_silent() -> None:
    prose, doc = place()
    assert hook.reminder(write(doc, generated.text(), added.UPDATE), None, prose) is None


@pytest.mark.parametrize("fence_mark", plain_words.FENCE_MARKS)
def test_control_only_a_fenced_block_added_is_silent(fence_mark: str) -> None:
    prose, doc = place()
    fence = fence_mark
    new = fence + text_lines.LINE_END + generated.text() + text_lines.LINE_END + fence
    assert hook.reminder(edit(doc, new), None, prose) is None


@pytest.mark.parametrize("fence_mark", plain_words.FENCE_MARKS)
def test_must_remind_prose_after_a_fence_closes(fence_mark: str) -> None:
    prose, doc = place()
    fence = fence_mark
    after = generated.text()
    new = text_lines.LINE_END.join([fence, generated.text(), fence, after])
    assert hook.reminder(edit(doc, new), None, prose) == reminded(doc, [after])


def test_control_a_doc_under_a_transient_root_is_silent() -> None:
    prose, _ = place()
    doc = os.path.join(picks.first(prose.transient), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    assert hook.reminder(edit(doc, generated.text()), None, prose) is None


def test_must_remind_a_doc_beside_a_transient_root_sharing_its_name() -> None:
    prose, _ = place()
    doc = os.path.join(
        picks.first(prose.transient) + generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )
    line = generated.text()
    assert hook.reminder(edit(doc, line), None, prose) == reminded(doc, [line])


def test_control_a_doc_in_a_memory_folder_is_silent() -> None:
    prose, _ = place()
    doc = os.path.join(
        DRIVE, generated.lowercase_token(), protocol.MEMORY_FOLDER, generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )
    assert hook.reminder(edit(doc, generated.text()), None, prose) is None


def test_control_a_doc_in_a_scratchpad_folder_is_silent() -> None:
    prose, _ = place()
    doc = os.path.join(
        DRIVE,
        generated.lowercase_token(),
        protocol.SCRATCHPAD_FOLDER,
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    )
    assert hook.reminder(edit(doc, generated.text()), None, prose) is None


def test_control_a_status_bearing_doc_by_name_is_silent() -> None:
    prose, _ = place()
    doc = os.path.join(DRIVE, generated.lowercase_token(), STATUS_DOC.upper())
    assert hook.reminder(edit(doc, generated.text()), None, prose) is None


@pytest.mark.parametrize("exempt_prefix", doc_state_check.EXEMPT_PREFIXES)
def test_control_a_status_bearing_doc_by_prefix_is_silent(exempt_prefix: str) -> None:
    prose, _ = place()
    name = exempt_prefix + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    doc = os.path.join(DRIVE, generated.lowercase_token(), name)
    assert hook.reminder(edit(doc, generated.text()), None, prose) is None


def test_must_judge_a_markdown_suffix_in_capitals_as_markdown() -> None:
    prose, _ = place()
    doc = os.path.join(
        DRIVE, generated.lowercase_token(), generated.lowercase_token() + workspace_names.MARKDOWN_SUFFIX.upper()
    )
    assert hook.in_scope(edit(doc, generated.text()), prose)


def test_control_a_file_that_is_not_markdown_is_out_of_scope() -> None:
    prose, _ = place()
    doc = os.path.join(DRIVE, generated.lowercase_token(), generated.file_name(generated.lowercase_token()))
    assert not hook.in_scope(edit(doc, generated.text()), prose)


def test_control_a_tool_that_is_no_edit_is_out_of_scope() -> None:
    prose, doc = place()
    payload = edit(doc, generated.text())
    payload[protocol.TOOL_NAME] = generated.uppercase_token()
    assert not hook.in_scope(payload, prose)


def test_control_an_edit_naming_no_file_is_out_of_scope() -> None:
    prose, _ = place()
    payload = {protocol.TOOL_NAME: protocol.EDIT, protocol.TOOL_INPUT: {}}
    assert not hook.in_scope(payload, prose)


def test_must_load_prose_lints_own_line_scanner() -> None:
    recorded: list[BaseException] = []
    assert hook.load_lint(recorded.append) is prose_lint.scan_line


def test_must_build_the_transient_roots_from_the_handed_adapters() -> None:
    adapters = fake_adapters()
    account = claude_temp.account_root_of(adapters)
    plans = os.path.join(claude_temp.home_in(adapters.environ), claude_temp.CLAUDE_FOLDER, hook.PLANS)
    assert hook.process_prose(adapters).transient == (
        adapters.files.temp_dir(),
        claude_temp.temp_root_of(adapters),
        account,
        plans,
        *doc_state_check.state_roots_under(account, claude_temp.gate_slot_root_of(adapters)),
    )


def test_must_read_the_status_docs_from_the_handed_adapters() -> None:
    adapters = fake_adapters(environ={env_names.HARNESS_STATUS_DOCS: STATUS_DOC})
    assert hook.process_prose(adapters).status_docs == frozenset({STATUS_DOC})


def test_control_a_plan_under_the_handed_profile_is_transient() -> None:
    profile = os.path.join(DRIVE, generated.lowercase_token())
    adapters = fake_adapters(environ={env_names.USERPROFILE: profile})
    plan = os.path.join(
        profile, claude_temp.CLAUDE_FOLDER, hook.PLANS, generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )
    assert not hook.in_scope(edit(plan, generated.text()), adapters)


def test_control_a_scanner_that_loads_records_nothing() -> None:
    recorded: list[BaseException] = []
    hook.load_lint(recorded.append)
    assert recorded == []
