import hashlib

from harness.shared import sha256_digest, text_lines
from harness.testing import generated


def test_must_give_the_digest_hashlib_gives() -> None:
    data = generated.text().encode(text_lines.UTF8)
    assert sha256_digest.hex_of(data) == hashlib.sha256(data).hexdigest()


def test_must_give_the_bytes_hashlib_gives() -> None:
    data = generated.text().encode(text_lines.UTF8)
    assert sha256_digest.bytes_of(data) == hashlib.sha256(data).digest()


def test_must_count_the_digits_of_a_digest() -> None:
    assert len(sha256_digest.hex_of(generated.text().encode(text_lines.UTF8))) == sha256_digest.HEX_DIGITS
