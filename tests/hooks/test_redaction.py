from collections.abc import Callable

import pytest

from harness.hooks import redaction
from harness.shared import env_names, plain_words
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, fake_adapters, generated_environ
from tests.hooks.record_post import credential_name
from tests.words import line, word


def named(suffix: str) -> str:
    return generated.uppercase_token() + redaction.WORD_JOIN + suffix


def token_body() -> str:
    return generated.lowercase_token(redaction.SHORTEST_TOKEN_BODY + generated.count())


def github_token() -> str:
    return picks.first(redaction.GITHUB_TOKEN_LEADS) + token_body()


def web_token() -> str:
    return redaction.WEB_TOKEN_LEAD + ".".join(generated.lowercase_token() for _ in range(generated.TEXT_TOKENS))


def key_block() -> str:
    kind = generated.uppercase_token() + plain_words.SPACE
    return "\n".join((redaction.KEY_OPEN.format(kind), token_body(), redaction.KEY_CLOSE.format(kind)))


@pytest.mark.parametrize("suffix", redaction.CREDENTIAL_NAMES)
def test_must_take_the_value_of_a_setting_named_as_a_credential(suffix: str) -> None:
    value = word()
    assert redaction.credential_values([{named(suffix): value}]) == [value]


@pytest.mark.parametrize("name", [env_names.PATH, env_names.COMPUTERNAME, env_names.HARNESS_OPERATOR_PUBLIC_KEY])
def test_control_a_setting_not_named_as_a_credential_is_none(name: str) -> None:
    assert redaction.credential_values([{name: word()}]) == []


@pytest.mark.parametrize("suffix", redaction.CREDENTIAL_NAMES)
def test_control_a_longer_word_that_starts_as_a_credential_name_is_none(suffix: str) -> None:
    assert redaction.credential_values([{named(suffix) + generated.uppercase_token(): word()}]) == []


def test_control_a_value_too_short_to_tell_from_text_is_no_credential() -> None:
    assert redaction.credential_values([{credential_name(): generated.short_word()}]) == []


def test_must_remove_a_credential_that_holds_another_one_whole() -> None:
    inner = word()
    outer = word() + inner + word()
    known = redaction.credential_values([{credential_name(): inner, credential_name(): outer}])
    assert redaction.redacted(outer, known) == redaction.REDACTED


@pytest.mark.parametrize("shape", [github_token, web_token, key_block])
def test_must_remove_text_in_the_shape_of_a_credential(shape: Callable[[], str]) -> None:
    before, after = word(), word()
    assert redaction.redacted(line(before, shape(), after), []) == line(before, redaction.REDACTED, after)


@pytest.mark.parametrize("name", redaction.VALUE_NAMES)
def test_must_remove_the_value_a_credential_name_leads(name: str) -> None:
    lead = name + "="
    assert redaction.redacted(lead + token_body(), []) == lead + redaction.REDACTED


def test_must_remove_a_quoted_value_whatever_the_names_case() -> None:
    lead = picks.first(redaction.VALUE_NAMES).upper() + ':"'
    assert redaction.redacted(lead + token_body(), []) == lead + redaction.REDACTED


@pytest.mark.parametrize("scheme", redaction.AUTHORIZATION_SCHEMES)
def test_must_remove_the_credential_an_authorization_scheme_leads(scheme: str) -> None:
    lead = scheme.capitalize() + plain_words.SPACE
    assert redaction.redacted(lead + token_body(), []) == lead + redaction.REDACTED


def test_must_remove_the_password_in_a_url_and_keep_its_host() -> None:
    lead, host = generated.URL_SCHEME + word() + ":", "@" + generated.host()
    assert redaction.redacted(lead + word() + host, []) == lead + redaction.REDACTED + host


def test_control_plain_text_is_unchanged() -> None:
    text = generated.text()
    assert redaction.redacted(text, [word()]) == text


@pytest.mark.parametrize("character", [redaction.NUL, "\ud800"])
def test_must_replace_a_character_the_store_cannot_keep(character: str) -> None:
    kept = word()
    assert character not in redaction.redacted(kept + character, [])


def test_must_clean_every_text_a_document_holds_and_keep_the_rest() -> None:
    name, count = word(), generated.number()
    found = redaction.redacted_values({name: [word(), {name: word()}, count, None]}, lambda _: redaction.REDACTED)
    assert found == {name: [redaction.REDACTED, {name: redaction.REDACTED}, count, None]}


def test_must_know_the_credentials_of_a_process_that_names_no_workspace() -> None:
    files, value = FakeFiles(), word()
    adapters = fake_adapters(files, environ={**generated_environ(files), credential_name(): value})
    assert redaction.cleaner(adapters)(value) == redaction.REDACTED


def test_must_show_every_field_of_an_input() -> None:
    first, second, text, count = word(), word(), word(), generated.number()
    assert redaction.input_text({first: text, second: count}) == redaction.PART_JOIN.join(
        (first + ":" + plain_words.SPACE + text, second + ":" + plain_words.SPACE + str(count))
    )
