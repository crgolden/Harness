import ast
import os

import pytest

from harness.hooks import transcript_read_lint as lint
from harness.shared import claude_code_protocol, harness_root, text_lines, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles

READ = """def {function}(files, {parameter}):
    return files.{read}({path})
"""
CALL = """def {function}(files, {parameter}):
    return {callee}(files, {parameter})
"""
HANDED_BY_KEYWORD = """def {function}({parameter}):
    return {callee}({keyword}={argument})
"""
SUFFIXED = """def {function}(files, folder, name):
    return files.{read}(os.path.join(folder, name + protocol.{suffix}))
"""
TESTED = """def {function}(files, folder):
    for name in files.list_dir(folder):
        if not name.{test}(protocol.{suffix}):
            continue
        files.{read}(os.path.join(folder, name))
"""
LISTING = """def {producer}(files, folder):
    return [os.path.join(folder, name) for name in files.list_dir(folder) if name.{test}(protocol.{suffix})]


def {function}(files, folder):
    for path in {producer}(files, folder):
        files.{read}(path)
"""
RAW_MODULE_CALL = """def {function}(files, path):
    return {module}.{name}(path, files)
"""
SEEKING = """def {function}(handle, path):
    handle.{seek}(os.path.{getsize}(path))
"""
NESTED = """def {outer}({parameter}):
    def {inner}(files):
        return files.{read}({parameter})
    return {inner}
"""
QUERY = """WANTED = store.{query}({types}=frozenset({{{kind}}}))
"""
PROTOCOL_NAME = "protocol.{name}"
JUDGED = """{name} = None
"""


def name() -> str:
    return generated.lowercase_token()


def module() -> str:
    return generated.file_name(workspace_names.PYTHON_SUFFIX)


def transcript_name() -> str:
    return lint.TRANSCRIPT + "_" + name()


def readers_of(*parts: tuple[str, str]) -> set[str]:
    return lint.transcript_readers([(module_name, ast.parse(text)) for module_name, text in parts])


def reader(module_name: str, function: str) -> str:
    return lint.READER.format(module=module_name, function=function)


def read_source(function: str, parameter: str, path: str, read: str = lint.FILE_READS[0]) -> str:
    return READ.format(function=function, parameter=parameter, read=read, path=path)


@pytest.mark.parametrize("read", lint.FILE_READS)
def test_must_catch_every_file_read_of_a_parameter_named_for_a_transcript(read: str) -> None:
    where, function, parameter = module(), name(), transcript_name()
    assert readers_of((where, read_source(function, parameter, parameter, read))) == {reader(where, function)}


@pytest.mark.parametrize("raw", lint.RAW_CALLS)
def test_must_catch_every_raw_read_whatever_its_path_is_named(raw: str) -> None:
    where, function, parameter = module(), name(), name()
    assert readers_of((where, read_source(function, parameter, parameter, raw))) == {reader(where, function)}


def test_must_catch_a_call_of_the_raw_transcript_module() -> None:
    where, function = module(), name()
    text = RAW_MODULE_CALL.format(function=function, module=lint.RAW_MODULE, name=name())
    assert readers_of((where, text)) == {reader(where, function)}


def test_must_catch_a_seek_to_a_files_size() -> None:
    where, function = module(), name()
    text = SEEKING.format(function=function, seek=lint.SEEK, getsize=lint.GETSIZE)
    assert readers_of((where, text)) == {reader(where, function)}


@pytest.mark.parametrize("keeper", lint.PATH_KEEPERS)
def test_must_follow_a_transcript_through_every_path_keeper(keeper: str) -> None:
    where, function, parameter = module(), name(), transcript_name()
    text = read_source(function, parameter, f"{keeper}({parameter})")
    assert readers_of((where, text)) == {reader(where, function)}


def test_must_follow_a_transcript_joined_as_the_last_part() -> None:
    where, function, parameter = module(), name(), transcript_name()
    text = read_source(function, parameter, f"os.path.{lint.JOIN}({name()}, {parameter})")
    assert readers_of((where, text)) == {reader(where, function)}


def test_control_a_path_joined_beside_a_transcript_is_no_transcript() -> None:
    parameter = transcript_name()
    text = read_source(name(), parameter, f"os.path.{lint.JOIN}({parameter}, {name()})")
    assert readers_of((module(), text)) == set()


def test_control_a_path_only_derived_from_a_transcript_is_no_transcript() -> None:
    parameter = transcript_name()
    assert readers_of((module(), read_source(name(), parameter, f"{name()}({parameter})"))) == set()


def test_control_a_read_of_another_file_is_no_transcript_read() -> None:
    parameter = name()
    assert readers_of((module(), read_source(name(), parameter, parameter))) == set()


def test_must_catch_a_read_of_a_path_built_with_the_transcript_suffix() -> None:
    where, function = module(), name()
    text = SUFFIXED.format(function=function, read=lint.FILE_READS[0], suffix=lint.SUFFIX_NAME)
    assert readers_of((where, text)) == {reader(where, function)}


def test_must_catch_a_read_of_a_name_tested_against_the_transcript_suffix() -> None:
    where, function = module(), name()
    text = TESTED.format(function=function, test=lint.SUFFIX_TEST, suffix=lint.SUFFIX_NAME, read=lint.FILE_READS[0])
    assert readers_of((where, text)) == {reader(where, function)}


def test_must_catch_a_read_of_a_path_a_transcript_listing_returned() -> None:
    where, function = module(), name()
    text = LISTING.format(
        producer=name(), function=function, test=lint.SUFFIX_TEST, suffix=lint.SUFFIX_NAME, read=lint.FILE_READS[0]
    )
    assert readers_of((where, text)) == {reader(where, function)}


def test_must_catch_the_reader_a_transcript_is_handed_to() -> None:
    where, callee, caller, parameter = module(), name(), name(), name()
    handing = CALL.format(function=caller, parameter=transcript_name(), callee=callee)
    text = read_source(callee, parameter, parameter) + handing
    assert readers_of((where, text)) == {reader(where, callee)}


def test_must_catch_the_reader_a_transcript_is_handed_to_by_keyword() -> None:
    where, callee, parameter, handed = module(), name(), name(), transcript_name()
    handing = HANDED_BY_KEYWORD.format(
        function=name(), parameter=handed, callee=callee, keyword=parameter, argument=handed
    )
    text = READ.format(function=callee, parameter=parameter, read=lint.FILE_READS[0], path=parameter) + handing
    assert readers_of((where, text)) == {reader(where, callee)}


def test_must_catch_the_reader_in_the_module_a_qualified_call_names() -> None:
    owner, caller_module, callee, parameter = module(), module(), name(), name()
    handed = transcript_name()
    qualified = f"{lint.module_stem(owner)}.{callee}"
    handing = CALL.format(function=name(), parameter=handed, callee=qualified)
    found = readers_of((owner, read_source(callee, parameter, parameter)), (caller_module, handing))
    assert found == {reader(owner, callee)}


def test_control_a_qualified_call_into_another_module_seeds_no_same_named_reader() -> None:
    owner, callee, parameter, handed = module(), name(), name(), transcript_name()
    handing = CALL.format(function=name(), parameter=handed, callee=f"{name()}.{callee}")
    assert readers_of((owner, read_source(callee, parameter, parameter)), (module(), handing)) == set()


def test_must_name_a_read_in_a_nested_function_after_the_nested_function() -> None:
    where, outer, inner = module(), name(), name()
    text = NESTED.format(outer=outer, parameter=transcript_name(), inner=inner, read=lint.FILE_READS[0])
    assert readers_of((where, text)) == {reader(where, inner)}


def planted_reader() -> tuple[list[tuple[str, ast.Module]], str]:
    where, function, parameter = module(), name(), transcript_name()
    return [(where, ast.parse(read_source(function, parameter, parameter)))], reader(where, function)


def test_must_report_a_reader_its_list_does_not_name() -> None:
    sources, found = planted_reader()
    assert lint.reader_problems(sources, frozenset()) == [lint.UNLISTED_READER.format(reader=found)]


def test_control_a_reader_its_list_names_is_no_problem() -> None:
    sources, found = planted_reader()
    assert lint.reader_problems(sources, frozenset({found})) == []


def test_must_report_a_listed_reader_that_reads_no_transcript_now() -> None:
    gone = reader(module(), name())
    assert lint.reader_problems([], frozenset({gone})) == [lint.LISTED_READER_GONE.format(reader=gone)]


def query_source(kind: str) -> str:
    return QUERY.format(query=lint.QUERY_CALL, types=lint.QUERY_TYPES, kind=kind)


@pytest.mark.parametrize("kind", lint.BOOKKEEPING_NAMES)
def test_must_report_a_query_for_a_bookkeeping_type_named_by_its_constant(kind: str) -> None:
    where = module()
    found = lint.bookkeeping_queries([(where, ast.parse(query_source(PROTOCOL_NAME.format(name=kind))))])
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert found == [lint.BOOKKEEPING_QUERY.format(at=at, names=kind)]


@pytest.mark.parametrize("kind", claude_code_protocol.BOOKKEEPING_TYPES)
def test_must_report_a_query_for_a_bookkeeping_type_spelled_out(kind: str) -> None:
    where = module()
    found = lint.bookkeeping_queries([(where, ast.parse(query_source(repr(kind))))])
    at = lint.AT.format(module=where, line=text_lines.FIRST_LINE)
    assert found == [lint.BOOKKEEPING_QUERY.format(at=at, names=kind)]


@pytest.mark.parametrize("constant", lint.BOOKKEEPING_NAMES)
def test_must_name_only_the_protocol_s_bookkeeping_constants(constant: str) -> None:
    assert getattr(claude_code_protocol, constant) in claude_code_protocol.BOOKKEEPING_TYPES


def test_control_a_query_for_a_kept_type_is_no_problem() -> None:
    kept = PROTOCOL_NAME.format(name=generated.uppercase_token())
    assert lint.bookkeeping_queries([(module(), ast.parse(query_source(kept)))]) == []


def tree_with_reader(folder: str) -> tuple[FakeFiles, str]:
    function, parameter = name(), transcript_name()
    path = os.path.join(folder, module())
    files = FakeFiles({path: read_source(function, parameter, parameter)})
    found = reader(os.path.relpath(path, harness_root.PACKAGE).replace(os.sep, lint.SLASH), function)
    return files, found


def test_must_judge_a_reader_under_the_hooks() -> None:
    files, found = tree_with_reader(harness_root.HOOKS)
    assert lint.UNLISTED_READER.format(reader=found) in lint.problems(files)


@pytest.mark.parametrize("unjudged", lint.UNJUDGED_PACKAGES)
def test_control_a_reader_in_the_entry_point_or_an_adapter_is_not_judged(unjudged: str) -> None:
    files, found = tree_with_reader(unjudged)
    files.write_text(os.path.join(harness_root.HOOKS, module()), JUDGED.format(name=generated.uppercase_token()))
    found_problems = lint.problems(files)
    assert (lint.UNLISTED_READER.format(reader=found) in found_problems, lint.NO_SOURCES.format(root=harness_root.PACKAGE) in found_problems) == (
        False,
        False,
    )


def test_must_report_a_tree_holding_no_module() -> None:
    root = name()
    assert lint.problems(FakeFiles(), root) == [lint.NO_SOURCES.format(root=root)]


def test_must_hold_every_planted_control() -> None:
    assert lint.control_problems() == []
