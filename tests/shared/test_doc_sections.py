import json

import pytest

from harness.shared import doc_sections, text_lines
from harness.skills.hook_status import hook_status
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import SPACE, phrase, word


def marked(name: str, body: str) -> str:
    return text_lines.LINE_END.join([doc_sections.START.format(name), body, doc_sections.END.format(name)]) + (
        text_lines.LINE_END
    )


def unwrapped(text: str) -> str:
    return text.replace(text_lines.LINE_END + doc_sections.INDENT, SPACE)


def framed(before: str, name: str, body: str, after: str) -> str:
    return before + text_lines.LINE_END + marked(name, body) + after + text_lines.LINE_END


def wrapped_shape(text: str) -> tuple[bool, list[str], int]:
    lines = doc_sections.bullet(text).splitlines()
    _, *wrapped = lines
    unindented = [line for line in wrapped if not line.startswith(doc_sections.INDENT)]
    return picks.first(lines).startswith(doc_sections.BULLET_MARK), unindented, max(len(line) for line in lines)


def spans(*names: str) -> list[str]:
    return [doc_sections.code_span(name) for name in names]


def missing_from(text: str, names: list[str]) -> list[str]:
    return [name for name in names if name not in text]


def opening_with(found: list[str], head: str) -> list[bool]:
    return [line.startswith(head) for line in found]


def test_must_name_one_name_as_its_code_span() -> None:
    name = word()
    assert doc_sections.spoken_list([name]) == doc_sections.code_span(name)


def test_must_join_two_names_with_and() -> None:
    first, second = word(), word()
    assert doc_sections.spoken_list([first, second]) == doc_sections.LAST_JOIN.join(spans(first, second))


def test_must_join_three_names_as_an_english_list() -> None:
    first, second, third = word(), word(), word()
    leading = doc_sections.LIST_JOIN.join(spans(first, second))
    assert doc_sections.spoken_list([first, second, third]) == leading + doc_sections.LAST_JOIN + picks.first(
        spans(third)
    )


def test_must_wrap_a_bullet_to_the_docs_width_with_its_continuation_indented() -> None:
    opens, unindented, widest = wrapped_shape(phrase(doc_sections.WIDTH))
    assert (opens, unindented, widest <= doc_sections.WIDTH) == (True, [], True)


def test_must_render_a_markdown_table_with_its_header_rule_and_rows() -> None:
    headings, cells = [word(), word()], [word(), word()]
    rule = doc_sections.RULE_OPEN + doc_sections.RULE_CELL * len(headings)
    expected = [doc_sections.table_row(headings), rule, doc_sections.table_row(cells)]
    assert doc_sections.markdown_table(headings, [cells]).splitlines() == expected


def test_must_render_a_table_row_between_its_cell_marks() -> None:
    first, second = word(), word()
    expected = doc_sections.CELL_OPEN + first + doc_sections.CELL_JOIN + second + doc_sections.CELL_CLOSE
    assert doc_sections.table_row([first, second]) == expected


def test_must_render_the_hook_table_from_its_rows_in_field_order() -> None:
    fields, headings = [word(), word()], [word(), word()]
    first, second = word(), word()
    row = dict(zip(fields, [first, second], strict=True))
    rendered = doc_sections.hook_table(headings, fields, [row]).splitlines()
    assert picks.last(rendered) == doc_sections.table_row([first, second])


def test_must_state_the_statuses_the_gate_holds() -> None:
    names = [word(), word()]
    assert doc_sections.spoken_list(names) in unwrapped(doc_sections.statuses(names))


def test_must_state_the_collections_the_gate_holds() -> None:
    names = [word(), word()]
    assert doc_sections.spoken_list(names) in unwrapped(doc_sections.collections(names))


def test_must_name_every_answer_field_and_the_withdrawal_reason() -> None:
    fields, status, answered, withdrawn, reason = [word(), word()], word(), word(), word(), word()
    text = unwrapped(doc_sections.answer_fields(fields, status, answered, withdrawn, reason))
    named = [*spans(*fields, reason), status, answered, withdrawn]
    assert missing_from(text, named) == []


def test_must_replace_only_the_text_between_a_sections_markers() -> None:
    name, before, after, old, new = word(), word(), word(), word(), word()
    assert doc_sections.regenerated(framed(before, name, old, after), name, new) == framed(before, name, new, after)


def test_must_refuse_a_doc_that_lost_a_sections_markers() -> None:
    with pytest.raises(doc_sections.MarkersMissing):
        doc_sections.regenerated(word(), word(), word())


def test_must_name_a_section_whose_doc_text_differs_from_its_render() -> None:
    name, doc = word(), word()
    section = doc_sections.Section(name, doc, lambda _: word())
    found = doc_sections.problems([section], lambda _: marked(name, word()))
    assert found == [doc_sections.STALE_LINE.format(name=name, doc=doc)]


def test_control_a_current_section_has_no_problem() -> None:
    name, body = word(), word()
    section = doc_sections.Section(name, word(), lambda _: body)
    assert doc_sections.problems([section], lambda _: marked(name, body)) == []


def test_must_name_a_section_whose_markers_are_gone_as_broken() -> None:
    name, doc = word(), word()
    section = doc_sections.Section(name, doc, lambda _: word())
    missing = doc_sections.MARKERS_MISSING.format(
        start=doc_sections.START.format(name), end=doc_sections.END.format(name)
    )
    found = doc_sections.problems([section], lambda _: word())
    assert found == [doc_sections.BROKEN_LINE.format(name=name, doc=doc, error=missing)]


def test_must_render_the_hook_status_table_from_the_hook_table_file_the_reader_returns() -> None:
    row = {field: generated.lowercase_token() for field in hook_status.HOOK_TABLE_FIELDS}
    files = FakeFiles({hook_status.HOOK_TABLE_SOURCE: json.dumps([row])})
    assert doc_sections.hook_status_table(files.read_text) == doc_sections.hook_table(
        hook_status.HOOK_TABLE_HEADINGS, hook_status.HOOK_TABLE_FIELDS, [row]
    )


def test_must_name_a_section_whose_data_file_is_no_json_as_broken() -> None:
    files = FakeFiles({hook_status.HOOK_TABLE_SOURCE: generated.lowercase_token()})
    section = doc_sections.Section(word(), hook_status.HOOK_TABLE_SOURCE, doc_sections.hook_status_table)
    found = doc_sections.problems([section], files.read_text)
    head = doc_sections.BROKEN_HEAD.format(name=section.name, doc=section.doc)
    assert opening_with(found, head) == [True]
