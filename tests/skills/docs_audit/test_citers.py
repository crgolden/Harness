import os
from argparse import Namespace

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.docs_audit import citers
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

PARENT = ".."


def words(count: int = generated.PHRASE_WORDS) -> list[str]:
    return [generated.uppercase_token() for _ in range(count)]


class Docs:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.workspace = os.path.join(drive(), generated.lowercase_token())
        self.folder = generated.lowercase_token()
        self.root = os.path.join(self.workspace, self.folder)
        self.name = generated.uppercase_token() + workspace_names.MARKDOWN_SUFFIX
        self.doc = os.path.join(self.root, self.name)
        self.title_words = words()
        first, second, third, fourth = self.title_words
        self.title = f"{first} {second} ({third}, {fourth})"
        self.anchor = citers.HYPHEN.join(word.lower() for word in self.title_words)
        self.other_title = plain_words.SPACE.join(words())
        self.files.write_text(
            self.doc, f"# {generated.uppercase_token()}\n\n## {self.title}\n\n## {self.other_title}\n"
        )
        self.citing = os.path.join(
            self.root, generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
        )
        self.repo = generated.repo_name()

    def link(self, fragment: str | None = None) -> str:
        parts = (PARENT + "/" + self.name, None if fragment is None else "#" + fragment)
        target = "".join(part for part in parts if part is not None)
        return f"[{self.name}]({target})"

    def other_link(self, fragment: str) -> str:
        return f"[{self.repo}/{self.name}]({PARENT}/{PARENT}/{self.repo}/{self.name}#{fragment})"

    def prefix(self) -> str:
        first, second, *_ = self.title_words
        return plain_words.SPACE.join((first, second))

    def problems(self, line: str) -> list[list[str]]:
        self.files.write_text(self.citing, line + "\n")
        return [problems for _, _, problems, _ in citers.citations(self.doc, self.root, None, self.files)]

    def run(self, record: str | None = None) -> tuple[int, list[str]]:
        options = Namespace(doc=self.doc, docs_root=self.root, workspace=None, record=record)
        return citers.run(options, self.files)


def test_control_a_quoted_section_mark_naming_a_heading_stays_quiet() -> None:
    docs = Docs()
    assert docs.problems(f'{generated.text()} {docs.link()} § "{docs.other_title}".') == [[]]


def test_must_fire_on_a_quoted_phrase_named_as_a_section_that_is_no_heading() -> None:
    docs = Docs()
    phrase = f"{generated.lowercase_token()} {generated.uppercase_token()} {generated.lowercase_token()}"
    line = f'{generated.lowercase_token()} "{phrase}" {picks.first(citers.HEADING_WORDS)} {docs.link()}.'
    assert docs.problems(line) == [[citers.QUOTED_HEADING + phrase]]


def test_control_a_quoted_phrase_on_a_line_naming_no_heading_is_no_problem() -> None:
    docs = Docs()
    phrase = f"{generated.lowercase_token()} {generated.uppercase_token()} {generated.lowercase_token()}"
    assert docs.problems(f'{generated.lowercase_token()} "{phrase}" {docs.link()}.') == [[]]


def test_control_a_live_anchor_stays_quiet() -> None:
    docs = Docs()
    assert docs.problems(f"{generated.text()} {docs.link(docs.anchor)} {generated.text()}.") == [[]]


def test_must_fire_on_a_dead_anchor() -> None:
    docs, dead = Docs(), generated.lowercase_token()
    assert docs.problems(f"{generated.text()} {docs.link(dead)} {generated.text()}.") == [[citers.ANCHOR + dead]]


def test_control_a_bare_mention_of_another_repos_same_named_doc_is_no_citation() -> None:
    docs = Docs()
    line = f'{generated.text()} {docs.repo}/{docs.name} {generated.text()}, § "{generated.uppercase_token()}".'
    assert docs.problems(line) == []


def test_control_a_link_to_another_repos_same_named_doc_is_no_citation() -> None:
    docs = Docs()
    assert docs.problems(f"{generated.text()}: {docs.other_link(generated.lowercase_token())}.") == []


def test_control_a_quoted_prefix_of_a_heading_stays_quiet() -> None:
    docs = Docs()
    heading_word = picks.first(citers.HEADING_WORDS)
    line = f'{generated.lowercase_token()} "{docs.prefix()}" {heading_word} {docs.link()} {generated.text()}.'
    assert docs.problems(line) == [[]]


def test_control_a_section_mark_inside_link_text_stays_quiet() -> None:
    docs = Docs()
    link = f"[{docs.name} § {docs.prefix()}]({PARENT}/{docs.name}#{docs.anchor})"
    assert docs.problems(f"{generated.text()}: {link} {generated.text()}.") == [[]]


def test_control_a_section_mark_after_another_files_name_is_not_this_docs() -> None:
    docs = Docs()
    other = docs.repo + "/" + generated.uppercase_token() + workspace_names.MARKDOWN_SUFFIX
    mark = plain_words.SPACE.join(words())
    line = f"{generated.text()} ({other} § {mark}) {generated.lowercase_token()} {docs.link()} {generated.text()}."
    assert docs.problems(line) == [[]]


def test_control_a_bare_section_mark_stops_at_a_colon() -> None:
    docs = Docs()
    line = f"{generated.text()} {docs.link()} § {docs.prefix()}: {generated.text()}."
    assert docs.problems(line) == [[]]


def test_must_fire_on_a_bare_section_mark_naming_no_heading() -> None:
    docs, missing = Docs(), plain_words.SPACE.join(words())
    line = f"{generated.text()} {docs.link()} § {missing}: {generated.text()}."
    assert docs.problems(line) == [[citers.SECTION + missing]]


def test_control_an_anchor_on_another_same_named_files_link_is_not_this_docs() -> None:
    docs = Docs()
    line = f"{generated.text()}: {docs.other_link(generated.lowercase_token())}; {docs.link(docs.anchor)}."
    assert docs.problems(line) == [[]]


def test_must_fire_on_a_dead_anchor_on_this_docs_link_beside_another_same_named_files() -> None:
    docs, dead = Docs(), generated.lowercase_token()
    line = f"{generated.text()}: {docs.other_link(generated.lowercase_token())}; {docs.link(dead)}."
    assert docs.problems(line) == [[citers.ANCHOR + dead]]


def test_must_sweep_a_markdown_file_at_the_workspace_root() -> None:
    docs = Docs()
    index = os.path.join(docs.workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    line = f"{generated.text()}: [{docs.name}]({docs.folder}/{docs.name}#{docs.anchor})"
    docs.files.write_text(index, line + "\n")
    assert citers.citations(docs.doc, docs.root, docs.workspace, docs.files) == [
        (index, text_lines.FIRST_LINE, [], line)
    ]


def test_must_list_a_repo_folders_top_level_docs() -> None:
    docs = Docs()
    readme = os.path.join(docs.workspace, docs.repo, picks.first(citers.REPO_TOP_LEVEL))
    docs.files.write_text(readme, generated.text())
    assert citers.workspace_entry_files(docs.workspace, docs.repo, docs.root, docs.files) == [readme]


def test_control_must_list_nothing_for_a_pruned_folder() -> None:
    docs, pruned = Docs(), picks.first(citers.PRUNE)
    docs.files.write_text(os.path.join(docs.workspace, pruned, picks.first(citers.REPO_TOP_LEVEL)), generated.text())
    assert citers.workspace_entry_files(docs.workspace, pruned, docs.root, docs.files) == []


def test_control_must_list_nothing_for_the_docs_tree_itself() -> None:
    docs = Docs()
    docs.files.write_text(os.path.join(docs.root, picks.first(citers.REPO_TOP_LEVEL)), generated.text())
    assert citers.workspace_entry_files(docs.workspace, docs.folder, docs.root, docs.files) == []


def test_control_must_list_nothing_for_a_file_that_is_no_folder() -> None:
    docs, loose = Docs(), generated.file_name(generated.lowercase_token())
    docs.files.write_text(os.path.join(docs.workspace, loose), generated.text())
    assert citers.workspace_entry_files(docs.workspace, loose, docs.root, docs.files) == []


def test_must_not_count_a_web_link_to_a_same_named_page_as_a_citation() -> None:
    docs = Docs()
    link = f"{picks.second(citers.WEB_SCHEMES)}{generated.host()}/{docs.name}"
    line = f"{generated.lowercase_token()} [{generated.lowercase_token()}]({link})"
    assert citers.cites_this_doc(line, docs.doc, docs.root, docs.name) is False


def test_control_must_count_a_bare_mention_beside_a_web_link_as_a_citation() -> None:
    docs = Docs()
    web = f"[{generated.lowercase_token()}]({picks.second(citers.WEB_SCHEMES)}{generated.host()})"
    assert citers.cites_this_doc(f"{generated.lowercase_token()} {docs.name} {web}", docs.doc, docs.root, docs.name)


def test_must_skip_the_anchor_of_a_web_link() -> None:
    docs = Docs()
    url = picks.second(citers.WEB_SCHEMES) + generated.host()
    line = f"[{generated.lowercase_token()}]({url}#{generated.lowercase_token()})"
    cited = citers.CitedDoc(docs.doc, docs.files)
    assert citers.anchors_on_this_doc(line, docs.doc, docs.root, docs.name, cited.anchor_rx) == []


def test_control_must_keep_a_bare_anchor_beside_a_link_to_a_differently_named_file() -> None:
    docs, fragment = Docs(), generated.lowercase_token()
    other = generated.uppercase_token() + workspace_names.MARKDOWN_SUFFIX
    line = f"[{generated.lowercase_token()}]({other}#{generated.lowercase_token()}) {docs.name}#{fragment}"
    cited = citers.CitedDoc(docs.doc, docs.files)
    assert citers.anchors_on_this_doc(line, docs.doc, docs.root, docs.name, cited.anchor_rx) == [fragment]


def test_must_exit_1_printing_an_unresolved_citing_line() -> None:
    docs, dead = Docs(), generated.lowercase_token()
    line = f"{generated.text()} {docs.link(dead)}"
    citing = [line]
    docs.problems(line)
    flag = citers.UNRESOLVED.format(problems=citers.ANCHOR + dead)
    assert docs.run() == (
        citers.UNRESOLVED_EXIT,
        [
            citers.ROW.format(path=docs.citing, number=text_lines.FIRST_LINE, flag=flag),
            citers.ROW_TEXT.format(text=line),
            citers.SUMMARY.format(rows=len(citing), unresolved=len(citing)),
        ],
    )


def test_must_write_the_receipt_on_a_clean_pass_naming_a_record_folder() -> None:
    docs = Docs()
    record, citing = (
        os.path.join(docs.workspace, generated.lowercase_token()),
        [f"{generated.text()} {docs.link(docs.anchor)}"],
    )
    docs.problems(picks.first(citing))
    code, lines = docs.run(record)
    receipt = docs.files.read_bytes(os.path.join(record, citers.RECEIPT_NAME))
    assert (code, picks.last(lines), receipt) == (
        exit_codes.SUCCEEDED,
        citers.RECORDED.format(record=record),
        citers.RECEIPT.format(rows=len(citing)).encode(),
    )


def test_control_a_clean_pass_naming_no_record_folder_writes_no_receipt() -> None:
    docs = Docs()
    citing, unresolved = [f"{generated.text()} {docs.link(docs.anchor)}"], list[str]()
    docs.problems(picks.first(citing))
    before = set(docs.files.texts)
    code, lines = docs.run()
    summary = citers.SUMMARY.format(rows=len(citing), unresolved=len(unresolved))
    assert (code, picks.last(lines), set(docs.files.texts)) == (exit_codes.SUCCEEDED, summary, before)


def test_must_cut_a_printed_citing_line_to_its_width() -> None:
    docs = Docs()
    line = f"{docs.link(docs.anchor)} {generated.lowercase_token() * citers.TEXT_WIDTH}"
    docs.problems(line)
    _, lines = docs.run()
    assert picks.second(lines) == citers.ROW_TEXT.format(text=line[: citers.TEXT_WIDTH])


def test_must_read_no_heading_from_a_heading_line_with_no_title() -> None:
    files, title = FakeFiles(), generated.lowercase_token()
    doc = os.path.join(drive(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    files.write_text(doc, f"# \n## {title}\n")
    assert citers.headings(doc, files) == {title: title}


def test_must_slug_a_heading_as_its_anchor() -> None:
    docs = Docs()
    assert citers.slug(docs.title) == docs.anchor
