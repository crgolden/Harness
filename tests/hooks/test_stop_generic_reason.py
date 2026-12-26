import types

from harness.hooks import landing_claims
from harness.hooks import stop_check as check
from harness.shared import plain_words, stop_tokens
from harness.testing import generated
from tests import picks
from tests.fakes import narrowed
from tests.hooks import items_bench
from tests.hooks import test_stop_peer_waits as peer_waits
from tests.hooks import test_stop_queued_gate as queued
from tests.hooks.stop_bench import FakeCadence, Recorder, open_item
from tests.words import folder, word


def pending(held: list[str]) -> str:
    return check.said(check.PENDING_WAIT_ACTION, ids=check.LIST_JOIN.join(held))


def test_must_log_an_untagged_refusal_under_the_unearned_tag() -> None:
    count = generated.number()
    assert check.logged_block_signal(None, count) == check.block_signal(check.UNEARNED_LOG_TAG, count)


def test_control_a_tagged_refusal_logs_under_its_own_tag() -> None:
    tag, count = word() + check.TAG_END, generated.number()
    assert check.logged_block_signal(tag, count) == check.block_signal(tag, count)


def test_must_name_a_refused_wait_claim_and_no_pending_remedy() -> None:
    why, held = word(), [word()]
    reason, _ = check.generic_reason(word(), None, (check.WAITING_TOKEN, why), held)
    assert (why in reason, pending(held) in reason) == (True, False)


def test_must_name_a_refused_wait_claim_ahead_of_the_token_menu() -> None:
    why = word()
    reason, _ = check.generic_reason(word(), None, (check.WAITING_TOKEN, why), [])
    assert reason.index(why) < reason.index(check.said(check.TOKEN_MENU))


def test_must_tag_a_refused_wait_claim_by_its_reason() -> None:
    why = word()
    assert picks.second(check.generic_reason(word(), None, (check.QUEUED_TOKEN, why), [])) == check.wait_claim_tag(why)


def test_must_name_the_token_a_refused_wait_claim_used() -> None:
    reason, _ = check.generic_reason(word(), None, (check.QUEUED_TOKEN, word()), [])
    assert check.QUEUED_TOKEN in reason


def test_must_hand_held_questions_the_pending_remedy() -> None:
    held = [word(), word()]
    reason, tag = check.generic_reason(word(), None, None, held)
    assert (pending(held) in reason, tag) == (True, None)


def test_control_a_next_item_outranks_the_pending_remedy() -> None:
    action, held = word(), [word()]
    reason, _ = check.generic_reason(word(), action, None, held)
    assert (action in reason, pending(held) in reason) == (True, False)


def test_control_nothing_workable_and_nothing_held_keeps_the_plain_reason() -> None:
    assert check.generic_reason(word(), None, None, []) == (check.refused(check.UNEARNED_REASON), None)


def test_must_note_a_near_miss_in_the_head() -> None:
    text = stop_tokens.DONE + stop_tokens.TOKEN_COLON + plain_words.SPACE + word()
    reason, _ = check.generic_reason(text, None, None, [])
    assert narrowed(check.near_miss_note(text), str) in narrowed(reason, str)


def test_must_tell_the_pending_remedy_to_end_on_a_needed_line_naming_the_held_ids() -> None:
    held = [word()]
    assert (landing_claims.NEEDED in pending(held), picks.first(held) in pending(held)) == (True, True)


class Refusing:
    def __init__(self, found: queued.Bench | None = None) -> None:
        self.items = items_bench.Bench()
        self.measured = peer_waits.Bench()
        self.found = found or queued.bench()
        self.loader = Recorder()
        self.readings = check.Readings(cadence_module=self.loader, read_declaration=Recorder(), record=Recorder())

    def stop(self, text: str) -> types.SimpleNamespace:
        decision = check.Decision(
            items=self.items.items,
            queues=self.found.queues,
            waits=queued.waits_of(self.found),
            readings=self.readings,
            peer_waits=self.measured.waits,
        )
        return types.SimpleNamespace(
            facts={check.ASSISTANT_TEXT: text, check.MESSAGED: False, check.MESSAGED_TO: ()},
            transcript=self.items.transcript,
            temp_root=folder(word()),
            hook_workspace=folder(word()),
            slot_directory=folder(word()),
            worktrees=folder(word()),
            decision=decision,
            adapters=None,
            ask_open=True,
        )


def test_must_find_the_next_item_through_the_decisions_items() -> None:
    refusing = Refusing()
    check.generic_refusal(refusing.stop(word()))
    assert refusing.items.transcript in refusing.items.cadence.asked


def test_must_refuse_a_queued_line_through_the_decisions_queues_and_waits() -> None:
    problem = open_item()
    refusing = Refusing(queued.bench(cadence=FakeCadence(holder=word()), declaration=problem))
    tag = picks.second(check.generic_refusal(refusing.stop(queued.queued_line(word()))))
    assert tag == check.wait_claim_tag(
        check.said(check.OPEN_DECLARATION_REASON, file=picks.first(problem), problem=picks.second(problem))
    )


def test_must_refuse_a_queued_line_through_the_decisions_peer_waits() -> None:
    refusing, peer, why = Refusing(), generated.session_id(), word()
    refusing.measured.closure.answer = why
    refusing.measured.item(generated.repo_name(), **peer_waits.peer_wait(peer))
    reason, _ = check.generic_refusal(refusing.stop(queued.queued_line(peer)))
    assert why in reason


def test_must_read_a_refused_waits_state_through_the_decisions_readings() -> None:
    refusing = Refusing()
    check.generic_refusal(refusing.stop(queued.queued_line(word())))
    assert refusing.loader.asked


def test_control_a_stop_claiming_no_wait_reads_no_waits_state() -> None:
    refusing = Refusing()
    check.generic_refusal(refusing.stop(word()))
    assert not refusing.loader.asked
