import copy
import dataclasses
import json
import os
import re
from typing import Any

import pytest

from harness.hooks import invoke_comment_reminder as hook
from harness.shared import claude_code_protocol, gates_checkout, messages, plain_words, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, dropped
from tests.words import folder, line, quoted, word

SLASH_COMMENT = "//"
BLOCK_OPEN = "/*"
BLOCK_CLOSE = "*/"
HASH = "#"
SHEBANG = "#!"
SHELL_BLOCK_OPEN = "<#"
SHELL_BLOCK_CLOSE = "#>"
SQL_COMMENT = "--"
STATEMENT_END = ";"
CALL = "()"
ASSIGN = "="
HELP_MARK = "."
DELETED_MARK = "-"
SLASH_LANGUAGES = (hook.CSHARP, hook.TYPESCRIPT, hook.JAVASCRIPT, hook.ASTRO)
HASH_LANGUAGES = (hook.PYTHON, claude_code_protocol.POWERSHELL, hook.SHELL, hook.YAML)
LANGUAGES = (*SLASH_LANGUAGES, *HASH_LANGUAGES, hook.CSS, hook.SQL)


@dataclasses.dataclass(frozen=True)
class ScopeData:
    extensions: dict[str, str]
    allowed: dict[str, str]
    suppression: str

    def text(self, **overrides: Any) -> str:
        patterns = {name: re.escape(marker) for name, marker in self.allowed.items()}
        patterns[hook.SUPPRESSION_PATTERN_NAME] = re.escape(self.suppression)
        document = {
            hook.EXTENSIONS: {extension: language for language, extension in self.extensions.items()},
            hook.PATTERNS: patterns,
        }
        return json.dumps({**document, **overrides})


def scope_data() -> ScopeData:
    extensions = {language: generated.EXTENSION_MARK + language.lower() for language in LANGUAGES}
    return ScopeData(extensions, {name: word() for name in hook.ALLOWED_PATTERN_NAMES}, word())


def uncovered_extension() -> str:
    return generated.EXTENSION_MARK + generated.letter()


SCOPE_DATA = scope_data()
SCOPE = hook.parse_scope(SCOPE_DATA.text())
WORKSPACE = folder(word())


def source_file(language: str, *folders: str) -> str:
    return os.path.join(WORKSPACE, generated.repo_name(), *folders, word() + SCOPE_DATA.extensions[language])


def edit(file_path: str, new: str, old: str | None = None) -> dict[str, Any]:
    return {
        claude_code_protocol.TOOL_NAME: claude_code_protocol.EDIT,
        hook.TOOL_RESPONSE: {},
        claude_code_protocol.TOOL_INPUT: {
            claude_code_protocol.FILE_PATH: file_path,
            claude_code_protocol.OLD_STRING: old,
            claude_code_protocol.NEW_STRING: new,
        },
    }


def patched(file_path: str, lines: list[str]) -> dict[str, Any]:
    payload = edit(file_path, word(), word())
    payload[hook.TOOL_RESPONSE] = {hook.STRUCTUREDPATCH: [{hook.PATCH_LINES: lines}]}
    return payload


def written(file_path: str, content: str, kind: str) -> dict[str, Any]:
    return {
        claude_code_protocol.TOOL_NAME: claude_code_protocol.WRITE,
        claude_code_protocol.TOOL_INPUT: {
            claude_code_protocol.FILE_PATH: file_path,
            claude_code_protocol.CONTENT: content,
        },
        hook.TOOL_RESPONSE: {hook.RESPONSE_TYPE: kind, hook.STRUCTUREDPATCH: []},
    }


def judged(payload: dict[str, Any]) -> messages.Text | None:
    return hook.reminder(payload, workspace=WORKSPACE, scope=SCOPE, files=FakeFiles(), environ={}, record=dropped)


def reminded(payload: dict[str, Any]) -> messages.Message | None:
    found = judged(payload)
    return None if found is None else found.message


def slash(slash_language: str = picks.first(SLASH_LANGUAGES)) -> str:
    return source_file(slash_language)


def hashed(hash_language: str = picks.first(HASH_LANGUAGES)) -> str:
    return source_file(hash_language)


def code() -> str:
    return line(word(), ASSIGN, word()) + STATEMENT_END


def test_must_parse_the_published_scope() -> None:
    assert SCOPE is not None
    extensions, allowed, suppression = SCOPE
    expected = {extension: language for language, extension in SCOPE_DATA.extensions.items()}
    assert (extensions, len(allowed), bool(suppression.search(SCOPE_DATA.suppression))) == (
        expected,
        len(hook.ALLOWED_PATTERN_NAMES),
        True,
    )


@pytest.mark.parametrize("language_member", LANGUAGES)
def test_must_read_a_scope_extension_in_any_case(language_member: str) -> None:
    extension, language = uncovered_extension(), language_member
    parsed = hook.parse_scope(SCOPE_DATA.text(**{hook.EXTENSIONS: {extension.upper(): language}}))
    assert parsed is not None
    assert picks.first(parsed) == {extension: language}


def test_control_no_scope_text_is_none() -> None:
    assert hook.parse_scope(None) is None


def test_control_a_scope_that_is_no_json_is_none() -> None:
    assert hook.parse_scope(BLOCK_OPEN + word()) is None


def test_control_a_scope_with_no_patterns_is_none() -> None:
    assert hook.parse_scope(json.dumps({hook.EXTENSIONS: {generated.extension(): word()}})) is None


def test_control_a_scope_with_no_extensions_is_none() -> None:
    assert hook.parse_scope(SCOPE_DATA.text(**{hook.EXTENSIONS: {}})) is None


@pytest.mark.parametrize("allowed_pattern_name", hook.ALLOWED_PATTERN_NAMES)
def test_control_a_scope_missing_an_allowed_pattern_is_none(allowed_pattern_name: str) -> None:
    allowed = dict(SCOPE_DATA.allowed)
    del allowed[allowed_pattern_name]
    missing = copy.replace(SCOPE_DATA, allowed=allowed)
    assert hook.parse_scope(missing.text()) is None


def test_control_no_gates_checkout_reads_no_scope() -> None:
    assert hook.load_scope(generated.blank(), files=FakeFiles(), record=dropped) is None


def test_must_load_the_scope_gates_publishes_in_its_checkout() -> None:
    gates = folder(word())
    files = FakeFiles({os.path.join(gates, *hook.COMMENT_PATTERNS): SCOPE_DATA.text()})
    assert hook.load_scope(gates, files=files, record=dropped) == SCOPE


def test_control_a_checkout_publishing_no_scope_reads_none_and_records_why() -> None:
    errors: list[BaseException] = []
    loaded = hook.load_scope(folder(word()), files=FakeFiles(), record=errors.append)
    assert (loaded, [type(error) for error in errors]) == (None, [FileNotFoundError])


@pytest.mark.parametrize("slash_language", SLASH_LANGUAGES)
def test_must_remind_of_a_slash_comment(slash_language: str) -> None:
    assert (
        reminded(edit(slash(slash_language=slash_language), line(SLASH_COMMENT, word()) + text_lines.LINE_END + code()))
        is hook.REMINDER
    )


def test_must_remind_of_a_slash_comment_after_a_statement() -> None:
    assert (
        reminded(edit(slash(), word() + CALL + STATEMENT_END + plain_words.SPACE + line(SLASH_COMMENT, word())))
        is hook.REMINDER
    )


def test_must_remind_of_a_slash_block_comment() -> None:
    assert reminded(edit(slash(), line(BLOCK_OPEN, word(), BLOCK_CLOSE))) is hook.REMINDER


@pytest.mark.parametrize("hash_language", HASH_LANGUAGES)
def test_must_remind_of_a_hash_comment_in_a_file_a_write_creates(hash_language: str) -> None:
    payload = written(hashed(hash_language=hash_language), line(HASH, word()) + text_lines.LINE_END + code(), word())
    assert reminded(payload) is hook.REMINDER


def test_must_remind_of_a_hash_comment_after_code() -> None:
    assert reminded(edit(hashed(), line(word(), word(), HASH, word()))) is hook.REMINDER


def test_must_remind_of_a_powershell_block_comment() -> None:
    payload = edit(source_file(claude_code_protocol.POWERSHELL), line(SHELL_BLOCK_OPEN, word(), SHELL_BLOCK_CLOSE))
    assert reminded(payload) is hook.REMINDER


def test_must_remind_of_a_sql_comment_outside_a_numbered_migration() -> None:
    assert reminded(edit(source_file(hook.SQL), line(SQL_COMMENT, word()))) is hook.REMINDER


def test_must_remind_of_a_css_block_comment() -> None:
    assert reminded(edit(source_file(hook.CSS), line(BLOCK_OPEN, word(), BLOCK_CLOSE))) is hook.REMINDER


def test_must_remind_of_a_comment_a_structured_patch_adds() -> None:
    lines = [plain_words.SPACE + code(), hook.ADDED_MARK + line(SLASH_COMMENT, word())]
    assert reminded(patched(slash(), lines)) is hook.REMINDER


def test_must_name_the_count_the_file_and_the_first_comment() -> None:
    file_path, comment = slash(), line(SLASH_COMMENT, word())
    expected = messages.text(hook.REMINDER, count=len([comment]), file=file_path, first=comment)
    assert judged(edit(file_path, comment + text_lines.LINE_END + code())) == expected


def test_control_code_alone_is_silent() -> None:
    assert judged(edit(slash(), code())) is None


def test_control_a_comment_the_old_string_held_is_silent() -> None:
    comment = line(SLASH_COMMENT, word())
    assert judged(edit(slash(), comment + text_lines.LINE_END + code(), comment + text_lines.LINE_END + code())) is None


def test_control_a_comment_only_as_patch_context_is_silent() -> None:
    lines = [plain_words.SPACE + line(SLASH_COMMENT, word()), DELETED_MARK + code(), hook.ADDED_MARK + code()]
    assert judged(patched(slash(), lines)) is None


def test_control_a_write_that_changed_nothing_is_silent() -> None:
    assert judged(written(hashed(), line(HASH, word()) + text_lines.LINE_END + code(), hook.UPDATE)) is None


def test_control_a_comment_mark_inside_a_string_is_silent() -> None:
    assert judged(edit(slash(), line(word(), ASSIGN, quoted(SLASH_COMMENT + word())) + STATEMENT_END)) is None


def test_control_a_hash_in_a_slash_language_is_silent() -> None:
    assert judged(edit(slash(), HASH + word())) is None


def test_control_a_suppression_named_inside_a_string_is_silent() -> None:
    assert judged(edit(hashed(), line(word(), ASSIGN, quoted(SCOPE_DATA.suppression)))) is None


@pytest.mark.parametrize("allowed_pattern_name", hook.ALLOWED_PATTERN_NAMES)
def test_control_a_comment_an_allowed_pattern_matches_is_silent(allowed_pattern_name: str) -> None:
    marker = SCOPE_DATA.allowed[allowed_pattern_name]
    assert judged(edit(slash(), line(SLASH_COMMENT, marker))) is None


def test_control_a_shebang_is_silent() -> None:
    assert judged(edit(hashed(), SHEBANG + folder(word()))) is None


def test_control_a_numbered_migration_header_is_silent() -> None:
    name = generated.digits(hook.MIGRATION_NUMBER_DIGITS) + hook.MIGRATION_NUMBER_END + word() + hook.SQL_SUFFIX
    file_path = os.path.join(WORKSPACE, generated.repo_name(), hook.MIGRATIONS_FOLDER, name)
    assert judged(written(file_path, line(SQL_COMMENT, word()) + text_lines.LINE_END + code(), word())) is None


def test_control_a_file_the_scope_does_not_cover_is_silent() -> None:
    file_path = os.path.join(WORKSPACE, generated.repo_name(), generated.file_name(uncovered_extension()))
    assert judged(edit(file_path, line(SLASH_COMMENT, word()))) is None


def test_control_a_path_outside_the_workspace_is_silent() -> None:
    file_path = folder(word(), generated.repo_name(), word() + SCOPE_DATA.extensions[hook.CSHARP])
    assert judged(edit(file_path, line(SLASH_COMMENT, word()))) is None


def test_control_a_tool_that_edits_no_file_is_silent() -> None:
    payload = {
        claude_code_protocol.TOOL_NAME: claude_code_protocol.POWERSHELL,
        claude_code_protocol.TOOL_INPUT: {claude_code_protocol.COMMAND: line(HASH, word())},
    }
    assert judged(payload) is None


def test_must_remind_that_a_suppression_directive_is_never_allowed() -> None:
    assert reminded(edit(hashed(), line(word(), SCOPE_DATA.suppression))) is hook.SUPPRESSION_REMINDER


def test_must_name_a_suppression_ahead_of_the_comment_beside_it() -> None:
    suppressed = line(SLASH_COMMENT, word(), SCOPE_DATA.suppression)
    assert reminded(edit(slash(), suppressed)) is hook.SUPPRESSION_REMINDER


@pytest.mark.parametrize("help_keyword", hook.HELP_KEYWORDS)
def test_must_remind_that_comment_based_help_is_never_allowed(help_keyword: str) -> None:
    keyword = HELP_MARK + help_keyword
    help_block = text_lines.LINE_END.join([SHELL_BLOCK_OPEN, keyword, word(), SHELL_BLOCK_CLOSE])
    assert reminded(edit(source_file(claude_code_protocol.POWERSHELL), help_block)) is hook.HELP_REMINDER


@pytest.mark.parametrize("help_keyword", hook.HELP_KEYWORDS)
def test_control_a_help_keyword_outside_powershell_is_no_help(help_keyword: str) -> None:
    keyword = HELP_MARK + help_keyword
    assert judged(edit(source_file(hook.PYTHON), line(keyword, ASSIGN, word()))) is None


def test_must_cut_a_long_first_comment_to_its_limit() -> None:
    kept = SLASH_COMMENT + generated.lowercase_token(hook.FIRST_LINE_LIMIT - len(hook.CUT_MARK) - len(SLASH_COMMENT))
    file_path = slash()
    expected = messages.text(hook.REMINDER, count=len([kept]), file=file_path, first=kept + hook.CUT_MARK)
    assert judged(edit(file_path, kept + word())) == expected


def test_control_a_first_comment_at_its_limit_is_kept_whole() -> None:
    comment = SLASH_COMMENT + generated.lowercase_token(hook.FIRST_LINE_LIMIT - len(SLASH_COMMENT))
    file_path = slash()
    assert judged(edit(file_path, comment)) == messages.text(
        hook.REMINDER, count=len([comment]), file=file_path, first=comment
    )


def test_must_read_the_workspace_and_the_scope_from_the_environment() -> None:
    gates = folder(word())
    files = FakeFiles({os.path.join(gates, *hook.COMMENT_PATTERNS): SCOPE_DATA.text()})
    environ = {
        session_home.WORKSPACE_VARIABLE: WORKSPACE,
        gates_checkout.GATE_LIBRARY: os.path.join(gates, generated.file_name(generated.extension())),
    }
    payload = edit(slash(), line(SLASH_COMMENT, word()))
    found = hook.reminder(payload, files=files, environ=environ, record=dropped)
    assert found is not None
    assert found.message is hook.REMINDER
