import dataclasses
import types

import pytest

from harness.hooks import coordination, parking_lot_fields, work_product_closure
from harness.hooks import stop_check as gate
from harness.shared import hook_marks, messages, plain_words, stop_tokens, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import REFUSAL_NAMES, Recorder, quiet
from tests.words import line, word

CMDLET_JOIN = "-"


def refused(v: types.SimpleNamespace) -> tuple[str, str]:
    return picks.first(gate.every_refusal(v))


def token_line(token: str, payload: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + payload


def test_no_row_is_listed_twice() -> None:
    assert len(REFUSAL_NAMES) == len(set(REFUSAL_NAMES))


def test_nothing_fired_allows() -> None:
    assert (gate.fired_refusals(quiet()), gate.every_refusal(quiet())) == ([], [])


@pytest.mark.parametrize(
    ("earlier", "later"),
    [
        (gate.WORKSPACE_MISSING, gate.PEER_OWED),
        (gate.UNDONE, gate.HANDOFF_LEFT),
        (gate.TRAILER, gate.SESSION_NAMES),
        (gate.UNPARKED, gate.UNPARKED_ASK),
        (gate.DONE_OPEN, gate.UNACCEPTED),
    ],
)
def test_the_earlier_row_names_the_reason(earlier: str, later: str) -> None:
    fired = gate.fired_refusals(quiet(**{earlier: word(), later: word()}))
    assert (REFUSAL_NAMES.index(earlier) < REFUSAL_NAMES.index(later), fired) == (True, [earlier, later])


def test_the_first_fired_row_builds_the_refusal() -> None:
    problem = word()
    reason, tag = refused(quiet(done_open=problem, unaccepted=word()))
    assert (tag, problem in reason) == (gate.DONE_OPEN_TAG, True)


def listed(v: types.SimpleNamespace) -> tuple[str, str]:
    refusal = gate.listed_refusals(gate.every_refusal(v))
    assert refusal is not None
    return refusal


def test_must_list_every_fired_refusal_with_its_remedy_in_one_refusal() -> None:
    first, second = word(), word()
    reason, tag = listed(quiet(done_open=first, unaccepted=second))
    assert (tag, reason.index(first) < reason.index(second)) == (gate.DONE_OPEN_TAG, True)


def stop_saying(text: str, **fired: object) -> types.SimpleNamespace:
    v = quiet(**fired)
    v.facts = {gate.ASSISTANT_TEXT: text}
    return v


def test_must_list_a_wait_token_requirement_beside_the_fired_refusals() -> None:
    fired, requirement = word(), word()
    v = stop_saying(token_line(stop_tokens.WAITING, word()), done_open=fired)
    reason, tag = gate.refusal_reason(v, None, generic=Recorder((requirement, gate.WAIT_CLAIM)))
    assert (tag, reason.index(fired) < reason.index(requirement)) == (gate.DONE_OPEN_TAG, True)


def test_control_a_plain_no_token_reason_is_not_added_to_the_fired_refusals() -> None:
    v = stop_saying(token_line(stop_tokens.QUEUED, word()), done_open=word())
    assert gate.refusal_reason(v, None, generic=Recorder((word(), None))) == refused(v)


def test_control_a_needed_stop_never_judges_the_wait_requirement() -> None:
    judge = Recorder((word(), gate.WAIT_CLAIM))
    v = stop_saying(token_line(stop_tokens.NEEDED, word()), done_open=word())
    assert (gate.refusal_reason(v, None, generic=judge), judge.asked) == (refused(v), False)


def test_must_refuse_an_unsaved_reason_before_judging_any_refusal() -> None:
    path, judge = word(), Recorder((word(), None))
    v = stop_saying(token_line(stop_tokens.WAITING, word()), done_open=word())
    expected = (gate.refused(gate.PENDING_UNSAVED_REASON, path=path), gate.PENDING_UNSAVED_TAG)
    assert (gate.refusal_reason(v, path, generic=judge), judge.asked) == (expected, False)


def test_control_with_nothing_fired_the_judge_builds_the_refusal() -> None:
    answer = (word(), word())
    v = stop_saying(token_line(stop_tokens.QUEUED, word()))
    assert gate.refusal_reason(v, None, generic=Recorder(answer)) == answer


def prose_ask_in_report(asked: str) -> str | None:
    return gate.prose_operator_ask(line(word(), word()) + plain_words.FULL_STOP + text_lines.LINE_END + asked)


def operator_action(operator_action_member: str = picks.first(gate.OPERATOR_ACTIONS)) -> str:
    return operator_action_member


@pytest.mark.parametrize("operator_action_member", gate.OPERATOR_ACTIONS)
def test_must_find_a_please_ask(operator_action_member: str) -> None:
    asked = line(gate.ASK_PLEASE, operator_action(operator_action_member=operator_action_member), word())
    assert prose_ask_in_report(asked) == asked


@pytest.mark.parametrize("owing_verb", gate.OWING_VERBS)
def test_must_find_a_you_will_need_to_ask(owing_verb: str) -> None:
    owing = (gate.ASKED_SUBJECT, gate.WILL, owing_verb, gate.OWING_LINK)
    asked = line(*owing, operator_action(), word())
    assert prose_ask_in_report(asked) == asked


@pytest.mark.parametrize("owing_verb", gate.OWING_VERBS)
def test_must_find_a_contracted_you_will_need_to_ask(owing_verb: str) -> None:
    owing = (gate.ASKED_SUBJECT + gate.CONTRACTED_WILL, owing_verb, gate.OWING_LINK)
    asked = line(*owing, operator_action(), word())
    assert prose_ask_in_report(asked) == asked


@pytest.mark.parametrize("asking_modal", gate.ASKING_MODALS)
def test_must_find_a_modal_ask(asking_modal: str) -> None:
    asked = line(asking_modal, gate.ASKED_SUBJECT, operator_action(), word())
    assert prose_ask_in_report(asked + stop_tokens.QUESTION_MARK) == asked + stop_tokens.QUESTION_MARK


@pytest.mark.parametrize("bullet_mark", gate.BULLET_MARKS)
@pytest.mark.parametrize("leading_action", gate.LEADING_ACTIONS)
def test_must_find_an_imperative_bullet_ask(bullet_mark: str, leading_action: str) -> None:
    asked = line(bullet_mark, leading_action, word())
    assert prose_ask_in_report(asked) == asked


@pytest.mark.parametrize("leading_action", gate.LEADING_ACTIONS)
def test_control_an_action_that_does_not_open_the_line_is_no_prose_ask(leading_action: str) -> None:
    assert prose_ask_in_report(line(word(), leading_action, word())) is None


def test_control_a_quoted_ask_is_no_prose_ask() -> None:
    quoted = plain_words.DOUBLE_QUOTE + line(gate.ASK_PLEASE, operator_action(), word()) + plain_words.DOUBLE_QUOTE
    assert prose_ask_in_report(line(word(), quoted, word())) is None


def test_control_a_needed_line_is_no_prose_ask() -> None:
    assert prose_ask_in_report(token_line(stop_tokens.NEEDED, line(gate.ASK_PLEASE, operator_action()))) is None


def test_control_a_line_naming_a_parked_question_is_no_prose_ask() -> None:
    parked = parking_lot_fields.QUESTION_LETTER + str(generated.count())
    assert prose_ask_in_report(line(gate.ASK_PLEASE, operator_action(), parked)) is None


@pytest.mark.parametrize("leading_action", gate.LEADING_ACTIONS)
def test_control_a_fenced_command_is_no_prose_ask(leading_action: str) -> None:
    fenced = text_lines.LINE_END.join([plain_words.FENCE, line(leading_action, word()), plain_words.FENCE])
    assert prose_ask_in_report(fenced) is None


@pytest.mark.parametrize("leading_action", gate.LEADING_ACTIONS)
def test_control_a_line_opening_with_a_cmdlet_name_is_no_prose_ask(leading_action: str) -> None:
    cmdlet = leading_action + CMDLET_JOIN + word()
    assert prose_ask_in_report(line(cmdlet, word())) is None


@pytest.mark.parametrize("typed_action", gate.TYPED_ACTIONS)
def test_control_a_typed_action_opening_the_line_is_no_prose_ask(typed_action: str) -> None:
    assert prose_ask_in_report(line(typed_action, word())) is None


@pytest.mark.parametrize("leading_action", gate.LEADING_ACTIONS)
def test_control_a_leading_action_before_a_number_is_no_prose_ask(leading_action: str) -> None:
    assert prose_ask_in_report(line(leading_action, str(generated.number()))) is None


def test_must_refuse_a_prose_ask_naming_the_park_then_needed_remedy() -> None:
    asked = word()
    assert listed(quiet(prose_ask=asked)) == (gate.refused(gate.PROSE_ASK_REASON, line=asked), gate.PROSE_ASK_TAG)


def test_control_a_single_fired_refusal_is_returned_unchanged() -> None:
    v = quiet(done_open=word())
    assert gate.listed_refusals(gate.every_refusal(v)) == refused(v)


def test_must_show_every_fired_refusal_in_the_one_line_view() -> None:
    reason, _ = listed(quiet(trailer=True, commit_ask=True))
    shown = gate.unearned_text(reason, None, reason_file=word())
    first = gate.first_sentence(gate.said(gate.COMMIT_ASK_REASON))
    second = gate.first_sentence(gate.said(gate.TRAILER_REASON))
    assert (first in shown, second in shown) == (True, True)


def test_control_one_refusal_holding_a_numbered_list_shows_one_line() -> None:
    items = [
        gate.LISTED_ITEM.format(number=gate.FIRST_LISTED, item=word()),
        gate.LISTED_ITEM.format(number=generated.count(), item=word()),
    ]
    body = word() + plain_words.FULL_STOP + text_lines.LINE_END + text_lines.LINE_END.join(items)
    shown = gate.unearned_text(hook_marks.STOP_HOOK_MARK + plain_words.SPACE + body, None, reason_file=word())
    assert text_lines.LINE_END not in shown


def test_control_one_refusal_shows_only_its_first_sentence() -> None:
    reason, _ = refused(quiet(trailer=True))
    assert text_lines.LINE_END not in gate.unearned_text(reason, None, reason_file=word())


def test_must_show_the_next_item_and_the_operators_direction_in_the_one_line_view() -> None:
    item, words = word(), word()
    action = gate.next_item_text(item, gate.said(gate.APPROVED_BY_WORDS, words=words))
    shown = gate.unearned_text(gate.refused(gate.GATE_REASON, action=action), None, reason_file=word())
    assert (item in shown, words in shown, text_lines.LINE_END in shown) == (True, True, False)


def test_control_a_refusal_naming_no_next_step_shows_none() -> None:
    shown = gate.unearned_text(gate.refused(gate.GATE_REASON), None, reason_file=word())
    assert gate.said(gate.NEXT_ITEM_LEAD) not in shown


@pytest.mark.parametrize("handoff_token", stop_tokens.HANDOFF_TOKENS)
def test_must_show_the_exact_line_an_unnamed_peer_refusal_asks_for(handoff_token: str) -> None:
    peer = generated.session_id()
    handoff = work_product_closure.HANDOFF_LINE.format(token=handoff_token, payload=word())
    standing = work_product_closure.standing_reason([(word(), peer)], handoff=True, line=handoff)
    shown = gate.unearned_text(gate.rendered(standing), handoff, reason_file=word())
    named = messages.render(messages.text(work_product_closure.PEER_NAMED_SUFFIX, peers=peer), {})
    assert work_product_closure.WRITE_THIS_LINE + handoff + named in shown


def test_a_master_push_names_its_questions() -> None:
    ids = [parking_lot_fields.QUESTION_LETTER + str(generated.count())]
    reason, tag = refused(quiet(unpushed=ids))
    assert (tag, picks.first(ids) in reason) == (gate.MASTER_PUSH, True)


def test_a_master_idle_with_open_audit_rows_names_each_row() -> None:
    row = word()
    reason, tag = refused(quiet(idle_audits=[row]))
    assert (tag, row in reason) == (gate.IDLE_AUDITS, True)


def test_control_a_master_idle_with_nothing_open_is_no_audit_refusal() -> None:
    assert gate.IDLE_AUDITS_2 not in gate.fired_refusals(quiet(idle_audits=[]))


@dataclasses.dataclass
class PageRecorders:
    goal: Recorder = dataclasses.field(default_factory=lambda: Recorder(False))
    parked: Recorder = dataclasses.field(default_factory=lambda: Recorder(False))
    needed: Recorder = dataclasses.field(default_factory=Recorder)
    told: Recorder = dataclasses.field(default_factory=lambda: Recorder(False))

    def checks(self) -> gate.PageChecks:
        return gate.PageChecks(
            asks_for_the_goal=self.goal,
            is_parked=self.parked,
            unparked_needed=self.needed,
            told_to_end_on_needed=self.told,
        )


def parked_vetoes(
    signal: str, page: PageRecorders, require_parked: bool = True, waiting: bool = False
) -> types.SimpleNamespace:
    return gate.parked_question_vetoes(
        word(), signal, handle.named(word()), word(), word(), False, waiting, require_parked, pages=page.checks()
    )


def test_no_parking_runs_no_page_check() -> None:
    page = PageRecorders()
    found = parked_vetoes(gate.QUESTION_SIGNAL, page, require_parked=False)
    assert (found.unparked, found.unparked_ask, found.prose_ask, page.parked.asked) == (False, None, None, False)


def test_a_question_for_the_goal_is_exempt_from_parking() -> None:
    page = PageRecorders(goal=Recorder(True))
    found = parked_vetoes(gate.QUESTION_SIGNAL, page)
    assert (found.unparked, page.parked.asked) == (False, False)


def test_a_recorded_wait_skips_the_needed_check() -> None:
    page = PageRecorders()
    parked_vetoes(gate.BLOCKER_SIGNAL, page, waiting=True)
    assert page.needed.asked is False


def test_control_with_no_recorded_wait_the_needed_check_runs() -> None:
    page = PageRecorders()
    parked_vetoes(gate.BLOCKER_SIGNAL, page)
    assert page.needed.asked is True


def test_an_unparked_closing_question_is_refused() -> None:
    assert parked_vetoes(gate.QUESTION_SIGNAL, PageRecorders()).unparked is True


def test_control_a_parked_closing_question_is_not_refused() -> None:
    assert parked_vetoes(gate.QUESTION_SIGNAL, PageRecorders(parked=Recorder(True))).unparked is False


def landing(signal: str, commit_ask: bool = False, stale: object = None) -> tuple[str | None, types.SimpleNamespace]:
    checks = gate.LandingChecks(
        commit_ask_without_message=Recorder(commit_ask),
        peer_landing_asked=Recorder(None),
        unlanded_claim_without_fetch=Recorder(stale),
    )
    return gate.landing_claim_vetoes(word(), signal, handle.named(word()), (), landings=checks)


def test_a_commit_ask_without_its_message_refuses_a_queued_stop() -> None:
    signal, found = landing(gate.QUEUED_GATE_SIGNAL, commit_ask=True)
    assert (signal, found.commit_ask) == (None, True)


def test_a_done_claim_is_no_stop_that_cannot_continue() -> None:
    signal, found = landing(gate.WORK_COMPLETE_SIGNAL, commit_ask=True)
    assert (signal, found.commit_ask) == (gate.WORK_COMPLETE_SIGNAL, False)


def test_a_refusal_is_a_stop_that_cannot_continue() -> None:
    signal, _ = landing(gate.REFUSAL_PREFIX + word(), stale=(stop_tokens.QUEUED, word()))
    assert signal is None


def test_control_a_queued_stop_no_landing_check_holds_keeps_its_signal() -> None:
    assert picks.first(landing(gate.QUEUED_GATE_SIGNAL)) == gate.QUEUED_GATE_SIGNAL


@dataclasses.dataclass
class SessionRecorders:
    master: bool = False
    start: Recorder = dataclasses.field(default_factory=lambda: Recorder((False, None)))
    pushes: Recorder = dataclasses.field(default_factory=lambda: Recorder([]))
    audits: Recorder = dataclasses.field(default_factory=lambda: Recorder([]))
    registration: Recorder = dataclasses.field(default_factory=lambda: Recorder((None, None)))

    def checks(self) -> gate.SessionVetoes:
        return gate.SessionVetoes(
            told_to_end_on_needed=Recorder(False),
            start_obligations=self.start,
            unpushed_parked_ids=self.pushes,
            idle_audit_problems=self.audits,
            registration_hold=self.registration,
            undeclared_under_goal=Recorder(False),
            master=self.master,
        )


def obligations(
    signal: str, session: SessionRecorders, board: coordination.Board | Adapters | None = None
) -> types.SimpleNamespace:
    return gate.session_obligation_vetoes(
        word(),
        signal,
        handle.named(word()),
        word(),
        True,
        False,
        False,
        word(),
        word(),
        board or fake_adapters(),
        FakeFiles(),
        vetoes=session.checks(),
    )


def test_the_operator_grant_owes_nothing() -> None:
    session = SessionRecorders()
    obligations(gate.GRANT_SIGNAL, session)
    assert session.start.asked is False


def test_control_a_needed_stop_reads_the_session_start() -> None:
    session = SessionRecorders()
    obligations(gate.BLOCKER_SIGNAL, session)
    assert session.start.asked is True


def test_only_the_master_owes_pushes() -> None:
    session = SessionRecorders()
    found = obligations(gate.BLOCKER_SIGNAL, session)
    assert (found.unpushed, session.pushes.asked) == ([], False)


def test_control_the_master_owes_pushes() -> None:
    session = SessionRecorders(master=True)
    obligations(gate.BLOCKER_SIGNAL, session)
    assert session.pushes.asked is True


def test_a_master_idle_reads_the_open_audit_rows() -> None:
    session = SessionRecorders(master=True)
    obligations(gate.MASTER_IDLE_SIGNAL, session)
    assert session.audits.calls == [session.audits.last_call]


def test_must_read_the_open_audit_rows_for_a_master_needed_stop() -> None:
    session = SessionRecorders(master=True)
    obligations(gate.BLOCKER_SIGNAL, session)
    assert session.audits.calls == [session.audits.last_call]


def test_control_a_master_closing_question_reads_no_audit_rows() -> None:
    session = SessionRecorders(master=True)
    found = obligations(gate.QUESTION_SIGNAL, session)
    assert (found.idle_audits, session.audits.asked) == ([], False)


def test_must_read_the_open_audit_rows_for_a_master_waiting_on_its_own_gate() -> None:
    session = SessionRecorders(master=True)
    obligations(gate.OWN_GATE_SIGNAL, session)
    assert session.audits.calls == [session.audits.last_call]


def test_control_a_waiting_line_from_any_other_session_reads_no_audit_rows() -> None:
    session = SessionRecorders()
    found = obligations(gate.OWN_GATE_SIGNAL, session)
    assert (found.idle_audits, session.audits.asked) == ([], False)


def test_must_hand_the_registration_check_the_board_it_is_given() -> None:
    session, board = SessionRecorders(), fake_adapters()
    obligations(gate.BLOCKER_SIGNAL, session, board)
    assert picks.last(session.registration.args) is board


def test_must_build_the_session_vetoes_from_the_live_checks() -> None:
    built = gate.process_session_vetoes(fake_adapters())
    assert (built.registration_hold, built.master) == (gate.registration_hold, False)
