import dataclasses
import enum
import functools
import re
import types
from collections.abc import Callable
from typing import cast

from harness.shared import code_digest, text_lines
from harness.testing import generated

HELD: object = generated.lowercase_token()


def template_reader() -> object:
    return HELD


(HELD_NAME,) = template_reader.__code__.co_names


def template_outer(held: object) -> Callable[[], object]:
    def reader() -> object:
        return held

    return reader


def package_module() -> str:
    return code_digest.PACKAGE_PREFIX + generated.lowercase_token()


def reader_holding(held: object, module: str) -> Callable[[], object]:
    return types.FunctionType(template_reader.__code__, {code_digest.MODULE_NAME: module, HELD_NAME: held})


def closure_holding(held: object, module: str) -> Callable[[], object]:
    outer = types.FunctionType(template_outer.__code__, {code_digest.MODULE_NAME: module})
    built: Callable[[], object] = outer(held)
    return built


class Digests:
    def __init__(self) -> None:
        self.held: dict[str, str] = {}

    def digest(self, name: str) -> str:
        return self.held.setdefault(name, generated.lowercase_token())


def wrapper_of(function: Callable[[], object]) -> Callable[[], object]:
    @functools.wraps(function)
    def run() -> object:
        return function()

    return run


def test_must_key_a_reader_naming_an_instrumented_wrapper_as_the_reader_naming_its_function() -> None:
    module, source_digest = package_module(), Digests().digest
    helper = reader_holding(generated.lowercase_token(), module)
    plain = code_digest.code_key([reader_holding(helper, module)], source_digest)
    wrapper = wrapper_of(helper)
    setattr(wrapper, code_digest.INSTRUMENTED, True)
    assert code_digest.code_key([reader_holding(wrapper, module)], source_digest) == plain


def test_control_a_reader_naming_an_unmarked_wrapper_keys_apart_from_its_function() -> None:
    module, source_digest = package_module(), Digests().digest
    helper = reader_holding(generated.lowercase_token(), module)
    plain = code_digest.code_key([reader_holding(helper, module)], source_digest)
    assert code_digest.code_key([reader_holding(wrapper_of(helper), module)], source_digest) != plain


def test_must_key_two_copies_of_one_function_held_in_a_tuple_alike() -> None:
    module, source_digest = package_module(), Digests().digest
    helper = reader_holding(generated.lowercase_token(), module)
    copy = types.FunctionType(helper.__code__, helper.__globals__)
    first = code_digest.key_of([reader_holding((helper,), module)], source_digest)
    assert code_digest.key_of([reader_holding((copy,), module)], source_digest) == first


def test_must_change_the_key_when_a_constant_the_reader_names_changes() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.key_of([reader_holding(generated.lowercase_token(), module)], source_digest)
    assert code_digest.key_of([reader_holding(generated.lowercase_token(), module)], source_digest) != first


def test_control_the_same_constant_keys_alike() -> None:
    module, source_digest, held = package_module(), Digests().digest, generated.lowercase_token()
    first = code_digest.key_of([reader_holding(held, module)], source_digest)
    assert code_digest.key_of([reader_holding(held, module)], source_digest) == first


def test_must_fold_the_holding_module_source_into_a_value_it_cannot_digest() -> None:
    module = package_module()
    first = code_digest.key_of([reader_holding({}, module)], Digests().digest)
    assert code_digest.key_of([reader_holding({}, module)], Digests().digest) != first


def test_control_one_module_source_keys_a_held_dict_alike_whatever_it_holds() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.key_of([reader_holding({}, module)], source_digest)
    held = {generated.lowercase_token(): generated.lowercase_token()}
    assert code_digest.key_of([reader_holding(held, module)], source_digest) == first


def test_must_change_the_key_when_data_a_closure_holds_changes() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.key_of([closure_holding(generated.lowercase_token(), module)], source_digest)
    assert code_digest.key_of([closure_holding(generated.lowercase_token(), module)], source_digest) != first


def test_control_equal_data_a_closure_holds_keys_alike() -> None:
    module, source_digest, held = package_module(), Digests().digest, generated.lowercase_token()
    first = code_digest.key_of([closure_holding(held, module)], source_digest)
    assert code_digest.key_of([closure_holding(held, module)], source_digest) == first


def test_must_memo_two_closures_holding_different_data_apart() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.code_key([closure_holding(generated.lowercase_token(), module)], source_digest)
    assert code_digest.code_key([closure_holding(generated.lowercase_token(), module)], source_digest) != first


def test_must_memo_a_closure_holding_data_with_no_hashable_signature() -> None:
    module, source_digest = package_module(), Digests().digest
    reader = closure_holding({generated.lowercase_token(): generated.lowercase_token()}, module)
    assert code_digest.code_key([reader], source_digest) == code_digest.key_of([reader], source_digest)


def test_must_walk_a_function_a_closure_holds() -> None:
    module, source_digest = package_module(), Digests().digest
    first_held = reader_holding(generated.lowercase_token(), module)
    second_held = reader_holding(generated.lowercase_token(), module)
    first = code_digest.key_of([closure_holding(first_held, module)], source_digest)
    assert code_digest.key_of([closure_holding(second_held, module)], source_digest) != first


def test_must_name_a_function_outside_the_package_without_walking_it() -> None:
    module, source_digest = generated.lowercase_token(), Digests().digest
    first = code_digest.key_of([reader_holding(generated.lowercase_token(), module)], source_digest)
    assert code_digest.key_of([reader_holding(generated.lowercase_token(), module)], source_digest) == first


@dataclasses.dataclass(frozen=True)
class Held:
    value: str


class Shade(enum.Enum):
    LIGHT = enum.auto()
    DARK = enum.auto()


def template_keyword(*, held: object = None) -> object:
    return held


def template_attribute() -> object:
    return generated.count


def differs(first: object, second: object) -> bool:
    module, source_digest = package_module(), Digests().digest
    one = code_digest.key_of([reader_holding(first, module)], source_digest)
    return one != code_digest.key_of([reader_holding(second, module)], source_digest)


def test_must_key_a_partial_by_the_arguments_it_holds() -> None:
    assert differs(
        functools.partial(str, generated.lowercase_token()), functools.partial(str, generated.lowercase_token())
    )


def test_must_key_a_frozen_record_by_its_field_values() -> None:
    assert differs(Held(generated.lowercase_token()), Held(generated.lowercase_token()))


def test_control_a_frozen_record_with_equal_fields_keys_alike() -> None:
    value = generated.lowercase_token()
    assert not differs(Held(value), Held(value))


def test_must_key_a_pattern_by_its_text() -> None:
    assert differs(re.compile(generated.lowercase_token()), re.compile(generated.lowercase_token()))


def test_must_key_an_enum_by_its_member() -> None:
    assert differs(Shade.LIGHT, Shade.DARK)


def test_must_key_a_builtin_by_its_name() -> None:
    assert differs(len, abs)


def test_must_key_a_value_met_twice_apart_from_two_values() -> None:
    held = {generated.lowercase_token(): generated.lowercase_token()}
    assert differs((held, held), (held, dict(held)))


def keyword_default(value: str, module: str) -> types.FunctionType:
    function = types.FunctionType(template_keyword.__code__, {code_digest.MODULE_NAME: module})
    function.__kwdefaults__ = dict.fromkeys(template_keyword.__kwdefaults__ or {}, value)
    return function


def test_must_key_a_function_by_its_keyword_defaults() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.key_of([keyword_default(generated.lowercase_token(), module)], source_digest)
    assert code_digest.key_of([keyword_default(generated.lowercase_token(), module)], source_digest) != first


def test_must_memo_two_functions_sharing_code_but_not_defaults_apart() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.code_key([keyword_default(generated.lowercase_token(), module)], source_digest)
    assert code_digest.code_key([keyword_default(generated.lowercase_token(), module)], source_digest) != first


def attribute_reader(value: str, module: str) -> Callable[[], object]:
    module_name, attribute = template_attribute.__code__.co_names
    held = types.ModuleType(package_module())
    vars(held).update({attribute: value})
    return types.FunctionType(template_attribute.__code__, {code_digest.MODULE_NAME: module, module_name: held})


def test_must_key_an_attribute_read_from_a_package_module_by_its_value() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.key_of([attribute_reader(generated.lowercase_token(), module)], source_digest)
    assert code_digest.key_of([attribute_reader(generated.lowercase_token(), module)], source_digest) != first


def test_must_key_values_with_no_hashable_signature_by_walking_them() -> None:
    source_digest, held = Digests().digest, [{generated.lowercase_token(): generated.lowercase_token()}]
    assert code_digest.code_key(held, source_digest) == code_digest.key_of(held, source_digest)


def test_must_memo_a_key_equal_to_the_walked_one() -> None:
    module, source_digest = package_module(), Digests().digest
    reader = reader_holding(generated.lowercase_token(), module)
    assert code_digest.code_key([reader], source_digest) == code_digest.key_of([reader], source_digest)


def template_importer() -> object:
    from harness.shared import text_lines

    return text_lines


def template_module_outer(held: types.ModuleType) -> Callable[[], object]:
    def reader() -> object:
        return held.lowercase_token

    return reader


def importer(module: str) -> types.FunctionType:
    return types.FunctionType(template_importer.__code__, {code_digest.MODULE_NAME: module})


def test_must_fold_the_source_of_a_module_imported_in_a_function_body_into_its_key() -> None:
    function = importer(package_module())
    first = code_digest.key_of([function], Digests().digest)
    assert code_digest.key_of([function], Digests().digest) != first


def test_must_ask_for_the_source_of_the_very_module_a_function_body_imports() -> None:
    digests = Digests()
    code_digest.key_of([importer(package_module())], digests.digest)
    assert text_lines.__name__ in digests.held


def test_control_a_function_importing_nothing_asks_for_no_imported_source() -> None:
    digests = Digests()
    code_digest.key_of([reader_holding(generated.lowercase_token(), package_module())], digests.digest)
    assert text_lines.__name__ not in digests.held


def test_control_a_function_importing_nothing_keys_alike_whatever_the_sources() -> None:
    function = reader_holding(generated.lowercase_token(), package_module())
    first = code_digest.key_of([function], Digests().digest)
    assert code_digest.key_of([function], Digests().digest) == first


def module_closure_reader(value: str, module: str) -> types.FunctionType:
    held = types.ModuleType(package_module())
    outer = types.FunctionType(template_module_outer.__code__, {code_digest.MODULE_NAME: module})
    reader = cast(types.FunctionType, outer(held))
    (attribute,) = reader.__code__.co_names
    vars(held)[attribute] = value
    return reader


def test_must_key_an_attribute_read_from_a_module_a_closure_holds_by_its_value() -> None:
    module, source_digest = package_module(), Digests().digest
    first = code_digest.key_of([module_closure_reader(generated.lowercase_token(), module)], source_digest)
    assert code_digest.key_of([module_closure_reader(generated.lowercase_token(), module)], source_digest) != first


def order_independent(first: object, second: object) -> bool:
    source_digest = Digests().digest
    forward = code_digest.ordered([(first, None), (second, None)], source_digest)
    return forward == code_digest.ordered([(second, None), (first, None)], source_digest)


def test_must_order_functions_sharing_a_qualified_name_the_same_whatever_order_they_come_in() -> None:
    module = package_module()
    first = reader_holding(generated.lowercase_token(), module)
    assert order_independent(first, reader_holding(generated.lowercase_token(), module))


def test_must_order_records_of_one_class_the_same_whatever_order_they_come_in() -> None:
    assert order_independent(Held(generated.lowercase_token()), Held(generated.lowercase_token()))


def test_must_memo_a_new_key_once_a_global_the_reader_names_is_rebound() -> None:
    module, source_digest = package_module(), Digests().digest
    reader = reader_holding(generated.lowercase_token(), module)
    first = code_digest.code_key([reader], source_digest)
    reader.__globals__[HELD_NAME] = generated.lowercase_token()
    assert code_digest.code_key([reader], source_digest) != first


def rebind_global_module_attribute(reader: types.FunctionType) -> None:
    module_name, attribute = template_attribute.__code__.co_names
    vars(reader.__globals__[module_name])[attribute] = generated.lowercase_token()


def rebind_closure_module_attribute(reader: types.FunctionType) -> None:
    (attribute,) = reader.__code__.co_names
    (cell,) = reader.__closure__ or ()
    vars(cell.cell_contents)[attribute] = generated.lowercase_token()


def memo_after_rebind(reader: types.FunctionType, rebind: Callable[[types.FunctionType], None]) -> tuple[str, str]:
    source_digest = Digests().digest
    code_digest.code_key([reader], source_digest)
    rebind(reader)
    return code_digest.code_key([reader], source_digest), code_digest.key_of([reader], source_digest)


def test_must_memo_a_new_key_once_an_attribute_read_from_a_package_module_is_rebound() -> None:
    reader = cast(types.FunctionType, attribute_reader(generated.lowercase_token(), package_module()))
    memoed, walked = memo_after_rebind(reader, rebind_global_module_attribute)
    assert memoed == walked


def test_must_memo_a_new_key_once_an_attribute_read_from_a_module_a_closure_holds_is_rebound() -> None:
    reader = module_closure_reader(generated.lowercase_token(), package_module())
    memoed, walked = memo_after_rebind(reader, rebind_closure_module_attribute)
    assert memoed == walked


def test_control_the_memo_keeps_the_key_while_a_module_attribute_the_reader_reads_is_unchanged() -> None:
    source_digest = Digests().digest
    reader = attribute_reader(generated.lowercase_token(), package_module())
    first = code_digest.code_key([reader], source_digest)
    assert code_digest.code_key([reader], source_digest) == first


def rebind_helper_global(reader: types.FunctionType) -> None:
    helper = cast(types.FunctionType, reader.__globals__[HELD_NAME])
    helper.__globals__[HELD_NAME] = generated.lowercase_token()


def reader_of_helper() -> types.FunctionType:
    module = package_module()
    helper = reader_holding(generated.lowercase_token(), module)
    return cast(types.FunctionType, reader_holding(helper, module))


def test_must_memo_a_new_key_once_a_global_a_package_helper_reads_is_rebound() -> None:
    memoed, walked = memo_after_rebind(reader_of_helper(), rebind_helper_global)
    assert memoed == walked


def test_control_the_memo_keeps_the_key_while_a_package_helper_and_its_globals_are_unchanged() -> None:
    source_digest, reader = Digests().digest, reader_of_helper()
    first = code_digest.code_key([reader], source_digest)
    assert code_digest.code_key([reader], source_digest) == first


def test_must_memo_a_reader_whose_global_names_itself_as_the_walked_key() -> None:
    source_digest = Digests().digest
    reader = cast(types.FunctionType, reader_holding(generated.lowercase_token(), package_module()))
    reader.__globals__[HELD_NAME] = reader
    assert code_digest.code_key([reader], source_digest) == code_digest.key_of([reader], source_digest)


def test_control_the_memo_keeps_the_key_while_the_reader_and_its_globals_are_unchanged() -> None:
    module, source_digest = package_module(), Digests().digest
    reader = reader_holding(generated.lowercase_token(), module)
    first = code_digest.code_key([reader], source_digest)
    assert code_digest.code_key([reader], source_digest) == first
