from harness.shared import sha256_digest

PUBLIC_EXPONENT = 65537
ONE = 1
BITS_PER_BYTE = 8
SALT_BYTES = 32
COUNTER_BYTES = 4
PREFIX_BYTES = 8
TRAILER = 0xBC
TRAILER_BITS = TRAILER.bit_length()
MESSAGE_PREFIX = bytes(PREFIX_BYTES)
SALT_BITS = SALT_BYTES * BITS_PER_BYTE
DIGEST_BITS = sha256_digest.DIGEST_BYTES * BITS_PER_BYTE
TAIL_BITS = DIGEST_BITS + TRAILER_BITS
SMALLEST_ENCODED_BITS = SALT_BITS + ONE + TAIL_BITS


def bytes_for(bits: int) -> int:
    return -(-bits // BITS_PER_BYTE)


def low_bits(value: int, bits: int) -> int:
    return value & ((ONE << bits) - ONE)


def mask(seed: bytes, bits: int) -> int:
    size = bytes_for(bits)
    blocks = range(-(-size // sha256_digest.DIGEST_BYTES))
    drawn = b"".join(sha256_digest.bytes_of(seed + block.to_bytes(COUNTER_BYTES)) for block in blocks)
    return low_bits(int.from_bytes(drawn[:size]), bits)


def salted_digest(data: bytes, salt: bytes) -> bytes:
    return sha256_digest.bytes_of(MESSAGE_PREFIX + sha256_digest.bytes_of(data) + salt)


def verifies(data: bytes, signature: bytes, modulus: int) -> bool:
    encoded_bits = modulus.bit_length() - ONE
    number = int.from_bytes(signature)
    if encoded_bits < SMALLEST_ENCODED_BITS or number >= modulus:
        return False
    if len(signature) != bytes_for(modulus.bit_length()):
        return False
    encoded = pow(number, PUBLIC_EXPONENT, modulus)
    digest = low_bits(encoded >> TRAILER_BITS, DIGEST_BITS).to_bytes(sha256_digest.DIGEST_BYTES)
    block = (encoded >> TAIL_BITS) ^ mask(digest, encoded_bits - TAIL_BITS)
    salt = low_bits(block, SALT_BITS).to_bytes(SALT_BYTES)
    return (
        low_bits(encoded, TRAILER_BITS) == TRAILER and block >> SALT_BITS == ONE and salted_digest(data, salt) == digest
    )
