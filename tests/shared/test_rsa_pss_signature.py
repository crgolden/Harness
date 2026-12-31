import pytest

from harness.shared import rsa_pss
from harness.testing import generated
from tests import operator_signer

SIGNER = operator_signer.operator()
SIGNATURE_BYTES = rsa_pss.bytes_for(SIGNER.modulus.bit_length())


def verifies(words: bytes, signature: bytes) -> bool:
    return rsa_pss.verifies(words, signature, SIGNER.modulus)


def test_must_verify_what_the_key_signed() -> None:
    words = generated.text().encode()
    assert verifies(words, SIGNER.signature(words))


def test_control_other_words_do_not_verify() -> None:
    words = generated.text().encode()
    assert not verifies(words + generated.text().encode(), SIGNER.signature(words))


@pytest.mark.parametrize("place", range(SIGNATURE_BYTES))
def test_control_a_signature_with_any_byte_changed_does_not_verify(place: int) -> None:
    words = generated.text().encode()
    changed = bytearray(SIGNER.signature(words))
    changed[place] ^= generated.RANDOM.randrange(rsa_pss.ONE, rsa_pss.ONE << rsa_pss.BITS_PER_BYTE)
    assert not verifies(words, bytes(changed))


def test_control_another_key_does_not_verify() -> None:
    words = generated.text().encode()
    assert not rsa_pss.verifies(words, SIGNER.signature(words), operator_signer.made().modulus)


def test_control_a_signature_of_another_length_does_not_verify() -> None:
    words = generated.text().encode()
    assert not verifies(words, bytes(rsa_pss.ONE) + SIGNER.signature(words))


def test_control_a_number_past_the_key_does_not_verify() -> None:
    words = generated.text().encode()
    past = int.from_bytes(SIGNER.signature(words)) + SIGNER.modulus
    assert not verifies(words, past.to_bytes(rsa_pss.bytes_for(past.bit_length())))


def test_control_a_key_too_short_to_hold_a_signature_verifies_nothing() -> None:
    assert not rsa_pss.verifies(generated.text().encode(), bytes(rsa_pss.ONE), generated.number())
