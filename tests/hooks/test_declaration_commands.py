import json
import os
from dataclasses import dataclass
from datetime import datetime

import pytest

from harness.hooks import declaration, declaration_fields, operator_approval, parking_lot_fields
from harness.shared import allowed_paths, claude_code_protocol, exit_codes, plain_words, text_lines, workspace_names
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.hooks.declaration_bench import (
    Bench,
    bench,
    extended,
    parked_id,
    question_id,
    quote_of,
    refusal,
    repo_file,
    sentence,
    span,
    withdrawal,
    words,
)
from tests.transcripts import transcript_fixtures


def removal(removal_word: str = picks.first(sorted(declaration.REMOVAL_WORDS))) -> str:
    return removal_word


def negation(negation_word: str = picks.first(sorted(operator_approval.NEGATION_WORDS))) -> str:
    return negation_word


@dataclass(frozen=True)
class Approved:
    item_id: str
    quote: str
    message_id: str
    said_at: str


def approved(place: Bench, *extra: str) -> Approved:
    said, said_at = sentence(), place.later()
    message_id = place.says(said, said_at)
    quote = quote_of(said)
    item_id = place.ok(
        declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, quote, *extra
    )
    return Approved(item_id, quote, message_id, said_at)


def answered(place: Bench) -> tuple[str, str]:
    asked, at = parked_id(), place.later()
    place.answers.append(
        {declaration_fields.ID: asked, parking_lot_fields.ANSWERED_AT: at, parking_lot_fields.ANSWER: generated.text()}
    )
    return asked, at


def test_must_write_an_empty_declaration_on_declare() -> None:
    place = bench()
    code, text = place.run(declaration.DECLARE)
    assert (code, text, place.doc()) == (
        exit_codes.SUCCEEDED,
        declaration.COMMAND_LINE.format(declaration.DECLARE, place.path),
        declaration.empty(),
    )


def test_must_refuse_a_second_declare() -> None:
    place = bench().declared()
    assert place.run(declaration.DECLARE) == refusal(declaration.ALREADY_DECLARED.format(place.path))


def test_must_refuse_a_change_before_declare() -> None:
    place = bench()
    assert place.run(declaration_fields.ADD, generated.repo_name(), generated.text()) == refusal(
        declaration.NOT_DECLARED.format(place.path)
    )


def test_must_print_the_command_and_the_id_it_changed() -> None:
    place, repo, text = bench().declared(), generated.repo_name(), generated.text()
    code, printed = place.run(declaration_fields.ADD, repo, text)
    assert (code, printed) == (
        exit_codes.SUCCEEDED,
        declaration.COMMAND_LINE.format(declaration_fields.ADD, declaration.new_id(declaration.empty(), repo, text)),
    )


def test_must_mark_an_item_added_before_the_operator_writes_again_as_baseline() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    assert place.item(item_id)[declaration_fields.BASELINE] is True


def test_control_an_operator_message_before_the_declare_keeps_the_baseline() -> None:
    place = bench().declared()
    place.says(generated.text(), place.earlier())
    item_id = place.added(generated.repo_name(), generated.text())
    assert place.item(item_id)[declaration_fields.BASELINE] is True


def test_must_refuse_an_unapproved_item_once_the_operator_has_written() -> None:
    place = bench().declared()
    place.says(generated.text())
    assert place.run(declaration_fields.ADD, generated.repo_name(), generated.text()) == refusal(
        declaration.NEEDS_WORDS
    )


def test_must_refuse_an_unapproved_ask_once_the_operator_has_written() -> None:
    place = bench().declared()
    place.says(generated.text())
    assert place.run(declaration_fields.ADD, generated.text()) == refusal(declaration.ASK_NEEDS_WORDS)


def test_must_bind_an_approval_to_the_operator_message_it_quotes() -> None:
    place = bench().declared()
    added = approved(place)
    assert place.item(added.item_id)[declaration_fields.APPROVAL] == {
        declaration_fields.WORDS: added.quote,
        declaration.MESSAGEID: added.message_id,
        declaration_fields.EVENT_AT: added.said_at,
    }


def test_must_refuse_an_approval_no_operator_message_holds() -> None:
    place = bench().declared()
    quote = words(declaration.SLUG_WORDS)
    code, text = place.run(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, quote)
    actual = (code, text)
    assert actual == refusal(declaration.NOT_VERBATIM.format(quote))


def test_must_bind_one_sentence_to_every_item_it_directs() -> None:
    place = bench().declared()
    added = approved(place)
    second = place.ok(
        declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, added.quote
    )
    bound = [
        place.item(item_id)[declaration_fields.APPROVAL][declaration.MESSAGEID] for item_id in (added.item_id, second)
    ]
    assert bound == [added.message_id, added.message_id]


def test_must_refuse_an_ask_whose_message_does_not_ask_for_it() -> None:
    place = bench().declared()
    said, why = sentence(), generated.text()
    place.says(said)
    place.refusal = why
    code, text = place.run(declaration_fields.ADD, generated.text(), declaration.APPROVAL, quote_of(said))
    actual = (code, text)
    assert actual == refusal(declaration.NOT_DIRECTED.format(quote_of(said), why))


def test_control_an_ask_whose_message_asks_for_it_is_added() -> None:
    place = bench().declared()
    said, text = sentence(), generated.text()
    place.says(said)
    ask_id = place.ok(declaration_fields.ADD, text, declaration.APPROVAL, quote_of(said))
    assert place.item(ask_id)[declaration_fields.REPO] == declaration.ASK_REPO


def test_must_refuse_an_add_to_a_repo_whose_message_does_not_direct_it() -> None:
    place = bench().declared()
    said, why = sentence(), generated.text()
    place.says(said)
    place.refusal = why
    actual = place.run(
        declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, quote_of(said)
    )
    assert actual == refusal(declaration.NOT_DIRECTED.format(quote_of(said), why))


def test_control_an_add_to_a_repo_whose_message_directs_it_binds_the_operator_s_words() -> None:
    place = bench().declared()
    added = approved(place)
    assert place.item(added.item_id)[declaration_fields.APPROVAL][declaration_fields.WORDS] == added.quote


def test_must_refuse_a_drop_whose_message_does_not_direct_it() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    said, why = sentence(), generated.text()
    place.says(said)
    place.refusal = why
    actual = place.run(declaration_fields.DROP, item_id, declaration.APPROVAL, quote_of(said))
    assert actual == refusal(declaration.NOT_DIRECTED.format(quote_of(said), why))


def test_control_a_drop_whose_message_directs_it_drops_the_item() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    said = withdrawal()
    place.says(said)
    assert place.run(declaration_fields.DROP, item_id, declaration.APPROVAL, quote_of(said)) == (
        exit_codes.SUCCEEDED,
        declaration.COMMAND_LINE.format(declaration_fields.DROP, item_id),
    )


def test_must_refuse_a_drop_quoting_the_message_that_added_the_item() -> None:
    place = bench().declared()
    added = approved(place)
    actual = place.run(declaration_fields.DROP, added.item_id, declaration.APPROVAL, added.quote)
    assert actual == refusal(declaration.DROP_SAME_MESSAGE.format(added.message_id))


def test_control_a_newer_message_withdrawing_an_added_item_drops_it() -> None:
    place = bench().declared()
    added = approved(place)
    said = withdrawal()
    place.says(said, (datetime.fromisoformat(added.said_at) + span()).isoformat())
    place.ok(declaration_fields.DROP, added.item_id, declaration.APPROVAL, quote_of(said))
    assert added.item_id in place.doc()[declaration_fields.DROPPED]


def advised(place: Bench, at: datetime) -> datetime:
    place.advice = session.AdvisorCall(at, generated.text())
    return at


def test_must_refuse_a_done_after_an_advisor_call_with_no_newer_operator_message() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    called = advised(place, place.now + span())
    refused = declaration.ADVICE_NEEDS_OPERATOR.format(declaration.DONE_COMMAND, called.isoformat())
    assert place.run(declaration.DONE_COMMAND, item_id) == refusal(refused)


def test_must_refuse_a_reword_after_an_advisor_call_with_no_newer_operator_message() -> None:
    place, old = bench().declared(), generated.text()
    item_id = place.added(generated.repo_name(), old)
    called = advised(place, place.now + span())
    refused = declaration.ADVICE_NEEDS_OPERATOR.format(declaration.REWORD, called.isoformat())
    assert place.run(declaration.REWORD, item_id, extended(old)) == refusal(refused)


def test_control_a_done_after_an_operator_message_newer_than_the_advisor_call_is_marked() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    advised(place, place.now)
    place.says(generated.text())
    place.ok(declaration.DONE_COMMAND, item_id)
    assert place.item(item_id)[declaration_fields.DONE] is True


def test_control_an_undo_after_an_advisor_call_needs_no_operator_message() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration.DONE_COMMAND, item_id)
    advised(place, place.now + span())
    place.ok(declaration.DONE_COMMAND, item_id, declaration.UNDO)
    assert place.item(item_id)[declaration_fields.DONE] is False


def test_must_refuse_a_done_when_the_transcript_cannot_be_read_for_advice() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    place.advice = session.Unavailable.STORE
    refused = declaration.ADVICE_UNREAD.format(declaration.DONE_COMMAND, session.Unavailable.STORE.value)
    assert place.run(declaration.DONE_COMMAND, item_id) == refusal(refused)


def test_must_refuse_a_drop_whose_withdrawal_predates_the_advisor_call() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    said, said_at = withdrawal(), place.now + span()
    place.says(said, said_at.isoformat())
    called = advised(place, said_at + span())
    place.says(generated.text(), (called + span()).isoformat())
    refused = declaration.DROP_BEFORE_ADVICE.format(called.isoformat(), said_at.isoformat())
    assert place.run(declaration_fields.DROP, item_id, declaration.APPROVAL, quote_of(said)) == refusal(refused)


def test_must_refuse_a_reword_whose_message_does_not_direct_it() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    said, why = sentence(), generated.text()
    place.says(said)
    place.refusal = why
    actual = place.run(declaration.REWORD, item_id, generated.text(), declaration.APPROVAL, quote_of(said))
    assert actual == refusal(declaration.NOT_DIRECTED.format(quote_of(said), why))


def test_control_a_reword_whose_message_directs_it_rewords_the_item() -> None:
    place, old = bench().declared(), generated.text()
    item_id = place.added(generated.repo_name(), old)
    said, text = sentence(), extended(old)
    place.says(said)
    place.ok(declaration.REWORD, item_id, text, declaration.APPROVAL, quote_of(said))
    assert place.item(item_id)[declaration_fields.TEXT] == text


def test_must_judge_a_drop_by_the_dropped_item_s_text_not_its_id() -> None:
    place = bench().declared()
    text = generated.text()
    item_id = place.added(generated.repo_name(), text)
    said = withdrawal()
    place.says(said)
    place.ok(declaration_fields.DROP, item_id, declaration.APPROVAL, quote_of(said))
    assert set(place.judged) == {text}


def test_control_an_add_is_judged_by_its_own_text() -> None:
    place = bench().declared()
    said, text = sentence(), generated.text()
    place.says(said)
    place.ok(declaration_fields.ADD, generated.repo_name(), text, declaration.APPROVAL, quote_of(said))
    assert set(place.judged) == {text}


def test_control_a_reword_is_judged_by_its_new_text() -> None:
    place, old = bench().declared(), generated.text()
    item_id = place.added(generated.repo_name(), old)
    said, text = sentence(), extended(old)
    place.says(said)
    place.ok(declaration.REWORD, item_id, text, declaration.APPROVAL, quote_of(said))
    assert set(place.judged) == {text}


def test_must_judge_an_add_as_adding_the_change() -> None:
    place = bench().declared()
    said = sentence()
    place.says(said)
    place.ok(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, quote_of(said))
    assert set(place.adding) == {True}


def test_control_a_reword_is_never_judged_as_adding() -> None:
    place, old = bench().declared(), generated.text()
    item_id = place.added(generated.repo_name(), old)
    said = sentence()
    place.says(said)
    place.ok(declaration.REWORD, item_id, extended(old), declaration.APPROVAL, quote_of(said))
    assert set(place.adding) == {False}


def pinned(place: Bench, goal: str) -> None:
    place.goals.append((declaration.GOAL_MESSAGE_ID, place.later(), goal))


@pytest.mark.parametrize("removal_word", sorted(declaration.REMOVAL_WORDS))
def test_must_bind_a_drop_to_a_pinned_goal_that_directs_the_removal(removal_word: str) -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    quote = removal(removal_word=removal_word) + plain_words.SPACE + generated.text()
    pinned(place, generated.text() + plain_words.SPACE + quote)
    place.ok(declaration_fields.DROP, item_id, declaration.APPROVAL, quote)
    drop_approval = place.doc()[declaration_fields.DROPPED][item_id][declaration.DROP_APPROVAL]
    assert drop_approval[declaration.MESSAGEID] == declaration.GOAL_MESSAGE_ID


def test_must_refuse_a_drop_quoting_a_pinned_goal_that_restates_the_work() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    quote = generated.text()
    pinned(place, quote)
    refused = declaration.GOAL_DROP_REFUSAL.format(declaration.LIST_JOIN.join(sorted(declaration.REMOVAL_WORDS)))
    assert place.run(declaration_fields.DROP, item_id, declaration.APPROVAL, quote) == refusal(
        declaration.NOT_DIRECTED.format(quote, refused)
    )


@pytest.mark.parametrize("negation_word", sorted(operator_approval.NEGATION_WORDS))
def test_must_refuse_a_drop_quoting_a_pinned_goal_s_negated_removal(negation_word: str) -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    quote = negation(negation_word=negation_word) + plain_words.SPACE + removal() + plain_words.SPACE + generated.text()
    pinned(place, quote)
    refused = declaration.GOAL_DROP_REFUSAL.format(declaration.LIST_JOIN.join(sorted(declaration.REMOVAL_WORDS)))
    assert place.run(declaration_fields.DROP, item_id, declaration.APPROVAL, quote) == refusal(
        declaration.NOT_DIRECTED.format(quote, refused)
    )


def test_control_a_drop_an_operator_message_holds_binds_to_the_message_over_the_goal() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    quote = removal() + plain_words.SPACE + generated.text()
    pinned(place, quote)
    message_id = place.says(quote)
    place.ok(declaration_fields.DROP, item_id, declaration.APPROVAL, quote)
    drop_approval = place.doc()[declaration_fields.DROPPED][item_id][declaration.DROP_APPROVAL]
    assert drop_approval[declaration.MESSAGEID] == message_id


def test_must_bind_an_add_to_a_pinned_goal_whose_sentence_directs_it() -> None:
    place = bench().declared()
    said = sentence()
    pinned(place, said)
    item_id = place.added(generated.repo_name(), generated.text(), declaration.APPROVAL, quote_of(said))
    assert place.item(item_id)[declaration_fields.APPROVAL][declaration.MESSAGEID] == declaration.GOAL_MESSAGE_ID


def test_must_bind_an_ask_to_a_pinned_goal_whose_sentence_directs_it() -> None:
    place = bench().declared()
    said = sentence()
    pinned(place, said)
    ask_id = place.ok(declaration.ASK, generated.text(), declaration.APPROVAL, quote_of(said))
    assert place.item(ask_id)[declaration_fields.APPROVAL][declaration.MESSAGEID] == declaration.GOAL_MESSAGE_ID


def test_must_refuse_an_add_quoting_a_pinned_goal_that_does_not_direct_it() -> None:
    place = bench().declared()
    said = sentence()
    pinned(place, said)
    place.refusal = generated.text()
    quote = quote_of(said)
    actual = place.run(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, quote)
    assert actual == refusal(declaration.NOT_DIRECTED.format(quote, place.refusal))


def test_control_an_add_an_operator_message_holds_binds_to_the_message_over_the_goal() -> None:
    place = bench().declared()
    said = sentence()
    pinned(place, said)
    message_id = place.says(said)
    item_id = place.added(generated.repo_name(), generated.text(), declaration.APPROVAL, quote_of(said))
    assert place.item(item_id)[declaration_fields.APPROVAL][declaration.MESSAGEID] == message_id


def test_must_refuse_a_reword_quoting_only_a_pinned_goal_naming_what_a_goal_approves() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    said = sentence()
    pinned(place, said)
    quote = quote_of(said)
    refused = declaration.GOAL_APPROVES_NO_OTHER.format(declaration.REWORD)
    assert place.run(declaration.REWORD, item_id, generated.text(), declaration.APPROVAL, quote) == refusal(
        declaration.NOT_DIRECTED.format(quote, refused)
    )


def test_control_words_in_no_message_and_no_goal_are_refused_as_not_verbatim() -> None:
    place = bench().declared()
    pinned(place, sentence())
    quote = quote_of(sentence())
    actual = place.run(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, quote)
    assert actual == refusal(declaration.NOT_VERBATIM.format(quote))


def test_must_bind_an_approved_by_to_an_answer_read_back() -> None:
    place = bench().declared()
    asked, at = answered(place)
    item_id = place.ok(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVED_BY, asked)
    assert place.item(item_id)[declaration_fields.APPROVAL] == {
        parking_lot_fields.QUESTION: asked,
        parking_lot_fields.ANSWERED_AT: at,
    }


def test_must_refuse_an_approved_by_no_answer_was_read_for() -> None:
    place, asked = bench().declared(), parked_id()
    code, text = place.run(
        declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVED_BY, asked
    )
    actual = (code, text)
    assert actual == refusal(declaration.NO_ANSWER.format(asked))


def test_must_refuse_an_approved_by_whose_answer_declines() -> None:
    place = bench().declared()
    asked, _ = answered(place)
    answer = picks.first(place.answers)[parking_lot_fields.ANSWER]
    place.refused.add(answer)
    code, text = place.run(
        declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVED_BY, asked
    )
    actual = (code, text)
    assert actual == refusal(declaration.ANSWER_DECLINES.format(asked, answer))


def test_must_keep_the_id_through_a_rewording() -> None:
    place, old = bench().declared(), generated.text()
    item_id = place.added(generated.repo_name(), old)
    text = extended(old)
    place.ok(declaration.REWORD, item_id, text)
    assert place.item(item_id)[declaration_fields.TEXT] == text


def test_must_replace_the_approval_with_the_words_a_rewording_carries() -> None:
    place = bench().declared()
    added = approved(place)
    said = sentence()
    message_id = place.says(said)
    text = extended(place.item(added.item_id)[declaration_fields.TEXT])
    place.ok(declaration.REWORD, added.item_id, text, declaration.APPROVAL, quote_of(said))
    assert place.item(added.item_id)[declaration_fields.APPROVAL][declaration.MESSAGEID] == message_id


def test_must_attach_a_repo_s_files_to_an_ask() -> None:
    place, repo, named = bench().declared(), generated.repo_name(), repo_file()
    ask_id = place.ok(declaration.ASK, generated.text())
    place.ok(declaration.ATTACH, ask_id, repo, named)
    assert place.item(ask_id)[declaration.FILES_KEY] == [repo + declaration.ASK_FILE_SEPARATOR + named]


def test_control_attach_refuses_a_repo_item() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    code, text = place.run(declaration.ATTACH, item_id, generated.repo_name(), repo_file())
    actual = (code, text)
    assert actual == refusal(declaration.NOT_AN_ASK.format(item_id))


def test_must_change_an_item_s_files_by_their_options() -> None:
    place, listed, created, dropped = bench().declared(), repo_file(), repo_file(), repo_file()
    item_id = place.added(generated.repo_name(), generated.text(), declaration.FILE, dropped)
    place.ok(
        declaration.FILES,
        item_id,
        declaration.FILE,
        listed,
        declaration.NEW_FILE,
        created,
        declaration.DROP_FILE,
        dropped,
    )
    found = place.item(item_id)
    assert (found[declaration.FILES_KEY], found[declaration.NEWFILES]) == (sorted([listed, created]), [created])


def test_must_keep_an_item_s_approval_through_a_files_change() -> None:
    place = bench().declared()
    added = approved(place, declaration.FILE, repo_file())
    before = place.item(added.item_id)[declaration_fields.APPROVAL]
    place.ok(declaration.FILES, added.item_id, declaration.FILE, repo_file())
    assert place.item(added.item_id)[declaration_fields.APPROVAL] == before


def test_must_judge_an_added_item_s_repo_and_files_by_the_shape_judge() -> None:
    place, repo, listed, created = bench().declared(), generated.repo_name(), repo_file(), repo_file()
    place.added(repo, generated.text(), declaration.FILE, listed, declaration.NEW_FILE, created)
    assert place.shapes == [(repo, sorted([listed, created]), {created})]


def test_must_refuse_an_item_the_shape_judge_refuses() -> None:
    place = bench().declared()
    place.shape = generated.text()
    code, text = place.run(
        declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.FILE, repo_file()
    )
    actual = (code, text)
    assert actual == refusal(place.shape)


def test_must_judge_a_files_change_by_the_item_s_own_repo() -> None:
    place, repo, listed = bench().declared(), generated.repo_name(), repo_file()
    item_id = place.added(repo, generated.text())
    place.ok(declaration.FILES, item_id, declaration.FILE, listed)
    assert picks.last(place.shapes) == (repo, [listed], set())


def test_control_a_files_change_that_only_drops_asks_no_shape() -> None:
    place, listed = bench().declared(), repo_file()
    item_id = place.added(generated.repo_name(), generated.text(), declaration.FILE, listed)
    place.ok(declaration.FILES, item_id, declaration.DROP_FILE, listed)
    assert place.shapes == [picks.first(place.shapes)]


def test_control_an_ask_asks_no_shape() -> None:
    place = bench().declared()
    place.ok(declaration_fields.ADD, generated.text())
    assert place.shapes == []


def test_control_a_standing_item_skips_the_shape_judge() -> None:
    place = bench().declared()
    place.shape = generated.text()
    item_id = place.added(generated.repo_name(), generated.text(), declaration.PEER, generated.session_id())
    assert (place.item(item_id)[declaration_fields.PEER] is not None, place.shapes) == (True, [])


def test_must_refuse_a_standing_item_whose_peer_is_the_declaring_session() -> None:
    place = bench().declared()
    own = os.path.basename(place.path)
    code, text = place.run(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.PEER, own)
    actual = (code, text)
    assert actual == refusal(declaration.OWN_PEER.format(own))


def test_control_a_standing_item_watching_another_session_is_added() -> None:
    place, peer = bench().declared(), generated.session_id()
    item_id = place.added(generated.repo_name(), generated.text(), declaration.PEER, peer)
    assert place.item(item_id)[declaration_fields.PEER] == peer


def test_must_refuse_a_pending_on_a_question_this_session_never_parked() -> None:
    place, asked = bench().declared(), parked_id()
    item_id = place.added(generated.repo_name(), generated.text())
    assert place.run(declaration_fields.PENDING, item_id, asked) == refusal(declaration.NOT_PARKED_HERE.format(asked))


def test_control_a_pending_on_a_parked_question_is_stored() -> None:
    place, asked = bench().declared(), parked_id()
    place.parked.add(asked)
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration_fields.PENDING, item_id, asked)
    assert place.item(item_id)[declaration_fields.PENDING] == asked


def test_must_clear_a_pending_question_named_by_no_id() -> None:
    place, asked = bench().declared(), parked_id()
    place.parked.add(asked)
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration_fields.PENDING, item_id, asked)
    place.ok(declaration_fields.PENDING, item_id)
    assert declaration_fields.PENDING not in place.item(item_id)


def waited(place: Bench, peer: str, named: str) -> str:
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration_fields.LINK, item_id, declaration.WAITS_ON_PEER, peer, declaration.WAITS_ON_FILE, named)
    return item_id


def test_must_store_a_wait_on_a_peer_s_files() -> None:
    place, peer, named = bench().declared(), generated.session_id(), repo_file()
    item_id = waited(place, peer, named)
    assert place.item(item_id)[declaration_fields.WAITS_ON] == {
        declaration_fields.PEER: peer,
        declaration.FILES_KEY: [named],
    }


def test_must_store_a_wait_on_a_peer_s_handoff_row() -> None:
    place, peer, row = bench().declared(), generated.session_id(), generated.lowercase_token()
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration_fields.LINK, item_id, declaration.WAITS_ON_PEER, peer, declaration.WAITS_ON_HANDOFF, row)
    assert place.item(item_id)[declaration_fields.WAITS_ON] == {
        declaration_fields.PEER: peer,
        declaration_fields.HANDOFF: row,
    }


def test_must_register_a_wait_for_the_peer_it_waits_on() -> None:
    place, peer, named, session = bench(), generated.session_id(), repo_file(), generated.session_id()
    place.environ[claude_code_protocol.SESSION_ENV] = session
    place.declared()
    waited(place, peer, named)
    assert place.registered == [(session, peer, [named])]


def test_control_a_wait_set_outside_a_session_registers_nothing() -> None:
    place = bench().declared()
    waited(place, generated.session_id(), repo_file())
    assert place.registered == []


def test_must_clear_a_wait_and_its_registration() -> None:
    place, session = bench(), generated.session_id()
    place.environ[claude_code_protocol.SESSION_ENV] = session
    place.declared()
    item_id = waited(place, generated.session_id(), repo_file())
    place.ok(declaration_fields.LINK, item_id, declaration.CLEAR_WAITS_ON)
    assert (declaration_fields.WAITS_ON in place.item(item_id), place.cleared) == (False, [session])


def test_must_clear_the_registration_when_a_waiting_item_is_done() -> None:
    place, session = bench(), generated.session_id()
    place.environ[claude_code_protocol.SESSION_ENV] = session
    place.declared()
    item_id = waited(place, generated.session_id(), repo_file())
    place.ok(declaration.DONE_COMMAND, item_id)
    assert place.cleared == [session]


def test_control_an_undone_waiting_item_keeps_its_registration() -> None:
    place, session = bench(), generated.session_id()
    place.environ[claude_code_protocol.SESSION_ENV] = session
    place.declared()
    item_id = waited(place, generated.session_id(), repo_file())
    place.ok(declaration.DONE_COMMAND, item_id, declaration.UNDO)
    assert (place.item(item_id)[declaration_fields.DONE], place.cleared) == (False, [])


def test_control_a_done_item_with_no_wait_clears_nothing() -> None:
    place = bench()
    place.environ[claude_code_protocol.SESSION_ENV] = generated.session_id()
    place.declared()
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration.DONE_COMMAND, item_id)
    assert (place.item(item_id)[declaration_fields.DONE], place.cleared) == (True, [])


def test_must_set_and_clear_a_link() -> None:
    place, quote = bench().declared(), words(declaration.SLUG_WORDS)
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration_fields.LINK, item_id, declaration.OPTION_PREFIX + declaration_fields.AFTER, quote)
    linked = place.item(item_id)[declaration_fields.AFTER]
    place.ok(declaration_fields.LINK, item_id, declaration.CLEAR_OPTION + declaration_fields.AFTER)
    assert (linked, declaration_fields.AFTER in place.item(item_id)) == (quote, False)


def test_must_store_an_acceptance_check_quoting_the_operator() -> None:
    place, said = bench().declared(), words(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS)
    place.says(said)
    check, first, second, expect = (
        generated.text(),
        generated.lowercase_token(),
        generated.lowercase_token(),
        generated.lowercase_token(),
    )
    arguments = [
        declaration.COMMAND,
        first,
        declaration.COMMAND,
        second,
        declaration.EXPECT,
        expect,
        declaration.APPROVAL,
        said,
    ]
    place.ok(declaration.ACCEPT, check, *arguments)
    assert place.view()[declaration_fields.ACCEPTANCE] == [
        {
            declaration_fields.CHECK: check,
            declaration_fields.EVENT_COMMAND: [first, second],
            declaration_fields.EXPECT: expect,
            declaration_fields.APPROVAL: said,
        }
    ]


def test_must_defer_and_undefer_a_finding() -> None:
    place, key, reason = bench().declared(), generated.lowercase_token(), generated.text()
    place.ok(declaration.DEFER, key, declaration.REASON_2, reason)
    deferred = place.doc()[declaration.DEFERRED]
    place.ok(declaration.UNDEFER, key)
    assert (deferred, place.doc()[declaration.DEFERRED]) == ([{declaration.KEY: key, declaration.REASON: reason}], [])


def test_must_never_reuse_a_dropped_item_s_id() -> None:
    place, repo, text = bench().declared(), generated.repo_name(), generated.text()
    item_id = place.added(repo, text)
    said = withdrawal()
    place.says(said)
    place.ok(declaration_fields.DROP, item_id, declaration.APPROVAL, quote_of(said))
    assert place.ok(declaration_fields.ADD, repo, text, declaration.APPROVAL, quote_of(said)) != item_id


def test_must_append_one_event_per_change() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration.DONE_COMMAND, item_id)
    commands = [event[declaration_fields.EVENT_COMMAND] for event in declaration.events(place.path, place.store)]
    assert commands == [declaration.DECLARE, declaration_fields.ADD, declaration.DONE_COMMAND]


def test_must_record_the_changed_id_on_its_event() -> None:
    place = bench().declared()
    item_id = place.added(generated.repo_name(), generated.text())
    assert picks.last(declaration.events(place.path, place.store))[declaration_fields.ID] == item_id


def test_control_a_refused_change_appends_no_event() -> None:
    place = bench().declared()
    place.says(generated.text())
    place.run(declaration_fields.ADD, generated.repo_name(), generated.text())
    events = declaration.events(place.path, place.store)
    assert events == [picks.first(events)]


def test_must_archive_a_done_item_once_its_repo_has_landed_and_record_it_on_the_event() -> None:
    place, repo = bench().declared(), generated.repo_name()
    item_id = place.added(repo, generated.text())
    place.landed.add(repo)
    place.ok(declaration.DONE_COMMAND, item_id)
    archive = declaration.load(place.path + declaration.ARCHIVE_SUFFIX, place.store)
    assert archive is not None
    event = picks.last(declaration.events(place.path, place.store))
    assert (
        item_id in place.doc()[declaration_fields.ITEMS],
        list(archive[declaration_fields.ITEMS]),
        event[declaration.ARCHIVED],
    ) == (
        False,
        [item_id],
        [item_id],
    )


def test_control_a_change_archiving_nothing_records_no_archive_on_its_event() -> None:
    place = bench().declared()
    place.added(generated.repo_name(), generated.text())
    assert declaration.ARCHIVED not in picks.last(declaration.events(place.path, place.store))


def test_must_show_the_declaration_as_json() -> None:
    place = bench().declared()
    place.added(generated.repo_name(), generated.text())
    code, text = place.run(declaration.SHOW)
    assert (code, json.loads(text)) == (exit_codes.SUCCEEDED, place.doc())


def test_must_list_the_open_items() -> None:
    place = bench().declared()
    place.added(generated.repo_name(), generated.text())
    assert place.run(declaration.OPEN) == (exit_codes.SUCCEEDED, declaration.open_items(place.doc()))


def text_file(place: Bench, text: str) -> str:
    path = os.path.join(place.folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    place.files.write_text(path, text + text_lines.LINE_END)
    return path


def test_must_take_an_add_s_text_from_its_text_file() -> None:
    place, text = bench().declared(), generated.text()
    place.allowed.append(place.folder)
    item_id = place.added(generated.repo_name(), declaration.TEXT_FILE, text_file(place, text))
    assert place.item(item_id)[declaration_fields.TEXT] == text


def test_must_tie_an_add_naming_only_its_text_file_to_no_repo() -> None:
    place = bench().declared()
    place.allowed.append(place.folder)
    ask_id = place.ok(declaration_fields.ADD, declaration.TEXT_FILE, text_file(place, generated.text()))
    assert place.item(ask_id)[declaration_fields.REPO] == declaration.ASK_REPO


def test_must_refuse_a_text_file_outside_every_allowed_folder() -> None:
    place = bench().declared()
    place.allowed.append(os.path.join(place.folder, generated.lowercase_token()))
    path = text_file(place, generated.text())
    outside = allowed_paths.OUTSIDE.format(path=path)
    assert place.run(declaration_fields.ADD, generated.repo_name(), declaration.TEXT_FILE, path) == refusal(
        declaration.TEXT_FILE_REFUSED.format(outside)
    )


def test_must_refuse_a_text_file_that_cannot_be_read() -> None:
    place = bench().declared()
    place.allowed.append(place.folder)
    path = os.path.join(place.folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    assert place.run(declaration_fields.ADD, generated.repo_name(), declaration.TEXT_FILE, path) == refusal(
        declaration.TEXT_FILE_UNREADABLE.format(path, FileNotFoundError(path))
    )


def test_control_an_add_naming_its_text_both_ways_is_refused() -> None:
    place = bench().declared()
    place.allowed.append(place.folder)
    path = text_file(place, generated.text())
    code, text = place.run(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.TEXT_FILE, path)
    actual = (code, text)
    assert actual == refusal(declaration.ADD_TEXT_ONCE)


def test_control_an_add_naming_no_text_is_refused() -> None:
    place = bench().declared()
    assert place.run(declaration_fields.ADD, declaration.FILE, repo_file()) == refusal(declaration.ADD_TEXT_ONCE)


def test_control_an_add_of_more_than_a_repo_and_its_text_is_refused() -> None:
    place = bench().declared()
    code, text = place.run(declaration_fields.ADD, generated.repo_name(), generated.text(), generated.text())
    actual = (code, text)
    assert actual == refusal(declaration.ADD_SHAPE)


def session_bench() -> tuple[Bench, handle.Session]:
    place, session = bench(), generated.session_id()
    config = os.path.join(place.folder, generated.lowercase_token())
    place.environ.update({claude_code_protocol.SESSION_ENV: session, claude_code_protocol.CONFIG_DIR_ENV: config})
    place.session_paths[session] = place.path
    project = os.path.join(config, claude_code_protocol.PROJECTS_FOLDER, generated.lowercase_token())
    return place, transcript_fixtures.written(place.files, project, generated.text(), session)


def test_must_find_the_session_s_own_declaration_when_no_path_is_given() -> None:
    place, _ = session_bench()
    declared = declaration.COMMAND_LINE.format(declaration.DECLARE, place.path)
    assert place.bare(declaration.DECLARE) == (exit_codes.SUCCEEDED, declared)


def test_must_bind_an_approval_through_the_session_s_own_transcript() -> None:
    place, transcript = session_bench()
    place.bare(declaration.DECLARE)
    said = sentence()
    place.says(said)
    place.consulted.clear()
    place.bare(declaration_fields.ADD, generated.repo_name(), generated.text(), declaration.APPROVAL, quote_of(said))
    items = place.doc()[declaration_fields.ITEMS]
    assert (place.consulted, [*items]) == ([transcript], [picks.first(items)])


def test_must_refuse_an_approval_with_no_transcript_as_that_never_as_missing_words() -> None:
    place = bench().declared()
    said = sentence()
    place.says(said)
    arguments = [declaration.PATH, place.path, declaration_fields.ADD, generated.repo_name(), generated.text()]
    code, text = place.bare(*arguments, declaration.APPROVAL, quote_of(said))
    actual = (code, text)
    assert actual == refusal(declaration.NO_TRANSCRIPT.format(claude_code_protocol.SESSION_ENV))


def test_must_refuse_a_call_naming_no_declaration_outside_a_session() -> None:
    assert bench().bare(declaration.DECLARE) == refusal(declaration.NO_PATH.format(claude_code_protocol.SESSION_ENV))


def test_must_refuse_a_pending_naming_no_question_id() -> None:
    place, named = bench().declared(), generated.text()
    item_id = place.added(generated.repo_name(), generated.text())
    assert place.run(declaration_fields.PENDING, item_id, named) == refusal(declaration.NOT_A_PARKED_ID.format(named))


def test_control_a_question_id_with_no_slug_is_parked_and_stored() -> None:
    place, asked = bench().declared(), question_id()
    place.parked.add(asked)
    item_id = place.added(generated.repo_name(), generated.text())
    place.ok(declaration_fields.PENDING, item_id, asked)
    assert place.item(item_id)[declaration_fields.PENDING] == asked
