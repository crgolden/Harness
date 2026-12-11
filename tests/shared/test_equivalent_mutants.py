import ast
import os

from harness.shared import equivalent_mutants, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import folder

CALLER_SOURCE = """from {package} import {owner}

{name} = {value}


def {callee}():
    if {flag}:
        return {name}, {flag}
    return {owner}.{other}, {flag}


def {caller}():
    {left}, {rest} = {callee}()
    return {left} != {name}
"""
OWNER_SOURCE = """{other} = {other_value}
"""
OPEN_ENDED_SOURCE = """{name} = {value}


def {callee}():
    if {flag}:
        return {name}
    {flag}()


def {caller}():
    {left} = {callee}()
    return {left} != {name}
"""
PARAMETER_SOURCE = """{name} = {value}


def {caller}({left}):
    return {left} == {name}
"""
CHAINED_SOURCE = """{name} = {value}


def {caller}({left}, {rest}):
    return {left} == {name} == {rest}
"""


def operator_name(original: str, replaced: str) -> str:
    return equivalent_mutants.COMPARISON_OPERATOR + original + equivalent_mutants.OPERATOR_SEPARATOR + replaced


class World:
    def __init__(self, template: str, value: int, other_value: str) -> None:
        self.files, self.root = FakeFiles(), folder()
        package, owner, other = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
        self.text = template.format(
            package=package,
            owner=owner,
            other=other,
            name=generated.uppercase_token(),
            value=value,
            callee=generated.lowercase_token(),
            flag=generated.lowercase_token(),
            caller=generated.lowercase_token(),
            left=generated.lowercase_token(),
            rest=generated.lowercase_token(),
        )
        self.module = generated.file_name(workspace_names.PYTHON_SUFFIX)
        self.files.write_text(os.path.join(self.root, self.module), self.text)
        owner_file = equivalent_mutants.module_file(package + equivalent_mutants.MODULE_SEPARATOR + owner)
        self.files.write_text(
            os.path.join(self.root, owner_file), OWNER_SOURCE.format(other=other, other_value=other_value)
        )
        self.sources = equivalent_mutants.Sources(lambda rel: self.files.read_text(os.path.join(self.root, rel)))

    def judged(self, original: str, replaced: str) -> bool:
        compare = next(node for node in ast.walk(ast.parse(self.text)) if isinstance(node, ast.Compare))
        position = equivalent_mutants.end_of(compare.left)
        return equivalent_mutants.equivalent(operator_name(original, replaced), self.module, position, self.sources)


LOWEST = picks.first(equivalent_mutants.CACHED_INTEGERS)
NEXT = picks.second(equivalent_mutants.CACHED_INTEGERS)
UNCACHED = picks.last(equivalent_mutants.CACHED_INTEGERS) + generated.number()


def returning(other_value: str = str(NEXT)) -> World:
    return World(CALLER_SOURCE, LOWEST, other_value)


def test_must_judge_greater_equivalent_to_not_equal_when_no_returned_value_is_below_the_constant() -> None:
    assert returning().judged(equivalent_mutants.NOT_EQUAL, equivalent_mutants.GREATER) is True


def test_control_greater_or_equal_differs_from_not_equal_at_the_constant_itself() -> None:
    assert returning().judged(equivalent_mutants.NOT_EQUAL, equivalent_mutants.GREATER_OR_EQUAL) is False


def test_must_judge_is_not_equivalent_to_not_equal_over_cached_returned_values() -> None:
    assert returning().judged(equivalent_mutants.NOT_EQUAL, equivalent_mutants.IS_NOT) is True


def test_control_a_returned_value_no_constant_resolves_proves_nothing() -> None:
    world = returning(repr(generated.lowercase_token()))
    assert world.judged(equivalent_mutants.NOT_EQUAL, equivalent_mutants.GREATER) is False


def test_control_an_owner_module_that_cannot_be_read_proves_nothing() -> None:
    world = returning()
    world.files = FakeFiles()
    world.files.write_text(os.path.join(world.root, world.module), world.text)
    assert world.judged(equivalent_mutants.NOT_EQUAL, equivalent_mutants.GREATER) is False


def test_control_a_function_that_can_end_without_returning_proves_nothing() -> None:
    world = World(OPEN_ENDED_SOURCE, LOWEST, str(NEXT))
    assert world.judged(equivalent_mutants.NOT_EQUAL, equivalent_mutants.GREATER) is False


def test_must_judge_is_equivalent_to_equal_against_a_cached_constant_whatever_the_left_holds() -> None:
    world = World(PARAMETER_SOURCE, LOWEST, str(NEXT))
    assert world.judged(equivalent_mutants.EQUAL, equivalent_mutants.IS) is True


def test_control_is_not_is_the_negation_of_equal_and_never_equivalent() -> None:
    world = World(PARAMETER_SOURCE, LOWEST, str(NEXT))
    assert world.judged(equivalent_mutants.EQUAL, equivalent_mutants.IS_NOT) is False


def test_control_is_against_an_uncached_constant_is_never_equivalent() -> None:
    world = World(PARAMETER_SOURCE, UNCACHED, str(NEXT))
    assert world.judged(equivalent_mutants.EQUAL, equivalent_mutants.IS) is False


def test_control_an_order_mutant_of_a_parameter_proves_nothing() -> None:
    world = World(PARAMETER_SOURCE, LOWEST, str(NEXT))
    assert world.judged(equivalent_mutants.EQUAL, equivalent_mutants.LESS_OR_EQUAL) is False


def test_control_a_chained_comparison_is_never_judged() -> None:
    world = World(CHAINED_SOURCE, LOWEST, str(NEXT))
    assert world.judged(equivalent_mutants.EQUAL, equivalent_mutants.IS) is False


def test_control_an_operator_that_replaces_no_comparison_is_never_equivalent() -> None:
    world = returning()
    compare = next(node for node in ast.walk(ast.parse(world.text)) if isinstance(node, ast.Compare))
    found = equivalent_mutants.equivalent(
        generated.lowercase_token(), world.module, equivalent_mutants.end_of(compare.left), world.sources
    )
    assert found is False


def test_must_read_the_original_and_replaced_comparison_from_the_operator_name() -> None:
    name = operator_name(equivalent_mutants.NOT_EQUAL, equivalent_mutants.GREATER)
    assert equivalent_mutants.operator_pair(name) == (equivalent_mutants.NOT_EQUAL, equivalent_mutants.GREATER)


def test_control_an_operator_name_naming_no_comparison_pairs_nothing() -> None:
    name = operator_name(equivalent_mutants.EQUAL, generated.uppercase_token())
    assert equivalent_mutants.operator_pair(name) is None
