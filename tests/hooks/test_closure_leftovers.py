import os
from datetime import UTC, datetime

from harness.hooks import declaration_fields
from harness.hooks import work_product_closure as closure
from harness.shared import (
    checkout_status,
    exit_codes,
    messages,
    safe_names,
    session_home,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.closure_bench import (
    Bench,
    FakeAudits,
    FakeCadence,
    RoutedGit,
    folder,
    status_output,
    status_routes,
)


def loose_ref(main: str, branch: str) -> str:
    return os.path.join(main, session_home.DOT_GIT, closure.REFS, closure.HEADS, branch)


def packed_refs(main: str) -> str:
    return os.path.join(main, session_home.DOT_GIT, closure.PACKED_REFS)


def packed_line(branch: str) -> str:
    return generated.hex_token() + closure.PACKED_HEAD + branch + text_lines.LINE_END


def test_must_find_a_loose_branch() -> None:
    main, branch = folder(), generated.session_id()
    files = FakeFiles({loose_ref(main, branch): generated.hex_token()})
    assert closure.branch_exists(main, branch, closure=Bench(files=files).closure()) is True


def test_must_find_a_packed_branch() -> None:
    main, branch = folder(), generated.session_id()
    files = FakeFiles({packed_refs(main): packed_line(generated.session_id()) + packed_line(branch)})
    assert closure.branch_exists(main, branch, closure=Bench(files=files).closure()) is True


def test_control_a_packed_branch_of_another_name_is_none() -> None:
    main, branch = folder(), generated.session_id()
    files = FakeFiles({packed_refs(main): packed_line(generated.session_id())})
    assert closure.branch_exists(main, branch, closure=Bench(files=files).closure()) is False


def test_control_a_checkout_with_no_refs_holds_no_branch() -> None:
    assert closure.branch_exists(folder(), generated.session_id(), closure=Bench().closure()) is False


class LeftoverWorld:
    def __init__(self) -> None:
        self.session, self.workspace = generated.session_id(), folder()
        self.bench = Bench(git=RoutedGit())
        self.cadence = FakeCadence()
        self.folder = os.path.join(self.bench.worktrees, self.session)

    def worktree(self) -> str:
        child = os.path.join(self.folder, generated.lowercase_token())
        self.bench.files.write_text(os.path.join(child, session_home.DOT_GIT), generated.text())
        return child

    def edited_worktree(self) -> str:
        child, repo = self.worktree(), generated.repo_name()
        self.cadence.checkouts.append((closure.checkout_key(child), repo))
        self.cadence.repo_edits.append((repo, os.path.join(child, generated.lowercase_token())))
        return child

    def dirty(self, child: str) -> None:
        self.bench.git.routes.update(
            status_routes(child, (exit_codes.SUCCEEDED, status_output(generated.lowercase_token())))
        )

    def problem(self, finishing: bool = False) -> str | None:
        return self.problem_of(self.session, finishing)

    def problem_of(self, session: str | None, finishing: bool = False) -> str | None:
        return closure.leftover_problem(
            self.cadence,
            handle.named(generated.text()),
            self.workspace,
            session,
            finishing=finishing,
            cache={},
            closure=self.bench.closure(),
        )

    def reason(self, *items: messages.Text) -> messages.Text:
        listed = closure.listed(items, closure.FILES_SHOWN)
        return messages.text(closure.LEFTOVER_REASON, items=listed, session=self.session, folder=self.folder)


def test_must_name_a_landed_worktree_the_session_wrote_in() -> None:
    world = LeftoverWorld()
    child = world.edited_worktree()
    assert world.problem() == world.reason(messages.text(closure.LANDED_WORKTREE, path=child))


def test_must_name_a_landed_worktree_a_session_command_changed() -> None:
    world = LeftoverWorld()
    child = world.worktree()
    world.cadence.commanded.add(closure.checkout_key(child))
    assert world.problem() == world.reason(messages.text(closure.LANDED_WORKTREE, path=child))


def test_must_read_every_worktree_s_status_before_asking_any_for_its_commits() -> None:
    world = LeftoverWorld()
    world.worktree()
    world.worktree()
    world.problem()
    status, ahead = checkout_status.ARGUMENTS, closure.AHEAD_ARGUMENTS
    assert [arguments for _, arguments in world.bench.git.calls] == [status, status, ahead, ahead]


def test_control_a_landed_worktree_the_session_never_worked_in_is_live() -> None:
    world = LeftoverWorld()
    world.worktree()
    assert world.problem() is None


def test_control_a_worktree_holding_unlanded_work_is_live() -> None:
    world = LeftoverWorld()
    world.dirty(world.edited_worktree())
    assert world.problem() is None


def test_must_ask_no_edit_while_no_worktree_has_landed() -> None:
    world = LeftoverWorld()
    world.dirty(world.edited_worktree())
    world.problem()
    assert world.cadence.edit_asks == []


def test_must_name_a_landed_worktree_whose_only_edit_an_earlier_decision_settled() -> None:
    world = LeftoverWorld()
    child = world.edited_worktree()
    transcript = handle.named(generated.text())
    asked = (world.cadence, transcript, world.workspace)
    closure.dirty_session_edits(*asked, {}, closure=world.bench.closure())
    closure.dirty_session_edits(*asked, {}, closure=world.bench.closure())
    assert closure.worked_in(*asked, closure.checkout_key(child), closure=world.bench.closure()) is True


def test_must_name_a_landed_worktree_an_edit_with_no_result_yet_lies_in() -> None:
    world = LeftoverWorld()
    child = world.edited_worktree()
    world.cadence.unanswered.update(path for _, path in world.cadence.repo_edits)
    assert world.problem() == world.reason(messages.text(closure.LANDED_WORKTREE, path=child))


def test_control_a_landed_worktree_whose_every_edit_failed_is_live() -> None:
    world = LeftoverWorld()
    world.edited_worktree()
    world.cadence.failed.update(path for _, path in world.cadence.repo_edits)
    assert world.problem() is None


def test_must_refuse_a_done_while_a_worktree_holds_unlanded_work() -> None:
    world = LeftoverWorld()
    child = world.edited_worktree()
    world.dirty(child)
    assert world.problem(finishing=True) == closure.UNLANDED_REASON.format(items=child)


def test_must_name_a_scratch_file_in_the_worktree_folder() -> None:
    world = LeftoverWorld()
    scratch = os.path.join(world.folder, generated.file_name(workspace_names.PYTHON_SUFFIX))
    world.bench.files.write_text(scratch, generated.text())
    assert world.problem() == world.reason(messages.Text(scratch))


def test_must_name_the_empty_folder_a_removed_worktree_leaves() -> None:
    world = LeftoverWorld()
    world.bench.files.make_dirs(world.folder)
    assert world.problem() == world.reason(messages.text(closure.EMPTY_FOLDER, path=world.folder))


def branched(world: LeftoverWorld) -> str:
    repo = generated.repo_name()
    main = os.path.join(world.workspace, repo)
    world.cadence.checkouts.append((main, repo))
    world.bench.files.write_text(loose_ref(main, world.session), generated.hex_token())
    return repo


def test_must_name_a_branch_for_the_session_with_no_worktree() -> None:
    world = LeftoverWorld()
    repo = branched(world)
    expected = messages.text(closure.LEFTOVER_BRANCH_PHRASE, branch=world.session, repo=repo)
    assert world.problem() == world.reason(expected)


def test_control_a_branch_whose_worktree_is_still_there_is_no_leftover() -> None:
    world = LeftoverWorld()
    repo = branched(world)
    world.bench.files.write_text(os.path.join(world.folder, repo, session_home.DOT_GIT), generated.text())
    assert world.problem() is None


def test_control_with_the_folder_gone_and_no_branch_nothing_is_left() -> None:
    assert LeftoverWorld().problem() is None


def test_must_allow_the_master_its_folder_and_branch() -> None:
    world = LeftoverWorld()
    branched(world)
    world.bench.files.make_dirs(world.folder)
    world.bench.master = True
    assert world.problem() is None


def test_control_a_session_with_no_id_has_no_leftover() -> None:
    world = LeftoverWorld()
    world.bench.files.make_dirs(world.folder)
    assert world.problem_of(None) is None


def audited(audit: FakeAudits) -> tuple[str | None, str]:
    return audited_with(audit, {})


def audited_with(audit: FakeAudits, data: closure.Record) -> tuple[str | None, str]:
    path = generated.text()
    return closure.audited_problem(data, generated.session_id(), path, closure=Bench(audit=audit).closure()), path


def test_must_name_the_messages_the_audit_holds_no_verdict_for() -> None:
    messages = [generated.session_id(), generated.session_id()]
    shown = closure.LIST_SEPARATOR.join(
        (picks.first(messages)[: safe_names.SHORT_ID_LENGTH], picks.second(messages)[: safe_names.SHORT_ID_LENGTH])
    )
    expected = closure.UNRECORDED_REASON.format(count=len(messages), ids=shown)
    assert picks.first(audited(FakeAudits(unrecorded_ids=messages))) == expected


def test_must_name_an_open_verdict_no_item_names() -> None:
    message, status = generated.session_id(), generated.lowercase_token()
    row = closure.AUDIT_ROW.format(id=message[: safe_names.SHORT_ID_LENGTH], status=status)
    rows = [(message, status)]
    found, path = audited(FakeAudits(rows=rows))
    assert found == closure.AUDITED_REASON.format(count=len(rows), rows=row, path=path)


def test_must_name_a_report_older_than_the_newest_verdict() -> None:
    stale = datetime.fromtimestamp(generated.number(), UTC)
    assert picks.first(audited(FakeAudits(stale_at=stale))) == closure.STALE_REPORT_REASON.format(at=stale.isoformat())


def test_control_an_audit_with_nothing_open_holds_nothing() -> None:
    assert picks.first(audited(FakeAudits())) is None


def test_must_ask_the_audit_nothing_while_an_item_is_edited() -> None:
    audit = FakeAudits(unrecorded_ids=[generated.session_id()])
    data = {
        declaration_fields.REPOS: {
            generated.repo_name(): [{declaration_fields.ITEM: generated.text(), declaration_fields.DONE: False}]
        }
    }
    assert (picks.first(audited_with(audit, data)), audit.asked) == (None, [])
