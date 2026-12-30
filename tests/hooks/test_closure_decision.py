import json
import os
from collections.abc import Callable

from harness.hooks import declaration_fields
from harness.hooks import work_product_closure as closure
from harness.shared import claude_temp, exit_codes, safe_names, session_home, stop_tokens
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.closure_bench import (
    Bench,
    FakeAudits,
    FakeCadence,
    RoutedGit,
    absolute,
    folder,
    relative,
    status_output,
    status_routes,
)
from tests.transcripts import transcript_fixtures


class World:
    def __init__(self, data: closure.Record) -> None:
        self.session, self.workspace = generated.session_id(), folder()
        self.transcript = transcript_fixtures.placed(folder(), self.session)
        self.cadence = FakeCadence()
        self.bench = Bench(git=RoutedGit())
        self.bench.views[self.cadence.declaration] = data
        self.landings: list[str] = []
        self.state = generated.uppercase_token()

    def edit(self, repo: str) -> tuple[str, str]:
        checkout, path = folder(), relative()
        edited = absolute(checkout, path)
        self.cadence.checkouts.append((checkout, repo))
        self.cadence.repo_edits.append((repo, edited))
        self.cadence.edit_times[closure.checkout_key(edited)] = float(generated.number())
        self.bench.git.routes.update(status_routes(checkout, (exit_codes.SUCCEEDED, status_output(path))))
        return checkout, path

    def landing(self, repo: str, workspace: str, session: str, checkout: str) -> tuple[str]:
        self.landings.append(repo)
        return (self.state,)

    def problem(self, text: str | None, waits_on_gate: bool = False, own_gate_runs: bool = False) -> str | None:
        return closure.closure_problem(
            self.cadence,
            self.transcript,
            self.workspace,
            self.session,
            text,
            waits_on_gate,
            self.landing,
            closure.every_path,
            judges=closure.ClosureJudges(own_gate_runs=own_gate_runs),
            cache={},
            closure=self.bench.closure(),
        )

    def done(self) -> str | None:
        return closure.done_problem(self.cadence, self.transcript, self.workspace, {}, closure=self.bench.closure())


def done_item(repo: str) -> closure.Record:
    return {
        declaration_fields.REPOS: {repo: [{declaration_fields.ITEM: generated.text(), declaration_fields.DONE: True}]}
    }


def standing(item: str, peer: str) -> closure.Record:
    return {
        declaration_fields.STANDING: [
            {declaration_fields.ITEM: item, declaration_fields.PEER: peer, declaration_fields.DONE: False}
        ]
    }


def uncovered(world: World, repo: str, path: str) -> str:
    files = [repo + closure.SLASH + path]
    joined = closure.LIST_SEPARATOR.join(files)
    return closure.UNCOVERED_REASON.format(count=len(files), files=joined, path=world.cadence.declaration)


def test_must_judge_nothing_with_no_declaration() -> None:
    world = World({})
    world.bench.views.clear()
    assert world.problem(generated.text()) is None


def test_must_refuse_an_edit_no_item_covers() -> None:
    world, repo = World({}), generated.repo_name()
    _, path = world.edit(repo)
    assert world.problem(generated.text()) == uncovered(world, repo, path)


def test_must_refuse_a_done_items_repo_its_gate_has_not_proven() -> None:
    repo = generated.repo_name()
    world = World(done_item(repo))
    checkout, path = world.edit(repo)
    expected = closure.UNGATED_REASON.format(repo=repo, files=path, checkout=checkout, state=world.state)
    assert (world.problem(generated.text()), world.landings) == (expected, [repo])


def finished(*repos: str) -> closure.Record:
    return {
        declaration_fields.REPOS: {
            repo: [{declaration_fields.ITEM: generated.text(), declaration_fields.DONE: True}] for repo in repos
        }
    }


def waiting_line(*words: str) -> str:
    return closure.HANDOFF_LINE.format(token=stop_tokens.WAITING, payload=generated.blank().join(words))


def test_must_name_the_finished_repo_a_gate_in_another_repo_does_not_cover() -> None:
    gating, forgotten = generated.repo_name(), generated.repo_name()
    world = World(finished(gating, forgotten))
    world.edit(gating)
    world.edit(forgotten)
    world.bench.line = closure.GateLine(gating=frozenset((gating.lower(),)))
    found = world.problem(waiting_line(generated.text(), forgotten), waits_on_gate=True, own_gate_runs=True)
    assert found == closure.UNLINED_REASON.format(repos=forgotten)


def test_must_excuse_the_repo_gating_and_the_repo_queued() -> None:
    gating, queued = generated.repo_name(), generated.repo_name()
    world = World(finished(gating, queued))
    world.edit(gating)
    world.edit(queued)
    world.bench.line = closure.GateLine(frozenset((gating.lower(),)), frozenset((queued.lower(),)))
    assert world.problem(generated.text(), waits_on_gate=True) is None


def test_must_excuse_a_repo_the_stop_names_once_the_queue_place_is_taken() -> None:
    queued, named = generated.repo_name(), generated.repo_name()
    world = World(finished(queued, named))
    world.edit(queued)
    world.edit(named)
    world.bench.line = closure.GateLine(queued=frozenset((queued.lower(),)))
    assert world.problem(waiting_line(generated.text(), named), waits_on_gate=True) is None


def test_control_an_unnamed_repo_is_refused_though_the_queue_place_is_taken() -> None:
    queued, unnamed = generated.repo_name(), generated.repo_name()
    world = World(finished(queued, unnamed))
    world.edit(queued)
    world.edit(unnamed)
    world.bench.line = closure.GateLine(queued=frozenset((queued.lower(),)))
    found = world.problem(waiting_line(generated.text()), waits_on_gate=True)
    assert found == closure.UNLINED_REASON.format(repos=unnamed)


def test_control_a_repo_with_an_open_item_is_no_finished_repo() -> None:
    repo = generated.repo_name()
    data = done_item(repo)
    data[declaration_fields.REPOS][repo].append(
        {declaration_fields.ITEM: generated.text(), declaration_fields.DONE: False}
    )
    world = World(data)
    world.edit(repo)
    assert world.problem(generated.text(), waits_on_gate=True) is None


def none_blocked(_repo: str, _checkout: str) -> bool:
    return False


def unlined(world: World, blocked: Callable[[str, str], bool] = none_blocked) -> list[str]:
    return closure.unlined_repos(
        world.cadence,
        world.transcript,
        world.workspace,
        world.landing,
        closure.every_path,
        {},
        {},
        blocked,
        closure=world.bench.closure(),
    )


def test_control_a_checkout_no_gate_may_run_in_yet_is_not_listed() -> None:
    repo = generated.repo_name()
    world = World(finished(repo))
    checkout, _ = world.edit(repo)
    assert unlined(world, lambda *asked: asked == (repo, checkout)) == []


def test_must_list_each_finished_repo_no_gate_and_no_queue_entry_covers() -> None:
    one, other = generated.repo_name(), generated.repo_name()
    world = World(finished(one, other))
    world.edit(one)
    world.edit(other)
    assert unlined(world) == sorted((one, other))


def test_control_a_finished_repo_its_gate_has_proven_is_not_listed() -> None:
    repo = generated.repo_name()
    world = World(finished(repo))
    world.edit(repo)
    world.state = closure.GREEN_CURRENT
    assert unlined(world) == []


def test_control_the_repo_gating_now_is_not_listed() -> None:
    repo = generated.repo_name()
    world = World(finished(repo))
    world.edit(repo)
    world.bench.line = closure.GateLine(gating=frozenset((repo.lower(),)))
    assert unlined(world) == []


def test_control_a_session_with_its_queue_place_taken_has_none_to_line_up() -> None:
    repo = generated.repo_name()
    world = World(finished(repo))
    world.edit(repo)
    world.bench.line = closure.GateLine(queued=frozenset((generated.repo_name().lower(),)))
    assert unlined(world) == []


def test_control_a_session_with_no_declaration_lists_none() -> None:
    world = World({})
    world.bench.views.clear()
    assert unlined(world) == []


def queue_of(*entries: object) -> tuple[str, FakeFiles]:
    files, path = FakeFiles(), folder()
    files.write_text(path, json.dumps(entries))
    return path, files


def queue_entry(session: str, repo: str) -> dict[str, str]:
    return {claude_temp.GATE_QUEUE_SESSION: session, claude_temp.GATE_QUEUE_REPO: repo}


def test_must_read_the_repo_this_session_queued_and_no_peers() -> None:
    session, repo = generated.session_id(), generated.repo_name()
    path, files = queue_of(queue_entry(generated.session_id(), generated.repo_name()), queue_entry(session, repo))
    assert closure.queued_repos(path, session, files) == {repo.lower()}


def test_must_read_the_queue_the_gates_keep_with_no_cadence_to_name_a_running_gate() -> None:
    adapters, repo = fake_adapters(FakeFiles()), generated.repo_name()
    session = generated.session_id()
    queue = os.path.join(claude_temp.gate_slot_root_of(adapters), claude_temp.GATE_QUEUE_RECORD)
    adapters.files.write_text(queue, json.dumps([queue_entry(session, repo)]))
    line = closure.gate_line(transcript_fixtures.placed(folder(), session), adapters=adapters)
    assert line == closure.GateLine(queued=frozenset((repo.lower(),)))


def test_control_no_queue_file_is_nothing_queued() -> None:
    assert closure.queued_repos(folder(), generated.session_id(), FakeFiles()) == frozenset()


def test_must_refuse_a_hand_off_naming_no_open_standing_items_peer() -> None:
    item, peer = generated.text(), generated.session_id()
    world = World(standing(item, peer))
    expected = closure.STANDING_UNNAMED_REASON.format(token=closure.HANDOFF_WORD, items=item, peers=peer)
    assert world.problem(generated.text()) == expected


def test_control_a_hand_off_naming_the_standing_items_peer_passes() -> None:
    item, peer = generated.text(), generated.session_id()
    world = World(standing(item, peer))
    assert world.problem(generated.blank().join((generated.text(), peer))) is None


def following(repo: str, item: str) -> closure.Record:
    target = generated.blank().join((generated.text(), generated.text()))
    follower = {
        declaration_fields.ITEM: item,
        declaration_fields.PEER: closure.OPERATOR_PEER,
        declaration_fields.DONE: False,
        declaration_fields.AFTER: target,
    }
    return {
        declaration_fields.REPOS: {repo: [{declaration_fields.ITEM: target, declaration_fields.DONE: True}]},
        declaration_fields.STANDING: [follower],
    }


def test_must_let_a_wait_on_its_own_running_gate_pass_an_item_that_follows_the_landing() -> None:
    repo = generated.repo_name()
    world = World(following(repo, generated.text()))
    world.edit(repo)
    world.bench.line = closure.GateLine(gating=frozenset((repo.lower(),)))
    assert world.problem(generated.text(), waits_on_gate=True, own_gate_runs=True) is None


def test_control_with_no_gate_of_its_own_running_the_item_that_follows_a_landing_is_named() -> None:
    repo, item = generated.repo_name(), generated.text()
    world = World(following(repo, item))
    world.edit(repo)
    assert world.problem(generated.text(), waits_on_gate=True) == closure.STANDING_AFTER_REASON.format(items=item)


def test_control_once_the_landing_is_done_its_own_running_gate_excuses_nothing() -> None:
    item = generated.text()
    world = World(following(generated.repo_name(), item))
    expected = closure.STANDING_OPERATOR_UNNAMED_REASON.format(items=item)
    assert world.problem(generated.text(), waits_on_gate=True, own_gate_runs=True) == expected


def test_control_its_own_running_gate_excuses_no_item_that_follows_nothing() -> None:
    item = generated.text()
    world = World(standing(item, closure.OPERATOR_PEER))
    expected = closure.STANDING_OPERATOR_UNNAMED_REASON.format(items=item)
    assert world.problem(generated.text(), waits_on_gate=True, own_gate_runs=True) == expected


def test_must_name_the_standing_item_that_cancels_a_gate_wait() -> None:
    repo, item, peer = generated.repo_name(), generated.text(), generated.session_id()
    world = World({**done_item(repo), **standing(item, peer)})
    checkout, _ = world.edit(repo)
    expected = closure.STANDING_CANCELS_REASON.format(
        repo=repo, checkout=checkout, state=world.state, items=closure.QUOTED.format(item), peers=peer
    )
    assert world.problem(peer, waits_on_gate=True) == expected


def test_must_refuse_a_standing_item_no_operator_approved_first() -> None:
    item = generated.text()
    world = World(standing(item, closure.OPERATOR_PEER))
    found = closure.closure_problem(
        world.cadence,
        world.transcript,
        world.workspace,
        world.session,
        generated.text(),
        False,
        world.landing,
        closure.every_path,
        judges=closure.ClosureJudges(approved=lambda words: False),
        cache={},
        closure=world.bench.closure(),
    )
    assert found == closure.STANDING_UNAPPROVED_REASON.format(items=item)


def test_must_refuse_an_uncovered_edit_before_an_unnamed_peer() -> None:
    repo, item, peer = generated.repo_name(), generated.text(), generated.session_id()
    world = World(standing(item, peer))
    _, path = world.edit(repo)
    assert world.problem(generated.text()) == uncovered(world, repo, path)


def test_must_never_ask_the_audit_on_a_hand_off_that_claims_nothing_done() -> None:
    world = World({})
    world.bench.audit = FakeAudits(unrecorded_ids=[generated.session_id()])
    assert (world.problem(generated.text()), world.bench.audit.asked) == (None, [])


def test_must_refuse_a_done_while_a_standing_item_is_open() -> None:
    item, peer = generated.text(), generated.session_id()
    world = World(standing(item, peer))
    assert world.done() == closure.STANDING_REASON.format(items=item, peers=peer)


def test_must_refuse_a_done_while_the_audit_holds_an_unrecorded_message() -> None:
    unrecorded = [generated.session_id()]
    world = World({})
    world.bench.audit = FakeAudits(unrecorded_ids=unrecorded)
    ids = closure.LIST_SEPARATOR.join(message[: safe_names.SHORT_ID_LENGTH] for message in unrecorded)
    expected = closure.UNRECORDED_REASON.format(count=len(unrecorded), ids=ids)
    assert world.done() == expected


def test_must_refuse_a_done_while_a_worktree_holds_unlanded_work() -> None:
    world = World({})
    child = os.path.join(world.bench.worktrees, world.session, generated.lowercase_token())
    world.bench.files.write_text(os.path.join(child, session_home.DOT_GIT), generated.text())
    world.bench.git.routes.update(status_routes(child, (exit_codes.SUCCEEDED, status_output(relative()))))
    assert world.done() == closure.UNLANDED_REASON.format(items=child)


def test_must_refuse_a_done_with_an_edit_no_item_covers() -> None:
    world, repo = World({}), generated.repo_name()
    _, path = world.edit(repo)
    assert world.done() == uncovered(world, repo, path)


def test_control_a_done_with_nothing_open_passes() -> None:
    assert World({}).done() is None


def test_control_a_done_with_no_declaration_judges_nothing() -> None:
    world = World({})
    world.bench.views.clear()
    assert world.done() is None
