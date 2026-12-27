from datetime import UTC, datetime
from typing import Any

from harness.hooks import gate_cadence_check as check
from harness.shared import checkout_status, exit_codes, git_args, plain_words
from harness.testing import generated
from tests.hooks.cadence_bench import Bench
from tests.words import folder, status_entry, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def after(at: datetime) -> datetime:
    return datetime.fromtimestamp(at.timestamp() + generated.number(), UTC)


class Siblings:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.repo = generated.repo_name()
        self.command, self.main = bench.workspace_gate(self.repo)
        self.peer = folder(word(), self.repo)
        bench.worktrees[self.repo] = [self.main, self.peer]
        self.sha, self.origin = generated.hex_token(), moment()
        bench.replies[check.LOG] = (exit_codes.SUCCEEDED, self.sha + plain_words.SPACE + self.origin.isoformat())
        bench.replies[git_args.MERGE_BASE] = (exit_codes.FAILED, word())
        self.record: dict[str, Any] = {
            check.VERDICT: check.PASSED,
            check.REPOPATH: self.peer,
            check.COMPLETEDAT: after(self.origin).isoformat(),
        }
        bench.gate_records[(self.repo, self.peer)] = self.record
        bench.greens[self.peer] = {check.RECORD_REPO: self.repo}

    def found(self) -> object:
        return check.peer_green_unlanded(self.command, self.bench.workspace, cadence=self.bench.cadence)

    def head(self) -> tuple[str, float, str]:
        return self.sha, self.origin.timestamp(), self.origin.isoformat()


def test_must_find_a_sibling_s_newer_green_change_not_on_origin() -> None:
    world = Siblings(Bench())
    assert world.found() == (world.peer, world.record, world.head())


def test_must_find_a_sibling_s_newer_green_change_still_uncommitted() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.replies[git_args.STATUS] = (
        exit_codes.SUCCEEDED,
        status_entry(word()),
    )
    bench.replies[git_args.MERGE_BASE] = (exit_codes.SUCCEEDED, word())
    assert world.found() == (world.peer, world.record, world.head())


def test_control_a_sibling_change_already_on_origin_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.replies[git_args.MERGE_BASE] = (exit_codes.SUCCEEDED, word())
    assert world.found() is None


def test_control_a_sibling_holding_only_a_gate_build_s_leftovers_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    leftover = word()
    bench.leftovers.add(leftover)
    bench.replies[git_args.STATUS] = (
        exit_codes.SUCCEEDED,
        status_entry(leftover),
    )
    bench.replies[git_args.MERGE_BASE] = (exit_codes.SUCCEEDED, word())
    assert world.found() is None


def test_control_a_sibling_whose_status_cannot_be_read_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.replies[git_args.STATUS] = (exit_codes.FAILED, status_entry(word()))
    assert world.found() is None


def test_must_ask_whether_the_sibling_s_head_is_in_origin_s_head() -> None:
    bench = Bench()
    world = Siblings(bench)
    world.found()
    asked = (world.peer, (git_args.MERGE_BASE, check.IS_ANCESTOR, git_args.HEAD, world.sha))
    assert asked in bench.git.calls


def test_must_ask_the_sibling_s_status_of_every_changed_and_untracked_file() -> None:
    bench = Bench()
    world = Siblings(bench)
    world.found()
    assert (world.peer, checkout_status.ARGUMENTS) in bench.git.calls


def test_control_a_sibling_pass_older_than_origin_s_head_holds_nothing() -> None:
    world = Siblings(Bench())
    world.record[check.COMPLETEDAT] = datetime.fromtimestamp(
        world.origin.timestamp() - generated.number(), UTC
    ).isoformat()
    assert world.found() is None


def test_control_a_sibling_pass_completed_at_origin_s_head_holds_nothing() -> None:
    world = Siblings(Bench())
    world.record[check.COMPLETEDAT] = world.origin.isoformat()
    assert world.found() is None


def test_control_a_sibling_record_that_did_not_pass_holds_nothing() -> None:
    world = Siblings(Bench())
    world.record[check.VERDICT] = check.RUNNING
    assert world.found() is None


def test_control_a_sibling_record_with_no_completion_time_holds_nothing() -> None:
    world = Siblings(Bench())
    del world.record[check.COMPLETEDAT]
    assert world.found() is None


def test_control_a_stale_sibling_green_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    del bench.greens[world.peer]
    assert world.found() is None


def test_control_a_sibling_record_another_checkout_wrote_holds_nothing() -> None:
    world = Siblings(Bench())
    world.record[check.REPOPATH] = folder(word(), world.repo)
    assert world.found() is None


def test_must_read_a_sibling_record_naming_it_in_another_case_as_its_own() -> None:
    world = Siblings(Bench())
    world.record[check.REPOPATH] = world.peer.upper()
    assert world.found() == (world.peer, world.record, world.head())


def test_control_a_sibling_record_that_cannot_be_read_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.unreadable_records.add(world.peer)
    assert world.found() is None


def test_control_a_sibling_status_entry_that_cannot_be_read_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.unreadable_greens.add(world.peer)
    assert world.found() is None


def test_control_a_sibling_record_that_is_no_mapping_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.gate_records[(world.repo, world.peer)] = word()
    assert world.found() is None


def test_control_the_gate_s_own_checkout_is_never_its_own_peer() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.worktrees[world.repo] = [world.main]
    bench.gate_records[(world.repo, world.main)] = dict(world.record, **{check.REPOPATH: world.main})
    bench.greens[world.main] = {check.RECORD_REPO: world.repo}
    assert world.found() is None


def test_control_a_gate_of_another_repo_reads_no_sibling() -> None:
    bench = Bench()
    Siblings(bench)
    command = bench.workspace_gate(generated.repo_name()).command
    assert (check.peer_green_unlanded(command, bench.workspace, cadence=bench.cadence), bench.git.calls) == (None, [])


def test_must_read_a_repo_s_gate_checkouts_through_the_cadence() -> None:
    bench = Bench()
    world = Siblings(bench)
    assert check.gate_checkouts(world.repo, bench.workspace, cadence=bench.cadence) == [world.main, world.peer]


def test_control_a_repo_with_no_sibling_checkout_asks_origin_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.worktrees[world.repo] = [world.main]
    assert (world.found(), bench.git.calls) == (None, [])


def test_control_no_origin_head_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.replies[check.LOG] = (exit_codes.FAILED, word())
    assert world.found() is None


def test_must_try_origin_s_head_then_its_main_branch() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.replies[check.LOG] = (exit_codes.FAILED, word())
    world.found()
    asked = [(world.main, (check.LOG, check.LAST_COMMIT, check.FORMAT_H_CI, ref)) for ref in check.ORIGIN_REFS]
    assert bench.git.calls == asked


def test_control_an_origin_head_with_no_time_holds_nothing() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.replies[check.LOG] = (exit_codes.SUCCEEDED, world.sha + plain_words.SPACE + word())
    assert world.found() is None


def test_control_an_origin_head_line_naming_no_time_is_no_head() -> None:
    bench = Bench()
    world = Siblings(bench)
    bench.replies[check.LOG] = (exit_codes.SUCCEEDED, world.sha)
    assert check.origin_head(world.main, cadence=bench.cadence) is None


def test_must_read_origin_s_head_sha_and_time() -> None:
    bench = Bench()
    world = Siblings(bench)
    assert check.origin_head(world.main, cadence=bench.cadence) == world.head()


def test_must_read_a_checkout_with_nothing_changed_and_its_head_in_origin_as_landed() -> None:
    bench = Bench()
    bench.replies[git_args.MERGE_BASE] = (exit_codes.SUCCEEDED, word())
    assert check.landed(folder(word()), generated.hex_token(), cadence=bench.cadence) is True


def landed_at(bench: Bench, head: str, asked: str) -> bool:
    checkout = folder(word())
    bench.committed_at[(checkout, git_args.HEAD)] = (head, moment().isoformat())
    return check.landed(checkout, asked, cadence=bench.cadence)


def test_must_read_a_checkout_at_the_very_head_asked_about_as_landed_with_no_ancestor_asked() -> None:
    bench, sha = Bench(), generated.commit_sha()
    bench.replies[git_args.MERGE_BASE] = (exit_codes.FAILED, word())
    assert landed_at(bench, sha, sha) is True


def test_control_a_checkout_at_another_commit_is_judged_by_its_ancestor() -> None:
    bench = Bench()
    bench.replies[git_args.MERGE_BASE] = (exit_codes.FAILED, word())
    assert landed_at(bench, generated.commit_sha(), generated.commit_sha()) is False


def test_must_ask_for_the_green_entry_of_the_sibling() -> None:
    bench = Bench()
    world = Siblings(bench)
    check.green_after(world.repo, bench.workspace, world.peer, world.origin.timestamp(), cadence=bench.cadence)
    assert bench.green_asks == [(world.repo, bench.workspace, world.peer)]


def test_must_take_origin_s_head_from_the_kept_commit_time_with_no_git() -> None:
    bench = Bench()
    checkout, sha, at = folder(word()), generated.commit_sha(), moment()
    bench.committed_at[(checkout, git_args.ORIGIN_HEAD)] = (sha, at.isoformat())
    found = check.origin_head(checkout, cadence=bench.cadence)
    assert (found, bench.git.calls) == ((sha, at.timestamp(), at.isoformat()), [])
