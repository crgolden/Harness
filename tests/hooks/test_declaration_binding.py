from datetime import UTC, datetime, timedelta

import pytest

from harness.hooks import declaration, declaration_fields, operator_approval, parking_lot_fields, shell_command_rules
from harness.hooks.stop_tokens import GOAL_TOKEN, TOKEN_COLON
from harness.shared import claude_code_protocol, claude_temp, plain_words, text_lines, utc_marks
from harness.testing import generated
from tests import picks
from tests.hooks.declaration_bench import moment, question_id, quote_of, sentence, words


def instant() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def approve_word(approve_word_member: str = picks.first(sorted(operator_approval.APPROVE_WORDS))) -> str:
    return approve_word_member


def negation(negation_word: str = picks.first(sorted(operator_approval.NEGATION_WORDS))) -> str:
    return negation_word


def removal(removal_word: str = picks.first(sorted(declaration.REMOVAL_WORDS))) -> str:
    return removal_word


def goal_line() -> str:
    return GOAL_TOKEN + TOKEN_COLON + declaration.SPACE + generated.text()


def no_words() -> str:
    return declaration.ASK_FILE_SEPARATOR * generated.number()


def test_must_read_a_time_that_is_not_iso_8601_as_none() -> None:
    assert declaration.parse_at(generated.lowercase_token()) is None


def test_must_read_a_value_that_is_not_text_as_no_time() -> None:
    assert declaration.parse_at(generated.number()) is None


def test_control_a_time_with_no_offset_reads_as_utc() -> None:
    at = instant()
    assert declaration.parse_at(at.replace(tzinfo=None).isoformat()) == at


def test_must_read_a_zulu_time_as_utc() -> None:
    at = instant()
    zulu = at.replace(tzinfo=None).isoformat() + utc_marks.ZULU
    assert declaration.parse_at(zulu) == at


@pytest.mark.parametrize("curly_apostrophe", declaration.CURLY_APOSTROPHES)
def test_must_read_a_curly_apostrophe_as_a_straight_one(curly_apostrophe: str) -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    typed = first + curly_apostrophe + second
    assert declaration.words(typed) == [first + plain_words.APOSTROPHE + second]


def test_must_refuse_an_approval_holding_no_words() -> None:
    assert declaration.quotes(no_words(), words(declaration.SLUG_WORDS)) is False


def test_must_accept_a_quote_of_consecutive_words_of_the_message() -> None:
    said = sentence()
    assert declaration.quotes(quote_of(said), said) is True


def test_control_the_same_words_out_of_order_are_no_quote() -> None:
    said = sentence()
    assert declaration.quotes(declaration.SPACE.join(reversed(quote_of(said).split(declaration.SPACE))), said) is False


@pytest.mark.parametrize("approve_word_member", sorted(operator_approval.APPROVE_WORDS))
def test_must_accept_a_short_approval_naming_and_approving_its_question(approve_word_member: str) -> None:
    asked, approve = question_id(), approve_word(approve_word_member=approve_word_member)
    approval = approve + declaration.SPACE + asked
    assert (
        declaration.quotes(
            approval,
            generated.lowercase_token()
            + declaration.SPACE
            + approval
            + declaration.SPACE
            + generated.lowercase_token(),
        )
        is True
    )


@pytest.mark.parametrize("negation_word", sorted(operator_approval.NEGATION_WORDS))
def test_control_a_short_approval_the_message_negates_is_refused(negation_word: str) -> None:
    asked, approve = question_id(), approve_word()
    approval = approve + declaration.SPACE + asked
    assert declaration.quotes(approval, negation(negation_word=negation_word) + declaration.SPACE + approval) is False


def test_control_a_short_approval_naming_no_question_is_refused() -> None:
    approval = approve_word() + declaration.SPACE + generated.lowercase_token()
    assert declaration.quotes(approval, approval) is False


def test_must_accept_a_short_quoted_approval_naming_the_question_it_approves() -> None:
    asked, approve = question_id(), approve_word()
    assert (
        declaration.quoted(
            approve + declaration.SPACE + asked,
            generated.lowercase_token() + declaration.SPACE + approve + declaration.SPACE + asked,
        )
        is True
    )


def test_control_a_short_quoted_approval_of_another_question_is_refused() -> None:
    approve = approve_word()
    asked = question_id()
    other = asked + str(generated.number())
    assert declaration.quoted(approve + declaration.SPACE + asked, approve + declaration.SPACE + other) is False


@pytest.mark.parametrize("curly_apostrophe", declaration.CURLY_APOSTROPHES)
def test_must_match_a_straight_apostrophe_quote_of_words_typed_with_a_curly_one(curly_apostrophe: str) -> None:
    first, second, rest = generated.lowercase_token(), generated.lowercase_token(), generated.text()
    typed = (
        first + curly_apostrophe + second + declaration.SPACE + rest + declaration.SPACE + generated.lowercase_token()
    )
    assert declaration.quoted(first + plain_words.APOSTROPHE + second + declaration.SPACE + rest, typed) is True


@pytest.mark.parametrize("curly_apostrophe", declaration.CURLY_APOSTROPHES)
def test_control_an_apostrophe_quote_of_words_never_typed_is_refused(curly_apostrophe: str) -> None:
    first, second, rest = generated.lowercase_token(), generated.lowercase_token(), generated.text()
    typed = first + curly_apostrophe + second + declaration.SPACE + rest
    assert (
        declaration.quoted(first + plain_words.APOSTROPHE + second + declaration.SPACE + generated.text(), typed)
        is False
    )


def test_must_never_count_a_record_with_no_time_after_a_floor() -> None:
    assert declaration.after(None, moment()) is False


def test_control_a_record_with_no_time_counts_when_there_is_no_floor() -> None:
    assert declaration.after(None, None) is True


def test_must_compare_a_z_time_with_an_offset_time_as_instants() -> None:
    floor = instant()
    later = (floor + timedelta(milliseconds=generated.number())).replace(tzinfo=None).isoformat() + utc_marks.ZULU
    assert declaration.after(later, floor.isoformat()) is True


def test_control_a_record_at_the_floor_itself_is_not_after_it() -> None:
    floor = instant().isoformat()
    assert declaration.after(floor, floor) is False


def test_must_never_count_a_goal_line_as_an_approval() -> None:
    assert declaration.without_goal(goal_line()) is None


def test_must_never_count_a_goal_command_as_an_approval() -> None:
    assert declaration.without_goal(claude_code_protocol.GOAL_COMMAND + declaration.SPACE + generated.text()) is None


def test_control_a_message_beside_its_goal_line_keeps_its_other_words() -> None:
    other = words(declaration.SLUG_WORDS)
    assert declaration.without_goal(goal_line() + text_lines.LINE_END + other) == other


def test_must_bind_an_approval_to_the_message_it_quotes() -> None:
    said, message_id, at = sentence(), generated.lowercase_token(), moment()
    records = [(generated.lowercase_token(), at, sentence()), (message_id, at, said)]
    assert declaration.bind_approval(quote_of(said), records) == {
        declaration_fields.WORDS: quote_of(said),
        declaration.MESSAGEID: message_id,
        declaration_fields.EVENT_AT: at,
    }


def test_must_bind_to_the_newest_message_holding_the_words() -> None:
    said, older, newer = sentence(), instant(), generated.lowercase_token()
    records = [
        (generated.lowercase_token(), older.isoformat(), said),
        (newer, (older + timedelta(seconds=generated.number())).isoformat(), said),
    ]
    assert declaration.bind_approval(quote_of(said), records)[declaration.MESSAGEID] == newer


def test_must_refuse_an_approval_no_message_holds() -> None:
    approval = words(declaration.SLUG_WORDS)
    given = [(generated.lowercase_token(), moment(), sentence())]
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.bind_approval(approval, given)
    assert str(refused.value) == declaration.NOT_VERBATIM.format(approval)


def test_control_words_the_message_does_not_direct_this_change_with_still_refuse() -> None:
    said, why = sentence(), generated.text()
    given = quote_of(said)
    given_2 = [(generated.lowercase_token(), moment(), said)]
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.bind_approval(given, given_2, lambda text: why)
    assert str(refused.value) == declaration.NOT_DIRECTED.format(quote_of(said), why)


def test_must_bind_an_older_message_that_directs_the_change_past_a_newer_one_that_does_not() -> None:
    said, other_said, older, directing = sentence(), sentence(), instant(), generated.lowercase_token()
    asked = quote_of(said)
    newer_text = other_said + declaration.SPACE + asked
    records = [
        (directing, older.isoformat(), said),
        (generated.lowercase_token(), (older + timedelta(seconds=generated.number())).isoformat(), newer_text),
    ]
    refusals, refusal = {said: None}, generated.text()
    bound = declaration.bind_approval(asked, records, lambda text: refusals.get(text, refusal))
    assert bound[declaration.MESSAGEID] == directing


def test_must_bind_a_question_to_the_answer_read_back_for_it() -> None:
    asked, answered_at = question_id(), moment()
    assert declaration.bind_question(asked, [(asked, answered_at)]) == {
        parking_lot_fields.QUESTION: asked,
        parking_lot_fields.ANSWERED_AT: answered_at,
    }


def test_must_refuse_a_question_whose_answer_read_back_declines() -> None:
    asked, answer = question_id(), generated.text()
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.bind_question(asked, [], {asked: answer})
    assert str(refused.value) == declaration.ANSWER_DECLINES.format(asked, answer)


def test_control_a_question_with_no_answer_read_back_is_refused_as_unanswered() -> None:
    asked = question_id()
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.bind_question(asked, [], {})
    assert str(refused.value) == declaration.NO_ANSWER.format(asked)


def test_must_refuse_a_negated_removal_as_a_goal_s_approval() -> None:
    refusal = declaration.removal_refusal(
        negation() + declaration.SPACE + removal() + declaration.SPACE + generated.text()
    )
    assert refusal == declaration.GOAL_DROP_REFUSAL.format(
        declaration.LIST_JOIN.join(sorted(declaration.REMOVAL_WORDS))
    )


def test_must_refuse_words_with_no_removal_as_a_goal_s_approval() -> None:
    refusal = declaration.removal_refusal(words(declaration.SLUG_WORDS))
    assert refusal == declaration.GOAL_DROP_REFUSAL.format(
        declaration.LIST_JOIN.join(sorted(declaration.REMOVAL_WORDS))
    )


@pytest.mark.parametrize("removal_word", sorted(declaration.REMOVAL_WORDS))
def test_control_a_removal_word_lets_a_goal_approve_the_drop(removal_word: str) -> None:
    assert (
        declaration.removal_refusal(removal(removal_word=removal_word) + declaration.SPACE + generated.text()) is None
    )


def test_must_number_a_new_id_past_one_a_dropped_item_holds() -> None:
    doc, repo, text = declaration.empty(), generated.lowercase_token(), generated.lowercase_token()
    stem = repo + declaration.ID_JOIN + text + declaration.ID_JOIN
    doc[declaration_fields.DROPPED][stem + str(declaration.FIRST_NUMBER)] = {}
    assert declaration.new_id(doc, repo, text) == stem + str(declaration.FIRST_NUMBER + declaration.NUMBER_STEP)


@pytest.mark.parametrize("name", claude_temp.SHELL_UNTOUCHED_FOLDERS)
def test_must_refuse_an_id_holding_a_name_the_shell_rule_refuses(name: str) -> None:
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.refuse_unnameable_id(name)
    assert str(refused.value) == declaration.UNNAMEABLE_ID.format(name)


@pytest.mark.parametrize("name", claude_temp.SHELL_UNTOUCHED_FOLDERS)
def test_control_a_new_id_from_text_naming_a_refused_name_is_nameable(name: str) -> None:
    item_id = declaration.new_id(declaration.empty(), generated.lowercase_token(), name)
    declaration.refuse_unnameable_id(item_id)
    assert not any(pattern.search(item_id) for pattern, _ in shell_command_rules.INTENT_RULES)


def test_control_text_holding_no_words_takes_the_item_slug() -> None:
    repo = generated.lowercase_token()
    expected = repo + declaration.ID_JOIN + declaration.ITEM_SLUG + declaration.ID_JOIN + str(declaration.FIRST_NUMBER)
    assert declaration.new_id(declaration.empty(), repo, no_words()) == expected


@pytest.mark.parametrize("refused_name", claude_temp.SHELL_UNTOUCHED_FOLDERS)
def test_must_give_an_id_no_shell_rule_refuses(refused_name: str) -> None:
    text = refused_name.replace(declaration.ID_JOIN, declaration.SPACE)
    found = declaration.new_id(declaration.empty(), generated.repo_name(), text)
    assert [pattern.search(found) for pattern, _ in shell_command_rules.INTENT_RULES] == [None] * len(
        shell_command_rules.INTENT_RULES
    )


def test_must_give_an_id_a_shell_passes_back_unquoted() -> None:
    repo, first, second = generated.repo_name(), generated.lowercase_token(), generated.lowercase_token()
    rest = words(declaration.SLUG_WORDS)
    text = first + plain_words.APOSTROPHE + second + declaration.SPACE + rest
    kept = [first + second, *rest.split(declaration.SPACE)][: declaration.SLUG_WORDS]
    expected = declaration.ID_JOIN.join([repo.lower(), *kept, str(declaration.FIRST_NUMBER)])
    assert declaration.new_id(declaration.empty(), repo, text) == expected
