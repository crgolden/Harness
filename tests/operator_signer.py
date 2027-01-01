import base64
import functools
import json
from typing import Any, NamedTuple

from harness.hooks import parking_lot_fields, record_rules, signed_words
from harness.shared import rsa_pss
from harness.testing import generated

PRIME_BITS = rsa_pss.DIGEST_BITS + rsa_pss.SALT_BITS
PRIME_ROUNDS = range(rsa_pss.SALT_BYTES)
HIGHEST_BITS = 0b11

type Row = dict[str, Any]


class Signer(NamedTuple):
    modulus: int
    exponent: int

    @property
    def public_key(self) -> str:
        return encoded(self.modulus)

    def signature(self, data: bytes) -> bytes:
        salt = generated.RANDOM.randbytes(rsa_pss.SALT_BYTES)
        digest = rsa_pss.salted_digest(data, salt)
        block_bits = self.modulus.bit_length() - rsa_pss.ONE - rsa_pss.TAIL_BITS
        block = (rsa_pss.ONE << rsa_pss.SALT_BITS) | int.from_bytes(salt)
        masked = block ^ rsa_pss.mask(digest, block_bits)
        tail = (int.from_bytes(digest) << rsa_pss.TRAILER_BITS) | rsa_pss.TRAILER
        number = pow((masked << rsa_pss.TAIL_BITS) | tail, self.exponent, self.modulus)
        return number.to_bytes(rsa_pss.bytes_for(self.modulus.bit_length()))

    def signed(self, words: Row) -> Row:
        text = json.dumps(words)
        value = base64.b64encode(self.signature(text.encode())).decode()
        return {signed_words.SIGNED: text, signed_words.VALUE: value}


def encoded(modulus: int) -> str:
    return base64.b64encode(modulus.to_bytes(rsa_pss.bytes_for(modulus.bit_length()))).decode()


def passes(candidate: int) -> bool:
    below = candidate - rsa_pss.ONE
    twos = (below & -below).bit_length() - rsa_pss.ONE
    start = pow(generated.RANDOM.randrange(generated.SMALLEST_NUMBER, below), below >> twos, candidate)
    squares = [pow(start, rsa_pss.ONE << times, candidate) for times in range(twos)]
    return start == rsa_pss.ONE or below in squares


def prime() -> int:
    top = HIGHEST_BITS << (PRIME_BITS - HIGHEST_BITS.bit_length())
    while True:
        candidate = generated.RANDOM.getrandbits(PRIME_BITS) | top | rsa_pss.ONE
        usable = (candidate - rsa_pss.ONE) % rsa_pss.PUBLIC_EXPONENT
        if usable and all(passes(candidate) for _ in PRIME_ROUNDS):
            return candidate


def made() -> Signer:
    first, second = prime(), prime()
    order = (first - rsa_pss.ONE) * (second - rsa_pss.ONE)
    return Signer(first * second, pow(rsa_pss.PUBLIC_EXPONENT, -rsa_pss.ONE, order))


@functools.cache
def operator() -> Signer:
    return made()


def answer_words(session_id: str, row: Row) -> Row:
    return {
        signed_words.KIND: signed_words.ANSWER_KIND,
        signed_words.SESSION_ID: session_id,
        parking_lot_fields.ROW_ID: row[parking_lot_fields.ROW_ID],
        signed_words.TEXT: row[parking_lot_fields.ANSWER],
        signed_words.AT: row[parking_lot_fields.ANSWERED_AT],
        signed_words.ABOUT: {name: row[name] for name in signed_words.ABOUT_FIELDS},
    }


def ask_words(session_id: str, row: Row) -> Row:
    return {
        signed_words.KIND: signed_words.ASK_KIND,
        signed_words.SESSION_ID: session_id,
        parking_lot_fields.ROW_ID: row[parking_lot_fields.ROW_ID],
        signed_words.TEXT: row[parking_lot_fields.QUESTION],
        signed_words.AT: row[record_rules.ASKEDAT],
        signed_words.ABOUT: None,
    }


def decision_words(session_id: str, row: Row, decision: str) -> Row:
    return {
        signed_words.KIND: signed_words.PERMISSION_KIND,
        signed_words.SESSION_ID: session_id,
        parking_lot_fields.ROW_ID: row[parking_lot_fields.ROW_ID],
        signed_words.TEXT: decision,
        signed_words.AT: generated.text(),
        signed_words.ABOUT: None,
        signed_words.PERMISSION: {name: row[name] for name in (signed_words.TOOL, signed_words.DETAIL)},
    }


def decided(session_id: str, row: Row, decision: str) -> Row:
    return {**row, signed_words.SIGNATURE: operator().signed(decision_words(session_id, row, decision))}


def answered(session_id: str, row: Row) -> Row:
    return {**row, signed_words.SIGNATURE: operator().signed(answer_words(session_id, row))}


def asked(session_id: str, row: Row) -> Row:
    return {**row, signed_words.SIGNATURE: operator().signed(ask_words(session_id, row))}
