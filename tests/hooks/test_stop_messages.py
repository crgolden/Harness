from harness.hooks import stop_check as gate
from harness.hooks import stop_tokens
from harness.hooks import work_product_closure as closure
from harness.shared import messages, plain_words
from tests.words import line, word


def overriding(message: messages.Message, template: str) -> dict[str, object]:
    return {message.key: template}


def test_must_render_a_stop_message_through_the_decision_catalog() -> None:
    template, value = line(word(), gate.PARKING_CHECK_UNRUN), word()
    with gate.decision_loader(None, lambda: overriding(gate.PARKING_CHECK_UNRUN, template)):
        shown = gate.said(gate.PARKING_CHECK_UNRUN, error=value)
    assert shown == template.format(error=value)


def test_control_a_decision_with_no_catalog_renders_the_default() -> None:
    value = word()
    with gate.decision_loader(None):
        shown = gate.said(gate.PARKING_CHECK_UNRUN, error=value)
    assert shown == gate.PARKING_CHECK_UNRUN.format(error=value)


def test_control_a_finished_decision_leaves_no_catalog_behind() -> None:
    template, value = line(word(), gate.PARKING_CHECK_UNRUN), word()
    with gate.decision_loader(None, lambda: overriding(gate.PARKING_CHECK_UNRUN, template)):
        pass
    assert gate.said(gate.PARKING_CHECK_UNRUN, error=value) == gate.PARKING_CHECK_UNRUN.format(error=value)


def test_must_open_a_refusal_with_the_stop_hook_mark() -> None:
    value = word()
    expected = stop_tokens.STOP_HOOK_MARK + plain_words.SPACE + gate.PARKING_CHECK_UNRUN.format(error=value)
    assert gate.refused(gate.PARKING_CHECK_UNRUN, error=value) == expected


def test_must_render_another_modules_text_through_the_decision_catalog() -> None:
    template = word()
    with gate.decision_loader(None, lambda: overriding(closure.WAIT_NEEDS_PEER, template)):
        shown = gate.rendered(messages.text(closure.WAIT_NEEDS_PEER))
    assert shown == template


def test_control_a_plain_string_renders_as_itself() -> None:
    text = word()
    with gate.decision_loader(None, lambda: overriding(closure.WAIT_NEEDS_PEER, word())):
        shown = gate.rendered(text)
    assert shown == text


def test_must_render_no_problem_as_none() -> None:
    assert gate.rendered_problem(None) is None
