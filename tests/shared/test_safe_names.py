import os

from harness.shared import safe_names
from harness.testing import generated
from tests import picks


def test_must_spell_every_unsafe_character_safely() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    expected = first + safe_names.SAFE_REPLACEMENT + second + safe_names.SAFE_REPLACEMENT
    assert safe_names.safe_name(first + os.sep + second + picks.first(generated.blank())) == expected


def test_control_letters_digits_dots_underscores_and_dashes_stay() -> None:
    name = generated.session_id() + os.extsep + generated.uppercase_token() + safe_names.SAFE_REPLACEMENT
    assert safe_names.safe_name(name) == name


def test_must_name_no_value_unknown() -> None:
    assert safe_names.safe_name(None) == safe_names.UNKNOWN


def test_must_name_a_blank_value_unknown() -> None:
    assert safe_names.safe_name(generated.blank()) == safe_names.UNKNOWN


def test_must_spell_a_value_that_is_no_text_as_its_text() -> None:
    number = generated.number()
    assert safe_names.safe_name(number) == str(number)
