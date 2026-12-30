import urllib.parse

import pytest

from harness.shared import commit_page_server, env_names, exit_codes, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeRun
from tests.words import word


def port() -> int:
    return generated.number(commit_page_server.FIRST_USER_PORT, commit_page_server.LAST_PORT)


def configured(value: object) -> int | None:
    return commit_page_server.port_in({env_names.HARNESS_COMMIT_PAGE_PORT: str(value)})


class Page:
    def __init__(self) -> None:
        self.run = FakeRun(exit_codes.SUCCEEDED, generated.text())
        self.renders: list[FakeRun] = []

    def render(self) -> FakeRun:
        self.renders.append(self.run)
        return self.run


@pytest.mark.parametrize("edge", [commit_page_server.FIRST_USER_PORT, commit_page_server.LAST_PORT])
def test_must_read_a_port_at_either_end_of_the_range(edge: int) -> None:
    assert configured(edge) == edge


def test_control_a_port_below_the_range_is_none() -> None:
    assert configured(generated.positive_below(commit_page_server.FIRST_USER_PORT)) is None


def test_control_a_port_above_the_range_is_none() -> None:
    assert configured(commit_page_server.LAST_PORT + generated.count()) is None


def test_control_a_port_that_is_no_number_is_none() -> None:
    assert configured(word()) is None


def test_control_an_unset_port_is_none() -> None:
    assert commit_page_server.port_in({}) is None


def test_must_name_the_address_on_this_machine_alone() -> None:
    chosen = port()
    named = urllib.parse.urlsplit(commit_page_server.address(chosen))
    assert (named.netloc in commit_page_server.own_hosts(chosen), named.path) == (True, commit_page_server.PAGE_PATH)


@pytest.mark.parametrize("own_name", [commit_page_server.LOOPBACK, commit_page_server.LOOPBACK_NAME])
def test_must_answer_its_own_address_with_the_page_as_html_nothing_may_keep_or_frame(own_name: str) -> None:
    page, chosen = Page(), port()
    host = commit_page_server.HOST_WITH_PORT.format(host=own_name, port=chosen)
    found = commit_page_server.answered(commit_page_server.PAGE_PATH, host, chosen, page.render)
    headers = {commit_page_server.CONTENT_TYPE: commit_page_server.HTML_TYPE, **commit_page_server.SAFE_HEADERS}
    body = str(page.run.stdout).encode(text_lines.UTF8)
    assert found == commit_page_server.Answer(commit_page_server.FOUND, headers, body)


def refused(host: str | None) -> tuple[int, list[FakeRun]]:
    page = Page()
    found = commit_page_server.answered(commit_page_server.PAGE_PATH, host, port(), page.render)
    return found.status, page.renders


def test_must_refuse_a_request_naming_another_host_without_reading_anything() -> None:
    assert refused(generated.host()) == (commit_page_server.FORBIDDEN, [])


def test_must_refuse_a_request_naming_no_host() -> None:
    assert refused(None) == (commit_page_server.FORBIDDEN, [])


def test_must_answer_any_other_path_as_missing_without_reading_anything() -> None:
    page, chosen = Page(), port()
    host = picks.first(commit_page_server.own_hosts(chosen))
    found = commit_page_server.answered(commit_page_server.PAGE_PATH + word(), host, chosen, page.render)
    assert (found.status, page.renders) == (commit_page_server.MISSING, [])


def test_must_show_the_error_of_a_page_that_could_not_be_read() -> None:
    page, chosen, error = Page(), port(), generated.text()
    page.run = FakeRun(generated.number(), generated.text(), error)
    host = picks.first(commit_page_server.own_hosts(chosen))
    found = commit_page_server.answered(commit_page_server.PAGE_PATH, host, chosen, page.render)
    body = commit_page_server.UNREADABLE.format(error=error).encode(text_lines.UTF8)
    assert (found.status, found.body) == (commit_page_server.FAILED, body)
