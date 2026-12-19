import ast
import inspect
from typing import NamedTuple

import pytest

from harness.hooks import hook_source_lint as lint
from harness.hooks import transcript_fold, transcript_index
from harness.ports import OpenedFiles
from harness.shared import text_lines, workspace_names
from harness.testing import generated
from tests import picks

FUNCTION = """def {function}({parameter}):
    return {body}
"""
NESTED = """def {outer}({parameter}):
    def {inner}():
        return {read}({parameter})
    return {inner}
"""
ARGUMENT_JOIN = ", "


def function_source(function: str, parameter: str, body: str) -> str:
    return FUNCTION.format(function=function, parameter=parameter, body=body)


def transcript_parameter() -> str:
    return lint.TRANSCRIPT + "_" + generated.lowercase_token()


def readers(body: str, parameter: str) -> tuple[set[str], str, str]:
    module, function = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    return lint.raw_readers(ast.parse(function_source(function, parameter, body)), module), module, function


def reader(module: str, function: str) -> set[str]:
    return {lint.READER.format(module=module, function=function)}


def test_must_catch_a_transcript_read_by_every_file_read() -> None:
    parameter = transcript_parameter()
    caught = {
        name
        for name in lint.FILE_READS
        if picks.first(readers(f"{generated.lowercase_token()}.{name}({parameter})", parameter))
    }
    assert caught == set(lint.FILE_READS)


def test_must_catch_every_raw_layer_call() -> None:
    parameter = generated.lowercase_token()
    caught = {name for name in lint.RAW_CALLS if picks.first(readers(f"{name}({parameter})", parameter))}
    assert caught == set(lint.RAW_CALLS)


def test_must_catch_a_byte_read_whatever_its_path_argument_is_named() -> None:
    parameter, files = generated.lowercase_token(), generated.lowercase_token()
    body = f"{files}.{picks.first(lint.BYTE_READS)}({parameter}, {generated.number()})"
    found, module, function = readers(body, parameter)
    assert found == reader(module, function)


def test_must_catch_a_transcript_passed_through_a_path_wrapper() -> None:
    parameter = transcript_parameter()
    body = (
        f"{picks.first(lint.FILE_READS)}({generated.lowercase_token()}.{picks.last(lint.PATH_WRAPPERS)}({parameter}))"
    )
    found, module, function = readers(body, parameter)
    assert found == reader(module, function)


def test_must_catch_a_seek_to_a_tail_of_the_files_size() -> None:
    parameter, handle = generated.lowercase_token(), generated.lowercase_token()
    body = f"{handle}.{lint.SEEK}({generated.lowercase_token()}.{lint.GETSIZE}({parameter}))"
    found, module, function = readers(body, parameter)
    assert found == reader(module, function)


def test_control_a_fold_call_is_no_raw_read() -> None:
    parameter = transcript_parameter()
    body = f"{generated.lowercase_token()}.{transcript_fold.fold.__name__}({parameter})"
    assert picks.first(readers(body, parameter)) == set()


def test_control_a_read_of_another_file_is_no_raw_read() -> None:
    parameter = generated.lowercase_token()
    assert (
        picks.first(readers(f"{generated.lowercase_token()}.{picks.last(lint.FILE_READS)}({parameter})", parameter))
        == set()
    )


def test_control_a_read_of_a_path_derived_from_the_transcript_is_no_raw_read() -> None:
    parameter = transcript_parameter()
    body = f"{picks.first(lint.FILE_READS)}({generated.lowercase_token()}({parameter}))"
    assert picks.first(readers(body, parameter)) == set()


def test_a_read_in_a_nested_function_is_the_nested_functions() -> None:
    module, outer, inner, parameter = (
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.lowercase_token(),
        generated.lowercase_token(),
        transcript_parameter(),
    )
    source = NESTED.format(outer=outer, parameter=parameter, inner=inner, read=picks.first(lint.FILE_READS))
    assert lint.raw_readers(ast.parse(source), module) == reader(module, inner)


OPENER = """def {function}(files, path):
    return files.{opened}(path)
"""


def layer(*functions: str) -> list[tuple[str, ast.Module]]:
    source = text_lines.LINE_END.join(
        OPENER.format(function=function, opened=OpenedFiles.opened.__name__) for function in functions
    )
    return [(lint.ONE_OPEN_MODULE, ast.parse(source))]


def one_open() -> str:
    return lint.READER.format(module=lint.ONE_OPEN_MODULE, function=transcript_index.opened_file.__name__)


def test_must_catch_a_second_open_in_the_transcript_layer() -> None:
    other = generated.lowercase_token()
    opener = lint.READER.format(module=lint.ONE_OPEN_MODULE, function=other)
    found = lint.layer_open_problems(layer(transcript_index.opened_file.__name__, other))
    assert found == [lint.SECOND_OPEN.format(opener=opener, one=one_open())]


def test_control_a_layer_whose_only_open_is_the_one_open_has_no_problem() -> None:
    assert lint.layer_open_problems(layer(transcript_index.opened_file.__name__)) == []


def test_must_report_a_layer_whose_one_open_opens_nothing() -> None:
    assert lint.layer_open_problems(layer()) == [lint.ONE_OPEN_GONE.format(one=one_open())]


def test_control_the_planted_second_open_is_still_caught() -> None:
    assert lint.SECOND_OPEN_CONTROL not in lint.layer_controls()


def layer_reader(read: str, stop: str) -> tuple[list[tuple[str, ast.Module]], str]:
    module, function, parameter = (
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.lowercase_token(),
        generated.lowercase_token(),
    )
    source = function_source(function, parameter, f"{transcript_index.__name__}.{read}({parameter}, {stop})")
    return [(module, ast.parse(source))], lint.READER.format(module=module, function=function)


def claimed_stop() -> str:
    return f"{transcript_index.__name__}.{transcript_index.claim.__name__}({generated.number()})"


def unclaimed_stop() -> str:
    return str(generated.number())


@pytest.mark.parametrize("read", lint.LAYER_READS)
def test_must_report_a_reader_of_the_transcript_layer_that_is_not_listed(read: str) -> None:
    sources, found = layer_reader(read, claimed_stop())
    assert lint.layer_reader_problems(sources, frozenset()) == [lint.UNLISTED_READER.format(reader=found)]


def test_control_a_listed_reader_of_the_transcript_layer_has_no_problem() -> None:
    sources, found = layer_reader(picks.first(lint.LAYER_READS), claimed_stop())
    assert lint.layer_reader_problems(sources, frozenset({found})) == []


@pytest.mark.parametrize("read", lint.LAYER_READS)
def test_must_report_a_reader_of_the_transcript_layer_that_claims_no_bytes(read: str) -> None:
    sources, found = layer_reader(read, unclaimed_stop())
    assert lint.layer_reader_problems(sources, frozenset({found})) == [lint.UNCLAIMED_READER.format(reader=found)]


def test_control_the_planted_claimed_layer_reader_passes_the_claim_rule() -> None:
    assert lint.CLAIMED_READER_CONTROL not in lint.layer_controls()


def test_must_report_a_listed_reader_that_no_longer_reads_the_transcript_layer() -> None:
    gone = lint.READER.format(
        module=generated.file_name(workspace_names.PYTHON_SUFFIX), function=generated.lowercase_token()
    )
    assert lint.layer_reader_problems([], frozenset({gone})) == [lint.LISTED_READER_GONE.format(reader=gone)]


def test_control_the_planted_unlisted_layer_reader_is_still_caught() -> None:
    assert lint.LAYER_READER_CONTROL not in lint.layer_controls()


def call_line(source: str, call: str) -> int:
    return next(number for number, text in enumerate(source.splitlines(), start=text_lines.FIRST_LINE) if call in text)


def test_must_catch_a_fold_lines_call_naming_no_needles() -> None:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    source = function_source(
        generated.lowercase_token(), parameter, f"{transcript_fold.fold_lines.__name__}({parameter})"
    )
    at = lint.AT.format(module=module, line=call_line(source, transcript_fold.fold_lines.__name__))
    assert lint.needleless_folds(ast.parse(source), module) == {at}


def test_control_a_fold_lines_call_naming_its_needles_is_no_needleless_fold() -> None:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    body = f"{transcript_fold.fold_lines.__name__}({parameter}, {lint.NEEDLE_GROUPS}={generated.uppercase_token()})"
    assert (
        lint.needleless_folds(ast.parse(function_source(generated.lowercase_token(), parameter, body)), module) == set()
    )


def test_must_judge_a_fold_lines_call_by_the_parameter_that_takes_its_needle_groups() -> None:
    annotation = inspect.signature(transcript_fold.fold_lines).parameters[lint.NEEDLE_GROUPS].annotation
    assert annotation == transcript_index.Groups | None


def made_fold_source(maker: str, parameter: str, needles: str | None = None) -> str:
    arguments = ARGUMENT_JOIN.join(part for part in (parameter, needles) if part is not None)
    return function_source(generated.lowercase_token(), parameter, f"{maker}({arguments})")


def test_must_catch_a_line_fold_made_for_the_adapters_naming_no_needles() -> None:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    maker = f"{generated.lowercase_token()}.{transcript_fold.fold_lines_with.__name__}({generated.lowercase_token()})"
    source = made_fold_source(maker, parameter)
    at = lint.AT.format(module=module, line=call_line(source, transcript_fold.fold_lines_with.__name__))
    assert lint.needleless_folds(ast.parse(source), module) == {at}


def test_must_catch_a_line_fold_built_from_a_union_naming_no_needles() -> None:
    module, parameter, given = (
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.lowercase_token(),
        generated.lowercase_token(),
    )
    folder = f"{generated.lowercase_token()}.{transcript_fold.fold_lines_with.__name__}"
    maker = f"{generated.lowercase_token()}({given}, {folder})"
    source = made_fold_source(maker, parameter)
    at = lint.AT.format(module=module, line=call_line(source, transcript_fold.fold_lines_with.__name__))
    assert lint.needleless_folds(ast.parse(source), module) == {at}


def test_control_a_made_line_fold_naming_its_needles_is_no_needleless_fold() -> None:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    maker = f"{transcript_fold.fold_lines_with.__name__}({generated.lowercase_token()})"
    source = made_fold_source(maker, parameter, f"{lint.NEEDLE_GROUPS}={generated.uppercase_token()}")
    assert lint.needleless_folds(ast.parse(source), module) == set()


def fold_call_source(needles: str, *extra: str) -> tuple[str, str]:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    arguments = ARGUMENT_JOIN.join(
        (parameter, generated.lowercase_token(), needles, generated.lowercase_token(), *extra)
    )
    body = f"{generated.lowercase_token()}.{transcript_fold.fold.__name__}({arguments})"
    return function_source(generated.lowercase_token(), parameter, body), module


def fold_at(source: str, module: str) -> set[str]:
    return {lint.AT.format(module=module, line=call_line(source, transcript_fold.fold.__name__))}


def blank_needle() -> str:
    return repr(b"")


def searchable_needle() -> str:
    return repr(generated.lowercase_token().encode(text_lines.UTF8))


def test_must_catch_a_fold_handed_an_empty_needle() -> None:
    source, module = fold_call_source(f"({blank_needle()},)")
    assert lint.needleless_folds(ast.parse(source), module) == fold_at(source, module)


def test_must_catch_a_fold_handed_a_group_led_by_an_empty_needle() -> None:
    source, module = fold_call_source(f"(({blank_needle()}, {searchable_needle()}),)")
    assert lint.needleless_folds(ast.parse(source), module) == fold_at(source, module)


def test_must_catch_a_fold_handed_an_empty_group() -> None:
    source, module = fold_call_source(f"({searchable_needle()}, ())")
    assert lint.needleless_folds(ast.parse(source), module) == fold_at(source, module)


def test_control_a_fold_handed_searchable_needles_is_no_needleless_fold() -> None:
    source, module = fold_call_source(f"({searchable_needle()}, ({searchable_needle()}, {blank_needle()}))")
    assert lint.needleless_folds(ast.parse(source), module) == set()


def test_control_a_fold_with_no_needles_that_names_its_restart_point_is_no_needleless_fold() -> None:
    source, module = fold_call_source("()", f"{lint.RESTART_ARGUMENT}={generated.lowercase_token()}")
    assert lint.needleless_folds(ast.parse(source), module) == set()


def test_must_catch_a_fold_lines_call_handed_no_groups() -> None:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    body = f"{transcript_fold.fold_lines.__name__}({parameter}, {lint.NEEDLE_GROUPS}={None})"
    source = function_source(generated.lowercase_token(), parameter, body)
    at = lint.AT.format(module=module, line=call_line(source, transcript_fold.fold_lines.__name__))
    assert lint.needleless_folds(ast.parse(source), module) == {at}


def test_control_a_fold_lines_call_naming_no_needles_but_its_restart_point_is_no_needleless_fold() -> None:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    body = f"{transcript_fold.fold_lines.__name__}({parameter}, {lint.RESTART_ARGUMENT}={generated.lowercase_token()})"
    assert (
        lint.needleless_folds(ast.parse(function_source(generated.lowercase_token(), parameter, body)), module) == set()
    )


def test_must_judge_the_restart_point_by_the_parameter_fold_lines_takes() -> None:
    annotation = inspect.signature(transcript_fold.fold_lines).parameters[lint.RESTART_ARGUMENT].annotation
    assert annotation == transcript_fold.Restart | None


def test_control_a_call_of_another_made_function_is_no_line_fold() -> None:
    module, parameter = generated.file_name(workspace_names.PYTHON_SUFFIX), generated.lowercase_token()
    source = made_fold_source(f"{generated.lowercase_token()}({generated.lowercase_token()})", parameter)
    assert lint.needleless_folds(ast.parse(source), module) == set()


class LatchCall(NamedTuple):
    source: str
    module: str
    latch: str


def latch_call_source(*arguments: str) -> LatchCall:
    latch = next(iter(lint.LATCH_CACHES))
    body = f"{generated.lowercase_token()}.{latch}({', '.join(arguments)})"
    source = function_source(generated.lowercase_token(), generated.lowercase_token(), body)
    return LatchCall(source, generated.file_name(workspace_names.PYTHON_SUFFIX), latch)


def test_must_catch_an_offset_latch_called_with_no_cache() -> None:
    source, module, latch = latch_call_source(generated.lowercase_token())
    at = lint.AT.format(module=module, line=call_line(source, latch))
    assert lint.uncached_latch_calls(ast.parse(source), module) == {at}


def test_control_an_offset_latch_given_its_cache_by_position_is_no_uncached_call() -> None:
    found = latch_call_source(generated.lowercase_token(), generated.lowercase_token())
    source, module = found.source, found.module
    assert lint.uncached_latch_calls(ast.parse(source), module) == set()


def test_control_an_offset_latch_given_its_cache_by_keyword_is_no_uncached_call() -> None:
    latch = next(iter(lint.LATCH_CACHES))
    keyword = picks.second(lint.LATCH_CACHES[latch])
    found = latch_call_source(generated.lowercase_token(), f"{keyword}={generated.lowercase_token()}")
    source, module = found.source, found.module
    assert lint.uncached_latch_calls(ast.parse(source), module) == set()
