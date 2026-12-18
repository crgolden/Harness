import ast
import os
import types
from collections.abc import Callable

import pytest

from harness.hooks import hook_exit_reach, hook_source_lint, shell_command_rules, stop_tokens, transcript_fold
from harness.shared import adapter_set, messages, text_lines, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import quoted

MODULE_JOIN = "."
SLASH = "/"
SPACE = " "
SLOT_OPEN = "{"
SLOT_CLOSE = "}"
CARET = "^"
BACKTICK = "`"
CHAIN = "; "
IMPORTING_MODULE = """from {package} import {module}
"""
EXITING = """import sys


def {name}():
    sys.exit()
"""
ASSIGNED_NONE = """{name} = None
"""
RETURNING_NONE = """def {name}():
    return None
"""
HANDLER_HEAD = """try:
    {call}()
except {caught}:
"""
HANDLER_BODY = """    {body}
"""
RECORDED_HANDLER = """try:
    {call}()
except {caught} as {bound}:
    {record}({bound})
"""
RAW_TOKEN_PATTERN = """{name} = re.compile({pattern})
"""
TOKEN_LINE_PATTERN = """{name} = stop_tokens.token_line(stop_tokens.{token})
"""
PLAIN_STRING = """{name} = {text}
"""
IMPORTING_BUILDER = """

def {built}():
    from {module} import {name}
    return {name}
"""
BUILT_ABOVE = """def {function}({bundle}=None):
    {reads} = {bundle} or {built}()
"""
GUARDED = """    try:
        return {reads}
    except {caught} as {bound}:
        {record}({bound})
"""
HANDED_ABOVE = """def {function}({bundle}):
    {reads} = {built_with}({bundle}, {built})
"""
CALLING_BUILDER = """

def {outer}():
    return {inner}()
"""
BUILT_INSIDE = """def {function}({bundle}=None):
    try:
        {reads} = {bundle} or {built}()
        return {reads}
    except {caught} as {bound}:
        {record}({bound})
"""
IMPORT_HEAD = """from {module} import {name}


"""
BUILDER_RETURNING_NONE = """

def {built}():
    return None
"""
MESSAGE_LINE = """{name} = messages.{kind}({key}, {text})
"""
HELD_MESSAGE_LINE = """{name} = messages.{kind}({key}, {held})
"""
READING = """

def {function}():
    return {name}
"""
READING_MEMBER = """

def {function}():
    return {owner}.{name}
"""
FORMATTED = """print({receiver}.{method}())
"""
IMPORTED_AS = """from {package} import {module} as {alias}
"""
FRAGMENT_LINE = """{name} = {text}
"""
SLOT_CALL = """print(messages.{text}({message}, {slot}={value}))
"""
OTHER_SLOT_CALL = """print({reader}.{text}({message}, {slot}={value}))
"""


def token() -> str:
    return generated.lowercase_token()


def source(root: str, module: str) -> str:
    return os.path.join(root, *module.split(MODULE_JOIN)) + workspace_names.PYTHON_SUFFIX


def dispatching(root: str, reached: str, text: str) -> FakeFiles:
    package, _, module = reached.rpartition(MODULE_JOIN)
    importing = IMPORTING_MODULE.format(package=package, module=module)
    return FakeFiles({source(root, hook_source_lint.DISPATCHER_MODULE): importing, source(root, reached): text})


def reached_module() -> str:
    return MODULE_JOIN.join((picks.first(hook_source_lint.DISPATCHER_MODULE.split(MODULE_JOIN)), token()))


def test_must_report_an_exit_in_a_module_the_dispatcher_reaches() -> None:
    root, reached = token(), reached_module()
    text = EXITING.format(name=token())
    files = dispatching(root, reached, text)
    found = hook_exit_reach.EXIT_AT.format(
        file=os.path.relpath(source(root, reached), root).replace(os.sep, SLASH), line=len(text.splitlines())
    )
    assert hook_source_lint.exit_problems(files, root) == [hook_source_lint.IN_PROCESS_EXIT.format(found)]


def test_must_report_a_walk_that_reaches_nothing_past_the_dispatcher() -> None:
    root = token()
    files = FakeFiles({source(root, hook_source_lint.DISPATCHER_MODULE): ASSIGNED_NONE.format(name=token())})
    assert hook_source_lint.exit_problems(files, root) == [hook_source_lint.UNREACHED_EXIT_RULE]


def test_control_a_dispatcher_reaching_only_clean_modules_has_no_problem() -> None:
    root, reached = token(), reached_module()
    clean = RETURNING_NONE.format(name=token())
    assert hook_source_lint.exit_problems(dispatching(root, reached, clean), root) == []


def handler_head(caught: str) -> str:
    return HANDLER_HEAD.format(call=token(), caught=caught)


def test_must_report_a_hook_handler_that_swallows_an_exception() -> None:
    folder, name = token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    head = handler_head(hook_source_lint.BROAD_EXCEPTION)
    files = FakeFiles({os.path.join(folder, name): head + HANDLER_BODY.format(body=hook_source_lint.PASS)})
    at = hook_source_lint.AT.format(module=name, line=len(head.splitlines()))
    assert hook_source_lint.swallow_problems(files, folder) == [hook_source_lint.SWALLOWED.format(at=at)]


def test_control_a_handler_that_records_its_exception_is_no_problem() -> None:
    folder, bound = token(), token()
    handler = RECORDED_HANDLER.format(
        call=token(), caught=hook_source_lint.BROAD_EXCEPTION, bound=bound, record=hook_source_lint.RECORD_CALL
    )
    files = FakeFiles({os.path.join(folder, generated.file_name(workspace_names.PYTHON_SUFFIX)): handler})
    assert hook_source_lint.swallow_problems(files, folder) == []


def fold_call(needles: list[ast.expr]) -> ast.Module:
    handed = ast.keyword(arg=hook_source_lint.FOLD_NEEDLES, value=ast.Tuple(elts=needles, ctx=ast.Load()))
    call = ast.Call(func=ast.Name(id=transcript_fold.fold.__name__, ctx=ast.Load()), args=[], keywords=[handed])
    return ast.fix_missing_locations(ast.Module(body=[ast.Expr(value=call)], type_ignores=[]))


def test_must_report_a_fold_handed_an_empty_needle_tuple() -> None:
    module = generated.file_name(workspace_names.PYTHON_SUFFIX)
    found = hook_source_lint.needleless_folds(fold_call([]), module)
    assert found == {hook_source_lint.AT.format(module=module, line=text_lines.FIRST_LINE)}


def test_control_a_fold_handed_a_needle_is_no_problem() -> None:
    needles: list[ast.expr] = [ast.Constant(value=token().encode())]
    assert hook_source_lint.needleless_folds(fold_call(needles), token()) == set()


def test_must_hold_the_empty_needle_fold_control() -> None:
    assert hook_source_lint.EMPTY_FOLD_CONTROL not in hook_source_lint.source_controls()


def test_must_hold_the_blank_needle_fold_control() -> None:
    assert hook_source_lint.BLANK_NEEDLE_CONTROL not in hook_source_lint.source_controls()


def test_must_hold_the_restarted_fold_control() -> None:
    assert hook_source_lint.RESTARTED_FOLD_CONTROL not in hook_source_lint.source_controls()


def test_must_report_a_folder_holding_no_hook_module() -> None:
    folder = token()
    files = FakeFiles({os.path.join(folder, generated.file_name(generated.extension())): generated.text()})
    assert hook_source_lint.swallow_problems(files, folder) == [hook_source_lint.NO_HOOK_MODULES.format(folder=folder)]


def raw_token_pattern(stop_token: str) -> str:
    pattern = hook_source_lint.RAW_PREFIX + quoted(CARET + stop_token + stop_tokens.TOKEN_COLON)
    return RAW_TOKEN_PATTERN.format(name=generated.uppercase_token(), pattern=pattern)


@pytest.mark.parametrize("hand_rolled_word", hook_source_lint.HAND_ROLLED_WORDS)
def test_must_report_a_raw_pattern_spelling_a_stop_token(hand_rolled_word: str) -> None:
    folder, name = token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    stop_token = hand_rolled_word
    text = raw_token_pattern(stop_token)
    files = FakeFiles({os.path.join(folder, name): text})
    at = hook_source_lint.AT.format(module=name, line=len(text.splitlines()))
    assert hook_source_lint.token_pattern_problems(files, folder) == [hook_source_lint.HAND_ROLLED_TOKEN.format(at=at)]


@pytest.mark.parametrize("hand_rolled_word", hook_source_lint.HAND_ROLLED_WORDS)
def test_control_the_tokens_own_module_may_spell_them(hand_rolled_word: str) -> None:
    folder = token()
    owned = raw_token_pattern(hand_rolled_word)
    files = FakeFiles({os.path.join(folder, hook_source_lint.TOKENS_OWNER): owned})
    assert hook_source_lint.token_pattern_problems(files, folder) == []


def test_control_a_pattern_built_from_the_token_names_is_no_problem() -> None:
    folder, name = token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    built = TOKEN_LINE_PATTERN.format(name=generated.uppercase_token(), token=generated.uppercase_token())
    files = FakeFiles({os.path.join(folder, name): built})
    assert hook_source_lint.token_pattern_problems(files, folder) == []


def test_control_a_plain_string_is_no_raw_pattern() -> None:
    folder, name = token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    text = PLAIN_STRING.format(name=generated.uppercase_token(), text=quoted(generated.text()))
    files = FakeFiles({os.path.join(folder, name): text})
    assert hook_source_lint.token_pattern_problems(files, folder) == []


def test_must_hold_the_token_pattern_control() -> None:
    assert hook_source_lint.TOKEN_CONTROL not in hook_source_lint.control_problems()


def builder() -> str:
    return hook_source_lint.BUILDER_PREFIX + token()


def importing(built: str, module: str, name: str) -> str:
    return IMPORTING_BUILDER.format(built=built, module=module, name=name)


def built_above(built: str, bundle: str, reads: str) -> str:
    return BUILT_ABOVE.format(function=token(), bundle=bundle, reads=reads, built=built)


def guarded(reads: str, caught: str) -> str:
    return GUARDED.format(reads=reads, caught=caught, bound=token(), record=hook_source_lint.RECORD_CALL)


def judged(text: str) -> tuple[str, list[str]]:
    name = generated.file_name(workspace_names.PYTHON_SUFFIX)
    return name, hook_source_lint.bundle_scope_problems([(name, ast.parse(text))])


def problems_of(text: str) -> list[str]:
    _, found = judged(text)
    return found


def test_must_report_a_bundle_built_above_its_broad_try() -> None:
    built, bundle, reads = builder(), token(), token()
    first = built_above(built, bundle, reads)
    imported = importing(built, reached_module(), token())
    name, found = judged(first + guarded(reads, hook_source_lint.BROAD_EXCEPTION) + imported)
    at = hook_source_lint.AT.format(module=name, line=len(first.splitlines()))
    assert found == [hook_source_lint.UNSCOPED_BUNDLE.format(at=at, builder=built)]


def handed_above(built: str, bundle: str, reads: str) -> str:
    return HANDED_ABOVE.format(
        function=token(), bundle=bundle, reads=reads, built_with=adapter_set.built.__name__, built=built
    )


def test_must_report_a_bundle_built_from_handed_adapters_above_its_broad_try() -> None:
    built, bundle, reads = builder(), token(), token()
    first = handed_above(built, bundle, reads)
    imported = importing(built, reached_module(), token())
    name, found = judged(first + guarded(reads, hook_source_lint.BROAD_EXCEPTION) + imported)
    at = hook_source_lint.AT.format(module=name, line=len(first.splitlines()))
    assert found == [hook_source_lint.UNSCOPED_BUNDLE.format(at=at, builder=built)]


def test_control_a_handed_builder_that_is_no_builder_is_no_problem() -> None:
    built, bundle, reads = builder(), token(), token()
    first = handed_above(token(), bundle, reads)
    imported = importing(built, reached_module(), token())
    assert problems_of(first + guarded(reads, hook_source_lint.BROAD_EXCEPTION) + imported) == []


def test_must_follow_a_builder_that_calls_a_builder_that_imports() -> None:
    outer, inner, bundle, reads = builder(), builder(), token(), token()
    first = built_above(outer, bundle, reads)
    calling = CALLING_BUILDER.format(outer=outer, inner=inner)
    imported = importing(inner, reached_module(), token())
    name, found = judged(first + guarded(reads, hook_source_lint.BROAD_EXCEPTION) + calling + imported)
    at = hook_source_lint.AT.format(module=name, line=len(first.splitlines()))
    assert found == [hook_source_lint.UNSCOPED_BUNDLE.format(at=at, builder=outer)]


def test_control_a_bundle_built_inside_its_try_is_no_problem() -> None:
    built = builder()
    text = BUILT_INSIDE.format(
        function=token(),
        bundle=token(),
        reads=token(),
        built=built,
        caught=hook_source_lint.BROAD_EXCEPTION,
        bound=token(),
        record=hook_source_lint.RECORD_CALL,
    )
    imported = importing(built, reached_module(), token())
    assert problems_of(text + imported) == []


def test_control_a_builder_importing_only_what_its_file_imports_is_no_problem() -> None:
    built, bundle, reads = builder(), token(), token()
    module, name = reached_module(), token()
    head = IMPORT_HEAD.format(module=module, name=name)
    text = head + built_above(built, bundle, reads) + guarded(reads, hook_source_lint.BROAD_EXCEPTION)
    imported = importing(built, module, name)
    other = importing(builder(), reached_module(), token())
    assert problems_of(text + imported + other) == []


def exempt_import_judged(module: str) -> list[str]:
    built, bundle, reads = builder(), token(), token()
    text = built_above(built, bundle, reads) + guarded(reads, hook_source_lint.BROAD_EXCEPTION)
    imported = importing(built, module, token())
    other = importing(builder(), reached_module(), token())
    return problems_of(text + imported + other)


def test_control_a_builder_importing_only_an_adapter_is_no_problem() -> None:
    adapter = hook_source_lint.ADAPTER_PACKAGE + hook_source_lint.DOT + token()
    assert exempt_import_judged(adapter) == []


def test_control_a_builder_importing_only_the_standard_library_is_no_problem() -> None:
    assert exempt_import_judged(ast.__name__) == []


def test_control_a_narrow_try_is_no_problem() -> None:
    built, bundle, reads = builder(), token(), token()
    text = built_above(built, bundle, reads) + guarded(reads, generated.uppercase_token())
    imported = importing(built, reached_module(), token())
    assert problems_of(text + imported) == []


def test_must_report_that_no_builder_imports_a_module_of_its_own() -> None:
    built, bundle, reads = builder(), token(), token()
    lone = BUILDER_RETURNING_NONE.format(built=built)
    text = built_above(built, bundle, reads) + guarded(reads, hook_source_lint.BROAD_EXCEPTION) + lone
    assert problems_of(text) == [hook_source_lint.NO_IMPORTING_BUILDER]


def test_must_see_the_planted_bundle_built_above_its_broad_try() -> None:
    assert hook_source_lint.UNSCOPED_CONTROL not in hook_source_lint.control_problems()


def message_module() -> str:
    return token() + workspace_names.PYTHON_SUFFIX


def message_name() -> str:
    return generated.uppercase_token() + stop_tokens.REASON_SUFFIX


def own_key(module: str, name: str) -> str:
    return messages.module_key(module.removesuffix(workspace_names.PYTHON_SUFFIX), name)


def message_line(name: str, key: str, text: str) -> str:
    return MESSAGE_LINE.format(name=name, kind=messages.Message.__name__, key=quoted(key), text=quoted(text))


def reading(name: str) -> str:
    return READING.format(function=token(), name=name)


def message_at(module: str) -> str:
    return hook_source_lint.AT.format(module=module, line=text_lines.FIRST_LINE)


def slot(name: str) -> str:
    return SLOT_OPEN + name + SLOT_CLOSE


def test_must_report_a_message_keyed_for_another_module() -> None:
    module, name, key = message_module(), message_name(), token()
    sources = [(module, ast.parse(message_line(name, key, token()) + reading(name)))]
    expected = hook_source_lint.WRONG_MESSAGE_KEY.format(
        at=message_at(module), name=name, key=key, expected=own_key(module, name)
    )
    assert hook_source_lint.message_problems(sources) == [expected]


def test_control_a_message_keyed_by_its_module_and_name_is_no_problem() -> None:
    module, name = message_module(), message_name()
    text = message_line(name, own_key(module, name), token()) + reading(name)
    assert hook_source_lint.message_problems([(module, ast.parse(text))]) == []


def test_must_report_a_message_rendered_nowhere() -> None:
    module, name = message_module(), message_name()
    sources = [(module, ast.parse(message_line(name, own_key(module, name), token())))]
    expected = hook_source_lint.UNUSED_MESSAGE.format(at=message_at(module), name=name)
    assert hook_source_lint.message_problems(sources) == [expected]


def test_control_a_message_another_module_reads_is_rendered() -> None:
    module, name, other = message_module(), message_name(), message_module()
    owner = message_line(name, own_key(module, name), token())
    reader = READING_MEMBER.format(function=token(), owner=token(), name=name)
    sources = [(module, ast.parse(owner)), (other, ast.parse(reader))]
    assert hook_source_lint.message_problems(sources) == []


def test_must_report_a_key_two_messages_share() -> None:
    module, name, twin = message_module(), message_name(), message_name()
    key = own_key(module, name)
    both = message_line(name, key, token()) + message_line(twin, key, token())
    sources = [(module, ast.parse(both + reading(name) + reading(twin)))]
    second = hook_source_lint.AT.format(module=module, line=len(both.splitlines()))
    expected = hook_source_lint.SHARED_MESSAGE_KEY.format(at=second, name=twin, key=key, first=message_at(module))
    assert expected in hook_source_lint.message_problems(sources)


def test_must_report_a_message_holding_a_head_a_hook_matches() -> None:
    module, name, head = message_module(), message_name(), picks.first(hook_source_lint.READ_BACK)
    text = SPACE.join((token(), head, token()))
    sources = [(module, ast.parse(message_line(name, own_key(module, name), text) + reading(name)))]
    expected = hook_source_lint.READ_BACK_MESSAGE.format(at=message_at(module), name=name, text=head)
    assert hook_source_lint.message_problems(sources) == [expected]


def test_must_report_a_message_whose_text_is_no_literal() -> None:
    module, name = message_module(), message_name()
    text = HELD_MESSAGE_LINE.format(
        name=name, kind=messages.Message.__name__, key=quoted(own_key(module, name)), held=token()
    )
    sources = [(module, ast.parse(text + reading(name)))]
    expected = hook_source_lint.UNREAD_MESSAGE.format(at=message_at(module), name=name)
    assert hook_source_lint.message_problems(sources) == [expected]


def test_must_report_that_no_module_registers_a_message() -> None:
    sources = [(message_module(), ast.parse(reading(message_name())))]
    assert hook_source_lint.message_problems(sources) == [hook_source_lint.NO_MESSAGES]


def test_must_see_the_planted_message_keyed_for_another_module() -> None:
    assert hook_source_lint.MESSAGE_CONTROL not in hook_source_lint.control_problems()


def formatted(receiver: str) -> str:
    return FORMATTED.format(receiver=receiver, method=hook_source_lint.FORMAT_METHOD)


def imported_as(module: str, alias: str) -> str:
    return IMPORTED_AS.format(package=token(), module=module.removesuffix(workspace_names.PYTHON_SUFFIX), alias=alias)


def test_must_report_a_message_formatted_in_its_own_module() -> None:
    module, name = message_module(), message_name()
    text = message_line(name, own_key(module, name), token()) + formatted(name)
    expected = hook_source_lint.FORMATTED_MESSAGE.format(
        at=hook_source_lint.AT.format(module=module, line=len(text.splitlines())), name=name
    )
    assert hook_source_lint.message_problems([(module, ast.parse(text))]) == [expected]


def test_must_report_a_message_formatted_through_its_modules_alias() -> None:
    module, name, reader, alias = message_module(), message_name(), message_module(), token()
    owner = message_line(name, own_key(module, name), token()) + reading(name)
    used = imported_as(module, alias) + formatted(MODULE_JOIN.join((alias, name)))
    expected = hook_source_lint.FORMATTED_MESSAGE.format(
        at=hook_source_lint.AT.format(module=reader, line=len(used.splitlines())), name=name
    )
    sources = [(module, ast.parse(owner)), (reader, ast.parse(used))]
    assert hook_source_lint.message_problems(sources) == [expected]


def test_control_a_same_named_constant_of_another_module_formatted_is_no_problem() -> None:
    module, name, reader, alias = message_module(), message_name(), message_module(), token()
    owner = message_line(name, own_key(module, name), token()) + reading(name)
    used = imported_as(message_module(), alias) + formatted(MODULE_JOIN.join((alias, name)))
    assert hook_source_lint.message_problems([(module, ast.parse(owner)), (reader, ast.parse(used))]) == []


def test_must_see_the_planted_message_formatted_directly() -> None:
    assert hook_source_lint.FORMAT_CONTROL not in hook_source_lint.control_problems()


def fragment_line(name: str) -> str:
    return FRAGMENT_LINE.format(name=name, text=quoted(generated.text()))


def slot_call(message_name_: str, slot_name: str, value: str) -> str:
    return SLOT_CALL.format(text=messages.text.__name__, message=message_name_, slot=slot_name, value=value)


def test_must_report_a_prose_constant_handed_to_a_text_slot_unregistered() -> None:
    module, name, fragment, held = message_module(), message_name(), message_name(), token()
    text = (
        fragment_line(fragment)
        + message_line(name, own_key(module, name), slot(held))
        + slot_call(name, held, fragment)
    )
    expected = hook_source_lint.UNREGISTERED_SLOT.format(
        at=hook_source_lint.AT.format(module=module, line=len(text.splitlines())), name=fragment
    )
    assert hook_source_lint.message_problems([(module, ast.parse(text))]) == [expected]


def test_must_report_another_modules_prose_constant_handed_through_its_alias() -> None:
    module, name, owner, fragment = message_module(), message_name(), message_module(), message_name()
    held, alias = token(), token()
    used = (
        imported_as(owner, alias)
        + message_line(name, own_key(module, name), slot(held))
        + slot_call(name, held, MODULE_JOIN.join((alias, fragment)))
    )
    sources = [(owner, ast.parse(fragment_line(fragment))), (module, ast.parse(used))]
    expected = hook_source_lint.UNREGISTERED_SLOT.format(
        at=hook_source_lint.AT.format(module=module, line=len(used.splitlines())), name=fragment
    )
    assert hook_source_lint.message_problems(sources) == [expected]


def test_control_a_registered_message_handed_to_a_text_slot_is_no_problem() -> None:
    module, name, held, slot_name = message_module(), message_name(), message_name(), token()
    text = (
        message_line(held, own_key(module, held), token())
        + message_line(name, own_key(module, name), slot(slot_name))
        + slot_call(name, slot_name, held)
    )
    assert hook_source_lint.message_problems([(module, ast.parse(text))]) == []


def test_control_a_prose_constant_handed_to_another_modules_text_function_is_no_slot() -> None:
    module, name, fragment, held, reader = message_module(), message_name(), message_name(), token(), token()
    text = (
        fragment_line(fragment)
        + message_line(name, own_key(module, name), slot(held))
        + OTHER_SLOT_CALL.format(reader=reader, text=messages.text.__name__, message=name, slot=held, value=fragment)
    )
    assert hook_source_lint.message_problems([(module, ast.parse(text))]) == []


def test_must_see_the_planted_fragment_handed_to_a_text_slot() -> None:
    assert hook_source_lint.SLOT_CONTROL not in hook_source_lint.control_problems()


def test_control_a_fixed_message_holding_a_head_a_hook_matches_is_no_problem() -> None:
    module, name, head = message_module(), message_name(), picks.first(hook_source_lint.READ_BACK)
    text = SPACE.join((token(), head, token()))
    line = MESSAGE_LINE.format(
        name=name, kind=messages.Fixed.__name__, key=quoted(own_key(module, name)), text=quoted(text)
    )
    assert hook_source_lint.message_problems([(module, ast.parse(line + reading(name)))]) == []


def test_must_see_the_planted_plain_message_holding_a_matched_head() -> None:
    assert hook_source_lint.READ_BACK_CONTROL not in hook_source_lint.control_problems()


def kind_name() -> str:
    return token().upper() + hook_source_lint.KIND_SUFFIX


def kind_module(**kinds: str) -> tuple[types.ModuleType, ast.Module]:
    made = types.ModuleType(token())
    vars(made).update(kinds)
    lines = [hook_source_lint.PLANTED_KIND_LINE.format(name=name, value=value) for name, value in kinds.items()]
    return made, ast.parse(text_lines.LINE_END.join(lines))


def full_name(module: types.ModuleType, name: str) -> str:
    return hook_source_lint.KIND_NAME.format(module=module.__name__, name=name)


def test_must_report_two_kinds_sharing_a_value() -> None:
    kind, first, second = generated.text(), kind_name(), kind_name()
    module, tree = kind_module(**{first: kind, second: kind})
    names = sorted((full_name(module, first), full_name(module, second)))
    expected = hook_source_lint.SHARED_KIND.format(names=hook_source_lint.KIND_JOIN.join(names), kind=kind)
    assert hook_source_lint.shared_kinds(hook_source_lint.module_kinds([(module, tree)])) == [expected]


def test_control_kinds_of_distinct_values_share_nothing() -> None:
    planted = kind_module(**{kind_name(): generated.text(), kind_name(): generated.text()})
    assert hook_source_lint.shared_kinds(hook_source_lint.module_kinds([planted])) == []


def test_control_a_kind_a_module_only_imports_is_not_its_own() -> None:
    name = kind_name()
    module, _ = kind_module(**{name: generated.text()})
    assert hook_source_lint.module_kinds([(module, ast.Module(body=[], type_ignores=[]))]) == {}


def test_control_a_name_without_the_kind_suffix_is_no_kind() -> None:
    planted = kind_module(**{token(): generated.text()})
    assert hook_source_lint.module_kinds([planted]) == {}


def no_kind_module(name: str) -> types.ModuleType:
    module, _ = kind_module()
    return module


def test_must_report_a_tree_holding_no_kind() -> None:
    module = os.path.join(hook_source_lint.HERE, generated.file_name(workspace_names.PYTHON_SUFFIX))
    source = hook_source_lint.PLANTED_KIND_LINE.format(name=token(), value=generated.text())
    files = FakeFiles({module: source})
    assert hook_source_lint.kind_problems(files, no_kind_module) == [hook_source_lint.NO_KINDS]


def test_must_hold_the_shared_kind_control() -> None:
    assert hook_source_lint.SHARED_KIND_CONTROL not in hook_source_lint.source_controls()


def one_hook_file() -> FakeFiles:
    module = os.path.join(hook_source_lint.HERE, generated.file_name(workspace_names.PYTHON_SUFFIX))
    return FakeFiles({module: generated.text()})


def carrying(text: str) -> Callable[[str], types.ModuleType]:
    made = types.ModuleType(token())
    vars(made)[token()] = messages.Message(token(), text)
    return lambda name: made


def python_command(separator: str, first: str, second: str) -> str:
    return shell_command_rules.PYTHON + SPACE + quoted(first) + separator + second


def test_must_report_a_hook_message_naming_a_command_the_shell_rule_refuses() -> None:
    text = BACKTICK + python_command(CHAIN, slot(token()), slot(token())) + BACKTICK
    filled = python_command(CHAIN, shell_command_rules.FILLED_SLOT, shell_command_rules.FILLED_SLOT)
    expected = [hook_source_lint.REFUSED_MESSAGE_COMMAND.format(command=filled)]
    assert hook_source_lint.message_command_problems(one_hook_file(), carrying(text)) == expected


def test_control_a_hook_message_naming_a_bare_command_is_clean() -> None:
    text = BACKTICK + python_command(SPACE, slot(token()), slot(token())) + BACKTICK
    assert hook_source_lint.message_command_problems(one_hook_file(), carrying(text)) == []


def test_must_report_a_catalog_naming_no_command() -> None:
    expected = [hook_source_lint.NO_MESSAGE_COMMANDS]
    assert hook_source_lint.message_command_problems(one_hook_file(), carrying(generated.text())) == expected


def test_must_hold_the_message_command_controls() -> None:
    assert hook_source_lint.message_command_controls() == []
