import json
from collections.abc import Callable

import pytest

from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, read_checkouts, stop_tokens
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import folder, word

ENDING_TOKENS = (*stop_tokens.HANDOFF_TOKENS, stop_tokens.DONE)


class LastStop:
    def __init__(self) -> None:
        self.root, self.session = folder(word()), generated.session_id()
        self.checkouts = [folder(word()), folder(word())]
        path = read_checkouts.kept_path(self.root, self.session)
        self.files = FakeFiles({path: json.dumps(self.checkouts)})

    def next_stop(self, text: str) -> list[str]:
        given = {protocol.SESSION_ID: self.session, protocol.LAST_ASSISTANT_MESSAGE: text}
        return read_checkouts.of_stop(json.dumps(given).encode(), self.root, self.files)


def token_said(token: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + word()


@pytest.mark.parametrize("token", ENDING_TOKENS)
def test_must_name_the_checkouts_the_last_stop_read_when_a_stop_token_ends_the_turn(token: str) -> None:
    last = LastStop()
    assert last.next_stop(token_said(token)) == last.checkouts


def test_control_a_stop_with_no_token_names_no_checkout() -> None:
    assert LastStop().next_stop(generated.text()) == []


@pytest.mark.parametrize("token", ENDING_TOKENS)
def test_control_a_token_inside_a_line_names_no_checkout(token: str) -> None:
    assert LastStop().next_stop(word() + plain_words.SPACE + token_said(token)) == []


@pytest.mark.parametrize("token", ENDING_TOKENS)
def test_control_a_session_with_no_kept_list_names_no_checkout(token: str) -> None:
    last = LastStop()
    last.session = generated.session_id()
    assert last.next_stop(token_said(token)) == []


def no_json() -> bytes:
    return word().encode()


def no_mapping() -> bytes:
    return json.dumps([word()]).encode()


def no_session() -> bytes:
    return json.dumps({protocol.LAST_ASSISTANT_MESSAGE: token_said(stop_tokens.DONE)}).encode()


@pytest.mark.parametrize("given", [no_json, no_mapping, no_session])
def test_control_a_payload_that_names_no_stop_names_no_checkout(given: Callable[[], bytes]) -> None:
    last = LastStop()
    assert read_checkouts.of_stop(given(), last.root, last.files) == []


def test_control_a_kept_list_that_is_no_list_names_no_checkout() -> None:
    root, session = folder(word()), generated.session_id()
    files = FakeFiles({read_checkouts.kept_path(root, session): json.dumps({word(): word()})})
    assert read_checkouts.kept(root, session, files) == []
