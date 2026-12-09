import ast
from typing import NamedTuple

from harness.hooks import hook_source_lint as lint
from harness.hooks import transcript_fold
from harness.shared import workspace_names
from harness.testing import generated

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
        name for name in lint.FILE_READS if readers(f"{generated.lowercase_token()}.{name}({parameter})", parameter)[0]
    }
    assert caught == set(lint.FILE_READS)


def test_must_catch_every_raw_layer_call() -> None:
    parameter = generated.lowercase_token()
    caught = {name for name in lint.RAW_CALLS if readers(f"{name}({parameter})", parameter)[0]}
    assert caught == set(lint.RAW_CALLS)


def test_must_catch_a_transcript_passed_through_a_path_wrapper() -> None:
    parameter = transcript_parameter()
    body = f"{lint.FILE_READS[0]}({generated.lowercase_token()}.{lint.PATH_WRAPPERS[-1]}({parameter}))"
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
    assert readers(body, parameter)[0] == set()


def test_control_a_read_of_another_file_is_no_raw_read() -> None:
    parameter = generated.lowercase_token()
    assert readers(f"{generated.lowercase_token()}.{lint.FILE_READS[-1]}({parameter})", parameter)[0] == set()


def test_control_a_read_of_a_path_derived_from_the_transcript_is_no_raw_read() -> None:
    parameter = transcript_parameter()
    body = f"{lint.FILE_READS[0]}({generated.lowercase_token()}({parameter}))"
    assert readers(body, parameter)[0] == set()


def test_a_read_in_a_nested_function_is_the_nested_functions() -> None:
    module, outer, inner, parameter = (
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.lowercase_token(),
        generated.lowercase_token(),
        transcript_parameter(),
    )
    source = NESTED.format(outer=outer, parameter=parameter, inner=inner, read=lint.FILE_READS[0])
    assert lint.raw_readers(ast.parse(source), module) == reader(module, inner)


def call_line(source: str, call: str) -> int:
    return next(number for number, text in enumerate(source.splitlines(), start=1) if call in text)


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
    keyword = lint.LATCH_CACHES[latch][1]
    found = latch_call_source(generated.lowercase_token(), f"{keyword}={generated.lowercase_token()}")
    source, module = found.source, found.module
    assert lint.uncached_latch_calls(ast.parse(source), module) == set()
