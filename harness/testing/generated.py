import random
import string
import uuid
from datetime import date

from harness.shared import plain_words

FIRST_MONTH = 1
FIRST_DAY = 1
TEXT_TOKENS = 3

SMALLEST_NUMBER = 2
LARGEST_NUMBER = 100000
ONE_CHARACTER = 1
SMALLEST_POSITIVE = 1
SMALLEST_NATURAL = 0
SMALLEST_NON_ASCII_BYTE = 0x80
BYTE_SPAN = 0x100
TOKEN_LENGTH = 8
SMALLEST_BLANK = 1
LARGEST_BLANK = 4
HEX_LETTERS = string.hexdigits[10:16]
EXTENSION_MARK = "."
HOST_SUFFIX = ".example"
EMAIL_JOIN = "@"
URL_SCHEME = "https://"
URL_SEPARATOR = "/"
PHRASE_WORDS = 4
SMALLEST_COUNT = 2
LARGEST_COUNT = 6
OCTET_SPAN = 256
OCTETS_AFTER_FIRST = 3
OCTET_JOIN = "."
PUBLIC_SMALLEST_FIRST_OCTET = 11
PUBLIC_LARGEST_FIRST_OCTET = 99
PRIVATE_FIRST_OCTET = 10
MULTICAST_FIRST_OCTET = 224
LINK_LOCAL_PREFIX = "fe80::"
IPV6_GROUP_LENGTH = 4
SCOPE_MARK = "%"
SHORT_WORD_LENGTH = 3
FIRST_YEAR = 2000
YEARS = 100
MONTHS = 12
SHARED_DAYS = 28
COMMIT_SHA_LENGTH = 40
SHA_DIGITS = string.hexdigits[:16]
RANDOM = random.SystemRandom()


def blank() -> str:
    return plain_words.SPACE * RANDOM.randint(SMALLEST_BLANK, LARGEST_BLANK)


def drawn(alphabet: str, length: int) -> str:
    return "".join(alphabet[byte % len(alphabet)] for byte in RANDOM.randbytes(length))


def lowercase_token(length: int = TOKEN_LENGTH) -> str:
    return drawn(string.ascii_lowercase, length)


def distinct_letters(count: int) -> list[str]:
    return RANDOM.sample(string.ascii_lowercase, count)


def short_word() -> str:
    return lowercase_token(SHORT_WORD_LENGTH)


def calendar_day() -> date:
    return date(
        RANDOM.randrange(FIRST_YEAR, FIRST_YEAR + YEARS),
        RANDOM.randint(FIRST_MONTH, MONTHS),
        RANDOM.randint(FIRST_DAY, SHARED_DAYS),
    )


def uppercase_token(length: int = TOKEN_LENGTH) -> str:
    return lowercase_token(length).upper()


def hex_token(length: int = TOKEN_LENGTH) -> str:
    return drawn(HEX_LETTERS, length)


def digits(length: int) -> str:
    return drawn(string.digits, length)


def number(smallest: int = SMALLEST_NUMBER, largest: int = LARGEST_NUMBER) -> int:
    return RANDOM.randrange(smallest, largest)


def letter() -> str:
    return lowercase_token(ONE_CHARACTER)


def upper_letter() -> str:
    return uppercase_token(ONE_CHARACTER)


def hex_letter() -> str:
    return hex_token(ONE_CHARACTER)


def digit() -> str:
    return digits(ONE_CHARACTER)


def above(floor: int, ceiling: int = LARGEST_NUMBER) -> int:
    return RANDOM.randrange(floor, ceiling) + SMALLEST_POSITIVE


def at_most(largest: int) -> int:
    return RANDOM.randint(SMALLEST_POSITIVE, largest)


def positive_below(largest: int) -> int:
    return number(SMALLEST_POSITIVE, largest)


def natural_below(largest: int) -> int:
    return number(SMALLEST_NATURAL, largest)


def non_ascii_byte() -> int:
    return number(SMALLEST_NON_ASCII_BYTE, BYTE_SPAN)


def session_id() -> str:
    return str(uuid.uuid4())


def repo_name() -> str:
    return lowercase_token().capitalize()


def file_name(extension: str) -> str:
    return lowercase_token() + extension


def host() -> str:
    return lowercase_token() + HOST_SUFFIX


def url(site: str, *path: str) -> str:
    return URL_SCHEME + URL_SEPARATOR.join((site, *path))


def email() -> str:
    return lowercase_token() + EMAIL_JOIN + host()


def extension() -> str:
    return EXTENSION_MARK + lowercase_token()


def count() -> int:
    return RANDOM.randint(SMALLEST_COUNT, LARGEST_COUNT)


def commit_sha() -> str:
    return drawn(SHA_DIGITS, COMMIT_SHA_LENGTH)


def octet() -> str:
    return str(RANDOM.randrange(OCTET_SPAN))


def ipv4_address(first_octet: int) -> str:
    return OCTET_JOIN.join((str(first_octet), *(octet() for _ in range(OCTETS_AFTER_FIRST))))


def public_address() -> str:
    return ipv4_address(RANDOM.randint(PUBLIC_SMALLEST_FIRST_OCTET, PUBLIC_LARGEST_FIRST_OCTET))


def private_address() -> str:
    return ipv4_address(PRIVATE_FIRST_OCTET)


def multicast_address() -> str:
    return ipv4_address(MULTICAST_FIRST_OCTET)


def link_local_address() -> str:
    return LINK_LOCAL_PREFIX + hex_token(IPV6_GROUP_LENGTH) + SCOPE_MARK + lowercase_token()


def text() -> str:
    return plain_words.SPACE.join(lowercase_token() for _ in range(TEXT_TOKENS))
