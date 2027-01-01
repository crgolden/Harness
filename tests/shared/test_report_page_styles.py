import html

import pytest

from harness.shared import report_page
from harness.testing import generated


def slot(name: str) -> str:
    return report_page.STYLE_SLOT.format(name=name)


@pytest.mark.parametrize("name", report_page.STYLES)
def test_must_put_a_named_styles_classes_in_its_slot(name: str) -> None:
    before, after = generated.text(), generated.text()
    assert report_page.styled(before + slot(name) + after) == before + report_page.STYLES[name] + after


def test_must_refuse_a_slot_that_names_no_style() -> None:
    markup = slot(generated.lowercase_token())
    with pytest.raises(KeyError):
        report_page.styled(markup)


def test_control_markup_with_no_slot_is_unchanged() -> None:
    markup = generated.text()
    assert report_page.styled(markup) == markup


def test_must_open_with_the_escaped_title_and_the_head() -> None:
    title, head = f"<{generated.lowercase_token()}>", generated.text()
    assert report_page.opening(title, head) == report_page.TITLE.format(title=html.escape(title)) + head
