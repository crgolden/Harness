import argparse
import os
import time

import pytest

from harness.shared import exit_codes, run_manifest, session_home, text_lines, verdict_ledger, workspace_names
from harness.skills.docs_audit import claim_ledger, docs_manifest
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive, word

COLON = ":"
TAB = "\t"
SPACE = " "
SLASH = "/"
EARLIER = float(generated.number())
LATER = EARLIER + generated.number()
SMALL = generated.count()
LARGE = SMALL + generated.count()


def snapshot_name() -> str:
    return docs_manifest.SNAPSHOT_PREFIX + word() + docs_manifest.SNAPSHOT_SUFFIX


def doc_name() -> str:
    return word() + workspace_names.MARKDOWN_SUFFIX


class Tree:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.root = os.path.join(drive(), word())
        self.docs_root = os.path.join(self.root, word())
        self.run = os.path.join(self.root, word())
        self.outside = os.path.join(self.root, word(), doc_name())
        self.stamp = generated.text()
        moment = time.gmtime(generated.number())
        self.docs = docs_manifest.Docs(self.files, [self.root], lambda: self.stamp, lambda: moment)
        self.files.make_dirs(self.run)

    def doc(self, rel: str, size: int = SMALL) -> str:
        path = os.path.join(self.docs_root, *rel.split(SLASH))
        self.files.write_text(path, generated.lowercase_token(size))
        return path

    def write_docs(self, *sized: tuple[str, int]) -> None:
        for rel, size in sized:
            self.doc(rel, size)

    def init(self, also: list[str] | None = None, exclude: frozenset[str] = frozenset()) -> list[str]:
        return docs_manifest.init(self.docs_root, self.run, exclude, also or [], self.docs)

    def rows(self) -> list[str]:
        data = docs_manifest.manifest(self.docs).load(self.run, self.files)
        return [row[docs_manifest.PATH_KEY] for row in data[docs_manifest.ROWS_KEY]]

    def snapshot(self, names: list[str], name: str | None = None) -> None:
        archive = name or docs_manifest.SNAPSHOT_PREFIX + word() + docs_manifest.SNAPSHOT_SUFFIX
        self.files.zips[os.path.normpath(os.path.join(self.run, archive))] = [
            (entry, word().encode()) for entry in names
        ]

    def move(self, rel: str, target: str) -> list[str]:
        return docs_manifest.transition(self.run, rel, target, self.docs)

    def ledger(self, rel: str, verdict: str, evidence: str) -> verdict_ledger.Ledger:
        folder = docs_manifest.ledger_dir(self.run, rel)
        held = claim_ledger.ledger(self.files, self.docs.now)
        claim_id = word()
        self.files.write_text(
            held.rows_path(folder), word() + text_lines.LINE_END + claim_id + TAB + word() + text_lines.LINE_END
        )
        held.add(folder, claim_id, verdict, evidence)
        return held

    def receipts(self, rel: str, moment: float = LATER) -> None:
        for receipt, _ in docs_manifest.RECEIPTS:
            path = os.path.join(docs_manifest.ledger_dir(self.run, rel), receipt)
            self.files.write_text(path, word())
            self.files.stamps[os.path.normpath(path)] = moment

    def ready(self, rel: str) -> None:
        self.snapshot([rel])
        self.move(rel, docs_manifest.START)
        self.ledger(rel, claim_ledger.VERIFIED, f"{word()}.{word()}{COLON}{generated.number()}")
        self.files.stamps[os.path.normpath(os.path.join(self.docs_root, rel))] = EARLIER
        self.receipts(rel)


def test_must_order_also_rows_then_top_level_smallest_first_then_repos_then_the_rest() -> None:
    tree = Tree()
    big, small = doc_name(), doc_name()
    repo = docs_manifest.REPOS_GROUP.upper() + SLASH + doc_name()
    other = word() + SLASH + doc_name()
    tree.write_docs((other, SMALL), (repo, SMALL), (big, LARGE), (small, SMALL))
    tree.files.write_text(tree.outside, word())
    tree.init([tree.outside])
    assert tree.rows() == [docs_manifest.also_label(tree.outside), small, big, repo, other]


def test_must_keep_an_also_rows_absolute_path() -> None:
    tree = Tree()
    tree.doc(doc_name())
    tree.files.write_text(tree.outside, word())
    tree.init([tree.outside])
    data = docs_manifest.manifest(tree.docs).load(tree.run, tree.files)
    assert picks.first(data[docs_manifest.ROWS_KEY])[docs_manifest.ABS_KEY] == tree.outside


def test_must_drop_an_excluded_doc_by_its_lowercased_name() -> None:
    tree = Tree()
    kept, dropped = doc_name(), doc_name()
    tree.doc(kept)
    tree.doc(dropped.upper())
    tree.init(exclude=frozenset({dropped.upper().lower()}))
    assert tree.rows() == [kept]


def test_must_stamp_the_manifest_with_its_clock() -> None:
    tree = Tree()
    tree.doc(doc_name())
    tree.init()
    assert docs_manifest.manifest(tree.docs).load(tree.run, tree.files)[docs_manifest.CREATED_KEY] == tree.stamp


def test_must_refuse_an_empty_manifest() -> None:
    tree = Tree()
    tree.files.make_dirs(tree.docs_root)
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.init()
    assert str(refusal.value) == docs_manifest.EMPTY_MANIFEST.format(docs_root=tree.docs_root)


def test_must_refuse_an_also_path_that_is_no_file() -> None:
    tree = Tree()
    with pytest.raises(run_manifest.Refused) as refusal:
        docs_manifest.also_rows([tree.outside], tree.files)
    assert str(refusal.value) == docs_manifest.NOT_A_FILE.format(path=tree.outside)


def test_must_refuse_a_docs_root_outside_every_allowed_folder() -> None:
    tree = Tree()
    elsewhere = os.path.join(drive(), word(), word())
    tree.files.write_text(os.path.join(elsewhere, doc_name()), word())
    with pytest.raises(run_manifest.Refused):
        list(docs_manifest.walk_markdown(elsewhere, tree.docs))


def pruned(folder: str) -> tuple[list[tuple[str, str]], str]:
    tree = Tree()
    kept = doc_name()
    tree.doc(kept)
    tree.doc(folder + SLASH + doc_name())
    return list(docs_manifest.walk_markdown(tree.docs_root, tree.docs)), kept


def test_must_prune_a_git_folder() -> None:
    found, kept = pruned(session_home.DOT_GIT)
    assert found == [(kept, kept)]


def test_must_prune_a_node_modules_folder() -> None:
    found, kept = pruned(workspace_names.NODE_MODULES)
    assert found == [(kept, kept)]


def test_must_prune_a_syncthing_versions_folder() -> None:
    found, kept = pruned(workspace_names.SYNC_VERSIONS)
    assert found == [(kept, kept)]


def test_control_must_walk_a_folder_that_is_not_pruned() -> None:
    tree = Tree()
    nested = word() + SLASH + doc_name()
    tree.doc(nested)
    assert [rel for rel, _ in docs_manifest.walk_markdown(tree.docs_root, tree.docs)] == [nested]


def test_must_report_a_conflict_copy_and_never_index_it() -> None:
    tree = Tree()
    kept = doc_name()
    copy = word() + docs_manifest.SYNC_CONFLICT_MARKER + word() + workspace_names.MARKDOWN_SUFFIX
    tree.doc(kept)
    tree.doc(copy)
    lines = tree.init()
    assert (tree.rows(), docs_manifest.CONFLICT_LINE.format(rel=copy) in lines) == ([kept], True)


def test_must_rank_an_also_label_first() -> None:
    assert docs_manifest.group_of(docs_manifest.ALSO_PREFIX + doc_name()) == docs_manifest.ALSO_GROUP


def test_must_rank_a_top_level_doc_before_any_folder() -> None:
    assert docs_manifest.group_of(doc_name()) == docs_manifest.TOP_GROUP


def test_must_rank_a_repos_doc_in_any_case() -> None:
    rel = docs_manifest.REPOS_GROUP.capitalize() + SLASH + doc_name()
    assert docs_manifest.group_of(rel) == docs_manifest.REPOS_GROUP_RANK


def test_must_rank_any_other_folder_last() -> None:
    assert docs_manifest.group_of(word() + SLASH + doc_name()) == docs_manifest.OTHER_GROUP


def test_must_name_the_first_pending_row_next() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    assert picks.last(tree.init()) == docs_manifest.NEXT_ROW.format(rel=rel)


def test_must_refuse_start_with_no_snapshot_in_the_run() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.move(rel, docs_manifest.START)
    assert str(refusal.value) == docs_manifest.NO_SNAPSHOT.format(run=tree.run)


def test_must_refuse_start_of_a_doc_only_an_older_snapshot_holds() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    older, newer = sorted((snapshot_name(), snapshot_name()))
    tree.snapshot([rel], older)
    tree.snapshot([doc_name()], newer)
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.move(rel, docs_manifest.START)
    assert str(refusal.value) == docs_manifest.NOT_IN_SNAPSHOT.format(rel=rel)


def test_must_keep_a_byte_copy_of_a_started_doc_and_report_it() -> None:
    tree = Tree()
    rel = doc_name()
    live = tree.files.read_bytes(tree.doc(rel))
    tree.init()
    tree.snapshot([rel])
    lines = tree.move(rel, docs_manifest.START)
    before = tree.files.read_bytes(os.path.join(docs_manifest.ledger_dir(tree.run, rel), docs_manifest.BEFORE_SNAPSHOT))
    assert (before, lines) == (
        live,
        [
            docs_manifest.BEFORE_WRITTEN.format(rel=rel, size=len(live)),
            run_manifest.MOVED.format(name=rel, target=docs_manifest.START),
        ],
    )


def test_must_copy_an_also_doc_from_its_absolute_path() -> None:
    tree = Tree()
    tree.doc(doc_name())
    tree.files.write_text(tree.outside, word())
    tree.init([tree.outside])
    label = docs_manifest.also_label(tree.outside)
    tree.snapshot([label])
    tree.move(label, docs_manifest.START)
    before = os.path.join(docs_manifest.ledger_dir(tree.run, label), docs_manifest.BEFORE_SNAPSHOT)
    assert tree.files.read_bytes(before) == tree.files.read_bytes(tree.outside)


def test_must_keep_the_first_copy_and_note_a_doc_changed_since() -> None:
    tree = Tree()
    rel = doc_name()
    path = tree.doc(rel)
    tree.init()
    tree.snapshot([rel])
    tree.move(rel, docs_manifest.START)
    first = tree.files.read_bytes(path)
    tree.files.write_text(path, word())
    lines = docs_manifest.keep_before_copy(tree.run, rel, path, tree.files)
    before = tree.files.read_bytes(os.path.join(docs_manifest.ledger_dir(tree.run, rel), docs_manifest.BEFORE_SNAPSHOT))
    assert (before, lines) == (first, [docs_manifest.BEFORE_DIFFERS.format(rel=rel)])


def test_control_must_note_nothing_for_an_unchanged_doc() -> None:
    tree = Tree()
    rel = doc_name()
    path = tree.doc(rel)
    tree.init()
    tree.snapshot([rel])
    tree.move(rel, docs_manifest.START)
    assert docs_manifest.keep_before_copy(tree.run, rel, path, tree.files) == []


def test_must_report_a_doc_added_after_init_as_unindexed() -> None:
    tree = Tree()
    tree.doc(doc_name())
    tree.init()
    late = doc_name()
    tree.doc(late)
    lines = docs_manifest.status(tree.run, tree.docs)
    unindexed = docs_manifest.UNINDEXED_LINE.format(size=SMALL, rel=late)
    *_, listed, told = lines
    assert (listed, told) == (unindexed, docs_manifest.NEXT_UNINDEXED.format(count=len([late])))


def test_must_name_nothing_next_once_every_row_is_done() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    tree.ready(rel)
    tree.move(rel, docs_manifest.DONE)
    assert picks.last(docs_manifest.status(tree.run, tree.docs)) == docs_manifest.NEXT_NOTHING


def test_must_refresh_nothing_when_nothing_arrived() -> None:
    tree = Tree()
    tree.doc(doc_name())
    tree.init()
    assert docs_manifest.refresh(tree.run, [], tree.docs) == [docs_manifest.NOTHING_TO_REFRESH]


def test_must_refuse_to_refresh_a_doc_the_newest_snapshot_lacks() -> None:
    tree = Tree()
    tree.doc(doc_name())
    tree.init()
    late = doc_name()
    tree.doc(late)
    tree.snapshot([doc_name()])
    with pytest.raises(run_manifest.Refused) as refusal:
        docs_manifest.refresh(tree.run, [], tree.docs)
    assert str(refusal.value) == docs_manifest.REFRESH_ABSENT.format(paths=late)


def test_must_refresh_a_doc_the_newest_snapshot_holds() -> None:
    tree = Tree()
    first = doc_name()
    tree.doc(first)
    tree.init()
    late = doc_name()
    tree.doc(late)
    tree.snapshot([late])
    lines = docs_manifest.refresh(tree.run, [], tree.docs)
    assert (lines, tree.rows()) == ([docs_manifest.ADDED.format(rel=late)], [first, late])


def test_must_refresh_an_also_doc_named_after_init() -> None:
    tree = Tree()
    tree.doc(doc_name())
    tree.init()
    tree.files.write_text(tree.outside, word())
    label = docs_manifest.also_label(tree.outside)
    tree.snapshot([label])
    assert docs_manifest.refresh(tree.run, [tree.outside], tree.docs) == [docs_manifest.ADDED.format(rel=label)]


def test_must_mark_done_a_doc_with_a_complete_ledger_and_fresh_receipts() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    tree.ready(rel)
    assert picks.last(tree.move(rel, docs_manifest.DONE)) == run_manifest.MOVED.format(
        name=rel, target=docs_manifest.DONE
    )


def test_must_refuse_done_while_a_claim_has_no_verdict() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    tree.ready(rel)
    held = claim_ledger.ledger(tree.files, tree.docs.now)
    rows = held.rows_path(docs_manifest.ledger_dir(tree.run, rel))
    tree.files.write_text(rows, tree.files.read_text(rows) + word() + TAB + word() + text_lines.LINE_END)
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.move(rel, docs_manifest.DONE)
    assert str(refusal.value) == docs_manifest.INCOMPLETE_LEDGER.format(rel=rel)


def test_must_refuse_done_with_a_receipt_missing() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    tree.ready(rel)
    folder = docs_manifest.ledger_dir(tree.run, rel)
    tree.files.remove(os.path.join(folder, docs_manifest.LINT_OK))
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.move(rel, docs_manifest.DONE)
    assert str(refusal.value) == docs_manifest.NO_RECEIPT.format(
        receipt=docs_manifest.LINT_OK, folder=folder, producer=docs_manifest.LINT_PRODUCER
    )


def test_must_refuse_done_with_a_receipt_older_than_the_doc() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    tree.ready(rel)
    tree.files.stamps[os.path.normpath(os.path.join(tree.docs_root, rel))] = LATER + LATER
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.move(rel, docs_manifest.DONE)
    assert str(refusal.value) == docs_manifest.STALE_RECEIPT.format(
        receipt=docs_manifest.LINT_OK, producer=docs_manifest.LINT_PRODUCER
    )


def test_must_refuse_done_while_a_doc_is_unindexed_and_carry_the_status() -> None:
    tree = Tree()
    rel = doc_name()
    tree.doc(rel)
    tree.init()
    tree.ready(rel)
    unindexed = doc_name()
    tree.doc(unindexed)
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.move(rel, docs_manifest.DONE)
    assert (str(refusal.value), picks.last(refusal.value.lines)) == (
        docs_manifest.UNINDEXED_REFUSAL,
        docs_manifest.NEXT_UNINDEXED.format(count=len([unindexed])),
    )


def test_must_mark_done_a_removed_doc_whose_every_claim_is_deleted() -> None:
    tree = Tree()
    rel = doc_name()
    path = tree.doc(rel)
    tree.init()
    tree.snapshot([rel])
    tree.move(rel, docs_manifest.START)
    tree.ledger(rel, claim_ledger.DELETE, picks.first(claim_ledger.CRITERIA))
    tree.files.remove(path)
    assert picks.last(tree.move(rel, docs_manifest.DONE)) == run_manifest.MOVED.format(
        name=rel, target=docs_manifest.DONE
    )


def test_must_refuse_done_for_a_removed_doc_keeping_a_verified_claim() -> None:
    tree = Tree()
    rel = doc_name()
    path = tree.doc(rel)
    tree.init()
    tree.snapshot([rel])
    tree.move(rel, docs_manifest.START)
    tree.ledger(rel, claim_ledger.VERIFIED, f"{word()}.{word()}{COLON}{generated.number()}")
    tree.files.remove(path)
    with pytest.raises(run_manifest.Refused) as refusal:
        tree.move(rel, docs_manifest.DONE)
    assert str(refusal.value) == docs_manifest.GONE_WITH_CLAIMS.format(rel=rel)


def test_must_read_each_verdict_count_of_a_ledger_line() -> None:
    first, second = generated.uppercase_token(), generated.uppercase_token()
    small, large = generated.number(), generated.number()
    line = docs_manifest.PAIR_SEPARATOR.join([f"{first}={small}", f"{second}={large}"])
    assert docs_manifest.verdict_counts(line) == {first: small, second: large}


def test_control_must_read_no_count_from_a_line_holding_no_pair() -> None:
    assert docs_manifest.verdict_counts(generated.text()) == {}


def options(**values: object) -> argparse.Namespace:
    defaults = docs_manifest.parser().parse_args([docs_manifest.STATUS, docs_manifest.RUN, word()])
    return argparse.Namespace(**{**vars(defaults), **values})


def test_must_refuse_init_naming_no_docs_root() -> None:
    tree = Tree()
    found = docs_manifest.run(options(command=docs_manifest.INIT, run=tree.run), tree.docs)
    assert found == (docs_manifest.REFUSED_EXIT, [docs_manifest.DOCS_ROOT_REQUIRED])


def test_must_refuse_a_move_naming_no_doc() -> None:
    tree = Tree()
    found = docs_manifest.run(options(command=docs_manifest.START, run=tree.run), tree.docs)
    assert found == (docs_manifest.REFUSED_EXIT, [docs_manifest.DOC_REQUIRED])


def test_must_init_through_run_excluding_the_named_docs() -> None:
    tree = Tree()
    kept, named = doc_name(), doc_name()
    tree.write_docs((kept, SMALL), (named, SMALL))
    chosen = options(command=docs_manifest.INIT, run=tree.run, docs_root=tree.docs_root, exclude=[named.upper()])
    code, _ = docs_manifest.run(chosen, tree.docs)
    assert (code, tree.rows()) == (exit_codes.SUCCEEDED, [kept])


def test_must_require_the_run_folder_on_every_command_line() -> None:
    parser = docs_manifest.parser()
    with pytest.raises(SystemExit):
        parser.parse_args([docs_manifest.STATUS])


def test_control_must_parse_a_move_with_its_doc() -> None:
    rel, run = doc_name(), word()
    parsed = docs_manifest.parser().parse_args([docs_manifest.DONE, rel, docs_manifest.RUN, run])
    assert (parsed.command, parsed.doc, parsed.run) == (docs_manifest.DONE, rel, run)
