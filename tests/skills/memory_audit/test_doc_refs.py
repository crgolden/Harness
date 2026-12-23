import os
from collections.abc import Iterable

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.docs_audit import prose_lint
from harness.skills.memory_audit import doc_refs as refs
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

COLON = ":"
COMMA = ","
TICK = "`"
HEADING = "# "
SUBHEADING = "## "
SOURCE = generated.extension()
TEXT_FILE = generated.extension()


def link(target: str) -> str:
    return "[" + generated.lowercase_token() + "](" + target + ")"


def ticked(path: str) -> str:
    return TICK + path + TICK


def anchor(words: str) -> str:
    return words.replace(plain_words.SPACE, refs.HYPHEN)


class Tree:
    def __init__(self) -> None:
        self.workspace = os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())
        self.docs = os.path.join(self.workspace, generated.lowercase_token())
        self.repo = generated.repo_name()
        self.files = FakeFiles()
        self.written: list[str] = []
        folder, name = generated.lowercase_token(), generated.file_name(SOURCE)
        self.files.write_text(os.path.join(self.workspace, self.repo, self.repo, folder, name), generated.text())
        self.nested = refs.SLASH.join((self.repo, folder, name))
        self.present = generated.file_name(workspace_names.MARKDOWN_SUFFIX)
        self.heading = generated.text()
        self.write(
            self.present,
            HEADING
            + generated.text()
            + text_lines.LINE_END
            + text_lines.LINE_END
            + SUBHEADING
            + self.heading
            + text_lines.LINE_END,
        )

    def write(self, name: str, text: str, folder: str | None = None) -> str:
        path = os.path.join(self.docs, folder, name) if folder else os.path.join(self.docs, name)
        self.files.write_text(path, text)
        self.written.append(path)
        return path

    def doc_in_each(self, folders: Iterable[str]) -> None:
        for folder in folders:
            self.write(generated.file_name(workspace_names.MARKDOWN_SUFFIX), generated.text(), folder)

    def folder_named_after_each(self, prefixes: Iterable[str]) -> None:
        for prefix in prefixes:
            self.files.make_dirs(os.path.join(self.workspace, prefix + generated.lowercase_token()))

    def check(self, text: str) -> refs.RefCheck:
        doc = self.write(generated.file_name(workspace_names.MARKDOWN_SUFFIX), text + text_lines.LINE_END)
        check = refs.RefCheck(self.workspace, self.files)
        check.check_doc(doc)
        return check

    def anchored(self) -> tuple[str]:
        return (link(self.present + refs.FRAGMENT + anchor(self.heading)),)

    def links(self) -> tuple[str, ...]:
        return link(self.present), *self.anchored()

    def ticks(self) -> tuple[str]:
        return (ticked(self.nested),)

    def clean_lines(self) -> tuple[str, ...]:
        return (*self.links(), *self.ticks())

    def clean(self) -> str:
        return "".join(line + text_lines.LINE_END for line in self.clean_lines())

    def run(self, *extra: str) -> tuple[int, list[str]]:
        return refs.run(self.docs, list(extra), self.files)


def targets(found: list[refs.Ref]) -> list[str]:
    return [target for _, _, target in found]


def dead_link_lines(check: refs.RefCheck) -> list[int]:
    return [line for _, line, _ in check.bad_target]


def test_must_report_a_dead_link_target() -> None:
    tree, absent = Tree(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    assert targets(tree.check(link(absent)).bad_target) == [absent]


def test_control_a_live_link_is_counted_and_not_reported() -> None:
    tree = Tree()
    check = tree.check(link(tree.present))
    assert (check.bad_target, targets(check.resolved_targets)) == ([], [tree.present])


def test_must_report_a_dead_anchor() -> None:
    tree, missing = Tree(), generated.lowercase_token()
    check = tree.check(link(tree.present + refs.FRAGMENT + missing))
    assert targets(check.bad_anchor) == [tree.present + refs.FRAGMENT + missing]


def test_control_an_anchor_whose_heading_carries_punctuation_resolves() -> None:
    tree, first, second = Tree(), generated.lowercase_token(), generated.lowercase_token()
    tree.write(tree.present, SUBHEADING + first + COMMA + plain_words.SPACE + second + text_lines.LINE_END)
    linked = tree.present + refs.FRAGMENT + first + refs.HYPHEN + second
    check = tree.check(link(linked))
    assert (check.bad_anchor, targets(check.resolved_anchors)) == ([], [linked])


def test_control_a_same_file_anchor_resolves_against_its_own_doc() -> None:
    tree, heading = Tree(), generated.text()
    check = tree.check(SUBHEADING + heading + text_lines.LINE_END + link(refs.FRAGMENT + anchor(heading)))
    assert (check.bad_target, check.bad_anchor, targets(check.resolved_anchors)) == (
        [],
        [],
        [refs.FRAGMENT + anchor(heading)],
    )


def test_must_report_the_line_of_a_dead_link() -> None:
    tree, absent = Tree(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    lines = (generated.text(), link(absent))
    assert dead_link_lines(tree.check(text_lines.LINE_END.join(lines))) == [len(lines)]


def test_control_a_project_nested_path_resolves() -> None:
    tree = Tree()
    check = tree.check(ticked(tree.nested))
    assert (check.unresolved, targets(check.resolved_paths)) == ([], [tree.nested])


def test_must_report_a_rooted_path_that_does_not_resolve() -> None:
    tree = Tree()
    ghost = refs.SLASH.join((tree.repo, generated.lowercase_token(), generated.file_name(SOURCE)))
    assert targets(tree.check(generated.lowercase_token() + plain_words.SPACE + ticked(ghost)).unresolved) == [ghost]


def test_control_a_path_the_sentence_says_was_removed_stays_silent() -> None:
    tree = Tree()
    gone = refs.SLASH.join((tree.repo, generated.lowercase_token(), generated.file_name(SOURCE)))
    check = tree.check(picks.first(refs.NEGATION_WORDS) + plain_words.SPACE + ticked(gone))
    assert (check.unresolved, targets(check.resolved_paths)) == ([], [gone])


def test_control_a_bare_filename_is_no_path_claim() -> None:
    check = Tree().check(ticked(generated.file_name(SOURCE)))
    assert (check.unresolved, check.resolved_paths) == ([], [])


def test_control_a_path_rooted_at_no_workspace_folder_is_no_path_claim() -> None:
    path = refs.SLASH.join((generated.lowercase_token(), generated.file_name(SOURCE)))
    check = Tree().check(ticked(path))
    assert (check.unresolved, check.resolved_paths) == ([], [])


def test_must_skip_a_web_link() -> None:
    address = (
        picks.second(refs.WEB_PREFIXES)
        + generated.host()
        + refs.SLASH
        + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )
    check = Tree().check(link(address))
    assert (check.bad_target, check.resolved_targets) == ([], [])


def test_must_skip_a_mailto_link() -> None:
    check = Tree().check(link(picks.last(refs.WEB_PREFIXES) + generated.lowercase_token() + "@" + generated.host()))
    assert (check.bad_target, check.resolved_targets) == ([], [])


def test_must_not_check_the_anchor_of_a_link_to_a_file_that_is_not_markdown() -> None:
    tree, name = Tree(), generated.file_name(TEXT_FILE)
    tree.write(name, generated.text())
    check = tree.check(link(name + refs.FRAGMENT + generated.lowercase_token()))
    assert (check.bad_anchor, targets(check.resolved_targets), check.resolved_anchors) == ([], [name], [])


def test_must_skip_a_backticked_path_that_reads_as_a_web_address() -> None:
    tree = Tree()
    rooted = picks.first(refs.UNPATH_PREFIXES) + generated.lowercase_token()
    tree.files.make_dirs(os.path.join(tree.workspace, rooted))
    check = tree.check(ticked(refs.SLASH.join((rooted, generated.file_name(SOURCE)))))
    assert (check.unresolved, check.resolved_paths) == ([], [])


def repo_guide(tree: Tree, folder: str, guides: str | None) -> tuple[str, list[str]]:
    other, name = generated.lowercase_token(), generated.file_name(SOURCE)
    claimed = refs.SLASH.join((other, name))
    tree.files.make_dirs(os.path.join(tree.workspace, other))
    tree.files.write_text(os.path.join(tree.workspace, tree.repo, other, name), generated.text())
    guide = tree.write(tree.repo + workspace_names.MARKDOWN_SUFFIX, ticked(claimed) + text_lines.LINE_END, folder)
    check = refs.RefCheck(tree.workspace, tree.files, guides)
    check.check_doc(guide)
    return claimed, targets(check.unresolved)


def guides_of(tree: Tree, folder: str) -> str:
    return refs.SLASH.join((os.path.basename(tree.docs), folder))


def test_must_resolve_a_repo_guides_path_relative_to_its_repo() -> None:
    tree, folder = Tree(), generated.uppercase_token()
    _, unresolved = repo_guide(tree, folder, guides_of(tree, folder))
    assert unresolved == []


def test_control_must_leave_the_same_path_unresolved_outside_the_configured_guide_folder() -> None:
    tree = Tree()
    claimed, unresolved = repo_guide(tree, generated.uppercase_token(), guides_of(tree, generated.uppercase_token()))
    assert unresolved == [claimed]


def test_control_must_leave_the_same_path_unresolved_with_no_guide_folder_configured() -> None:
    claimed, unresolved = repo_guide(Tree(), generated.uppercase_token(), None)
    assert unresolved == [claimed]


def test_must_resolve_a_path_inside_the_documented_repo_and_its_nesting() -> None:
    workspace, repo = generated.lowercase_token(), generated.repo_name()
    rest = refs.SLASH.join((generated.lowercase_token(), generated.file_name(SOURCE)))
    expected = [
        os.path.join(workspace, rest),
        os.path.join(workspace, repo, rest),
        os.path.join(workspace, repo, repo, rest),
    ]
    assert refs.resolve(rest, workspace, repo, set()) == expected


def test_must_resolve_a_rooted_extra_path_in_every_repo() -> None:
    workspace, repo = generated.lowercase_token(), generated.repo_name()
    path = refs.SLASH.join((picks.first(sorted(refs.ROOTED_EXTRA)), generated.file_name(SOURCE)))
    expected = [os.path.join(workspace, path), os.path.join(workspace, repo, path)]
    assert refs.resolve(path, workspace, None, {repo}) == expected


def test_control_must_resolve_an_unrooted_path_at_the_workspace_only() -> None:
    workspace = generated.lowercase_token()
    path = refs.SLASH.join((generated.lowercase_token(), generated.file_name(SOURCE)))
    assert refs.resolve(path, workspace, None, set()) == [os.path.join(workspace, path)]


def test_must_read_no_anchors_from_a_file_that_cannot_be_read() -> None:
    tree = Tree()
    check = refs.RefCheck(tree.workspace, tree.files)
    assert (
        check.anchors_of(os.path.join(tree.docs, generated.file_name(workspace_names.MARKDOWN_SUFFIX))) == frozenset()
    )


def test_must_read_a_files_anchors_once() -> None:
    tree, name, heading = Tree(), generated.file_name(workspace_names.MARKDOWN_SUFFIX), generated.text()
    path = tree.write(name, SUBHEADING + heading + text_lines.LINE_END)
    check = refs.RefCheck(tree.workspace, tree.files)
    check.anchors_of(path)
    tree.write(name, SUBHEADING + generated.text() + text_lines.LINE_END)
    assert check.anchors_of(path) == frozenset({anchor(heading)})


def test_must_list_each_extra_file_that_exists() -> None:
    tree = Tree()
    extra = os.path.join(tree.workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    tree.files.write_text(extra, generated.text())
    missing = os.path.join(tree.workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    assert refs.doc_files(tree.docs, [extra, missing], tree.files) == [os.path.join(tree.docs, tree.present), extra]


def test_must_not_list_a_doc_in_any_pruned_folder() -> None:
    tree = Tree()
    tree.doc_in_each(refs.PRUNE)
    assert refs.doc_files(tree.docs, [], tree.files) == [os.path.join(tree.docs, tree.present)]


def test_control_must_not_list_a_file_that_is_not_markdown() -> None:
    tree = Tree()
    tree.write(generated.file_name(TEXT_FILE), generated.text())
    assert refs.doc_files(tree.docs, [], tree.files) == [os.path.join(tree.docs, tree.present)]


def test_must_take_only_visible_folders_as_repo_roots() -> None:
    tree = Tree()
    tree.folder_named_after_each(refs.HIDDEN_PREFIXES)
    tree.files.write_text(
        os.path.join(tree.workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX)), generated.text()
    )
    assert refs.repo_roots(tree.workspace, tree.files) == {tree.repo, os.path.basename(tree.docs)}


def test_must_read_absence_in_a_text_with_no_sentence_break_before_the_path() -> None:
    text = picks.first(refs.NEGATION_WORDS) + plain_words.SPACE + ticked(generated.file_name(SOURCE))
    assert refs.describes_absence(text, text.index(TICK)) is True


def test_control_must_not_read_absence_into_a_sentence_without_a_negation() -> None:
    text = (
        picks.first(refs.NEGATION_WORDS) + refs.SENTENCE_END + plain_words.SPACE + ticked(generated.file_name(SOURCE))
    )
    assert refs.describes_absence(text, text.index(TICK)) is False


def test_control_must_not_read_a_negation_beyond_the_absence_window() -> None:
    text = (
        picks.first(refs.NEGATION_WORDS) + plain_words.SPACE * refs.ABSENCE_WINDOW + ticked(generated.file_name(SOURCE))
    )
    assert refs.describes_absence(text, text.index(TICK)) is False


def test_must_read_a_negation_inside_the_absence_window() -> None:
    lead, negation = plain_words.SPACE, picks.first(refs.NEGATION_WORDS)
    gap = plain_words.SPACE * (refs.ABSENCE_WINDOW - len(negation) - len(lead))
    text = lead + negation + gap + ticked(generated.file_name(SOURCE))
    assert refs.describes_absence(text, text.index(TICK)) is True


def test_must_strip_punctuation_from_a_slug() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert refs.slug(first.upper() + COMMA + plain_words.SPACE + second) == first + refs.HYPHEN + second


def test_must_leave_two_hyphens_where_a_dash_was_stripped() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert (
        refs.slug(first + plain_words.SPACE + prose_lint.EM_DASH + plain_words.SPACE + second)
        == first + refs.HYPHEN + refs.HYPHEN + second
    )


def test_must_strip_markup_from_a_slug() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert refs.slug(ticked(first) + plain_words.SPACE + "[" + second + "]") == first + refs.HYPHEN + second


def test_control_exit_0_over_a_tree_with_no_definitive_break() -> None:
    tree = Tree()
    tree.write(generated.file_name(workspace_names.MARKDOWN_SUFFIX), tree.clean())
    broken: list[refs.Ref] = []
    expected = [
        text_lines.LINE_END.join(
            (
                refs.DOCS_SCANNED.format(count=len(tree.written)),
                refs.RESOLVED.format(targets=len(tree.links()), anchors=len(tree.anchored()), paths=len(tree.ticks())),
            )
        ),
        refs.TARGETS_HEADING.format(count=len(broken)),
        refs.ANCHORS_HEADING.format(count=len(broken)),
        refs.PATHS_HEADING.format(count=len(broken)),
        text_lines.LINE_END.join(refs.CANNOT_SEE),
    ]
    assert tree.run() == (exit_codes.SUCCEEDED, expected)


def test_must_exit_1_naming_a_broken_link_target() -> None:
    tree, absent = Tree(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    probe_lines = (*tree.clean_lines(), link(absent))
    probe = tree.write(
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
        "".join(line + text_lines.LINE_END for line in probe_lines),
    )
    code, lines = tree.run()
    row = refs.ROW.format(doc=os.path.relpath(probe, tree.workspace), line=len(probe_lines), target=absent)
    assert (code, row in text_lines.LINE_END.join(lines).splitlines()) == (exit_codes.FAILED, True)


def test_must_name_a_broken_anchor_on_the_document_itself_by_its_link() -> None:
    tree, missing = Tree(), generated.lowercase_token()
    check = tree.check(link(refs.FRAGMENT + missing))
    assert targets(check.bad_anchor) == [refs.FRAGMENT + missing]


def test_control_a_bare_fragment_link_checks_no_anchor() -> None:
    check = Tree().check(link(refs.FRAGMENT))
    assert (check.bad_anchor, check.resolved_anchors) == ([], [])


def test_control_an_unresolved_path_alone_never_fails_the_run() -> None:
    tree = Tree()
    ghost = refs.SLASH.join((tree.repo, generated.lowercase_token(), generated.file_name(SOURCE)))
    tree.write(generated.file_name(workspace_names.MARKDOWN_SUFFIX), tree.clean() + ticked(ghost) + text_lines.LINE_END)
    assert picks.first(tree.run()) == exit_codes.SUCCEEDED


def test_must_fail_the_control_when_a_class_resolves_nothing() -> None:
    tree = Tree()
    tree.write(
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
        link(tree.present) + text_lines.LINE_END + ticked(tree.nested) + text_lines.LINE_END,
    )
    code, lines = tree.run()
    assert (code, picks.last(picks.last(lines).splitlines())) == (exit_codes.FAILED, refs.CONTROL_FAILED)


def test_must_check_an_extra_index_outside_the_docs_folder() -> None:
    tree, absent = Tree(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    tree.write(generated.file_name(workspace_names.MARKDOWN_SUFFIX), tree.clean())
    extra = os.path.join(tree.workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    tree.files.write_text(extra, link(absent) + text_lines.LINE_END)
    row = refs.ROW.format(doc=os.path.basename(extra), line=text_lines.FIRST_LINE, target=absent)
    _, lines = tree.run(extra)
    assert row in text_lines.LINE_END.join(lines).splitlines()
