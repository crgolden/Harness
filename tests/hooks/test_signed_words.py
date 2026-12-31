from harness.hooks import parking_lot_fields, signed_words
from harness.shared import env_names
from harness.testing import generated
from tests import operator_signer
from tests.hooks.parked_bench import doc_id, recorded_answer, recorded_question


def test_must_read_the_public_key_from_its_setting() -> None:
    signer = operator_signer.operator()
    environ = {env_names.HARNESS_OPERATOR_PUBLIC_KEY: signer.public_key}
    assert signed_words.public_key(environ) == signer.modulus


def test_control_no_setting_is_no_key() -> None:
    assert signed_words.public_key({}) is None


def test_control_a_setting_that_is_not_base64_is_no_key() -> None:
    assert signed_words.public_key({env_names.HARNESS_OPERATOR_PUBLIC_KEY: generated.blank()}) is None


def test_control_with_no_key_no_answer_counts() -> None:
    document, session_id = doc_id(), generated.session_id()
    row = operator_signer.answered(session_id, {**recorded_question(document), **recorded_answer(document)})
    operator = {parking_lot_fields.ANSWERED: [row]}
    held = signed_words.answers(operator, session_id, operator_signer.operator().modulus)
    assert (len(held), signed_words.answers(operator, session_id, None)) == (len([row]), [])


def test_control_a_signature_that_is_not_base64_does_not_verify() -> None:
    assert not signed_words.verified(generated.text(), generated.blank(), operator_signer.operator().modulus)
