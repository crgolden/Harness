import pytest

from harness.hooks import artifact_check as check
from harness.hooks import landing_words, parking_lot_fields, question_authority
from harness.shared import claude_code_protocol, messages, plain_words, stop_tokens
from harness.testing import generated
from tests import picks
from tests.hooks.artifact_bench import (
    answered,
    defect_word,
    instant,
    landing_verb,
    not_settled,
    question_data,
    question_id,
    words,
)

*NOT_WITHDRAWN, _ = check.QUESTION_STATUSES


def already_answered(doc: str, answer: str) -> messages.Text:
    return messages.text(
        check.ALREADY_ANSWERED,
        doc_id=doc,
        answer=answer,
        not_settled=messages.text(check.NOT_SETTLED),
        short=check.short_id(doc),
    )


def around(word: str) -> str:
    return generated.text() + plain_words.SPACE + word + plain_words.SPACE + generated.text()


@pytest.mark.parametrize("landing_verb_member", landing_words.LANDING_VERBS)
def test_must_refuse_a_landing_word_in_the_question(landing_verb_member: str) -> None:
    verb = landing_verb(landing_verb_member=landing_verb_member)
    data = question_data(**{parking_lot_fields.QUESTION: around(verb)})
    assert check.asks_about_committing(data) == check.committing_problem(verb, verb, parking_lot_fields.QUESTION)


def test_must_refuse_a_landing_word_in_the_recommendation() -> None:
    verb = landing_verb()
    data = question_data(**{check.RECOMMENDATION: around(verb)})
    assert check.asks_about_committing(data) == check.committing_problem(verb, verb, check.RECOMMENDATION)


def test_must_refuse_a_landing_word_in_an_option_naming_it_an_option() -> None:
    verb = landing_verb()
    data = question_data(**{check.OPTIONS: [generated.text(), around(verb)]})
    problem = check.asks_about_committing(data)
    assert (problem, check.AN_OPTION in str(problem)) == (check.committing_problem(verb, verb, check.OPTIONS), True)


def test_must_name_the_whole_word_a_landing_word_sits_in() -> None:
    word = generated.lowercase_token() + check.ID_SEPARATOR + landing_words.COMMIT
    data = question_data(**{parking_lot_fields.QUESTION: around(word)})
    assert check.asks_about_committing(data) == check.committing_problem(
        landing_words.COMMIT, word, parking_lot_fields.QUESTION
    )


def test_control_a_landing_word_in_the_context_is_no_ask() -> None:
    assert check.asks_about_committing(question_data(**{parking_lot_fields.CONTEXT: around(landing_verb())})) is None


def test_control_a_question_naming_no_landing_word() -> None:
    assert check.asks_about_committing(question_data()) is None


@pytest.mark.parametrize("plain_defect_word", question_authority.PLAIN_DEFECT_WORDS)
def test_must_refuse_a_defect_offer_in_the_recommendation(plain_defect_word: str) -> None:
    word = defect_word(plain_defect_word=plain_defect_word)
    data = question_data(**{check.RECOMMENDATION: around(word)})
    assert check.offers_a_defect(data) == check.defect_wording_problem(word, check.RECOMMENDATION)


def test_must_refuse_a_defect_offer_in_an_option() -> None:
    word = defect_word()
    data = question_data(**{check.OPTIONS: [around(word)]})
    assert check.offers_a_defect(data) == check.defect_wording_problem(word, check.OPTIONS)


def test_control_a_defect_word_in_the_context_is_no_offer() -> None:
    assert check.offers_a_defect(question_data(**{parking_lot_fields.CONTEXT: around(defect_word())})) is None


def test_control_a_question_offering_no_defect() -> None:
    assert check.offers_a_defect(question_data()) is None


def test_must_refuse_a_question_naming_no_authority() -> None:
    data = question_data(**{parking_lot_fields.AUTHORITY: None})
    meanings = check.MEANING_SEPARATOR.join(question_authority.AUTHORITY_MEANINGS)
    assert check.authority_problem(data) == check.NO_AUTHORITY_PROBLEM.format(meanings=meanings, found=None)


def test_must_refuse_an_authority_the_list_does_not_hold() -> None:
    found = generated.lowercase_token()
    meanings = check.MEANING_SEPARATOR.join(question_authority.AUTHORITY_MEANINGS)
    problem = check.authority_problem(question_data(**{parking_lot_fields.AUTHORITY: found}))
    assert problem == check.NO_AUTHORITY_PROBLEM.format(meanings=meanings, found=found)


@pytest.mark.parametrize("authority", question_authority.AUTHORITIES)
def test_control_a_listed_authority_is_accepted(authority: str) -> None:
    assert check.authority_problem(question_data(**{parking_lot_fields.AUTHORITY: authority})) is None


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_find_an_ask_to_run_a_gate(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    assert check.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is True


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_find_an_ask_to_run_a_gate_in_an_option(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    assert check.asks_to_run_a_gate(question_data(**{check.OPTIONS: [asked]})) is True


@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_find_an_ask_to_stop_a_gate(gate_object: str) -> None:
    asked = around(check.STOP_VERB + plain_words.SPACE + generated.lowercase_token() + plain_words.SPACE + gate_object)
    assert check.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is True


@pytest.mark.parametrize("stop_determiner", check.STOP_DETERMINERS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_control_stop_after_a_determiner_is_a_noun(stop_determiner: str, gate_object: str) -> None:
    determiner = stop_determiner
    noun = determiner + plain_words.SPACE + check.STOP_VERB + plain_words.SPACE + generated.lowercase_token()
    asked = around(noun + plain_words.SPACE + gate_object)
    assert check.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


@pytest.mark.parametrize("stop_noun", check.STOP_NOUNS)
def test_control_stop_before_the_word_gate_or_hook_is_a_noun(stop_noun: str) -> None:
    asked = around(check.STOP_VERB + plain_words.SPACE + stop_noun)
    assert check.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
def test_control_a_gate_hook_is_no_gate(gate_ask_verb: str) -> None:
    noun = picks.first(check.STOP_NOUNS) + plain_words.SPACE + check.HOOK_NOUN
    asked = around(gate_ask_verb + plain_words.SPACE + noun)
    assert check.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_control_a_gate_word_beyond_the_span_is_no_ask(gate_ask_verb: str, gate_object: str) -> None:
    filler = words(check.GATE_ASK_SPAN)
    asked = around(gate_ask_verb + plain_words.SPACE + filler + plain_words.SPACE + gate_object)
    assert check.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


def test_control_a_question_asking_no_gate_run() -> None:
    assert check.asks_to_run_a_gate(question_data()) is False


def test_must_find_a_repeat_sharing_a_run_with_the_answered_question() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: around(run)}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_must_find_a_repeat_sharing_a_run_with_the_answer() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    row = answered(run)
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)]) == (doc, run)


def test_must_find_a_repeat_sharing_a_run_with_the_context() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.CONTEXT: run})
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_must_find_a_repeat_whatever_its_case() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run.upper()}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_control_a_run_one_word_short_is_no_repeat() -> None:
    *short, _ = words(check.REPEAT_RUN_WORDS).split()
    run = plain_words.SPACE.join(short)
    rows = [(question_id(), answered(**{parking_lot_fields.QUESTION: run}))]
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), rows) is None


def test_control_a_not_settled_sentence_naming_the_question_lets_it_stand() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    data = question_data(**{parking_lot_fields.QUESTION: run, parking_lot_fields.CONTEXT: around(not_settled(doc))})
    assert check.answered_repeat(data, [(doc, answered(**{parking_lot_fields.QUESTION: run}))]) is None


def test_must_find_a_repeat_whose_not_settled_sentence_names_another_question() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    data = question_data(
        **{parking_lot_fields.QUESTION: run, parking_lot_fields.CONTEXT: around(not_settled(question_id()))}
    )
    assert check.answered_repeat(data, [(doc, row)]) == (doc, row[parking_lot_fields.ANSWER])


def test_control_no_answered_rows_is_no_repeat() -> None:
    assert check.answered_repeat(question_data(), None) is None


def test_must_find_the_item_a_question_quotes() -> None:
    item = words(check.MADE_WORK_WORDS + check.MADE_WORK_WORDS)
    _, *after_first = item.split()
    asked = question_data(
        **{parking_lot_fields.QUESTION: around(plain_words.SPACE.join(after_first[: check.MADE_WORK_WORDS]))}
    )
    assert check.quoted_item(asked, [generated.text(), item]) == item


def test_control_a_question_quoting_one_word_too_few_names_no_item() -> None:
    item = words(check.MADE_WORK_WORDS + check.MADE_WORK_WORDS)
    _, *after_first = item.split()
    *too_few, _ = after_first[: check.MADE_WORK_WORDS]
    asked = question_data(**{parking_lot_fields.QUESTION: around(plain_words.SPACE.join(too_few))})
    assert check.quoted_item(asked, [item]) is None


def test_must_find_a_short_item_quoted_whole() -> None:
    *short, _ = words(check.MADE_WORK_WORDS).split()
    item = plain_words.SPACE.join(short)
    assert check.quoted_item(question_data(**{parking_lot_fields.QUESTION: around(item)}), [item]) == item


def test_control_a_new_question_breaking_no_rule_is_parked() -> None:
    assert check.new_question_problem(question_id(), question_data(), None, ()) is None


def test_must_refuse_a_question_id_not_shaped_qn_slug() -> None:
    doc = generated.lowercase_token()
    assert check.new_question_problem(doc, question_data(), None, ()) == check.BAD_QUESTION_ID.format(id=doc)


@pytest.mark.parametrize("question_text_field", check.QUESTION_TEXT_FIELDS)
def test_must_refuse_a_question_missing_a_text_field(question_text_field: str) -> None:
    field = question_text_field
    data = question_data(**{field: generated.blank()})
    assert check.new_question_problem(question_id(), data, None, ()) == check.MISSING_QUESTION_FIELDS.format(
        fields=field
    )


def test_must_refuse_a_question_with_no_options() -> None:
    data = question_data(**{check.OPTIONS: []})
    assert check.new_question_problem(question_id(), data, None, ()) == check.MISSING_QUESTION_FIELDS.format(
        fields=check.OPTIONS
    )


def test_must_refuse_a_question_with_a_blank_option() -> None:
    data = question_data(**{check.OPTIONS: [generated.text(), generated.blank()]})
    assert check.new_question_problem(question_id(), data, None, ()) == check.MISSING_QUESTION_FIELDS.format(
        fields=check.OPTIONS
    )


def test_must_name_every_missing_field_at_once() -> None:
    data = question_data(**{parking_lot_fields.CONTEXT: None, check.OPTIONS: None})
    expected = check.MISSING_QUESTION_FIELDS.format(
        fields=check.LIST_JOIN.join((parking_lot_fields.CONTEXT, check.OPTIONS))
    )
    assert check.new_question_problem(question_id(), data, None, ()) == expected


def test_must_refuse_a_new_question_naming_no_authority() -> None:
    data = question_data(**{parking_lot_fields.AUTHORITY: None, check.ASKEDAT: generated.text()})
    assert check.new_question_problem(question_id(), data, None, ()) == check.authority_problem(data)


def test_must_refuse_an_unmeasured_asked_at() -> None:
    asked = generated.text()
    data = question_data(**{check.ASKEDAT: asked})
    assert check.new_question_problem(question_id(), data, None, ()) == check.UNMEASURED_ASKED_AT.format(value=asked)


def test_must_refuse_a_new_question_whose_status_is_not_open() -> None:
    status = generated.lowercase_token()
    data = question_data(**{parking_lot_fields.STATUS: status})
    assert check.new_question_problem(question_id(), data, None, ()) == check.NEW_STATUS.format(status=status)


def test_must_refuse_a_new_question_repeating_an_answered_one_naming_its_answer() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    expected = already_answered(doc, row[parking_lot_fields.ANSWER])
    assert (
        check.new_question_problem(question_id(), question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)], ())
        == expected
    )


def test_must_refuse_a_new_question_about_made_work_naming_the_item_cut() -> None:
    item = words(check.MADE_WORK_ITEM_WIDTH)
    data = question_data(
        **{parking_lot_fields.QUESTION: around(plain_words.SPACE.join(item.split()[: check.MADE_WORK_WORDS]))}
    )
    expected = check.MADE_WORK_QUESTION_PROBLEM.format(item=item[: check.MADE_WORK_ITEM_WIDTH])
    assert check.new_question_problem(question_id(), data, None, [item]) == expected


@pytest.mark.parametrize("member", NOT_WITHDRAWN)
def test_must_refuse_a_status_other_than_withdrawn(member: str) -> None:
    status = member
    expected = check.AGENT_STATUS.format(statuses=check.LIST_JOIN.join(check.QUESTION_STATUSES), status=status)
    assert check.question_status_problem({parking_lot_fields.STATUS: status}) == expected


def test_must_refuse_a_withdrawal_with_no_reason() -> None:
    data = {
        parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN,
        parking_lot_fields.WITHDRAWN_REASON: generated.blank(),
    }
    assert check.question_status_problem(data) == messages.text(check.NO_WITHDRAWN_REASON)


def test_control_a_withdrawal_with_its_reason_is_accepted() -> None:
    data = {
        parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN,
        parking_lot_fields.WITHDRAWN_REASON: generated.text(),
    }
    assert check.question_status_problem(data) is None


def test_control_an_update_setting_no_status_is_accepted() -> None:
    assert check.question_status_problem({parking_lot_fields.CONTEXT: generated.text()}) is None


@pytest.mark.parametrize("member", [*check.ANSWER_FIELDS, parking_lot_fields.STATUS])
def test_must_refuse_an_edit_in_place_of_the_answer_or_status(member: str) -> None:
    field = member
    assert check.question_edit_problem(field, generated.text()) == check.EDITED_IN_PLACE.format(field=field)


@pytest.mark.parametrize("question_ask_field", check.QUESTION_ASK_FIELDS)
def test_must_refuse_an_edit_in_place_putting_a_landing_word_in_the_ask(question_ask_field: str) -> None:
    verb, field = landing_verb(), question_ask_field
    assert check.question_edit_problem(field, around(verb)) == check.committing_problem(verb, verb, field)


@pytest.mark.parametrize("question_ask_field", check.QUESTION_ASK_FIELDS)
def test_must_refuse_an_edit_in_place_offering_a_defect(question_ask_field: str) -> None:
    word, field = defect_word(), question_ask_field
    assert check.question_edit_problem(field, around(word)) == check.defect_wording_problem(word, field)


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_refuse_an_edit_in_place_asking_to_run_a_gate(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    assert check.question_edit_problem(parking_lot_fields.QUESTION, asked) == messages.text(check.GATE_QUESTION_PROBLEM)


def test_control_an_edit_in_place_of_the_context_is_not_judged() -> None:
    assert check.question_edit_problem(parking_lot_fields.CONTEXT, around(landing_verb())) is None


def test_control_an_edit_in_place_with_no_text_is_not_judged() -> None:
    assert check.question_edit_problem(parking_lot_fields.QUESTION, None) is None


@pytest.mark.parametrize("question_ask_field", check.QUESTION_ASK_FIELDS)
def test_control_a_plain_edit_in_place_is_accepted(question_ask_field: str) -> None:
    assert check.question_edit_problem(question_ask_field, generated.text()) is None


def test_must_refuse_deleting_a_question() -> None:
    assert check.question_problem(claude_code_protocol.ARTIFACT_DELETE, question_id(), None, None) == messages.text(
        check.DELETED_QUESTION
    )


def test_must_judge_a_string_replace_as_an_edit_in_place() -> None:
    problem = check.question_problem(
        claude_code_protocol.STR_REPLACE, question_id(), None, parking_lot_fields.STATUS, generated.text()
    )
    assert problem == check.EDITED_IN_PLACE.format(field=parking_lot_fields.STATUS)


def test_must_refuse_question_data_that_cannot_be_read() -> None:
    assert check.question_problem(claude_code_protocol.ARTIFACT_SET, question_id(), None, None) == messages.text(
        check.UNREADABLE_QUESTION
    )


@pytest.mark.parametrize("member", [claude_code_protocol.ARTIFACT_SET, claude_code_protocol.ARTIFACT_UPDATE])
def test_must_refuse_writing_an_answer_naming_each_field(member: str) -> None:
    data = question_data(**{parking_lot_fields.ANSWER: generated.text(), parking_lot_fields.ANSWERED_AT: instant()})
    expected = check.ANSWER_WRITTEN.format(fields=check.OR_JOIN.join(check.ANSWER_FIELDS))
    assert (
        check.question_problem(
            member,
            question_id(),
            data,
            None,
        )
        == expected
    )


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_judge_a_landing_word_before_a_gate_ask(gate_ask_verb: str, gate_object: str) -> None:
    verb = landing_verb()
    asked = around(verb) + plain_words.SPACE + gate_ask_verb + plain_words.SPACE + gate_object
    data = question_data(**{parking_lot_fields.QUESTION: asked})
    assert check.question_problem(
        claude_code_protocol.ARTIFACT_SET, question_id(), data, None
    ) == check.committing_problem(verb, verb, parking_lot_fields.QUESTION)


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_refuse_a_written_question_asking_to_run_a_gate(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    data = question_data(**{parking_lot_fields.QUESTION: asked})
    assert check.question_problem(claude_code_protocol.ARTIFACT_UPDATE, question_id(), data, None) == messages.text(
        check.GATE_QUESTION_PROBLEM
    )


def test_must_refuse_a_written_question_offering_a_defect() -> None:
    word = defect_word()
    data = question_data(**{check.RECOMMENDATION: around(word)})
    expected = check.defect_wording_problem(word, check.RECOMMENDATION)
    assert check.question_problem(claude_code_protocol.ARTIFACT_UPDATE, question_id(), data, None) == expected


def test_must_judge_a_set_as_a_new_question() -> None:
    doc = generated.lowercase_token()
    assert check.question_problem(
        claude_code_protocol.ARTIFACT_SET, doc, question_data(), None
    ) == check.BAD_QUESTION_ID.format(id=doc)


def test_must_judge_an_update_by_its_status() -> None:
    status = parking_lot_fields.ANSWERED
    expected = check.AGENT_STATUS.format(statuses=check.LIST_JOIN.join(check.QUESTION_STATUSES), status=status)
    assert (
        check.question_problem(
            claude_code_protocol.ARTIFACT_UPDATE, question_id(), {parking_lot_fields.STATUS: status}, None
        )
        == expected
    )


def test_must_hand_a_set_the_answered_rows_and_made_work() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    problem = check.question_problem(
        claude_code_protocol.ARTIFACT_SET,
        question_id(),
        question_data(**{parking_lot_fields.QUESTION: run}),
        None,
        None,
        [(doc, row)],
    )
    assert problem == already_answered(doc, row[parking_lot_fields.ANSWER])


def test_control_a_question_mark_alone_asks_nothing() -> None:
    assert check.asks_to_run_a_gate({parking_lot_fields.QUESTION: stop_tokens.QUESTION_MARK}) is False
