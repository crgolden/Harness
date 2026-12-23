import base64

from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words
from harness.testing import generated
from harness.transcripts import session
from tests.transcript_records import signed


def test_must_read_a_narrations_label_from_its_signature() -> None:
    assert session._signature_label(signed(protocol.NARRATION)) == protocol.NARRATION


def test_control_an_unreadable_signature_names_no_kind() -> None:
    assert session._signature_label(plain_words.OPTIONAL + generated.lowercase_token()) is None


def test_control_no_signature_names_no_kind() -> None:
    assert session._signature_label(None) is None


def test_control_a_signature_with_no_tag_names_no_kind() -> None:
    plain = base64.b64encode(generated.lowercase_token().encode()).decode()
    assert session._signature_label(plain) is None
