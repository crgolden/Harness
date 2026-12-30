from collections.abc import Callable, Mapping
from typing import NamedTuple

from harness.ports import Reported
from harness.shared import env_names, run_output, text_lines

LOOPBACK = "127.0.0.1"
LOOPBACK_NAME = "localhost"
ADDRESS = "http://localhost:{port}/"
HOST_WITH_PORT = "{host}:{port}"
PAGE_PATH = "/"

FIRST_USER_PORT = 1024
LAST_PORT = 65535

FOUND = 200
FORBIDDEN = 403
MISSING = 404
FAILED = 500

HTML_TYPE = "text/html; charset=utf-8"
TEXT_TYPE = "text/plain; charset=utf-8"
CONTENT_TYPE = "Content-Type"
SAFE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
}

OTHER_HOST = "This page answers only at its own address on this machine."
NO_SUCH_PAGE = "There is only one page here, at /."
UNREADABLE = "The page could not be read: {error}"


class Answer(NamedTuple):
    status: int
    headers: Mapping[str, str]
    body: bytes


def port_in(environ: Mapping[str, str]) -> int | None:
    value = environ.get(env_names.HARNESS_COMMIT_PAGE_PORT)
    if value is None or not value.strip().isdecimal():
        return None
    port = int(value)
    return port if FIRST_USER_PORT <= port <= LAST_PORT else None


def address(port: int) -> str:
    return ADDRESS.format(port=port)


def own_hosts(port: int) -> tuple[str, ...]:
    return tuple(HOST_WITH_PORT.format(host=host, port=port) for host in (LOOPBACK, LOOPBACK_NAME))


def answer(status: int, content_type: str, text: str) -> Answer:
    return Answer(status, {CONTENT_TYPE: content_type, **SAFE_HEADERS}, text.encode(text_lines.UTF8))


def answered(path: str, host: str | None, port: int, render: Callable[[], Reported]) -> Answer:
    if host not in own_hosts(port):
        return answer(FORBIDDEN, TEXT_TYPE, OTHER_HOST)
    if path != PAGE_PATH:
        return answer(MISSING, TEXT_TYPE, NO_SUCH_PAGE)
    ran = render()
    page = run_output.succeeded_output(ran)
    if page is None:
        return answer(FAILED, TEXT_TYPE, UNREADABLE.format(error=ran.stderr))
    return answer(FOUND, HTML_TYPE, page)
