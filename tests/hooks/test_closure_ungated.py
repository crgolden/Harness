from collections.abc import Callable, Sequence

from harness.hooks import declaration_fields
from harness.hooks import work_product_closure as closure
from harness.testing import generated
from tests.hooks.closure_bench import folder, relative


class Ungated:
    def __init__(self, state: str, done: bool = True) -> None:
        self.repo, self.checkout, self.path, self.state = generated.repo_name(), folder(), relative(), state
        self.data = {
            declaration_fields.REPOS: {
                self.repo: [{declaration_fields.ITEM: generated.text(), declaration_fields.DONE: done}]
            }
        }
        self.asked: list[tuple[str, str]] = []

    def landing(self, repo: str, workspace: str, session: str, checkout: str) -> tuple[str]:
        self.asked.append((repo, checkout))
        return (self.state,)

    def problem(
        self,
        covered: Callable[[str], bool] = closure.every_path,
        gate_wait: bool = False,
        failed_here: Callable[[str, str, str, str], bool] | None = None,
        blocked: Callable[[str, str], bool] | None = None,
        cancelled_by: Sequence[tuple[str, str | None]] = (),
        lined_up: Callable[[str], bool] | None = None,
    ) -> str | None:
        return closure.ungated_problem(
            self.data,
            [(self.repo, self.checkout, self.path)],
            folder(),
            generated.session_id(),
            self.landing,
            covered,
            gate_wait=gate_wait,
            failed_here=failed_here,
            blocked=blocked,
            cancelled_by=cancelled_by,
            lined_up=lined_up,
        )

    def reason(self) -> str:
        return closure.UNGATED_REASON.format(repo=self.repo, files=self.path, checkout=self.checkout, state=self.state)


def unproven() -> Ungated:
    return Ungated(generated.uppercase_token())


def test_must_refuse_a_done_items_repo_whose_checkout_is_not_green() -> None:
    world = unproven()
    assert world.problem() == world.reason()


def test_control_a_green_current_checkout_owes_nothing() -> None:
    assert Ungated(closure.GREEN_CURRENT).problem() is None


def test_control_an_open_items_repo_owes_no_gate_yet() -> None:
    assert Ungated(generated.uppercase_token(), done=False).problem() is None


def test_control_a_path_the_gate_does_not_cover_owes_nothing() -> None:
    world = unproven()
    assert world.problem(world.path.__ne__) is None


def test_must_ask_coverage_of_the_edit_s_repo_relative_path() -> None:
    world = unproven()
    asked: list[str] = []

    def covered(path: str) -> bool:
        asked.append(path)
        return True

    world.problem(covered)
    assert asked == [world.path]


def test_must_excuse_an_unproven_tree_while_the_stop_waits_on_a_gate() -> None:
    assert unproven().problem(gate_wait=True) is None


def test_must_refuse_a_gate_wait_for_a_repo_not_lined_up() -> None:
    world = unproven()
    found = world.problem(gate_wait=True, lined_up=lambda _: False)
    assert found == closure.UNLINED_REASON.format(repos=world.repo)


def test_control_a_gate_wait_excuses_a_blocked_checkout_not_lined_up() -> None:
    world = unproven()
    assert world.problem(gate_wait=True, blocked=lambda *_: True, lined_up=lambda _: False) is None


def test_must_refuse_a_gate_wait_on_a_tree_that_failed_here() -> None:
    world = unproven()
    found = world.problem(gate_wait=True, failed_here=lambda *_: True)
    assert found == closure.FAILED_HERE_REASON.format(repo=world.repo, checkout=world.checkout)


def test_must_excuse_a_checkout_no_gate_may_run_in_yet() -> None:
    assert unproven().problem(blocked=lambda *_: True) is None


def test_must_refuse_a_tree_that_failed_here_however_its_checkout_is_excused() -> None:
    world = unproven()
    found = world.problem(failed_here=lambda *_: True, blocked=lambda *_: True)
    assert found == closure.FAILED_HERE_REASON.format(repo=world.repo, checkout=world.checkout)


def test_control_a_checkout_the_blocked_check_clears_still_owes_its_gate() -> None:
    world = unproven()
    assert world.problem(blocked=lambda *_: False) == world.reason()


def test_must_ask_the_landing_state_of_the_edits_own_checkout() -> None:
    world = unproven()
    world.problem()
    assert world.asked == [(world.repo, world.checkout)]


def test_must_name_the_standing_item_that_took_the_gate_waits_excuse_away() -> None:
    world, item, peer = unproven(), generated.text(), generated.session_id()
    expected = closure.STANDING_CANCELS_REASON.format(
        repo=world.repo,
        checkout=world.checkout,
        state=world.state,
        items=closure.QUOTED.format(item),
        peers=peer,
    )
    assert world.problem(cancelled_by=[(item, peer)]) == expected


def test_must_name_none_for_a_cancelling_item_with_no_peer() -> None:
    world, item = unproven(), generated.text()
    expected = closure.STANDING_CANCELS_REASON.format(
        repo=world.repo,
        checkout=world.checkout,
        state=world.state,
        items=closure.QUOTED.format(item),
        peers=closure.NONE_NAMED,
    )
    assert world.problem(cancelled_by=[(item, None)]) == expected
