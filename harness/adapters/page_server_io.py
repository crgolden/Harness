from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from harness.shared.commit_page_server import LOOPBACK, Answer

HOST_HEADER = "Host"
CONTENT_LENGTH = "Content-Length"

type Answering = Callable[[str, str | None, int], Answer]


class LoopbackServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True

    def __init__(self, port: int, answering: Answering) -> None:
        self.answering = answering
        super().__init__((LOOPBACK, port), PageHandler)


class PageHandler(BaseHTTPRequestHandler):
    server: LoopbackServer

    def do_GET(self) -> None:
        answer = self.server.answering(self.path, self.headers.get(HOST_HEADER), self.server.server_port)
        self.send_response(answer.status)
        for name, value in answer.headers.items():
            self.send_header(name, value)
        self.send_header(CONTENT_LENGTH, str(len(answer.body)))
        self.end_headers()
        self.wfile.write(answer.body)

    def log_message(self, format: str, *args: object) -> None: ...


def bound(port: int, answering: Answering) -> LoopbackServer | None:
    try:
        return LoopbackServer(port, answering)
    except OSError:
        return None
