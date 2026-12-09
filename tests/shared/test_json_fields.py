from harness.shared import json_fields
from harness.testing import generated


def test_must_read_a_fields_text() -> None:
    key, value = generated.lowercase_token(), generated.text()
    assert json_fields.text({key: value}, key) == value


def test_control_a_field_that_is_no_string_reads_as_none() -> None:
    key = generated.lowercase_token()
    assert json_fields.text({key: generated.number()}, key) is None


def test_control_a_missing_field_reads_as_none() -> None:
    assert json_fields.text({}, generated.lowercase_token()) is None


def test_control_a_record_that_is_no_mapping_reads_as_none() -> None:
    assert json_fields.text(generated.text(), generated.lowercase_token()) is None


def test_must_match_a_fields_text_whatever_its_case() -> None:
    key, value = generated.lowercase_token(), generated.lowercase_token()
    assert json_fields.same_text({key: value.upper()}, key, value) is True


def test_control_other_text_does_not_match() -> None:
    key, value = generated.lowercase_token(), generated.lowercase_token()
    assert json_fields.same_text({key: value}, key, value + generated.lowercase_token()) is False


def test_control_a_missing_field_matches_nothing() -> None:
    assert json_fields.same_text({}, generated.lowercase_token(), generated.lowercase_token()) is False


def test_control_nothing_wanted_matches_nothing() -> None:
    key = generated.lowercase_token()
    assert json_fields.same_text({key: generated.lowercase_token()}, key, None) is False
