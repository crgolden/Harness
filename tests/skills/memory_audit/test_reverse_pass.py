import os
from typing import NamedTuple
from urllib.parse import quote

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.memory_audit import reverse_pass
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

COLON = ":"
TICK = "`"


def docs_dir() -> str:
    return os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())


def doc() -> str:
    return generated.file_name(workspace_names.MARKDOWN_SUFFIX)


def link(target: str) -> str:
    return "[" + generated.lowercase_token() + "](" + target + ")"


def tick(target: str) -> str:
    return TICK + target + TICK


def on_disk(root: str, tree: dict[str, str]) -> FakeFiles:
    return FakeFiles({os.path.join(root, *rel.split(reverse_pass.SLASH)): text for rel, text in tree.items()})


class Tiered(NamedTuple):
    index_doc: str
    folder: str
    leaf: str
    tree: dict[str, str]


def tiered() -> Tiered:
    index, folder, readme, leaf = doc(), generated.lowercase_token(), doc(), doc()
    tree = {
        index: link(folder + reverse_pass.SLASH + readme) + text_lines.LINE_END,
        folder + reverse_pass.SLASH + readme: link(leaf) + text_lines.LINE_END,
        folder + reverse_pass.SLASH + leaf: generated.text() + text_lines.LINE_END,
    }
    return Tiered(index, folder, leaf, tree)


def sweep(tree: dict[str, str], *indexes: str) -> tuple[str, int, list[str]]:
    root = docs_dir()
    code, lines = reverse_pass.run(root, [os.path.join(root, index) for index in indexes], on_disk(root, tree))
    return root, code, lines


def printed(index: str, line: str) -> list[str]:
    *_, lines = sweep({index: line + text_lines.LINE_END}, index)
    return lines


def signals_after_heading(lines: list[str]) -> list[str]:
    _, *after = lines[lines.index(reverse_pass.SIGNALS_HEADING) :]
    return after


def signal(label: str, rel: str, line: str) -> str:
    return reverse_pass.SIGNAL.format(label=label, rel=rel, number=text_lines.FIRST_LINE, line=line)


def test_control_a_doc_reachable_through_a_sub_index_is_no_gap() -> None:
    found = tiered()
    index, tree = found.index_doc, found.tree
    root, code, lines = sweep(tree, index)
    gaps: list[str] = []
    expected = reverse_pass.GAPS.format(count=len(gaps), docs=root, indexes=index)
    assert (code, picks.first(lines)) == (exit_codes.SUCCEEDED, expected)


def test_must_fail_a_gap_another_doc_references_as_load_bearing() -> None:
    found = tiered()
    index, folder, tree = found.index_doc, found.folder, found.tree
    hidden, orphan = folder + reverse_pass.SLASH + doc(), doc()
    _, code, lines = sweep(tree | {hidden: generated.text(), orphan: tick(hidden) + text_lines.LINE_END}, index)
    gap = reverse_pass.GAP.format(marker=reverse_pass.LOAD_BEARING, rel=hidden)
    assert (code, gap + reverse_pass.REFERRED_BY.format(referrers=orphan) in lines) == (exit_codes.FAILED, True)


def test_must_mark_a_gap_nothing_references_as_unreferenced() -> None:
    found = tiered()
    index, tree = found.index_doc, found.tree
    orphan = doc()
    _, code, lines = sweep(tree | {orphan: generated.text()}, index)
    assert (code, reverse_pass.GAP.format(marker=reverse_pass.UNREFERENCED, rel=orphan) in lines) == (
        exit_codes.FAILED,
        True,
    )


def test_must_leave_a_pruned_folder_out() -> None:
    found = tiered()
    index, tree = found.index_doc, found.tree
    pruned = picks.first(sorted(reverse_pass.PRUNE)) + reverse_pass.SLASH + doc()
    _, code, _ = sweep(tree | {pruned: generated.text()}, index)
    assert code == exit_codes.SUCCEEDED


def test_must_leave_a_file_that_is_not_markdown_out() -> None:
    found = tiered()
    index, tree = found.index_doc, found.tree
    other = generated.file_name(os.extsep + generated.lowercase_token(len(workspace_names.MARKDOWN_SUFFIX)))
    _, code, _ = sweep(tree | {other: generated.text()}, index)
    assert code == exit_codes.SUCCEEDED


def test_must_resolve_a_reference_by_its_basename_from_another_folder() -> None:
    index, folder, leaf = doc(), generated.lowercase_token(), doc()
    _, code, _ = sweep(
        {index: tick(leaf) + text_lines.LINE_END, folder + reverse_pass.SLASH + leaf: generated.text()}, index
    )
    assert code == exit_codes.SUCCEEDED


def test_must_follow_an_index_outside_the_docs_folder() -> None:
    root, leaf, outside = docs_dir(), doc(), docs_dir()
    index = os.path.join(outside, doc())
    files = on_disk(root, {leaf: generated.text()})
    files.write_text(index, link(os.path.join(os.pardir, os.path.basename(root), leaf)) + text_lines.LINE_END)
    assert picks.first(reverse_pass.run(root, [index], files)) == exit_codes.SUCCEEDED


def test_must_follow_an_index_on_another_drive_than_the_docs_folder() -> None:
    root, leaf = docs_dir(), doc()
    index = os.path.join(os.sep + os.sep + generated.host(), generated.lowercase_token(), doc())
    files = on_disk(root, {leaf: generated.text()})
    files.write_text(index, link(leaf) + text_lines.LINE_END)
    assert picks.first(reverse_pass.run(root, [index], files)) == exit_codes.SUCCEEDED


def test_must_name_the_indexes_lowercased_in_name_order() -> None:
    first, second = sorted([doc(), doc()])
    tree = {second.upper(): link(first) + text_lines.LINE_END, first: generated.text()}
    root, _, lines = sweep(tree, second.upper(), first)
    indexes, gaps = reverse_pass.NAME_SEPARATOR.join([first, second]), list[str]()
    assert picks.first(lines) == reverse_pass.GAPS.format(count=len(gaps), docs=root, indexes=indexes)


def test_must_decode_a_link_and_forward_a_ticked_path() -> None:
    spaced = generated.lowercase_token() + plain_words.SPACE + doc()
    folder, name = generated.lowercase_token(), doc()
    text = link(quote(spaced)) + plain_words.SPACE + tick(folder + reverse_pass.BACKSLASH + name)
    assert reverse_pass.md_refs(text) == {spaced, folder + reverse_pass.SLASH + name}


def test_must_report_agent_conduct_without_failing() -> None:
    index, line = doc(), generated.text() + plain_words.SPACE + picks.first(reverse_pass.CONDUCT_WORDS)
    _, code, lines = sweep({index: line + text_lines.LINE_END}, index)
    assert (code, signal(reverse_pass.AGENT_CONDUCT, index, line) in lines) == (exit_codes.SUCCEEDED, True)


def test_must_report_an_operator_preference() -> None:
    index = doc()
    line = (
        reverse_pass.OPERATOR_SUBJECT
        + plain_words.SPACE
        + picks.first(reverse_pass.OPERATOR_VERBS)
        + plain_words.SPACE
        + generated.text()
    )
    assert signal(reverse_pass.PREFERENCE, index, line) in printed(index, line)


def test_must_report_a_machine_name() -> None:
    index = doc()
    name = picks.first(reverse_pass.MACHINE_PREFIXES) + reverse_pass.MACHINE_SEPARATOR
    line = name + generated.uppercase_token(reverse_pass.MACHINE_SUFFIX_MIN)
    assert signal(reverse_pass.MACHINE_NAME, index, line) in printed(index, line)


def test_control_a_machine_suffix_shorter_than_the_minimum_is_no_signal() -> None:
    index = doc()
    name = picks.first(reverse_pass.MACHINE_PREFIXES) + reverse_pass.MACHINE_SEPARATOR
    line = name + generated.uppercase_token(generated.positive_below(reverse_pass.MACHINE_SUFFIX_MIN))
    assert picks.last(printed(index, line)) == reverse_pass.NO_SIGNALS


def test_must_report_a_read_first_trap() -> None:
    index, line = doc(), picks.first(reverse_pass.READ_FIRST_WORDS) + plain_words.SPACE + generated.text()
    assert signal(reverse_pass.READ_FIRST_TRAP, index, line) in printed(index, line)


def test_must_report_only_the_first_signal_a_line_matches() -> None:
    index = doc()
    machine = picks.first(reverse_pass.MACHINE_PREFIXES) + reverse_pass.MACHINE_SEPARATOR
    line = (
        picks.first(reverse_pass.CONDUCT_WORDS)
        + plain_words.SPACE
        + machine
        + generated.uppercase_token(reverse_pass.MACHINE_SUFFIX_MIN)
    )
    assert signals_after_heading(printed(index, line)) == [signal(reverse_pass.AGENT_CONDUCT, index, line)]


def test_must_cut_a_signal_line_to_its_width() -> None:
    index = doc()
    line = (
        picks.first(reverse_pass.CONDUCT_WORDS)
        + plain_words.SPACE
        + generated.lowercase_token(reverse_pass.SIGNAL_WIDTH)
    )
    assert signal(reverse_pass.AGENT_CONDUCT, index, line[: reverse_pass.SIGNAL_WIDTH]) in printed(index, line)
