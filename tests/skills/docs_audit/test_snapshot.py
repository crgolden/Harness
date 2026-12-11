import os
from datetime import UTC, datetime

from harness.shared import allowed_paths, exit_codes, workspace_names
from harness.skills.docs_audit import snapshot
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

MOMENT = datetime.fromtimestamp(generated.number(), UTC)


class Tree:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.top = os.path.join(drive(), generated.lowercase_token())
        self.root = os.path.join(self.top, generated.lowercase_token())
        self.run = os.path.join(self.top, generated.lowercase_token())
        self.files.make_dirs(self.root)

    def doc(self, *folders: str) -> tuple[str, str]:
        path = os.path.join(self.root, *folders, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        text = generated.text()
        self.files.write_text(path, text)
        return path, text

    def outside(self) -> str:
        path = os.path.join(self.top, generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.files.write_text(path, generated.text())
        return path

    def archive(self, *also: str) -> str:
        code, lines = snapshot.run(snapshot.Snapshot(self.root, self.run, also), self.files, [self.top], MOMENT)
        assert code == exit_codes.SUCCEEDED, lines
        return self.archive_path()

    def archive_path(self) -> str:
        return os.path.join(self.run, snapshot.ARCHIVE_NAME.format(stamp=MOMENT.strftime(snapshot.STAMP_FORMAT)))

    def verify(self, root: str, rel: str, allowed: str | None = None) -> tuple[int, list[str]]:
        request = snapshot.Verify(self.archive_path(), root, rel)
        return snapshot.run(request, self.files, [allowed or self.top], MOMENT)


def test_must_archive_a_nested_file_under_its_forward_slash_entry_with_its_bytes() -> None:
    tree, folder = Tree(), generated.lowercase_token()
    path, text = tree.doc(folder)
    archive = tree.archive()
    entry = folder + snapshot.SLASH + os.path.basename(path)
    assert tree.files.zip_read(archive, entry) == text.encode()


def test_must_archive_an_also_file_under_its_also_label() -> None:
    tree = Tree()
    tree.doc()
    also = tree.outside()
    label = snapshot.ALSO_LABEL.format(parent=os.path.basename(os.path.dirname(also)), name=os.path.basename(also))
    assert label in tree.files.zip_names(tree.archive(also))


def test_control_a_pruned_folder_is_not_archived() -> None:
    tree = Tree()
    kept, _ = tree.doc()
    tree.doc(picks.second(snapshot.PRUNE))
    assert tree.files.zip_names(tree.archive()) == [os.path.basename(kept)]


def test_must_print_the_archive_named_for_the_moment_and_its_entry_count() -> None:
    tree = Tree()
    docs = (tree.doc(), tree.doc())
    result = snapshot.run(snapshot.Snapshot(tree.root, tree.run, ()), tree.files, [tree.top], MOMENT)
    assert result == (exit_codes.SUCCEEDED, [snapshot.ARCHIVED.format(archive=tree.archive_path(), entries=len(docs))])


def test_must_refuse_a_docs_root_that_is_no_folder() -> None:
    tree = Tree()
    missing = os.path.join(tree.top, generated.lowercase_token())
    result = snapshot.run(snapshot.Snapshot(missing, tree.run, ()), tree.files, [tree.top], MOMENT)
    assert result == (snapshot.REFUSED_EXIT, [snapshot.NOT_A_DIRECTORY.format(path=missing)])


def test_must_refuse_an_also_file_that_is_no_file() -> None:
    tree = Tree()
    tree.doc()
    missing = os.path.join(tree.top, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    result = snapshot.run(snapshot.Snapshot(tree.root, tree.run, (missing,)), tree.files, [tree.top], MOMENT)
    assert result == (snapshot.REFUSED_EXIT, [snapshot.NOT_A_FILE.format(path=missing)])


def test_must_refuse_an_empty_tree_and_write_no_archive() -> None:
    tree = Tree()
    result = snapshot.run(snapshot.Snapshot(tree.root, tree.run, ()), tree.files, [tree.top], MOMENT)
    assert (result, tree.files.zips) == ((snapshot.REFUSED_EXIT, [snapshot.NOTHING_UNDER.format(path=tree.root)]), {})


class BadEntryFiles(FakeFiles):
    def __init__(self, bad: str) -> None:
        super().__init__()
        self.bad = bad

    def zip_first_bad_entry(self, path: str) -> str | None:
        return self.bad


class ShortListingFiles(FakeFiles):
    def zip_names(self, path: str) -> list[str]:
        return []


def test_must_refuse_an_archive_that_fails_its_test() -> None:
    tree, bad = Tree(), generated.lowercase_token()
    tree.files = BadEntryFiles(bad)
    tree.files.make_dirs(tree.root)
    tree.doc()
    result = snapshot.run(snapshot.Snapshot(tree.root, tree.run, ()), tree.files, [tree.top], MOMENT)
    assert result == (snapshot.REFUSED_EXIT, [snapshot.FAILED_TESTZIP.format(entry=bad)])


def test_must_refuse_an_archive_listing_fewer_entries_than_were_written() -> None:
    tree = Tree()
    tree.files = ShortListingFiles()
    tree.files.make_dirs(tree.root)
    written, listed = [tree.doc()], list[str]()
    result = snapshot.run(snapshot.Snapshot(tree.root, tree.run, ()), tree.files, [tree.top], MOMENT)
    mismatch = snapshot.COUNT_MISMATCH.format(listed=len(listed), written=len(written))
    assert result == (snapshot.REFUSED_EXIT, [mismatch])


def test_must_accept_verifying_a_byte_identical_docs_file() -> None:
    tree = Tree()
    path, _ = tree.doc()
    archive, rel = tree.archive(), os.path.basename(path)
    assert tree.verify(tree.root, rel) == (exit_codes.SUCCEEDED, [snapshot.IDENTICAL.format(rel=rel, archive=archive)])


def test_must_accept_verifying_an_also_file_against_the_file_itself() -> None:
    tree = Tree()
    tree.doc()
    also = tree.outside()
    archive, label = tree.archive(also), snapshot.also_label(also)
    assert tree.verify(also, label) == (exit_codes.SUCCEEDED, [snapshot.IDENTICAL.format(rel=label, archive=archive)])


def test_must_read_a_backslash_relative_path_as_its_forward_slash_entry() -> None:
    tree, folder = Tree(), generated.lowercase_token()
    path, _ = tree.doc(folder)
    archive, entry = tree.archive(), folder + snapshot.SLASH + os.path.basename(path)
    result = tree.verify(tree.root, folder + snapshot.BACKSLASH + os.path.basename(path))
    assert result == (exit_codes.SUCCEEDED, [snapshot.IDENTICAL.format(rel=entry, archive=archive)])


def test_must_refuse_verifying_a_path_the_archive_lacks() -> None:
    tree = Tree()
    tree.doc()
    archive, rel = tree.archive(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    assert tree.verify(tree.root, rel) == (snapshot.REFUSED_EXIT, [snapshot.NOT_IN.format(rel=rel, archive=archive)])


def test_must_refuse_verifying_a_file_edited_since_the_snapshot() -> None:
    tree = Tree()
    path, text = tree.doc()
    archive, rel = tree.archive(), os.path.basename(path)
    tree.files.write_text(path, text + generated.text())
    assert tree.verify(tree.root, rel) == (snapshot.REFUSED_EXIT, [snapshot.DIFFERS.format(rel=rel, archive=archive)])


def test_must_refuse_verifying_a_live_file_outside_every_allowed_folder() -> None:
    tree = Tree()
    path, _ = tree.doc()
    tree.archive()
    elsewhere = os.path.join(drive(), generated.lowercase_token())
    live = os.path.join(tree.root, os.path.basename(path))
    result = tree.verify(tree.root, os.path.basename(path), elsewhere)
    assert result == (snapshot.REFUSED_EXIT, [allowed_paths.OUTSIDE.format(path=live)])


def test_must_route_a_verify_with_its_three_arguments() -> None:
    archive, root, rel = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    assert snapshot.route([snapshot.VERIFY, archive, root, rel]) == snapshot.Verify(archive, root, rel)


def test_must_route_a_snapshot_with_its_also_files() -> None:
    root, run = generated.lowercase_token(), generated.lowercase_token()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    arguments = [root, run, snapshot.ALSO, first, snapshot.ALSO, second]
    assert snapshot.route(arguments) == snapshot.Snapshot(root, run, (first, second))


def test_control_must_route_a_snapshot_ignoring_an_argument_that_is_not_also() -> None:
    root, run = generated.lowercase_token(), generated.lowercase_token()
    arguments = [root, run, generated.lowercase_token(), generated.lowercase_token()]
    assert snapshot.route(arguments) == snapshot.Snapshot(root, run, ())


def test_control_must_route_nothing_for_a_verify_missing_an_argument() -> None:
    assert snapshot.route([snapshot.VERIFY, generated.lowercase_token(), generated.lowercase_token()]) is None


def test_control_must_route_nothing_for_an_unknown_option() -> None:
    option = snapshot.OPTION_PREFIX + generated.lowercase_token()
    assert snapshot.route([option, generated.lowercase_token()]) is None


def test_control_must_route_nothing_for_a_docs_root_with_no_run_folder() -> None:
    assert snapshot.route([generated.lowercase_token()]) is None
