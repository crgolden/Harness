import dataclasses
import os
from typing import Any

from harness.hooks import declaration, declaration_fields, parking_lot_fields
from harness.hooks import gate_cadence_check as check
from harness.shared import plain_words
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.cadence_bench import Bench, BrokenDeclaration, python_script
from tests.words import line, word


def item_text() -> str:
    return line(word(), word(), word(), word())


def parked_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number()) + check.QUESTION_SLUG_SEPARATOR + word()


def entry(text: str, done: bool, **fields: Any) -> dict[str, Any]:
    return {declaration_fields.ITEM: text, declaration_fields.DONE: done, declaration_fields.BASELINE: True, **fields}


def added(text: str, done: bool, **fields: Any) -> dict[str, Any]:
    return {declaration_fields.ITEM: text, declaration_fields.DONE: done, **fields}


@dataclasses.dataclass
class Launch:
    bench: Bench
    transcript: handle.Session
    repo: str
    command: str
    path: str

    def declare(self, repos: dict[str, list[dict[str, Any]]], **top: Any) -> None:
        self.bench.views[self.path] = {declaration_fields.REPOS: repos, declaration_fields.DROPPED: {}, **top}

    def refusal(self) -> check.Decision | None:
        return check.declaration_refusal(
            self.command, self.transcript, self.bench.workspace, cadence=self.bench.cadence
        )

    def problem(self, **options: Any) -> tuple[str, str] | None:
        return check.work_product_problem(self.transcript, self.bench.workspace, cadence=self.bench.cadence, **options)

    def plant(self, text: str) -> str:
        name = python_script()
        self.bench.files.write_text(os.path.join(self.bench.workspace, self.repo, name), text)
        return name

    def open_reason(self, *items: str) -> str:
        return check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_OPEN_REASON.format(
            repo=self.repo, count=len(items), items=check.PROBLEM_SEPARATOR.join(items), path=self.path
        )


def launch() -> Launch:
    bench = Bench()
    transcript = bench.transcript()
    repo = generated.repo_name()
    command = bench.workspace_gate(repo).command
    return Launch(bench, transcript, repo, command, bench.declaration_path(bench.sessions[transcript]))


def test_must_let_a_full_gate_run_once_every_item_of_its_repo_is_done() -> None:
    run = launch()
    run.declare({run.repo: [entry(item_text(), True)]})
    assert run.refusal() is None


def test_must_refuse_a_full_gate_while_an_item_of_its_repo_is_open() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(item_text(), True), entry(text, False)]})
    assert run.refusal() == (check.DENY, run.open_reason(text))


def test_must_refuse_a_full_gate_while_an_item_waits_on_a_parked_question() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(text, False, **{declaration_fields.PENDING: word()})]})
    assert run.refusal() == (check.DENY, run.open_reason(text))


def test_must_refuse_a_full_gate_while_an_item_waits_on_a_peer() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(text, False, **{declaration_fields.WAITS_ON: {declaration_fields.PEER: word()}})]})
    assert run.refusal() == (check.DENY, run.open_reason(text))


def test_control_an_item_waiting_on_a_parked_question_is_no_open_item_off_a_launch() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(text, False, **{declaration_fields.PENDING: word()})]})
    assert run.problem(repos=[run.repo]) is None


def test_must_excuse_an_open_item_whose_plant_is_in_place_at_a_launch() -> None:
    run = launch()
    plant = run.plant(line(word(), check.PLANT_MARKER, word()))
    run.declare({run.repo: [entry(item_text(), False, **{declaration_fields.PLANT: plant})]})
    assert run.refusal() is None


def test_control_an_open_item_whose_plant_was_removed_is_refused_its_launch() -> None:
    run = launch()
    text = item_text()
    plant = run.plant(line(word(), word()))
    run.declare({run.repo: [entry(text, False, **{declaration_fields.PLANT: plant})]})
    assert run.refusal() == (check.DENY, run.open_reason(text))


def test_must_refuse_a_launch_whose_open_plant_item_names_a_file_that_does_not_exist() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(text, False, **{declaration_fields.PLANT: python_script()})]})
    assert run.refusal() == (check.DENY, run.open_reason(text))


def test_must_refuse_a_launch_whose_plant_is_in_place_beside_another_open_item() -> None:
    run = launch()
    text = item_text()
    plant = run.plant(check.PLANT_MARKER)
    run.declare({run.repo: [entry(item_text(), False, **{declaration_fields.PLANT: plant}), entry(text, False)]})
    assert run.refusal() == (check.DENY, run.open_reason(text))


def test_must_refuse_an_item_marked_done_while_its_plant_is_in_place() -> None:
    run = launch()
    text = item_text()
    plant = run.plant(check.PLANT_MARKER)
    run.declare({run.repo: [entry(text, True, **{declaration_fields.PLANT: plant})]})
    assert run.refusal() == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD
        + check.PLANT_CLAIMED_DONE_REASON.format(plant=check.PLANT_MARKER, repo=run.repo, items=text),
    )


def test_must_refuse_a_full_gate_of_a_repo_with_no_item() -> None:
    run = launch()
    run.declare({generated.repo_name(): [entry(item_text(), True)]})
    missing = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_MISSING_REASON.format(
        approval_route=check.APPROVAL_ROUTE, repo=run.repo, path=run.path
    )
    assert run.refusal() == (check.DENY, missing)


def test_must_refuse_a_full_gate_with_no_declaration() -> None:
    run = launch()
    missing = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_MISSING_REASON.format(
        approval_route=check.APPROVAL_ROUTE, repo=run.repo, path=run.path
    )
    assert run.refusal() == (check.DENY, missing)


def test_must_refuse_a_declaration_the_cli_did_not_write_naming_its_error() -> None:
    run = launch()
    error = BrokenDeclaration(word())

    def broken(path: str) -> dict[str, Any]:
        raise error

    reads = dataclasses.replace(run.bench.cadence.declarations, view=broken)
    cadence = dataclasses.replace(run.bench.cadence, declarations=reads)
    missing = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_MISSING_REASON.format(
        approval_route=check.APPROVAL_ROUTE, repo=run.repo, path=run.path
    )
    assert check.declaration_refusal(run.command, run.transcript, run.bench.workspace, cadence=cadence) == (
        check.DENY,
        plain_words.SPACE.join((missing, str(error))),
    )


def test_control_a_command_running_no_workspace_gate_is_never_judged() -> None:
    run = launch()
    run.declare({run.repo: [entry(item_text(), False)]})
    assert check.declaration_refusal(word(), run.transcript, run.bench.workspace, cadence=run.bench.cadence) is None


def test_must_refuse_a_gate_launch_while_an_item_tied_to_no_repo_is_open() -> None:
    run = launch()
    text = item_text()
    open_items = [text]
    run.declare(
        {run.repo: [entry(item_text(), True)], declaration.ASK_REPO: [entry(item, False) for item in open_items]}
    )
    reason = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_OPEN_REASON.format(
        repo=declaration.ASK_REPO, count=len(open_items), items=text, path=run.path
    )
    assert run.refusal() == (check.DENY, reason)


def test_control_judging_only_the_named_repo_passes_beside_an_open_item_tied_to_no_repo() -> None:
    run = launch()
    run.declare({run.repo: [entry(item_text(), True)], declaration.ASK_REPO: [entry(item_text(), False)]})
    assert run.problem(repos=[run.repo], allow_waiting=False) is None


def test_must_refuse_an_item_added_after_the_baseline_with_no_approval() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [added(text, True)]})
    reason = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_ADDED_REASON.format(
        approval_route=check.APPROVAL_ROUTE, path=run.path, items=text
    )
    assert run.refusal() == (check.DENY, reason)


def test_control_an_added_item_carrying_the_operator_s_words_passes() -> None:
    run = launch()
    run.declare({run.repo: [added(item_text(), True, **{declaration_fields.APPROVAL: item_text()})]})
    assert run.refusal() is None


def test_control_an_added_item_an_answered_question_approves_passes() -> None:
    run = launch()
    run.declare({run.repo: [added(item_text(), True, **{declaration_fields.APPROVED_BY: word()})]})
    assert run.refusal() is None


def test_must_refuse_a_done_added_item_pending_its_approval_where_no_pending_approval_is_allowed() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [added(text, True, **{declaration_fields.PENDING: parked_id()})]})
    assert run.problem(repos=[run.repo]) == (
        run.repo,
        check.GATE_PROTOCOL_HEAD
        + check.WORK_PRODUCT_ADDED_REASON.format(approval_route=check.APPROVAL_ROUTE, path=run.path, items=text),
    )


def test_control_a_done_added_item_pending_its_approval_passes_where_pending_approval_is_allowed() -> None:
    run = launch()
    run.declare({run.repo: [added(item_text(), True, **{declaration_fields.PENDING: parked_id()})]})
    assert run.problem(repos=[run.repo], allow_pending_approval=True) is None


def test_must_refuse_a_standing_item_added_with_no_approval() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(item_text(), True)]}, **{declaration_fields.STANDING: [added(text, False)]})
    reason = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_ADDED_REASON.format(
        approval_route=check.APPROVAL_ROUTE, path=run.path, items=text
    )
    assert run.problem(repos=[run.repo]) == (declaration_fields.STANDING, reason)


def test_must_refuse_an_until_link_naming_no_other_item() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(text, True, **{declaration_fields.UNTIL: item_text()})]})
    reason = check.GATE_PROTOCOL_HEAD + check.UNTIL_UNRESOLVED_REASON.format(
        until_words=check.UNTIL_MIN_WORDS, repo=run.repo, items=text
    )
    assert run.refusal() == (check.DENY, reason)


def test_must_hold_a_done_item_open_while_the_item_its_until_quotes_is_open() -> None:
    run = launch()
    held, other = item_text(), item_text()
    run.declare({run.repo: [entry(held, True, **{declaration_fields.UNTIL: other}), entry(other, False)]})
    assert run.refusal() == (check.DENY, run.open_reason(held, other))


def test_must_refuse_an_until_link_quoting_fewer_words_than_the_least_of_a_declared_item() -> None:
    run = launch()
    first, second, third = word(), word(), word()
    held = item_text()
    other = line(first, second, third, word())
    run.declare(
        {run.repo: [entry(held, True, **{declaration_fields.UNTIL: line(first, second, third)}), entry(other, False)]}
    )
    assert run.refusal() == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD
        + check.UNTIL_UNRESOLVED_REASON.format(until_words=check.UNTIL_MIN_WORDS, repo=run.repo, items=held),
    )


def test_must_refuse_an_until_link_quoting_only_its_own_item() -> None:
    run = launch()
    text = item_text()
    run.declare({run.repo: [entry(text, True, **{declaration_fields.UNTIL: text})]})
    assert run.refusal() == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD
        + check.UNTIL_UNRESOLVED_REASON.format(until_words=check.UNTIL_MIN_WORDS, repo=run.repo, items=text),
    )


def test_must_hold_a_done_item_open_through_a_chain_of_links() -> None:
    run = launch()
    first, middle, last = item_text(), item_text(), item_text()
    run.declare(
        {
            run.repo: [
                entry(first, True, **{declaration_fields.UNTIL: middle}),
                entry(middle, True, **{declaration_fields.UNTIL: last}),
                entry(last, False),
            ]
        }
    )
    chain = [first, middle, last]
    named, rest = chain[: check.ITEMS_SHOWN], chain[check.ITEMS_SHOWN :]
    shown = check.PROBLEM_SEPARATOR.join(named) + check.MORE_ITEMS.format(more=len(rest), path=run.path)
    reason = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_OPEN_REASON.format(
        repo=run.repo, count=len(chain), items=shown, path=run.path
    )
    assert run.refusal() == (check.DENY, reason)


def test_must_hold_a_done_item_with_a_trailing_space_open_while_its_link_s_item_is_open() -> None:
    run = launch()
    held, other = item_text(), item_text()
    run.declare(
        {run.repo: [entry(held + plain_words.SPACE, True, **{declaration_fields.UNTIL: other}), entry(other, False)]}
    )
    assert run.refusal() == (check.DENY, run.open_reason(held, other))


def test_control_a_done_item_whose_link_s_item_is_done_closes() -> None:
    run = launch()
    held, other = item_text(), item_text()
    run.declare({run.repo: [entry(held, True, **{declaration_fields.UNTIL: other}), entry(other, True)]})
    assert run.refusal() is None


def test_must_name_the_first_items_shown_and_count_the_rest() -> None:
    run = launch()
    named = [item_text() for _ in range(check.ITEMS_SHOWN)]
    rest = [item_text() for _ in range(generated.count())]
    run.declare({run.repo: [entry(item, False) for item in (*named, *rest)]})
    shown = check.PROBLEM_SEPARATOR.join(named) + check.MORE_ITEMS.format(more=len(rest), path=run.path)
    reason = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_OPEN_REASON.format(
        repo=run.repo, count=len(named) + len(rest), items=shown, path=run.path
    )
    assert run.refusal() == (check.DENY, reason)


def test_control_an_item_exactly_the_clip_width_is_shown_whole() -> None:
    item = generated.lowercase_token(check.ITEM_CLIP)
    assert check.item_summary([item], word()) == item


def test_must_cut_an_item_past_the_clip_width_to_that_width_marking_the_cut() -> None:
    kept = generated.lowercase_token(check.ITEM_CLIP - len(check.CLIPPED))
    item = kept + generated.lowercase_token(generated.above(len(check.CLIPPED), check.ITEM_CLIP))
    assert check.item_summary([item], word()) == kept + check.CLIPPED


def test_control_an_open_item_passes_where_open_items_are_allowed() -> None:
    run = launch()
    run.declare({run.repo: [entry(item_text(), False)]})
    assert run.problem(repos=[run.repo], allow_open=True) is None


def test_must_refuse_a_whole_judgment_while_another_keys_item_is_open() -> None:
    run, other = launch(), generated.uppercase_token()
    text = item_text()
    open_items = [text]
    run.declare({run.repo: [entry(item_text(), True)], other: [entry(item, False) for item in open_items]})
    reason = check.GATE_PROTOCOL_HEAD + check.WORK_PRODUCT_OPEN_REASON.format(
        repo=other, count=len(open_items), items=text, path=run.path
    )
    assert run.problem(allow_waiting=False) == (other, reason)


def test_control_another_keys_open_item_leaves_a_repo_s_own_judgment_alone() -> None:
    run = launch()
    run.declare({run.repo: [entry(item_text(), True)], generated.uppercase_token(): [entry(item_text(), False)]})
    assert run.refusal() is None


def test_control_an_empty_declaration_of_a_session_that_edited_no_repo_passes() -> None:
    run = launch()
    run.declare({})
    assert run.problem() is None
