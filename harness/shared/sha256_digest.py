from _sha2 import sha256

HEX_DIGITS = sha256().digest_size * 2


def hex_of(data: bytes) -> str:
    return sha256(data).hexdigest()
