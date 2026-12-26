import ast
import copy
import dataclasses
import os

import pytest

from harness.hooks import transcript_read_lint as lint
from harness.shared import claude_code_protocol, harness_root, text_lines, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles

HANDLER_DEFINITIONS = """import {imported}

{constant} = {imported}.{constant}
{hidden_constant} = {imported}.{constant}
{annotated}: int = {imported}.{constant}


class {kind}:
    pass


def {question}():
    return {hidden}()


def {hidden}():
    return {constant}
"""
QUERY = """WANTED = store.{query}({types}=frozenset({{{kind}}}))
"""
REACHED = """{name} = {handler}.{internal}
"""
IMPORTED_HANDLER = """from {package} import {handler}


"""
IMPORTED_HANDLER_AS = """from {package} import {handler} as {alias}


"""
IMPORTED_MODULE = """import {module} as {handler}


"""
IMPORTED_NAME = """from {module} import {internal}
"""
IMPORTED_NAME_AS = """from {module} import {internal} as {alias}


"""
IMPORTED_PLAINLY = """import {module}


"""
SHADOWING = """def {function}({handler}):
    return {handler}.{internal}
"""
SHADOWED_VALUE = """def {function}({handler}):
    return {handler}
"""
BUILT = """{name} = {owner}.{built}()
"""
MARK_KIND = """class {kind}({base}):
    pass


"""
QUESTION = """def {question}({parameter}) -> {returned}:
    return {body}


"""
PROTOCOL_QUERY = """WANTED = store.{query}({types}=frozenset({{protocol.{kind}}}))
"""
READ_BACK = """def {function}({parameter}):
    return {handler}.{reader}({parameter}.get({key!r}))
"""
HANDED_BARE = """{handler}
"""
HANDED_BY_GETATTR = """getattr({handler}, {quoted})
"""
HANDED_TO_CALL = """{function}({handler})
"""
ANNOTATED = """def {name}(mark: {handler}.{mark}) -> {handler}.{mark}:
    return mark
"""
JUDGED = """{name} = None
"""
PERSISTED = """def {function}({parameter}):
    return {handler}.{reader}({value})
"""
PERSISTED_HELD = """def {function}({parameter}):
    {held} = {value}
    return {handler}.{reader}({held})
"""
HELD_READ_BACK = """def {function}({parameter}):
    {held} = {parameter}.get({key!r})
    return {handler}.{reader}({held})
"""
HANDLE_SOURCE = """{public} = {public_text!r}
{private} = {text!r}


class {kind}:
    {hidden}: str


"""
TAKES_HANDLE = """from {package} import {handle}


def {question}({parameter}: {handle}.{kind}):
    return {parameter}


"""
TAKES_HANDLE_SECOND = """from {package} import {handle}


def {question}({first}, {parameter}: {handle}.{kind}):
    return {parameter}


"""
MADE = """{name} = {maker}({argument!r})
"""
OPENED = """def {function}({parameter}):
    return {parameter}.{hidden}
"""
KEYED = """{name} = {payload}[{key}]
"""
ANNOTATED_TEXT = """{private}: str = {text!r}
"""
HANDED_KIND = """{name} = {function}({kind})
"""
ALIASED_KIND = """{name} = {kind}
"""
SPREAD_KIND = """{name} = {function}(*[{kind}])
"""
KEYWORD_SPREAD_KIND = """{name} = {function}(**{{{key!r}: {kind}}})
"""
RETURNED_KIND = """def {function}(): return {kind}
"""
DEFAULTED_KIND = """{name} = lambda {parameter}={kind}: {parameter}
"""
LISTED_KIND = """{name} = [{kind}]
"""
CHOSEN_KIND = """{name} = {kind} if {other} else {other}
"""
WALRUS_KIND = """{name} = ({other} := {kind})
"""
LOOPED_KIND = """for {name} in ({kind},): pass
"""
EITHER_KIND = """{name} = {other} or {kind}
"""
SLICED_KIND = """{name} = {other}[{kind}]
"""
BOUND_KIND = """def {function}[{parameter}: {kind} = {kind}](): pass
"""
TYPED_KIND = """{alias} = Callable[[{kind}], int]


def {function}({parameter}: {kind}) -> list[{kind}]:
    return [{parameter}]
"""
BARE_HANDLE = """class {kind}:
    {field}: str


"""


def name() -> str:
    return generated.lowercase_token()


def owner_name() -> str:
    return name().capitalize()


def module() -> str:
    return generated.file_name(workspace_names.PYTHON_SUFFIX)


def private() -> str:
    return lint.PRIVATE_MARK + name()


MARK = owner_name()
MARK_READER = name()
HANDLE_KIND = owner_name()
HANDLE_BUILDER = name()
HIDDEN = private()
TEXT_HEAD, TEXT_TAIL = name(), name()
HANDLE = lint.Handle(
    name=name(),
    offered=frozenset({HANDLE_KIND, HANDLE_BUILDER}),
    kinds=frozenset({HANDLE_KIND}),
    hidden=frozenset({HIDDEN}),
    texts=frozenset({TEXT_HEAD + TEXT_TAIL}),
)
HANDLER = lint.Handler(
    name=name(),
    offered=frozenset({name()}),
    marks=frozenset({MARK}),
    mark_readers=frozenset({MARK_READER}),
    handles=(HANDLE,),
)
HANDLER_FILE = os.path.join(harness_root.TRANSCRIPTS, HANDLER.name + workspace_names.PYTHON_SUFFIX)


def persisted(parameter: str, value: str) -> str:
    return PERSISTED.format(function=name(), parameter=parameter, handler=HANDLER.name, reader=MARK_READER, value=value)


def test_must_name_the_bookkeeping_types_by_every_protocol_name_bound_to_them() -> None:
    bound = {getattr(claude_code_protocol, kind) for kind in lint.BOOKKEEPING_NAMES}
    assert bound == set(claude_code_protocol.BOOKKEEPING_TYPES)


def reach_at(text: str) -> tuple[list[str], str]:
    where = module()
    return lint.handler_reach([(where, ast.parse(text))]), lint.AT.format(module=where, line=text_lines.FIRST_LINE)


@pytest.mark.parametrize("built", lint.STORE_TYPES)
def test_must_report_a_store_type_built_outside_the_handler(built: str) -> None:
    found, at = reach_at(BUILT.format(name=name(), owner=name(), built=built))
    assert found == [lint.HANDLER_REACH.format(at=at, names=built)]


def test_control_a_question_asked_of_the_handler_is_no_reach() -> None:
    found, _ = reach_at(REACHED.format(name=name(), handler=HANDLER.name, internal=name()))
    assert found == []


def test_must_report_a_transcript_mark_built_outside_the_handler() -> None:
    where = module()
    found = lint.minted_marks([(where, ast.parse(BUILT.format(name=name(), owner=HANDLER.name, built=MARK)))], HANDLER)
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert found == [lint.MINTED_MARK.format(at=at, handler=HANDLER.module, names=MARK)]


def test_must_report_a_computed_value_handed_to_the_mark_reader() -> None:
    where, size = module(), name()
    text = persisted(size, f"{size} - {generated.count()}")
    found = lint.minted_marks([(where, ast.parse(text))], HANDLER)
    at = lint.AT.format(module=where, line=len(text.splitlines()))
    assert found == [lint.COMPUTED_MARK.format(at=at, handler=HANDLER.module, names=MARK_READER)]


def persisted_held(parameter: str, value: str) -> str:
    return PERSISTED_HELD.format(
        function=name(), parameter=parameter, held=name(), value=value, handler=HANDLER.name, reader=MARK_READER
    )


def test_must_report_a_computed_value_held_in_a_local_before_the_mark_reader() -> None:
    where, size = module(), name()
    text = persisted_held(size, f"{size} - {generated.count()}")
    found = lint.minted_marks([(where, ast.parse(text))], HANDLER)
    at = lint.AT.format(module=where, line=len(text.splitlines()))
    assert found == [lint.COMPUTED_MARK.format(at=at, handler=HANDLER.module, names=MARK_READER)]


def test_control_a_value_read_back_into_a_local_is_no_computed_mark() -> None:
    text = HELD_READ_BACK.format(
        function=name(), parameter=name(), held=name(), key=name(), handler=HANDLER.name, reader=MARK_READER
    )
    assert lint.minted_marks([(module(), ast.parse(text))], HANDLER) == []


def test_control_a_value_read_back_as_persisted_is_no_computed_mark() -> None:
    text = READ_BACK.format(function=name(), parameter=name(), handler=HANDLER.name, reader=MARK_READER, key=name())
    assert lint.minted_marks([(module(), ast.parse(text))], HANDLER) == []


def test_control_a_mark_only_named_in_an_annotation_is_no_mark_built() -> None:
    held = ANNOTATED.format(name=name(), handler=HANDLER.name, mark=MARK)
    assert lint.minted_marks([(module(), ast.parse(held))], HANDLER) == []


def planted_handler(files: FakeFiles, text: str) -> str:
    stem = name()
    files.write_text(os.path.join(harness_root.TRANSCRIPTS, stem + workspace_names.PYTHON_SUFFIX), text)
    return stem


def test_must_judge_a_mark_built_under_the_hooks() -> None:
    files, path, mark = FakeFiles(), os.path.join(harness_root.HOOKS, module()), owner_name()
    stem = planted_handler(files, MARK_KIND.format(kind=mark, base=lint.MARK_BASES[0]))
    files.write_text(path, BUILT.format(name=name(), owner=stem, built=mark))
    where = os.path.relpath(path, harness_root.PACKAGE).replace(os.sep, lint.SLASH)
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    handler = lint.HANDLER_PACKAGE_IMPORT + "." + stem
    assert lint.MINTED_MARK.format(at=at, handler=handler, names=mark) in lint.problems(files)


def handler_import(alias: str | None = None) -> str:
    if alias is None:
        return IMPORTED_HANDLER.format(package=lint.HANDLER_PACKAGE_IMPORT, handler=HANDLER.name)
    return IMPORTED_HANDLER_AS.format(package=lint.HANDLER_PACKAGE_IMPORT, handler=HANDLER.name, alias=alias)


def handle_import() -> str:
    return IMPORTED_HANDLER.format(package=lint.HANDLER_PACKAGE_IMPORT, handler=HANDLE.name)


def surface_of(text: str, offered: tuple[str, ...]) -> tuple[list[str], str]:
    where = module()
    line = len(text.splitlines())
    found = lint.off_surface([(where, ast.parse(text))], copy.replace(HANDLER, offered=frozenset(offered)))
    return found, lint.AT.format(module=where, line=line)


def off_surface(at: str, internal: str) -> str:
    return lint.OFF_SURFACE.format(at=at, handler=HANDLER.module, name=internal)


def test_must_report_a_reach_past_the_handlers_surface() -> None:
    internal = name()
    found, at = surface_of(handler_import() + REACHED.format(name=name(), handler=HANDLER.name, internal=internal), ())
    assert found == [off_surface(at, internal)]


def test_must_report_a_reach_through_the_handler_imported_under_another_name() -> None:
    alias, internal = name(), name()
    text = handler_import(alias) + REACHED.format(name=name(), handler=alias, internal=internal)
    found, at = surface_of(text, ())
    assert found == [off_surface(at, internal)]


def test_must_report_a_reach_through_the_handler_module_imported_whole() -> None:
    alias, internal = name(), name()
    text = IMPORTED_MODULE.format(module=HANDLER.module, handler=alias)
    found, at = surface_of(text + REACHED.format(name=name(), handler=alias, internal=internal), ())
    assert found == [off_surface(at, internal)]


def test_must_report_a_reach_through_the_handlers_full_name() -> None:
    internal = name()
    found, at = surface_of(REACHED.format(name=name(), handler=HANDLER.module, internal=internal), ())
    assert found == [off_surface(at, internal)]


def test_must_report_a_name_imported_from_the_handler_past_its_surface() -> None:
    internal = name()
    found, at = surface_of(IMPORTED_NAME.format(module=HANDLER.module, internal=internal), ())
    assert found == [off_surface(at, internal)]


def test_control_a_name_the_surface_offers_is_no_problem() -> None:
    offered = name()
    text = handler_import() + REACHED.format(name=name(), handler=HANDLER.name, internal=offered)
    found, _ = surface_of(text + IMPORTED_NAME.format(module=HANDLER.module, internal=offered), (offered,))
    assert found == []


def test_control_a_parameter_shadowing_the_handler_is_no_reach() -> None:
    text = handler_import() + SHADOWING.format(function=name(), handler=HANDLER.name, internal=name())
    found, _ = surface_of(text, ())
    assert found == []


def test_control_a_module_that_does_not_import_the_handler_reaches_nothing() -> None:
    found, _ = surface_of(REACHED.format(name=name(), handler=HANDLER.name, internal=name()), ())
    assert found == []


def test_must_report_a_reach_past_the_handle_modules_surface() -> None:
    where, internal = module(), private()
    text = handle_import() + REACHED.format(name=name(), handler=HANDLE.name, internal=internal)
    at = lint.AT.format(module=where, line=len(text.splitlines()))
    found = lint.off_surface([(where, ast.parse(text))], HANDLE)
    assert found == [lint.OFF_SURFACE.format(at=at, handler=HANDLE.module, name=internal)]


def test_control_a_name_the_handle_module_offers_is_no_problem() -> None:
    text = handle_import() + REACHED.format(name=name(), handler=HANDLE.name, internal=HANDLE_KIND)
    assert lint.off_surface([(module(), ast.parse(text))], HANDLE) == []


def test_must_offer_exactly_the_handlers_top_level_definitions_without_a_leading_underscore() -> None:
    constant, annotated, kind, question = name().upper(), name().upper(), name().capitalize(), name()
    text = HANDLER_DEFINITIONS.format(
        imported=name(),
        constant=constant,
        hidden_constant=private(),
        annotated=annotated,
        kind=kind,
        question=question,
        hidden=private(),
    )
    assert lint.offered_by(ast.parse(text)) == {constant, annotated, kind, question}


def surface_reach(internal: str | None) -> tuple[list[str], str]:
    files, offered = FakeFiles(), name()
    handler = HANDLER_DEFINITIONS.format(
        imported=name(),
        constant=name().upper(),
        hidden_constant=private(),
        annotated=name().upper(),
        kind=name().capitalize(),
        question=offered,
        hidden=private(),
    )
    files.write_text(HANDLER_FILE, handler)
    reached = offered if internal is None else internal
    text = handler_import() + REACHED.format(name=name(), handler=HANDLER.name, internal=reached)
    path = os.path.join(harness_root.HOOKS, module())
    files.write_text(path, text)
    at = lint.AT.format(module=hooks_module(path), line=len(text.splitlines()))
    return lint.problems(files), off_surface(at, reached)


def test_must_judge_a_reach_against_the_handlers_own_source() -> None:
    found, reach = surface_reach(private())
    assert reach in found


def test_control_a_question_the_handlers_source_defines_is_offered() -> None:
    found, reach = surface_reach(None)
    assert reach not in found


def part_import_shapes(part: str) -> list[str]:
    dotted = lint.HANDLER_PACKAGE_IMPORT + "." + part
    return [
        IMPORTED_HANDLER.format(package=lint.HANDLER_PACKAGE_IMPORT, handler=part),
        IMPORTED_MODULE.format(module=dotted, handler=name()),
        IMPORTED_NAME.format(module=dotted, internal=name()),
    ]


@pytest.mark.parametrize("shape", range(len(part_import_shapes(HANDLER.name))))
def test_must_report_every_shape_of_import_of_a_handler_part(shape: int) -> None:
    where, part = module(), name()
    found = lint.part_imports([(where, ast.parse(part_import_shapes(part)[shape]))], HANDLER)
    assert found == [lint.PART_IMPORT.format(at=lint.AT.format(module=where, line=text_lines.FIRST_LINE), name=part)]


@pytest.mark.parametrize("shape", range(len(part_import_shapes(HANDLE.name))))
def test_control_every_shape_of_import_of_the_handle_module_is_no_part_import(shape: int) -> None:
    assert lint.part_imports([(module(), ast.parse(part_import_shapes(HANDLE.name)[shape]))], HANDLER) == []


def package_import_shapes() -> list[str]:
    parent, _, leaf = lint.HANDLER_PACKAGE_IMPORT.rpartition(".")
    return [
        IMPORTED_HANDLER.format(package=parent, handler=leaf),
        IMPORTED_MODULE.format(module=lint.HANDLER_PACKAGE_IMPORT, handler=name()),
    ]


@pytest.mark.parametrize("shape", range(len(package_import_shapes())))
def test_must_report_every_shape_of_import_of_the_whole_handler_package(shape: int) -> None:
    where = module()
    found = lint.part_imports([(where, ast.parse(package_import_shapes()[shape]))], HANDLER)
    assert found == [lint.PACKAGE_IMPORT.format(at=lint.AT.format(module=where, line=text_lines.FIRST_LINE))]


def test_control_an_import_of_another_module_of_the_handlers_parent_is_no_package_import() -> None:
    parent, _, _ = lint.HANDLER_PACKAGE_IMPORT.rpartition(".")
    text = IMPORTED_HANDLER.format(package=parent, handler=name())
    assert lint.part_imports([(module(), ast.parse(text))], HANDLER) == []


ESCAPE_SHAPES = (HANDED_BARE, HANDED_BY_GETATTR, HANDED_TO_CALL)


@pytest.mark.parametrize("shape", ESCAPE_SHAPES)
def test_must_report_the_handler_handed_on_as_a_value(shape: str) -> None:
    where = module()
    text = handler_import() + shape.format(handler=HANDLER.name, quoted=repr(name()), function=name())
    found = lint.escaped_handler([(where, ast.parse(text))], HANDLER)
    assert found == [lint.ESCAPED.format(at=lint.AT.format(module=where, line=len(text.splitlines())))]


@pytest.mark.parametrize("shape", ESCAPE_SHAPES)
def test_must_report_the_handle_module_handed_on_as_a_value(shape: str) -> None:
    where = module()
    text = handle_import() + shape.format(handler=HANDLE.name, quoted=repr(name()), function=name())
    found = lint.escaped_handler([(where, ast.parse(text))], HANDLE)
    assert found == [lint.ESCAPED.format(at=lint.AT.format(module=where, line=len(text.splitlines())))]


def test_control_a_parameter_named_for_the_handler_is_no_escape() -> None:
    text = handler_import() + SHADOWED_VALUE.format(function=name(), handler=HANDLER.name)
    assert lint.escaped_handler([(module(), ast.parse(text))], HANDLER) == []


def test_control_an_import_of_the_handler_itself_is_no_part_import() -> None:
    text = handler_import() + IMPORTED_NAME.format(module=HANDLER.module, internal=name())
    assert lint.part_imports([(module(), ast.parse(text))], HANDLER) == []


def built_by(text: str) -> tuple[list[str], str]:
    where = module()
    found = lint.built_handles([(where, ast.parse(text))], HANDLE)
    return found, lint.AT.format(module=where, line=len(text.splitlines()))


def made(maker: str) -> str:
    return MADE.format(name=name(), maker=maker, argument=name())


def built_shapes() -> list[str]:
    alias = name()
    return [
        handle_import() + made(f"{HANDLE.name}.{HANDLE_KIND}"),
        IMPORTED_MODULE.format(module=HANDLE.module, handler=alias) + made(f"{alias}.{HANDLE_KIND}"),
        IMPORTED_NAME_AS.format(module=HANDLE.module, internal=HANDLE_KIND, alias=alias) + made(alias),
        handle_import() + HANDED_KIND.format(name=name(), function=name(), kind=f"{HANDLE.name}.{HANDLE_KIND}"),
        handle_import() + ALIASED_KIND.format(name=name(), kind=f"{HANDLE.name}.{HANDLE_KIND}"),
        handle_import() + SPREAD_KIND.format(name=name(), function=name(), kind=f"{HANDLE.name}.{HANDLE_KIND}"),
        handle_import()
        + KEYWORD_SPREAD_KIND.format(name=name(), function=name(), key=name(), kind=f"{HANDLE.name}.{HANDLE_KIND}"),
        *(handle_import() + held_in(template) for template in HELD_KINDS),
    ]


HELD_KINDS = (RETURNED_KIND, DEFAULTED_KIND, LISTED_KIND, CHOSEN_KIND, WALRUS_KIND, LOOPED_KIND, EITHER_KIND)


def held_in(template: str) -> str:
    kind = f"{HANDLE.name}.{HANDLE_KIND}"
    return template.format(name=name(), function=name(), parameter=name(), other=name(), kind=kind)


@pytest.mark.parametrize("shape", range(len(built_shapes())))
def test_must_report_every_shape_of_a_handle_built_outside_the_handler(shape: int) -> None:
    found, at = built_by(built_shapes()[shape])
    assert found == [lint.BUILT_HANDLE.format(at=at, handle=HANDLE.module, kind=HANDLE_KIND)]


def test_control_a_spread_of_values_naming_no_handle_kind_is_not_built() -> None:
    found, _ = built_by(handle_import() + SPREAD_KIND.format(name=name(), function=name(), kind=name()))
    assert found == []


def test_control_a_handle_asked_of_its_module_is_not_built() -> None:
    found, _ = built_by(handle_import() + made(f"{HANDLE.name}.{HANDLE_BUILDER}"))
    assert found == []


def test_control_a_handle_class_named_as_a_type_is_not_built() -> None:
    kind = f"{HANDLE.name}.{HANDLE_KIND}"
    typed = TYPED_KIND.format(alias=owner_name(), function=name(), parameter=name(), kind=kind)
    found, _ = built_by(handle_import() + typed)
    assert found == []


def test_control_a_handle_class_in_a_subscript_slice_is_not_built() -> None:
    found, _ = built_by(handle_import() + held_in(SLICED_KIND))
    assert found == []


def test_control_a_handle_class_bounding_a_type_parameter_is_not_built() -> None:
    found, _ = built_by(handle_import() + held_in(BOUND_KIND))
    assert found == []


def test_control_a_same_named_class_of_another_module_is_no_handle() -> None:
    found, _ = built_by(made(f"{name()}.{HANDLE_KIND}") + made(HANDLE_KIND))
    assert found == []


def test_must_report_a_private_field_of_a_handle_read_outside_the_handler() -> None:
    found, at = built_by(OPENED.format(function=name(), parameter=name(), hidden=HIDDEN))
    assert found == [lint.OPENED_HANDLE.format(at=at, handle=HANDLE.module, name=HIDDEN)]


def test_control_another_private_field_is_no_handle_read() -> None:
    found, _ = built_by(OPENED.format(function=name(), parameter=name(), hidden=private()))
    assert found == []


def spelled_by(key: str) -> tuple[list[str], str]:
    where = module()
    text = KEYED.format(name=name(), payload=name(), key=key)
    found = lint.spelled_texts([(where, ast.parse(text))], HANDLE)
    return found, lint.AT.format(module=where, line=text_lines.FIRST_LINE)


@pytest.mark.parametrize("key", [repr(TEXT_HEAD + TEXT_TAIL), f"{TEXT_HEAD!r} + {TEXT_TAIL!r}"])
def test_must_report_a_text_the_handle_module_holds_privately_spelled_outside_it(key: str) -> None:
    found, at = spelled_by(key)
    assert found == [lint.SPELLED_TEXT.format(at=at, handle=HANDLE.module, text=TEXT_HEAD + TEXT_TAIL)]


@pytest.mark.parametrize("key", [repr(TEXT_HEAD), repr(name())])
def test_control_a_piece_of_the_handles_text_or_another_text_is_no_spelling(key: str) -> None:
    found, _ = spelled_by(key)
    assert found == []


def hooks_module(path: str) -> str:
    return os.path.relpath(path, harness_root.PACKAGE).replace(os.sep, lint.SLASH)


def handled_files() -> FakeFiles:
    return FakeFiles({HANDLER_FILE: JUDGED.format(name=generated.uppercase_token())})


def relayed_tree(attribute: str) -> tuple[list[str], str]:
    files, relay = handled_files(), name()
    relay_path = os.path.join(harness_root.HOOKS, relay + workspace_names.PYTHON_SUFFIX)
    files.write_text(relay_path, handler_import())
    package = lint.dotted_module(hooks_module(relay_path)).rpartition(".")[0]
    reach = REACHED.format(name=name(), handler=relay + "." + attribute, internal=name())
    text = IMPORTED_HANDLER.format(package=package, handler=relay) + reach
    reacher = os.path.join(harness_root.HOOKS, module())
    files.write_text(reacher, text)
    at = lint.AT.format(module=hooks_module(reacher), line=len(text.splitlines()))
    return lint.problems(files), lint.RELAYED.format(at=at, name=attribute)


def test_must_report_the_handler_reached_through_another_module() -> None:
    found, problem = relayed_tree(HANDLER.name)
    assert problem in found


def test_control_a_name_another_module_defines_is_no_relay() -> None:
    found, problem = relayed_tree(name())
    assert problem not in found


RELATIVE_PART = """from ..{package} import {part}
"""
RELATIVE_SIBLING = """from . import {part}
"""


def relative_tree(template: str) -> tuple[list[str], str]:
    files, part = handled_files(), name()
    importer = os.path.join(harness_root.HOOKS, module())
    files.write_text(importer, template.format(package=lint.PACKAGE_NAME, part=part))
    at = lint.AT.format(module=hooks_module(importer), line=text_lines.FIRST_LINE)
    return lint.problems(files), lint.PART_IMPORT.format(at=at, name=part)


def test_must_report_a_handler_part_a_hook_imports_by_a_relative_name() -> None:
    found, problem = relative_tree(RELATIVE_PART)
    assert problem in found


def test_control_a_hook_importing_its_sibling_by_a_relative_name_imports_no_part() -> None:
    found, problem = relative_tree(RELATIVE_SIBLING)
    assert problem not in found


def dotted_reach(part: str) -> tuple[list[str], str]:
    where = module()
    reach = REACHED.format(name=name(), handler=lint.HANDLER_PACKAGE_IMPORT + "." + part, internal=name())
    text = IMPORTED_PLAINLY.format(module=HANDLER.module) + reach
    at = lint.AT.format(module=where, line=len(text.splitlines()))
    return lint.relayed_handler([(where, ast.parse(text))], {}, HANDLER), lint.RELAYED.format(at=at, name=part)


def test_must_report_a_handler_part_reached_by_its_full_name() -> None:
    found, problem = dotted_reach(name())
    assert found == [problem]


@pytest.mark.parametrize("part", [HANDLER.name, HANDLE.name])
def test_control_the_handler_or_its_handle_reached_by_its_full_name_is_no_relay(part: str) -> None:
    found, _ = dotted_reach(part)
    assert found == []


LOADED = """{name} = {loader}({module!r})
"""


def loaded(module_name: str) -> tuple[list[str], str]:
    where = module()
    text = LOADED.format(name=name(), loader=name(), module=module_name)
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    return lint.named_by_string([(where, ast.parse(text))]), lint.NAMED_BY_STRING.format(at=at, name=module_name)


def test_must_report_a_handler_part_named_in_a_string() -> None:
    found, problem = loaded(lint.HANDLER_PACKAGE_IMPORT + "." + name())
    assert found == [problem]


def test_control_a_module_outside_the_handler_named_in_a_string_is_no_problem() -> None:
    found, _ = loaded(lint.HARNESS + "." + name())
    assert found == []


TESTS = os.path.join(harness_root.ROOT, lint.TESTS_FOLDER)


def reach_in(files: FakeFiles, path: str, top: str) -> str:
    internal = name()
    text = handler_import() + REACHED.format(name=name(), handler=HANDLER.name, internal=internal)
    files.write_text(path, text)
    at = lint.AT.format(module=os.path.relpath(path, top).replace(os.sep, lint.SLASH), line=len(text.splitlines()))
    return off_surface(at, internal)


def judged_test_reach(folder: str) -> tuple[list[str], str]:
    files = judged_files()
    problem = reach_in(files, os.path.join(TESTS, folder, module()), TESTS)
    return lint.problems(files), problem


def test_must_judge_a_test_outside_the_handlers_own_tests() -> None:
    found, problem = judged_test_reach(name())
    assert problem in found


def test_control_the_handlers_own_tests_are_not_judged() -> None:
    found, problem = judged_test_reach(lint.PACKAGE_NAME)
    assert problem not in found


def judged_files() -> FakeFiles:
    files = handled_files()
    files.write_text(os.path.join(harness_root.HOOKS, module()), JUDGED.format(name=generated.uppercase_token()))
    return files


def scripts_with_reach(top: str) -> tuple[list[str], str]:
    files = judged_files()
    problem = reach_in(files, os.path.join(top, name(), module()), top)
    return lint.problems(files), problem


def test_must_judge_a_reach_in_a_skills_script() -> None:
    found, problem = scripts_with_reach(harness_root.SKILLS)
    assert problem in found


def test_control_a_reach_in_a_folder_no_rule_judges_is_not_reported() -> None:
    found, problem = scripts_with_reach(os.path.join(harness_root.ROOT, name()))
    assert problem not in found


def integration_with_reach(top: str) -> tuple[list[str], str]:
    files = judged_files()
    problem = reach_in(files, os.path.join(top, module()), top)
    return lint.problems(files), problem


def test_must_judge_a_reach_past_the_surface_in_an_integration_test() -> None:
    found, problem = integration_with_reach(harness_root.INTEGRATION)
    assert problem in found


def test_control_a_reach_past_the_surface_in_a_folder_no_rule_judges_is_not_reported() -> None:
    found, problem = integration_with_reach(os.path.join(harness_root.ROOT, name()))
    assert problem not in found


def query_source(kind: str) -> str:
    return QUERY.format(query=lint.QUERY_CALL, types=lint.QUERY_TYPES, kind=kind)


def protocol_query(kind: str) -> str:
    return PROTOCOL_QUERY.format(query=lint.QUERY_CALL, types=lint.QUERY_TYPES, kind=kind)


@pytest.mark.parametrize("kind", lint.BOOKKEEPING_NAMES)
def test_must_report_a_query_for_a_bookkeeping_type_named_by_its_constant(kind: str) -> None:
    where = module()
    found = lint.bookkeeping_queries([(where, ast.parse(protocol_query(kind)))])
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert found == [lint.BOOKKEEPING_QUERY.format(at=at, names=kind)]


@pytest.mark.parametrize("kind", claude_code_protocol.BOOKKEEPING_TYPES)
def test_must_report_a_query_for_a_bookkeeping_type_spelled_out(kind: str) -> None:
    where = module()
    found = lint.bookkeeping_queries([(where, ast.parse(query_source(repr(kind))))])
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert found == [lint.BOOKKEEPING_QUERY.format(at=at, names=kind)]


def test_control_a_query_for_a_kept_type_is_no_problem() -> None:
    assert lint.bookkeeping_queries([(module(), ast.parse(protocol_query(generated.uppercase_token())))]) == []


def entry_point_reach(folder: str) -> tuple[list[str], str]:
    files = judged_files()
    path = os.path.join(folder, module())
    problem = reach_in(files, path, harness_root.PACKAGE)
    return lint.problems(files), problem


def test_must_judge_a_reach_under_the_hooks() -> None:
    found, problem = entry_point_reach(harness_root.HOOKS)
    assert problem in found


def test_control_a_reach_inside_the_handler_package_is_not_judged() -> None:
    found, problem = entry_point_reach(harness_root.TRANSCRIPTS)
    unread = lint.NO_SOURCES.format(root=harness_root.PACKAGE)
    assert (problem in found, unread in found) == (False, False)


def test_must_judge_a_bookkeeping_query_inside_the_handler() -> None:
    kind = next(iter(lint.BOOKKEEPING_NAMES))
    path = os.path.join(harness_root.TRANSCRIPTS, module())
    files = FakeFiles({path: protocol_query(kind)})
    files.write_text(os.path.join(harness_root.HOOKS, module()), JUDGED.format(name=generated.uppercase_token()))
    where = os.path.relpath(path, harness_root.PACKAGE).replace(os.sep, lint.SLASH)
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert lint.BOOKKEEPING_QUERY.format(at=at, names=kind) in lint.problems(files)


def test_must_report_a_tree_holding_no_module() -> None:
    root = name()
    assert lint.problems(FakeFiles(), root) == [lint.NO_SOURCES.format(root=root)]


def test_must_hold_every_planted_control() -> None:
    assert lint.control_problems() == []


def plain_part() -> str:
    return JUDGED.format(name=generated.uppercase_token())


def importing(part: str) -> str:
    return IMPORTED_HANDLER.format(package=lint.HANDLER_PACKAGE_IMPORT, handler=part)


def derived(*parts: tuple[str, str]) -> list[lint.Handler]:
    return lint.handlers_in(lint.planted_package(parts))


def test_must_take_the_one_module_no_sibling_imports_as_the_handler() -> None:
    asked, served = name(), name()
    assert [handler.name for handler in derived((asked, importing(served)), (served, plain_part()))] == [asked]


def test_control_a_package_whose_modules_import_each_other_holds_no_handler() -> None:
    asked, served = name(), name()
    assert derived((asked, importing(served)), (served, importing(asked))) == []


def test_must_find_every_module_no_sibling_imports() -> None:
    first, second = sorted((name(), name()))
    assert [handler.name for handler in derived((first, plain_part()), (second, plain_part()))] == [first, second]


def one_handler(text: str) -> lint.Handler:
    [handler] = derived((name(), text))
    return handler


@pytest.mark.parametrize("base", lint.MARK_BASES)
def test_must_take_a_public_class_on_a_mark_base_as_a_mark(base: str) -> None:
    kind = owner_name()
    assert one_handler(MARK_KIND.format(kind=kind, base=base)).marks == {kind}


def test_control_a_class_on_another_base_is_no_mark() -> None:
    assert one_handler(MARK_KIND.format(kind=owner_name(), base=owner_name())).marks == set()


def test_control_a_private_class_on_a_mark_base_is_no_mark() -> None:
    kind = lint.PRIVATE_MARK + owner_name()
    assert one_handler(MARK_KIND.format(kind=kind, base=lint.MARK_BASES[0])).marks == set()


def question(asked: str, returned: str, body: str) -> str:
    return QUESTION.format(question=asked, parameter=name(), returned=returned, body=body)


def test_must_take_a_question_returning_a_mark_as_a_mark_reader() -> None:
    kind, reader_name = owner_name(), name()
    text = MARK_KIND.format(kind=kind, base=lint.MARK_BASES[0]) + question(reader_name, kind, lint.MARK_BASES[0])
    assert one_handler(text).mark_readers == {reader_name}


def test_control_a_question_asking_through_a_port_is_no_mark_reader() -> None:
    kind, ported = owner_name(), f"{name()}, *, {name()}"
    asked = QUESTION.format(question=name(), parameter=ported, returned=kind, body=lint.MARK_BASES[0])
    assert one_handler(MARK_KIND.format(kind=kind, base=lint.MARK_BASES[0]) + asked).mark_readers == set()


def test_control_a_question_returning_no_mark_is_no_mark_reader() -> None:
    kind = owner_name()
    text = MARK_KIND.format(kind=kind, base=lint.MARK_BASES[0]) + question(name(), owner_name(), lint.MARK_BASES[0])
    assert one_handler(text).mark_readers == set()


def taking(handle: str, kind: str) -> str:
    return TAKES_HANDLE.format(
        package=lint.HANDLER_PACKAGE_IMPORT, handle=handle, question=name(), parameter=name(), kind=kind
    )


def handle_source(kind: str, hidden: str, text: str) -> str:
    return HANDLE_SOURCE.format(
        public=name().upper(), public_text=name(), private=private().upper(), text=text, kind=kind, hidden=hidden
    )


def test_must_take_the_sibling_whose_class_the_handlers_question_takes_first_as_the_handle() -> None:
    root, handle, kind = name(), name(), owner_name()
    [handler] = derived((root, taking(handle, kind)), (handle, handle_source(kind, private(), name())))
    assert [part.name for part in handler.handles] == [handle]


def test_must_take_the_handles_classes_private_fields_and_its_private_texts() -> None:
    root, handle, kind, hidden, text = name(), name(), owner_name(), private(), name()
    [handler] = derived((root, taking(handle, kind)), (handle, handle_source(kind, hidden, text)))
    [found] = handler.handles
    assert (found.kinds, found.hidden, found.texts) == (frozenset({kind}), frozenset({hidden}), frozenset({text}))


def test_must_take_an_annotated_private_text_of_the_handle() -> None:
    root, handle, kind, text = name(), name(), owner_name(), name()
    annotated = ANNOTATED_TEXT.format(private=private().upper(), text=text)
    [handler] = derived((root, taking(handle, kind)), (handle, handle_source(kind, private(), name()) + annotated))
    [found] = handler.handles
    assert text in found.texts


def test_control_a_sibling_that_imports_another_part_is_no_handle() -> None:
    root, handle, kind, other = name(), name(), owner_name(), name()
    leaning = importing(other) + handle_source(kind, private(), name())
    [handler] = derived((root, taking(handle, kind)), (handle, leaning), (other, plain_part()))
    assert handler.handles == ()


def test_control_a_class_the_handler_takes_after_its_first_parameter_names_no_handle() -> None:
    root, handle, kind = name(), name(), owner_name()
    second = TAKES_HANDLE_SECOND.format(
        package=lint.HANDLER_PACKAGE_IMPORT, handle=handle, question=name(), first=name(), parameter=name(), kind=kind
    )
    [handler] = derived((root, second), (handle, handle_source(kind, private(), name())))
    assert handler.handles == ()


def package_files(*parts: tuple[str, str]) -> FakeFiles:
    held = {os.path.join(harness_root.TRANSCRIPTS, stem + workspace_names.PYTHON_SUFFIX): text for stem, text in parts}
    return FakeFiles({os.path.join(harness_root.HOOKS, module()): plain_part(), **held})


def handler_module(stem: str) -> str:
    return lint.HANDLER_PACKAGE_IMPORT + "." + stem


def test_must_report_a_handler_holding_no_mark() -> None:
    stem = name()
    found = lint.problems(package_files((stem, question(name(), str.__name__, repr(name())))))
    assert lint.NO_MARKS.format(handler=handler_module(stem), bases=lint.MARK_BASE_LIST) in found


def test_must_report_a_handler_reading_no_mark_back() -> None:
    stem = name()
    found = lint.problems(package_files((stem, MARK_KIND.format(kind=owner_name(), base=lint.MARK_BASES[0]))))
    assert lint.NO_MARK_READERS.format(handler=handler_module(stem)) in found


def no_handle(stem: str) -> str:
    return lint.HANDLE_PARTS.format(handler=handler_module(stem), count=len(()), parts=lint.NAMES_JOIN.join(()))


def test_must_report_a_handler_taking_no_handle() -> None:
    stem = name()
    assert no_handle(stem) in lint.problems(package_files((stem, plain_part())))


def test_must_report_a_handler_taking_two_handles() -> None:
    stem, kind, other_kind = name(), owner_name(), owner_name()
    handles = tuple(sorted((name(), name())))
    first, second = handles
    root = taking(first, kind) + taking(second, other_kind)
    parts = ((first, handle_source(kind, private(), name())), (second, handle_source(other_kind, private(), name())))
    found = lint.problems(package_files((stem, root), *parts))
    listed = lint.NAMES_JOIN.join(handles)
    assert lint.HANDLE_PARTS.format(handler=handler_module(stem), count=len(handles), parts=listed) in found


def whole_handler(handle: str, kind: str) -> str:
    mark = owner_name()
    return (
        taking(handle, kind)
        + MARK_KIND.format(kind=mark, base=lint.MARK_BASES[0])
        + question(name(), mark, lint.MARK_BASES[0])
    )


def bare_handle_problems() -> tuple[list[str], str]:
    stem, handle, kind = name(), name(), owner_name()
    parts = ((stem, whole_handler(handle, kind)), (handle, BARE_HANDLE.format(kind=kind, field=name())))
    return lint.problems(package_files(*parts)), handler_module(handle)


@pytest.mark.parametrize("missing", [lint.NO_HANDLE_FIELDS, lint.NO_HANDLE_TEXTS])
def test_must_report_a_handle_holding_no_private_field_or_no_private_text(missing: str) -> None:
    found, handle = bare_handle_problems()
    assert missing.format(handle=handle) in found


def test_control_a_handler_holding_every_part_owes_none() -> None:
    stem, handle, kind = name(), name(), owner_name()
    owed = {
        lint.NO_MARKS.format(handler=handler_module(stem), bases=lint.MARK_BASE_LIST),
        lint.NO_MARK_READERS.format(handler=handler_module(stem)),
        no_handle(stem),
        lint.NO_HANDLE_FIELDS.format(handle=handler_module(handle)),
        lint.NO_HANDLE_TEXTS.format(handle=handler_module(handle)),
    }
    parts = ((stem, whole_handler(handle, kind)), (handle, handle_source(kind, private(), name())))
    assert owed.isdisjoint(lint.problems(package_files(*parts)))


@dataclasses.dataclass(frozen=True)
class HandleTree:
    stem: str = dataclasses.field(default_factory=name)
    handle: str = dataclasses.field(default_factory=name)
    kind: str = dataclasses.field(default_factory=owner_name)
    key: str = dataclasses.field(default_factory=name)

    @property
    def handle_module(self) -> str:
        return handler_module(self.handle)

    @property
    def imported(self) -> str:
        return IMPORTED_HANDLER.format(package=lint.HANDLER_PACKAGE_IMPORT, handler=self.handle)

    def judged(self, text: str) -> tuple[list[str], str]:
        files = package_files(
            (self.stem, whole_handler(self.handle, self.kind)),
            (self.handle, handle_source(self.kind, private(), self.key)),
        )
        path = os.path.join(harness_root.HOOKS, module())
        files.write_text(path, text)
        return lint.problems(files), hooks_module(path)


def test_must_judge_a_handle_text_spelled_under_the_hooks() -> None:
    tree = HandleTree()
    found, where = tree.judged(KEYED.format(name=name(), payload=name(), key=repr(tree.key)))
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert lint.SPELLED_TEXT.format(at=at, handle=tree.handle_module, text=tree.key) in found


def test_must_judge_a_handle_built_under_the_hooks() -> None:
    tree = HandleTree()
    text = tree.imported + made(f"{tree.handle}.{tree.kind}")
    found, where = tree.judged(text)
    at = lint.AT.format(module=where, line=len(text.splitlines()))
    assert lint.BUILT_HANDLE.format(at=at, handle=tree.handle_module, kind=tree.kind) in found


def test_must_judge_a_reach_past_the_handles_surface_under_the_hooks() -> None:
    tree, internal = HandleTree(), private()
    text = tree.imported + REACHED.format(name=name(), handler=tree.handle, internal=internal)
    found, where = tree.judged(text)
    at = lint.AT.format(module=where, line=len(text.splitlines()))
    assert lint.OFF_SURFACE.format(at=at, handler=tree.handle_module, name=internal) in found


def test_control_the_derived_handle_imported_under_the_hooks_is_no_part_import() -> None:
    tree = HandleTree()
    found, where = tree.judged(tree.imported)
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert lint.PART_IMPORT.format(at=at, name=tree.handle) not in found
