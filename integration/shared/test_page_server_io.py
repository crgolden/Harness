import http.client
import threading
from collections.abc import Iterator

import pytest

from harness.adapters import page_server_io
from harness.shared import commit_page_server, text_lines
from harness.testing import generated

ANY_FREE_PORT = 0


class Pages:
    def __init__(self) -> None:
        headers = {commit_page_server.CONTENT_TYPE: commit_page_server.HTML_TYPE}
        body = generated.text().encode(text_lines.UTF8)
        self.answer = commit_page_server.Answer(commit_page_server.FOUND, headers, body)
        self.asked: list[tuple[str, str | None, int]] = []

    def answered(self, path: str, host: str | None, port: int) -> commit_page_server.Answer:
        self.asked.append((path, host, port))
        return self.answer


@pytest.fixture
def pages() -> Pages:
    return Pages()


@pytest.fixture
def server(pages: Pages) -> Iterator[page_server_io.LoopbackServer]:
    with page_server_io.LoopbackServer(ANY_FREE_PORT, pages.answered) as serving:
        thread = threading.Thread(target=serving.serve_forever)
        thread.start()
        yield serving
        serving.shutdown()
        thread.join()


def test_must_send_the_answer_to_a_request_for_the_path_and_host_it_names(
    pages: Pages, server: page_server_io.LoopbackServer
) -> None:
    port, path = server.server_port, commit_page_server.PAGE_PATH + generated.lowercase_token()
    asking = http.client.HTTPConnection(commit_page_server.LOOPBACK, port)
    asking.request(http.HTTPMethod.GET, path)
    reply = asking.getresponse()
    received = (reply.status, reply.getheader(commit_page_server.CONTENT_TYPE), reply.read())
    asking.close()
    host = commit_page_server.HOST_WITH_PORT.format(host=commit_page_server.LOOPBACK, port=port)
    assert received == (commit_page_server.FOUND, commit_page_server.HTML_TYPE, pages.answer.body)
    assert pages.asked == [(path, host, port)]


def test_must_leave_a_port_another_server_holds_alone(pages: Pages, server: page_server_io.LoopbackServer) -> None:
    assert page_server_io.bound(server.server_port, pages.answered) is None
