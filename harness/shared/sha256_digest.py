from _sha2 import sha256

DIGEST_BYTES = sha256().digest_size
HEX_DIGITS = DIGEST_BYTES * 2


def hex_of(data: bytes) -> str:
    return sha256(data).hexdigest()


def bytes_of(data: bytes) -> bytes:
    return sha256(data).digest()
