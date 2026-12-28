import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from harness.hooks import declaration, declaration_fields, parking_lot_fields
from harness.shared import plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.hooks.declaration_bench import (
    approval_of,
    extended,
    parked_id,
    question_id,
    repo_file,
    span,
    words,
)


def with_item(repo: str | None = None, peer: str | None = None) -> tuple[declaration.Doc, str]:
    doc = declaration.empty()
    named = None if peer is not None else [repo_file()]
    item_id = declaration.add(doc, repo or generated.repo_name(), generated.text(), named, peer=peer, baseline=True)
    return doc, item_id


def with_ask() -> tuple[declaration.Doc, str]:
    doc = declaration.empty()
    return doc, declaration.add_ask(doc, generated.text(), None, baseline=True)


def refusal_of(change: Callable[[], object]) -> str:
    with pytest.raises(declaration.DeclarationError) as refused:
        change()
    return str(refused.value)


def acceptance_approval() -> declaration.Approval:
    return approval_of(words(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS))


def test_must_refuse_an_id_the_declaration_does_not_hold() -> None:
    missing = generated.lowercase_token()
    assert refusal_of(lambda: declaration.item(declaration.empty(), missing)) == declaration.NO_SUCH_ITEM_ERROR.format(
        missing
    )


def test_must_add_an_item_that_names_no_file() -> None:
    doc, repo, text = declaration.empty(), generated.repo_name(), generated.text()
    item_id = declaration.add(doc, repo, text, None, baseline=True)
    assert doc[declaration_fields.ITEMS][item_id] == {
        declaration_fields.REPO: repo,
        declaration_fields.TEXT: text,
        declaration.FILES_KEY: [],
        declaration.NEWFILES: [],
        declaration_fields.DONE: False,
        declaration_fields.APPROVAL: None,
        declaration_fields.PEER: None,
        declaration_fields.BASELINE: True,
    }


def test_must_store_an_item_s_text_stripped() -> None:
    doc, text = declaration.empty(), generated.text()
    item_id = declaration.add(
        doc, generated.repo_name(), generated.blank() + text + generated.blank(), None, baseline=True
    )
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT] == text


def test_must_list_an_item_s_files_and_new_files_together_sorted() -> None:
    doc, listed, created = declaration.empty(), repo_file(), repo_file()
    item_id = declaration.add(
        doc, generated.repo_name(), generated.text(), [listed], new_files=[created], baseline=True
    )
    found = doc[declaration_fields.ITEMS][item_id]
    assert (found[declaration.FILES_KEY], found[declaration.NEWFILES]) == (sorted([listed, created]), [created])


def test_must_refuse_an_item_with_blank_text() -> None:
    doc = declaration.empty()
    assert (
        refusal_of(lambda: declaration.add(doc, generated.repo_name(), generated.blank(), None, baseline=True))
        == declaration.NO_TEXT
    )


def test_must_refuse_an_unapproved_item_outside_the_baseline() -> None:
    doc = declaration.empty()
    assert (
        refusal_of(lambda: declaration.add(doc, generated.repo_name(), generated.text(), None))
        == declaration.NEEDS_WORDS
    )


def test_must_refuse_a_standing_item_naming_a_file() -> None:
    doc = declaration.empty()
    assert (
        refusal_of(
            lambda: declaration.add(
                doc, generated.repo_name(), generated.text(), [repo_file()], peer=generated.session_id(), baseline=True
            )
        )
        == declaration.STANDING_NAMES_FILES
    )


def test_control_an_approved_item_carries_its_approval_and_no_baseline_mark() -> None:
    doc, approval = declaration.empty(), approval_of(generated.text())
    item_id = declaration.add(doc, generated.repo_name(), generated.text(), None, approval)
    found = doc[declaration_fields.ITEMS][item_id]
    assert (found[declaration_fields.APPROVAL], declaration_fields.BASELINE in found) == (approval, False)


def test_must_refuse_a_rewording_with_blank_text() -> None:
    doc, item_id = with_item()
    assert refusal_of(lambda: declaration.reword(doc, item_id, generated.blank(), None)) == declaration.NO_TEXT


def gate_word_text(form: str) -> str:
    return plain_words.SPACE.join((generated.text(), form.upper(), generated.text()))


@pytest.mark.parametrize("form", declaration.GATE_WORD_FORMS)
def test_must_refuse_an_added_item_whose_text_names_the_gate(form: str) -> None:
    text = gate_word_text(form)
    assert refusal_of(
        lambda: declaration.add(declaration.empty(), generated.repo_name(), text, None, baseline=True)
    ) == declaration.GATE_WORD_ITEM.format(text)


@pytest.mark.parametrize("form", declaration.GATE_WORD_FORMS)
def test_must_refuse_a_rewording_whose_text_names_the_gate(form: str) -> None:
    doc, item_id = with_item()
    text = gate_word_text(form)
    assert refusal_of(lambda: declaration.reword(doc, item_id, text, None)) == declaration.GATE_WORD_ITEM.format(text)


@pytest.mark.parametrize("form", declaration.GATE_WORD_FORMS)
def test_must_refuse_an_ask_whose_text_names_the_gate(form: str) -> None:
    text = gate_word_text(form)
    assert refusal_of(
        lambda: declaration.add_ask(declaration.empty(), text, None, baseline=True)
    ) == declaration.GATE_WORD_ITEM.format(text)


def test_control_a_rewording_naming_no_gate_keeps_the_new_text() -> None:
    doc, item_id = with_item()
    text = extended(doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT])
    declaration.reword(doc, item_id, text, None)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT] == text


def test_control_the_gate_word_run_into_another_word_is_added() -> None:
    text = generated.lowercase_token() + picks.first(declaration.GATE_WORD_FORMS)
    doc = declaration.empty()
    item_id = declaration.add(doc, generated.repo_name(), text, None, baseline=True)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT] == text


def test_must_replace_the_approval_with_the_one_a_rewording_carries() -> None:
    doc, item_id = with_item()
    approval, old = approval_of(generated.text()), doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT]
    declaration.reword(doc, item_id, extended(old), approval)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.APPROVAL] == approval


def test_must_keep_a_reworded_item_s_approval_when_the_reword_carries_none() -> None:
    doc, approval, old = declaration.empty(), approval_of(generated.text()), generated.text()
    item_id = declaration.add(doc, generated.repo_name(), old, None, approval)
    text = extended(old)
    declaration.reword(doc, item_id, text, None)
    found = doc[declaration_fields.ITEMS][item_id]
    assert (found[declaration_fields.TEXT], found[declaration_fields.APPROVAL]) == (text, approval)


def test_must_refuse_a_rewording_that_loses_a_word_of_the_old_item() -> None:
    doc, item_id = with_item()
    kept, *lost = declaration.words(doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT])
    refused = declaration.REWORD_LOSES_WORDS.format(declaration.LIST_JOIN.join(sorted(lost)))
    assert refusal_of(lambda: declaration.reword(doc, item_id, extended(kept), None)) == refused


def test_must_refuse_a_rewording_that_keeps_a_repeated_word_only_once() -> None:
    word = generated.lowercase_token()
    doc = declaration.empty()
    item_id = declaration.add(doc, generated.repo_name(), plain_words.SPACE.join((word, word)), None, baseline=True)
    refused = declaration.REWORD_LOSES_WORDS.format(word)
    assert refusal_of(lambda: declaration.reword(doc, item_id, extended(word), None)) == refused


def test_control_a_rewording_that_keeps_every_word_in_a_new_order_is_kept() -> None:
    doc, item_id = with_item()
    old = declaration.words(doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT])
    text = extended(plain_words.SPACE.join(reversed(old)))
    declaration.reword(doc, item_id, text, None)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT] == text


def test_must_refuse_an_ask_with_blank_text() -> None:
    doc = declaration.empty()
    assert (
        refusal_of(lambda: declaration.add_ask(doc, generated.blank(), None, baseline=True)) == declaration.ASK_NO_TEXT
    )


def test_must_refuse_an_unapproved_ask_outside_the_baseline() -> None:
    doc = declaration.empty()
    assert refusal_of(lambda: declaration.add_ask(doc, generated.text(), None)) == declaration.ASK_NEEDS_WORDS


def test_must_add_an_ask_tied_to_no_repo() -> None:
    doc, text = declaration.empty(), generated.text()
    ask_id = declaration.add_ask(doc, text, None, baseline=True)
    found = doc[declaration_fields.ITEMS][ask_id]
    assert (found[declaration_fields.REPO], found[declaration_fields.TEXT], found[declaration_fields.BASELINE]) == (
        declaration.ASK_REPO,
        text,
        True,
    )


def test_control_an_approved_ask_carries_no_baseline_mark() -> None:
    doc = declaration.empty()
    ask_id = declaration.add_ask(doc, generated.text(), approval_of(generated.text()))
    assert declaration_fields.BASELINE not in doc[declaration_fields.ITEMS][ask_id]


def test_must_attach_a_repo_s_files_to_an_ask() -> None:
    doc, ask_id = with_ask()
    repo, named = generated.repo_name(), repo_file()
    declaration.attach(doc, ask_id, repo, [named])
    assert doc[declaration_fields.ITEMS][ask_id][declaration.FILES_KEY] == [
        repo + declaration.ASK_FILE_SEPARATOR + named
    ]


def test_must_refuse_to_attach_files_to_a_repo_item() -> None:
    doc, item_id = with_item()
    assert refusal_of(
        lambda: declaration.attach(doc, item_id, generated.repo_name(), [repo_file()])
    ) == declaration.NOT_AN_ASK.format(item_id)


def test_must_refuse_an_attach_naming_no_file() -> None:
    doc, ask_id = with_ask()
    assert (
        refusal_of(lambda: declaration.attach(doc, ask_id, generated.repo_name(), [generated.blank()]))
        == declaration.ATTACH_NAMES_NOTHING
    )


def test_must_read_an_ask_s_attached_files_by_repo() -> None:
    doc, ask_id = with_ask()
    repo, first, second = generated.repo_name(), repo_file(), repo_file()
    declaration.attach(doc, ask_id, repo, [first, second])
    assert declaration.ask_files(doc[declaration_fields.ITEMS][ask_id]) == {repo: sorted([first, second])}


def test_must_refuse_a_file_on_a_standing_item() -> None:
    doc, item_id = with_item(peer=generated.session_id())
    assert refusal_of(lambda: declaration.set_files(doc, item_id, [repo_file()])) == declaration.STANDING_EDITS_NO_FILE


def test_must_mark_a_file_a_files_change_creates_as_new() -> None:
    doc, item_id = with_item()
    created = repo_file()
    declaration.set_files(doc, item_id, None, [created])
    assert doc[declaration_fields.ITEMS][item_id][declaration.NEWFILES] == [created]


def test_must_add_a_named_file_and_keep_the_files_already_listed() -> None:
    doc, item_id = with_item()
    listed, added = picks.first(doc[declaration_fields.ITEMS][item_id][declaration.FILES_KEY]), repo_file()
    declaration.set_files(doc, item_id, [added])
    assert doc[declaration_fields.ITEMS][item_id][declaration.FILES_KEY] == sorted([listed, added])


def test_must_drop_only_the_file_a_drop_names() -> None:
    doc, item_id = with_item()
    listed, created = picks.first(doc[declaration_fields.ITEMS][item_id][declaration.FILES_KEY]), repo_file()
    declaration.set_files(doc, item_id, None, [created])
    declaration.set_files(doc, item_id, None, None, [created])
    found = doc[declaration_fields.ITEMS][item_id]
    assert (found[declaration.FILES_KEY], found[declaration.NEWFILES]) == ([listed], [])


def test_must_drop_the_last_file_of_an_item() -> None:
    doc, item_id = with_item()
    listed = picks.first(doc[declaration_fields.ITEMS][item_id][declaration.FILES_KEY])
    declaration.set_files(doc, item_id, None, None, [listed])
    assert doc[declaration_fields.ITEMS][item_id][declaration.FILES_KEY] == []


def test_must_refuse_a_drop_naming_a_file_the_item_does_not_list() -> None:
    doc, item_id = with_item()
    other = repo_file()
    assert refusal_of(
        lambda: declaration.set_files(doc, item_id, None, None, [other])
    ) == declaration.NO_FILE_TO_DROP.format(item_id, other)


def test_must_refuse_a_files_change_naming_nothing_to_add_or_drop() -> None:
    doc, item_id = with_item()
    assert refusal_of(lambda: declaration.set_files(doc, item_id, None)) == declaration.FILES_NAME_NOTHING


def test_must_reopen_an_item_marked_not_done() -> None:
    doc, item_id = with_item()
    declaration.set_done(doc, item_id)
    declaration.set_done(doc, item_id, False)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.DONE] is False


def test_control_an_item_marked_done_reads_done() -> None:
    doc, item_id = with_item()
    declaration.set_done(doc, item_id)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.DONE] is True


def test_must_clear_a_pending_question() -> None:
    doc, item_id = with_item()
    declaration.set_pending(doc, item_id, parked_id())
    declaration.set_pending(doc, item_id, None)
    assert declaration_fields.PENDING not in doc[declaration_fields.ITEMS][item_id]


def test_control_a_parked_question_id_is_stored_as_pending() -> None:
    doc, item_id = with_item()
    waiting = parked_id()
    declaration.set_pending(doc, item_id, waiting)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.PENDING] == waiting


def test_must_refuse_a_pending_that_names_no_question() -> None:
    doc, item_id = with_item()
    named = generated.text()
    assert refusal_of(lambda: declaration.set_pending(doc, item_id, named)) == declaration.NOT_A_PARKED_ID.format(named)


def test_must_refuse_a_link_field_it_does_not_know() -> None:
    doc, item_id = with_item()
    unknown = generated.lowercase_token()
    assert refusal_of(
        lambda: declaration.set_link(doc, item_id, {unknown: generated.text()})
    ) == declaration.NOT_A_LINK_FIELD_ERROR.format(unknown)


def test_must_store_an_until_link() -> None:
    doc, item_id = with_item()
    quote = words(declaration.SLUG_WORDS)
    declaration.set_link(doc, item_id, {declaration_fields.UNTIL: quote})
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.UNTIL] == quote


def test_must_remove_a_link_given_as_none() -> None:
    doc, item_id = with_item()
    declaration.set_link(doc, item_id, {declaration_fields.AFTER: words(declaration.SLUG_WORDS)})
    declaration.set_link(doc, item_id, {declaration_fields.AFTER: None})
    assert declaration_fields.AFTER not in doc[declaration_fields.ITEMS][item_id]


def test_must_refuse_a_wait_naming_no_files_or_handoff() -> None:
    doc, item_id = with_item()
    assert (
        refusal_of(lambda: declaration.set_link(doc, item_id, {}, {declaration_fields.PEER: generated.session_id()}))
        == declaration.WAIT_INCOMPLETE
    )


def test_must_refuse_a_wait_naming_no_peer() -> None:
    doc, item_id = with_item()
    assert (
        refusal_of(lambda: declaration.set_link(doc, item_id, {}, {declaration.FILES_KEY: [repo_file()]}))
        == declaration.WAIT_INCOMPLETE
    )


def test_must_refuse_a_wait_naming_both_files_and_a_handoff() -> None:
    doc, item_id = with_item()
    wait = {
        declaration_fields.PEER: generated.session_id(),
        declaration.FILES_KEY: [repo_file()],
        declaration_fields.HANDOFF: generated.lowercase_token(),
    }
    assert refusal_of(lambda: declaration.set_link(doc, item_id, {}, wait)) == declaration.WAIT_BOTH


def test_control_a_wait_on_a_handoff_row_is_stored() -> None:
    doc, item_id = with_item()
    wait = {declaration_fields.PEER: generated.session_id(), declaration_fields.HANDOFF: generated.lowercase_token()}
    declaration.set_link(doc, item_id, {}, wait)
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.WAITS_ON] == wait


def test_must_clear_a_wait_whose_peer_has_finished() -> None:
    doc, item_id = with_item()
    wait = {declaration_fields.PEER: generated.session_id(), declaration.FILES_KEY: [repo_file()]}
    declaration.set_link(doc, item_id, {}, wait)
    declaration.set_link(doc, item_id, {}, clear_wait=True)
    assert declaration_fields.WAITS_ON not in doc[declaration_fields.ITEMS][item_id]


def test_control_a_link_without_the_clear_flag_keeps_the_wait() -> None:
    doc, item_id = with_item()
    wait = {declaration_fields.PEER: generated.session_id(), declaration.FILES_KEY: [repo_file()]}
    declaration.set_link(doc, item_id, {}, wait)
    declaration.set_link(doc, item_id, {declaration_fields.AFTER: None})
    assert doc[declaration_fields.ITEMS][item_id][declaration_fields.WAITS_ON] == wait


def test_must_refuse_an_acceptance_check_with_no_approval() -> None:
    doc = declaration.empty()
    assert refusal_of(
        lambda: declaration.accept(
            doc, generated.text(), [generated.lowercase_token()], generated.lowercase_token(), None
        )
    ) == declaration.ACCEPTANCE_FEW_WORDS.format(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS)


def test_must_refuse_an_acceptance_check_quoting_one_word_too_few() -> None:
    *short, _ = words(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS).split()
    doc, approval = declaration.empty(), approval_of(plain_words.SPACE.join(short))
    assert refusal_of(
        lambda: declaration.accept(
            doc, generated.text(), [generated.lowercase_token()], generated.lowercase_token(), approval
        )
    ) == declaration.ACCEPTANCE_FEW_WORDS.format(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS)


def test_must_refuse_an_acceptance_check_with_no_command() -> None:
    doc = declaration.empty()
    assert (
        refusal_of(
            lambda: declaration.accept(doc, generated.text(), [], generated.lowercase_token(), acceptance_approval())
        )
        == declaration.ACCEPTANCE_INCOMPLETE
    )


def test_must_refuse_an_acceptance_check_with_an_invalid_pattern() -> None:
    doc, pattern = declaration.empty(), generated.lowercase_token() + picks.last(declaration.ACCEPTANCE_BAD_PATTERN)
    given = generated.text()
    given_2 = [generated.lowercase_token()]
    given_3 = acceptance_approval()
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.accept(doc, given, given_2, pattern, given_3)
    assert isinstance(refused.value.__cause__, re.error)
    assert str(refused.value) == declaration.ACCEPTANCE_BAD_PATTERN.format(refused.value.__cause__)


def test_must_refuse_a_second_acceptance_check_of_the_same_name() -> None:
    doc, check, approval = declaration.empty(), generated.text(), acceptance_approval()
    declaration.accept(doc, check, [generated.lowercase_token()], generated.lowercase_token(), approval)
    assert refusal_of(
        lambda: declaration.accept(doc, check, [generated.lowercase_token()], generated.lowercase_token(), approval)
    ) == declaration.ACCEPTANCE_EXISTS.format(check)


def test_must_refuse_an_acceptance_check_named_as_an_item_s_id() -> None:
    doc, item_id = with_item()
    assert refusal_of(
        lambda: declaration.accept(
            doc,
            generated.blank() + item_id,
            [generated.lowercase_token()],
            generated.lowercase_token(),
            acceptance_approval(),
        )
    ) == declaration.ACCEPTANCE_NAMES_ITEM.format(item_id)


def test_must_never_give_an_item_the_name_of_an_acceptance_check() -> None:
    doc, repo, text = declaration.empty(), generated.repo_name(), generated.text()
    taken = declaration.new_id(doc, repo, text)
    declaration.accept(doc, taken, [generated.lowercase_token()], generated.lowercase_token(), acceptance_approval())
    assert declaration.new_id(doc, repo, text) != taken


def test_control_an_acceptance_check_is_stored_under_its_stripped_name() -> None:
    doc, check, command, expect, approval = (
        declaration.empty(),
        generated.text(),
        [generated.lowercase_token()],
        generated.lowercase_token(),
        acceptance_approval(),
    )
    assert declaration.accept(doc, generated.blank() + check, command, expect, approval) == check
    assert doc[declaration_fields.ACCEPTANCE] == [
        {
            declaration_fields.CHECK: check,
            declaration_fields.EVENT_COMMAND: command,
            declaration_fields.EXPECT: expect,
            declaration_fields.APPROVAL: approval,
        }
    ]


def test_must_refuse_a_drop_with_no_approval() -> None:
    doc, item_id = with_item()
    assert refusal_of(lambda: declaration.drop(doc, item_id, None)) == declaration.DROP_NEEDS_WORDS


def directed_by(message_id: str, at: datetime) -> dict[str, Any]:
    return {
        declaration_fields.TEXT: generated.text(),
        declaration_fields.APPROVAL: {
            declaration_fields.WORDS: generated.text(),
            declaration.MESSAGEID: message_id,
            declaration_fields.EVENT_AT: at.isoformat(),
        },
    }


def quoted_at(said: str, message_id: str, at: datetime) -> declaration.Approval:
    return {
        declaration_fields.WORDS: said,
        declaration.MESSAGEID: message_id,
        declaration_fields.EVENT_AT: at.isoformat(),
    }


def logged_event(item_id: str, command: str, at: datetime) -> dict[str, Any]:
    return {
        declaration_fields.ID: item_id,
        declaration_fields.EVENT_COMMAND: command,
        declaration_fields.EVENT_AT: at.isoformat(),
    }


def test_must_refuse_a_drop_replaying_the_dropped_pester_unit_item_s_own_message() -> None:
    message_id, at = generated.lowercase_token(), datetime.now(UTC)
    found = directed_by(message_id, at)
    problem = declaration.withdrawal_problem(found, quoted_at(generated.text(), message_id, at), at)
    assert problem == declaration.DROP_SAME_MESSAGE.format(message_id)


def test_must_refuse_a_drop_quoting_the_directing_message_under_a_later_moment() -> None:
    message_id, at, later = generated.lowercase_token(), datetime.now(UTC), datetime.now(UTC) + span()
    problem = declaration.withdrawal_problem(
        directed_by(message_id, at), quoted_at(generated.text(), message_id, later), at
    )
    assert problem == declaration.DROP_SAME_MESSAGE.format(message_id)


def test_control_a_newer_pinned_goal_drops_an_item_an_earlier_goal_approved() -> None:
    at, newer = datetime.now(UTC), datetime.now(UTC) + span()
    found = directed_by(declaration.GOAL_MESSAGE_ID, at)
    approval = quoted_at(generated.text(), declaration.GOAL_MESSAGE_ID, newer)
    assert declaration.withdrawal_problem(found, approval, at) is None


def test_must_refuse_a_drop_quoting_a_message_older_than_the_direction() -> None:
    at, older = datetime.now(UTC), datetime.now(UTC) - span()
    approval = quoted_at(generated.text(), generated.lowercase_token(), older)
    problem = declaration.withdrawal_problem(directed_by(generated.lowercase_token(), at), approval, at)
    assert problem == declaration.DROP_NOT_NEWER.format(at.isoformat(), older.isoformat())


def test_control_a_newer_message_drops_the_item_whatever_its_words() -> None:
    at, newer = datetime.now(UTC), datetime.now(UTC) + span()
    approval = quoted_at(generated.text(), generated.lowercase_token(), newer)
    assert declaration.withdrawal_problem(directed_by(generated.lowercase_token(), at), approval, at) is None


def test_control_a_newer_answer_withdrawing_the_item_drops_it() -> None:
    at, newer = datetime.now(UTC), datetime.now(UTC) + span()
    approval = {parking_lot_fields.QUESTION: parked_id(), parking_lot_fields.ANSWERED_AT: newer.isoformat()}
    assert declaration.withdrawal_problem(directed_by(generated.lowercase_token(), at), approval, at) is None


def test_must_take_a_baseline_item_s_direction_from_its_newest_add_or_reword() -> None:
    item_id, added, reworded = generated.lowercase_token(), datetime.now(UTC), datetime.now(UTC) + span()
    logged = [
        logged_event(item_id, declaration_fields.ADD, added),
        logged_event(item_id, declaration.REWORD, reworded),
        logged_event(item_id, declaration.DONE_COMMAND, reworded + span()),
        logged_event(generated.lowercase_token(), declaration.REWORD, reworded + span()),
    ]
    found = {declaration_fields.TEXT: generated.text(), declaration_fields.APPROVAL: None}
    assert declaration.directed_at(found, item_id, logged) == reworded


def test_must_move_a_dropped_item_with_its_approval() -> None:
    doc, item_id = with_item()
    approval = approval_of(generated.text())
    declaration.drop(doc, item_id, approval)
    dropped = doc[declaration_fields.DROPPED][item_id][declaration.DROP_APPROVAL]
    assert (item_id in doc[declaration_fields.ITEMS], dropped) == (False, approval)


def test_must_refuse_a_deferral_with_no_reason() -> None:
    doc = declaration.empty()
    assert (
        refusal_of(lambda: declaration.defer(doc, generated.lowercase_token(), generated.blank()))
        == declaration.DEFER_INCOMPLETE
    )


def test_must_keep_only_the_newest_reason_for_a_key_deferred_again() -> None:
    doc, key, newer = declaration.empty(), generated.lowercase_token(), generated.text()
    declaration.defer(doc, key, generated.text())
    declaration.defer(doc, key, newer)
    assert doc[declaration.DEFERRED] == [{declaration.KEY: key, declaration.REASON: newer}]


def test_must_remove_only_the_undeferred_key() -> None:
    doc, removed, kept, reason = (
        declaration.empty(),
        generated.lowercase_token(),
        generated.lowercase_token(),
        generated.text(),
    )
    declaration.defer(doc, removed, generated.text())
    declaration.defer(doc, kept, reason)
    declaration.undefer(doc, removed)
    assert doc[declaration.DEFERRED] == [{declaration.KEY: kept, declaration.REASON: reason}]


def test_must_refuse_to_undefer_a_key_with_no_deferral() -> None:
    doc, missing = declaration.empty(), generated.lowercase_token()
    declaration.defer(doc, generated.lowercase_token(), generated.text())
    assert refusal_of(lambda: declaration.undefer(doc, missing)) == declaration.NO_DEFERRAL.format(missing)


def test_must_list_a_wait_on_a_peer_and_the_standing_items_last() -> None:
    doc = declaration.empty()
    standing_repo, standing_text, repo, text, peer = (
        generated.repo_name(),
        generated.text(),
        generated.repo_name(),
        generated.text(),
        generated.session_id(),
    )
    standing = declaration.add(doc, standing_repo, standing_text, None, peer=generated.session_id(), baseline=True)
    waiting = declaration.add(doc, repo, text, None, baseline=True)
    declaration.set_link(
        doc, waiting, {}, {declaration_fields.PEER: peer, declaration_fields.HANDOFF: generated.lowercase_token()}
    )
    assert declaration.open_items(doc) == text_lines.LINE_END.join(
        [
            declaration.OPEN_LINE.format(waiting, repo, declaration.WAITS_ON_LINE.format(peer), text),
            declaration.OPEN_LINE.format(standing, standing_repo, declaration.NO_WAIT, standing_text),
        ]
    )


def test_must_list_an_open_item_s_pending_question_and_leave_out_a_done_one() -> None:
    doc, item_id = with_item()
    done_id = declaration.add(doc, generated.repo_name(), generated.text(), None, baseline=True)
    declaration.set_done(doc, done_id)
    waiting = parked_id()
    declaration.set_pending(doc, item_id, waiting)
    found = doc[declaration_fields.ITEMS][item_id]
    assert declaration.open_items(doc) == declaration.OPEN_LINE.format(
        item_id, found[declaration_fields.REPO], waiting, found[declaration_fields.TEXT]
    )


def test_must_cut_an_open_item_s_text_to_its_width_on_one_line() -> None:
    doc = declaration.empty()
    repo, first, second = (
        generated.repo_name(),
        generated.lowercase_token(),
        generated.lowercase_token(declaration.OPEN_TEXT_CHARS),
    )
    item_id = declaration.add(doc, repo, first + text_lines.LINE_END + second, None, baseline=True)
    cut = (first + plain_words.SPACE + second)[: declaration.OPEN_TEXT_CHARS]
    assert declaration.open_items(doc) == declaration.OPEN_LINE.format(item_id, repo, declaration.NO_WAIT, cut)


def test_control_an_empty_declaration_lists_none() -> None:
    assert declaration.open_items(declaration.empty()) == declaration.NO_OPEN_ITEMS


def test_must_show_a_repo_item_with_its_quoted_words_as_approval() -> None:
    doc, repo, text, named, said = (
        declaration.empty(),
        generated.repo_name(),
        generated.text(),
        repo_file(),
        generated.text(),
    )
    item_id = declaration.add(doc, repo, text, [named], approval_of(said))
    assert declaration.view(doc)[declaration_fields.REPOS] == {
        repo: [
            {
                declaration_fields.ID: item_id,
                declaration_fields.ITEM: text,
                declaration_fields.NAMED: declaration.BACKTICK + named + declaration.BACKTICK,
                declaration_fields.DONE: False,
                declaration.FILES_KEY: [named],
                declaration.NEWFILES: [],
                declaration_fields.APPROVAL: said,
            }
        ]
    }


def test_must_show_a_page_approval_as_approved_by() -> None:
    doc, repo, asked = declaration.empty(), generated.repo_name(), parked_id()
    declaration.add(
        doc,
        repo,
        generated.text(),
        None,
        {parking_lot_fields.QUESTION: asked, parking_lot_fields.ANSWERED_AT: generated.lowercase_token()},
    )
    assert picks.first(declaration.view(doc)[declaration_fields.REPOS][repo])[declaration_fields.APPROVED_BY] == asked


def test_must_show_an_item_s_links_and_baseline_mark() -> None:
    doc, item_id = with_item()
    quote, waiting = words(declaration.SLUG_WORDS), parked_id()
    declaration.set_link(doc, item_id, {declaration_fields.UNTIL: quote})
    declaration.set_pending(doc, item_id, waiting)
    shown = picks.first(next(iter(declaration.view(doc)[declaration_fields.REPOS].values())))
    assert (shown[declaration_fields.UNTIL], shown[declaration_fields.PENDING], shown[declaration_fields.BASELINE]) == (
        quote,
        waiting,
        True,
    )


def test_must_show_a_standing_item_under_standing_and_not_under_its_repo() -> None:
    peer = generated.session_id()
    doc, item_id = with_item(peer=peer)
    shown = declaration.view(doc)
    standing = shown[declaration_fields.STANDING]
    assert (
        [entry[declaration_fields.ID] for entry in standing],
        picks.first(standing)[declaration_fields.PEER],
        shown[declaration_fields.REPOS],
    ) == (
        [item_id],
        peer,
        {},
    )


def test_must_show_an_item_tied_to_no_repo_among_the_asks() -> None:
    doc, ask_id = with_ask()
    found = doc[declaration_fields.ITEMS][ask_id]
    assert declaration.view(doc)[declaration_fields.ASKS] == [
        {
            declaration_fields.ID: ask_id,
            declaration_fields.ITEM: found[declaration_fields.TEXT],
            declaration_fields.DONE: False,
        }
    ]


def test_must_show_an_ask_s_attached_files_under_each_repo_naming_only_those_files() -> None:
    doc = declaration.empty()
    named_in_text = repo_file()
    ask_id = declaration.add_ask(doc, generated.text() + plain_words.SPACE + named_in_text, None, baseline=True)
    repo, attached = generated.repo_name(), repo_file()
    declaration.attach(doc, ask_id, repo, [attached])
    entry = picks.first(declaration.view(doc)[declaration_fields.REPOS][repo])
    assert (entry[declaration_fields.ID], entry[declaration.FILES_KEY], entry[declaration_fields.NAMED]) == (
        ask_id,
        [attached],
        declaration.BACKTICK + attached + declaration.BACKTICK,
    )


def test_must_name_the_files_a_repo_item_s_text_names_beside_its_listed_files() -> None:
    doc, listed, in_text = declaration.empty(), repo_file(), repo_file()
    item_id = declaration.add(
        doc, generated.repo_name(), generated.text() + plain_words.SPACE + in_text, [listed], baseline=True
    )
    expected = plain_words.SPACE.join(
        declaration.BACKTICK + name + declaration.BACKTICK for name in sorted([listed, in_text])
    )
    assert declaration.named_text(doc[declaration_fields.ITEMS][item_id]) == expected


def test_must_show_a_dropped_item_with_its_drop_approval() -> None:
    repo, said = generated.repo_name(), generated.text()
    doc, item_id = with_item(repo=repo)
    text = doc[declaration_fields.ITEMS][item_id][declaration_fields.TEXT]
    declaration.drop(doc, item_id, approval_of(said))
    assert declaration.view(doc)[declaration_fields.DROPPED] == {
        repo: [{declaration_fields.ID: item_id, declaration_fields.ITEM: text, declaration_fields.APPROVAL: said}]
    }


def test_must_show_a_dropped_item_approved_by_a_question() -> None:
    repo, asked = generated.repo_name(), question_id()
    doc, item_id = with_item(repo=repo)
    declaration.drop(
        doc, item_id, {parking_lot_fields.QUESTION: asked, parking_lot_fields.ANSWERED_AT: generated.lowercase_token()}
    )
    assert picks.first(declaration.view(doc)[declaration_fields.DROPPED][repo])[declaration_fields.APPROVAL] == asked


def test_must_show_the_deferred_findings() -> None:
    doc, key, reason = declaration.empty(), generated.lowercase_token(), generated.text()
    declaration.defer(doc, key, reason)
    assert declaration.view(doc)[declaration.DEFERRED] == [{declaration.KEY: key, declaration.REASON: reason}]


def test_must_show_an_acceptance_check_with_its_quoted_words() -> None:
    doc, check, command, expect, approval = (
        declaration.empty(),
        generated.text(),
        [generated.lowercase_token()],
        generated.lowercase_token(),
        acceptance_approval(),
    )
    declaration.accept(doc, check, command, expect, approval)
    assert declaration.view(doc)[declaration_fields.ACCEPTANCE] == [
        {
            declaration_fields.CHECK: check,
            declaration_fields.EVENT_COMMAND: command,
            declaration_fields.EXPECT: expect,
            declaration_fields.APPROVAL: approval[declaration_fields.WORDS],
        }
    ]


def test_control_an_empty_declaration_shows_no_deferrals_or_acceptance() -> None:
    assert declaration.view(declaration.empty()) == {
        declaration_fields.REPOS: {},
        declaration_fields.STANDING: [],
        declaration_fields.DROPPED: {},
        declaration_fields.ASKS: [],
    }


def test_control_an_approval_that_is_not_a_mapping_shows_nothing() -> None:
    assert declaration.approval_fields(generated.lowercase_token()) == {}


def test_control_an_approval_with_no_words_and_no_question_shows_nothing() -> None:
    assert declaration.approval_fields({declaration.MESSAGEID: generated.lowercase_token()}) == {}
