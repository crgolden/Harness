from harness.hooks import stop_check as check
from harness.hooks import work_product_closure as closure
from harness.shared import hook_marks, messages, plain_words
from tests.words import line, word


def overriding(message: messages.Message, template: str) -> dict[str, object]:
    return {message.key: template}


def test_must_render_a_stop_message_through_the_decision_catalog() -> None:
    template, value = line(word(), check.PARKING_CHECK_UNRUN), word()
    with check.decision_loader(None, lambda: overriding(check.PARKING_CHECK_UNRUN, template)):
        shown = check.said(check.PARKING_CHECK_UNRUN, error=value)
    assert shown == template.format(error=value)


def test_control_a_decision_with_no_catalog_renders_the_default() -> None:
    value = word()
    with check.decision_loader(None):
        shown = check.said(check.PARKING_CHECK_UNRUN, error=value)
    assert shown == check.PARKING_CHECK_UNRUN.format(error=value)


def test_control_a_finished_decision_leaves_no_catalog_behind() -> None:
    template, value = line(word(), check.PARKING_CHECK_UNRUN), word()
    with check.decision_loader(None, lambda: overriding(check.PARKING_CHECK_UNRUN, template)):
        pass
    assert check.said(check.PARKING_CHECK_UNRUN, error=value) == check.PARKING_CHECK_UNRUN.format(error=value)


def test_must_open_a_refusal_with_the_stop_hook_mark() -> None:
    value = word()
    expected = hook_marks.STOP_HOOK_MARK + plain_words.SPACE + check.PARKING_CHECK_UNRUN.format(error=value)
    assert check.refused(check.PARKING_CHECK_UNRUN, error=value) == expected


def test_must_render_another_modules_text_through_the_decision_catalog() -> None:
    template = word()
    with check.decision_loader(None, lambda: overriding(closure.WAIT_NEEDS_PEER, template)):
        shown = check.rendered(messages.text(closure.WAIT_NEEDS_PEER))
    assert shown == template


def test_control_a_plain_string_renders_as_itself() -> None:
    text = word()
    with check.decision_loader(None, lambda: overriding(closure.WAIT_NEEDS_PEER, word())):
        shown = check.rendered(text)
    assert shown == text


def test_must_render_no_problem_as_none() -> None:
    assert check.rendered_problem(None) is None
