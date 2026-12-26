import hashlib
import json
import os
import posixpath
from collections.abc import Iterable, Sequence
from typing import Any

from harness.hooks import commit_blocks
from harness.hooks import invoke_command_writes as writes
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, git_args, plain_words, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeRun, RefusingFolders
from tests.words import status_code

RENAMED = " -> "


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        drive = picks.first(os.path.splitdrive(self.files.temp)) + os.sep
        self.home = os.path.normcase(os.path.join(drive, generated.lowercase_token()))
        self.workspace = os.path.join(self.home, generated.lowercase_token())
        self.checkout = os.path.normcase(os.path.join(self.workspace, generated.repo_name()))
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.command = generated.text()
        self.targets: dict[str | None, list[str]] = {self.command: [self.checkout]}
        self.hold(self.checkout)
        self.dirty: list[str] = []
        self.code: int | None = exit_codes.SUCCEEDED
        self.statuses: list[tuple[str, tuple[str, ...]]] = []
        self.errors: list[BaseException] = []
        self.clock = float(generated.number())
        self.session = generated.session_id()
        self.call = generated.lowercase_token()

    def status(self, checkout: str, arguments: Sequence[str]) -> FakeRun:
        self.statuses.append((checkout, tuple(arguments)))
        return FakeRun(self.code, "".join(status_code() + path + text_lines.LINE_END for path in self.dirty))

    def hold(self, checkout: str) -> None:
        head = os.path.join(checkout, session_home.DOT_GIT, git_args.HEAD)
        self.files.write_text(head, generated.text())

    def link(self, worktree: str) -> None:
        registry = os.path.join(self.checkout, session_home.DOT_GIT, session_home.WORKTREES)
        pointer = session_home.GITDIR + plain_words.SPACE + os.path.join(registry, generated.lowercase_token())
        self.files.write_text(os.path.join(worktree, session_home.DOT_GIT), pointer)

    def writes(self) -> writes.Writes:
        return writes.Writes(
            files=self.files,
            status=self.status,
            targets=lambda command: self.targets.get(command, []),
            home=self.home,
            root=self.root,
            workspace=self.workspace,
            record=self.errors.append,
            now=lambda: self.clock,
        )

    def write(self, relative: str, text: str) -> None:
        self.files.write_text(os.path.join(self.checkout, relative), text)
        if relative not in self.dirty:
            self.dirty.append(relative)

    def write_each(self, relatives: Iterable[str]) -> None:
        for relative in relatives:
            self.write(relative, generated.text())

    def payload(self, command: str | None = None) -> dict[str, Any]:
        return {
            protocol.SESSION_ID: self.session,
            protocol.TOOL_USE_ID: self.call,
            protocol.TOOL_INPUT: {writes.COMMAND: self.command if command is None else command},
        }

    def before(self) -> str:
        return writes.before_path(self.session, self.call, self.root)

    def journal(self) -> str:
        return writes.journal_path(self.session, self.root)

    def ran(self) -> dict[str, set[str]]:
        assert writes.evaluate(self.payload(), writes=self.writes()) == (writes.DEFER, None)
        return self.after()

    def after(self) -> dict[str, set[str]]:
        writes.record_after(self.payload(), writes=self.writes())
        return writes.written_files(self.session, writes=self.writes())


def file_name() -> str:
    return generated.file_name(os.extsep + generated.lowercase_token())


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def journal_line(checkout: str, paths: list[str], at: float) -> str:
    return json.dumps({writes.CHECKOUT: checkout, writes.PATHS: paths, writes.AT: at}) + text_lines.LINE_END


def test_must_record_a_dirty_file_the_command_rewrote() -> None:
    bench, name = Bench(), file_name()
    bench.write(name, generated.text())
    writes.evaluate(bench.payload(), writes=bench.writes())
    bench.write(name, generated.text())
    assert bench.after() == {bench.checkout: {name}}


def test_must_record_a_file_the_command_made_dirty() -> None:
    bench, name = Bench(), file_name()
    writes.evaluate(bench.payload(), writes=bench.writes())
    bench.write(name, generated.text())
    assert bench.after() == {bench.checkout: {name}}


def test_control_a_peers_dirty_file_the_command_never_touched_is_not_recorded() -> None:
    bench = Bench()
    bench.write(file_name(), generated.text())
    assert bench.ran() == {}


def test_must_record_only_the_file_the_command_changed_beside_a_peers() -> None:
    bench, peer, name = Bench(), file_name(), file_name()
    bench.write(peer, generated.text())
    bench.write(name, generated.text())
    writes.evaluate(bench.payload(), writes=bench.writes())
    bench.write(name, generated.text())
    assert bench.after() == {bench.checkout: {name}}


def test_must_journal_the_written_paths_sorted_with_their_checkout_and_moment() -> None:
    bench, names = Bench(), sorted(file_name() for _ in range(generated.count()))
    writes.evaluate(bench.payload(), writes=bench.writes())
    bench.write_each(reversed(names))
    bench.after()
    assert bench.files.read_text(bench.journal()) == journal_line(bench.checkout, names, bench.clock)


def test_must_keep_the_snapshot_of_the_dirty_digests_with_its_checkout_and_moment() -> None:
    bench, name, text = Bench(), file_name(), generated.text()
    bench.write(name, text)
    writes.evaluate(bench.payload(), writes=bench.writes())
    expected = [{writes.CHECKOUT: bench.checkout, writes.BEFORE: {name: digest(text)}, writes.AT: bench.clock}]
    assert json.loads(bench.files.read_text(bench.before())) == expected


def test_must_remove_the_snapshot_once_the_result_lands() -> None:
    bench = Bench()
    bench.ran()
    assert not bench.files.exists(bench.before())


def test_control_a_result_with_no_snapshot_journals_nothing() -> None:
    bench = Bench()
    bench.write(file_name(), generated.text())
    assert bench.after() == {}
    assert bench.errors == []


def test_control_a_snapshot_that_is_no_json_journals_nothing() -> None:
    bench = Bench()
    bench.files.write_text(bench.before(), generated.text())
    assert bench.after() == {}


def test_must_record_a_snapshot_missing_its_checkout() -> None:
    bench = Bench()
    bench.files.write_text(bench.before(), json.dumps([{writes.BEFORE: {}}]))
    bench.after()
    assert [type(error) for error in bench.errors] == [KeyError]


def test_must_ask_git_status_in_the_resolved_checkout() -> None:
    bench = Bench()
    bench.ran()
    asked = (bench.checkout, commit_blocks.STATUS)
    assert bench.statuses == [asked, asked]


def test_control_a_command_naming_no_checkout_takes_no_snapshot() -> None:
    bench = Bench()
    assert writes.evaluate(bench.payload(generated.text()), writes=bench.writes()) == (writes.DEFER, None)
    assert not bench.files.exists(writes.writes_dir(bench.root))


def test_control_a_payload_with_no_tool_input_takes_no_snapshot() -> None:
    bench = Bench()
    payload = {protocol.SESSION_ID: bench.session, protocol.TOOL_USE_ID: bench.call}
    assert writes.evaluate(payload, writes=bench.writes()) == (writes.DEFER, None)
    assert bench.statuses == []


def test_control_a_checkout_git_cannot_read_takes_no_snapshot() -> None:
    bench = Bench()
    bench.code = exit_codes.FAILED
    writes.evaluate(bench.payload(), writes=bench.writes())
    assert not bench.files.exists(bench.before())


def test_must_record_a_snapshot_that_cannot_be_kept_and_still_defer() -> None:
    bench = Bench()
    bench.files = RefusingFolders()
    bench.hold(bench.checkout)
    assert writes.evaluate(bench.payload(), writes=bench.writes()) == (writes.DEFER, None)
    assert [type(error) for error in bench.errors] == [NotADirectoryError]


class Unlisted(FakeFiles):
    def list_dir(self, path: str) -> list[str]:
        raise PermissionError(path)


def test_must_find_a_targets_checkout_without_listing_the_workspace() -> None:
    bench = Bench()
    bench.files = Unlisted()
    bench.hold(bench.checkout)
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == [bench.checkout]


def test_must_take_a_linked_worktree_kept_outside_the_workspace() -> None:
    bench = Bench()
    worktree = os.path.join(bench.home, generated.lowercase_token())
    bench.link(worktree)
    bench.targets[bench.command] = [os.path.join(worktree, generated.lowercase_token())]
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == [worktree]


def test_control_a_repository_outside_the_workspace_is_no_checkout() -> None:
    bench = Bench()
    outside = os.path.join(bench.home, generated.lowercase_token())
    bench.hold(outside)
    bench.targets[bench.command] = [outside]
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == []


def test_control_a_repository_nested_in_a_checkout_is_measured_as_that_checkout() -> None:
    bench = Bench()
    nested = os.path.join(bench.checkout, generated.lowercase_token())
    bench.hold(nested)
    bench.targets[bench.command] = [nested]
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == [bench.checkout]


def test_must_take_the_nearest_workspace_checkout_holding_the_target() -> None:
    bench = Bench()
    nested = os.path.join(bench.checkout, generated.lowercase_token())
    bench.link(nested)
    bench.targets[bench.command] = [os.path.join(nested, generated.lowercase_token())]
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == [nested]


def test_must_take_a_checkout_the_target_names_exactly() -> None:
    bench = Bench()
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == [bench.checkout]


def test_must_take_each_checkout_the_targets_name_once() -> None:
    bench = Bench()
    other = os.path.normcase(os.path.join(bench.workspace, generated.lowercase_token()))
    bench.hold(other)
    bench.targets[bench.command] = [bench.checkout, os.path.join(bench.checkout, file_name()), other]
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == [bench.checkout, other]


def test_must_record_what_a_command_wrote_in_each_checkout_it_names() -> None:
    bench, name = Bench(), file_name()
    other = os.path.normcase(os.path.join(bench.workspace, generated.lowercase_token()))
    bench.hold(other)
    bench.targets[bench.command] = [bench.checkout, other]
    writes.evaluate(bench.payload(), writes=bench.writes())
    bench.files.write_text(os.path.join(other, name), generated.text())
    bench.write(name, generated.text())
    assert bench.after() == {bench.checkout: {name}, other: {name}}


def test_control_a_target_sharing_only_a_name_prefix_is_no_checkout() -> None:
    bench = Bench()
    bench.targets[bench.command] = [bench.checkout + generated.lowercase_token()]
    assert writes.target_checkouts(bench.command, writes=bench.writes()) == []


def test_control_a_command_changing_nothing_has_no_target() -> None:
    bench = Bench()
    assert writes.target_checkouts(generated.text(), writes=bench.writes()) == []


def test_must_locate_a_dirty_path_inside_its_checkout() -> None:
    bench, name = Bench(), file_name()
    assert writes.inside(bench.checkout, name, bench.files) == os.path.normcase(os.path.join(bench.checkout, name))


def test_control_a_dirty_path_that_climbs_out_of_its_checkout_is_never_read() -> None:
    bench = Bench()
    climbing = os.path.join(os.pardir, generated.lowercase_token())
    assert writes.inside(bench.checkout, climbing, bench.files) is None


def test_control_a_climbing_dirty_path_has_no_digest() -> None:
    bench = Bench()
    bench.dirty.append(posixpath.join(os.pardir, generated.lowercase_token()))
    assert writes.dirty_digests(bench.checkout, writes=bench.writes()) == {picks.first(bench.dirty): None}


def test_must_digest_a_renamed_file_by_its_new_name() -> None:
    bench, old, new, text = Bench(), file_name(), file_name(), generated.text()
    bench.files.write_text(os.path.join(bench.checkout, new), text)
    bench.dirty.append(old + RENAMED + new)
    assert writes.dirty_digests(bench.checkout, writes=bench.writes()) == {new: digest(text)}


def test_control_a_dirty_path_that_cannot_be_read_has_no_digest() -> None:
    bench, name = Bench(), file_name()
    bench.dirty.append(name)
    assert writes.dirty_digests(bench.checkout, writes=bench.writes()) == {name: None}


def test_must_take_no_digests_for_a_checkout_outside_the_profile() -> None:
    bench = Bench()
    outside = os.path.join(os.path.dirname(bench.home), generated.lowercase_token())
    assert writes.dirty_digests(outside, writes=bench.writes()) is None
    assert bench.statuses == []


def test_control_a_folder_sharing_only_the_profiles_name_prefix_is_outside_it() -> None:
    bench = Bench()
    assert writes.dirty_digests(bench.home + generated.lowercase_token(), writes=bench.writes()) is None


def test_must_take_digests_for_the_profile_folder_itself() -> None:
    bench = Bench()
    assert writes.dirty_digests(bench.home, writes=bench.writes()) == {}


def test_control_a_checkout_that_never_started_git_takes_no_digests() -> None:
    bench = Bench()
    bench.code = None
    assert writes.dirty_digests(bench.checkout, writes=bench.writes()) is None


def test_must_drop_a_snapshot_a_day_old() -> None:
    bench = Bench()
    stale = writes.before_path(bench.session, generated.lowercase_token(), bench.root)
    bench.files.write_text(stale, generated.text())
    bench.files.stamps[os.path.normpath(stale)] = bench.clock - writes.STALE_BEFORE_SECONDS - generated.number()
    writes.drop_stale_befores(writes.writes_dir(bench.root), writes=bench.writes())
    assert not bench.files.exists(stale)


def test_control_a_snapshot_just_under_a_day_old_stays() -> None:
    bench = Bench()
    fresh = writes.before_path(bench.session, generated.lowercase_token(), bench.root)
    bench.files.write_text(fresh, generated.text())
    bench.files.stamps[os.path.normpath(fresh)] = bench.clock - writes.STALE_BEFORE_SECONDS
    writes.drop_stale_befores(writes.writes_dir(bench.root), writes=bench.writes())
    assert bench.files.exists(fresh)


def test_control_an_old_journal_is_never_dropped() -> None:
    bench = Bench()
    bench.files.write_text(bench.journal(), generated.text())
    writes.drop_stale_befores(writes.writes_dir(bench.root), writes=bench.writes())
    assert bench.files.exists(bench.journal())


def test_must_name_the_snapshot_by_session_and_call() -> None:
    root, session, call = generated.lowercase_token(), generated.session_id(), generated.lowercase_token()
    name = session + writes.NAME_JOIN + call + writes.BEFORE_SUFFIX
    assert writes.before_path(session, call, root) == os.path.join(root, writes.WRITES_DIRECTORY, name)


def test_must_keep_the_newest_moment_a_path_was_written() -> None:
    bench, name = Bench(), file_name()
    newer = bench.clock + generated.number()
    lines = journal_line(bench.checkout, [name], newer) + journal_line(bench.checkout, [name], bench.clock)
    bench.files.write_text(bench.journal(), lines)
    assert writes.write_times(bench.session, writes=bench.writes()) == {bench.checkout: {name: newer}}


def test_must_key_a_journal_entry_by_its_normcased_checkout() -> None:
    bench, name = Bench(), file_name()
    bench.files.write_text(bench.journal(), journal_line(bench.checkout.upper(), [name], bench.clock))
    assert writes.written_files(bench.session, writes=bench.writes()) == {
        os.path.normcase(bench.checkout.upper()): {name}
    }


def test_control_a_broken_journal_line_is_skipped() -> None:
    bench, name = Bench(), file_name()
    lines = generated.text() + text_lines.LINE_END + json.dumps({writes.PATHS: [name]}) + text_lines.LINE_END
    bench.files.write_text(bench.journal(), lines + journal_line(bench.checkout, [name], bench.clock))
    assert writes.written_files(bench.session, writes=bench.writes()) == {bench.checkout: {name}}


def test_control_an_entry_with_no_moment_reads_as_the_epoch() -> None:
    bench, name = Bench(), file_name()
    entry = json.dumps({writes.CHECKOUT: bench.checkout, writes.PATHS: [name]}) + text_lines.LINE_END
    bench.files.write_text(bench.journal(), entry)
    assert writes.write_times(bench.session, writes=bench.writes()) == {bench.checkout: {name: writes.EPOCH}}


def test_control_a_session_with_no_journal_wrote_nothing() -> None:
    assert writes.written_files(generated.session_id(), writes=Bench().writes()) == {}
