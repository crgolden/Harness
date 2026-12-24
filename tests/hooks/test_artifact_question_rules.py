import pytest

from harness.hooks import artifact_check as gate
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

*NOT_WITHDRAWN, _ = gate.QUESTION_STATUSES


def already_answered(doc: str, answer: str) -> messages.Text:
    return messages.text(
        gate.ALREADY_ANSWERED,
        doc_id=doc,
        answer=answer,
        not_settled=messages.text(gate.NOT_SETTLED),
        short=gate.short_id(doc),
    )


def around(word: str) -> str:
    return generated.text() + plain_words.SPACE + word + plain_words.SPACE + generated.text()


@pytest.mark.parametrize("landing_verb_member", landing_words.LANDING_VERBS)
def test_must_refuse_a_landing_word_in_the_question(landing_verb_member: str) -> None:
    verb = landing_verb(landing_verb_member=landing_verb_member)
    data = question_data(**{parking_lot_fields.QUESTION: around(verb)})
    assert gate.asks_about_committing(data) == gate.committing_problem(verb, verb, parking_lot_fields.QUESTION)


def test_must_refuse_a_landing_word_in_the_recommendation() -> None:
    verb = landing_verb()
    data = question_data(**{gate.RECOMMENDATION: around(verb)})
    assert gate.asks_about_committing(data) == gate.committing_problem(verb, verb, gate.RECOMMENDATION)


def test_must_refuse_a_landing_word_in_an_option_naming_it_an_option() -> None:
    verb = landing_verb()
    data = question_data(**{gate.OPTIONS: [generated.text(), around(verb)]})
    problem = gate.asks_about_committing(data)
    assert (problem, gate.AN_OPTION in str(problem)) == (gate.committing_problem(verb, verb, gate.OPTIONS), True)


def test_must_name_the_whole_word_a_landing_word_sits_in() -> None:
    word = generated.lowercase_token() + gate.ID_SEPARATOR + landing_words.COMMIT
    data = question_data(**{parking_lot_fields.QUESTION: around(word)})
    assert gate.asks_about_committing(data) == gate.committing_problem(
        landing_words.COMMIT, word, parking_lot_fields.QUESTION
    )


def test_control_a_landing_word_in_the_context_is_no_ask() -> None:
    assert gate.asks_about_committing(question_data(**{parking_lot_fields.CONTEXT: around(landing_verb())})) is None


def test_control_a_question_naming_no_landing_word() -> None:
    assert gate.asks_about_committing(question_data()) is None


@pytest.mark.parametrize("plain_defect_word", question_authority.PLAIN_DEFECT_WORDS)
def test_must_refuse_a_defect_offer_in_the_recommendation(plain_defect_word: str) -> None:
    word = defect_word(plain_defect_word=plain_defect_word)
    data = question_data(**{gate.RECOMMENDATION: around(word)})
    assert gate.offers_a_defect(data) == gate.defect_wording_problem(word, gate.RECOMMENDATION)


def test_must_refuse_a_defect_offer_in_an_option() -> None:
    word = defect_word()
    data = question_data(**{gate.OPTIONS: [around(word)]})
    assert gate.offers_a_defect(data) == gate.defect_wording_problem(word, gate.OPTIONS)


def test_control_a_defect_word_in_the_context_is_no_offer() -> None:
    assert gate.offers_a_defect(question_data(**{parking_lot_fields.CONTEXT: around(defect_word())})) is None


def test_control_a_question_offering_no_defect() -> None:
    assert gate.offers_a_defect(question_data()) is None


def test_must_refuse_a_question_naming_no_authority() -> None:
    data = question_data(**{parking_lot_fields.AUTHORITY: None})
    meanings = gate.MEANING_SEPARATOR.join(question_authority.AUTHORITY_MEANINGS)
    assert gate.authority_problem(data) == gate.NO_AUTHORITY_PROBLEM.format(meanings=meanings, found=None)


def test_must_refuse_an_authority_the_list_does_not_hold() -> None:
    found = generated.lowercase_token()
    meanings = gate.MEANING_SEPARATOR.join(question_authority.AUTHORITY_MEANINGS)
    problem = gate.authority_problem(question_data(**{parking_lot_fields.AUTHORITY: found}))
    assert problem == gate.NO_AUTHORITY_PROBLEM.format(meanings=meanings, found=found)


@pytest.mark.parametrize("authority", question_authority.AUTHORITIES)
def test_control_a_listed_authority_is_accepted(authority: str) -> None:
    assert gate.authority_problem(question_data(**{parking_lot_fields.AUTHORITY: authority})) is None


@pytest.mark.parametrize("gate_ask_verb", gate.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_must_find_an_ask_to_run_a_gate(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    assert gate.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is True


@pytest.mark.parametrize("gate_ask_verb", gate.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_must_find_an_ask_to_run_a_gate_in_an_option(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    assert gate.asks_to_run_a_gate(question_data(**{gate.OPTIONS: [asked]})) is True


@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_must_find_an_ask_to_stop_a_gate(gate_object: str) -> None:
    asked = around(gate.STOP_VERB + plain_words.SPACE + generated.lowercase_token() + plain_words.SPACE + gate_object)
    assert gate.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is True


@pytest.mark.parametrize("stop_determiner", gate.STOP_DETERMINERS)
@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_control_stop_after_a_determiner_is_a_noun(stop_determiner: str, gate_object: str) -> None:
    determiner = stop_determiner
    noun = determiner + plain_words.SPACE + gate.STOP_VERB + plain_words.SPACE + generated.lowercase_token()
    asked = around(noun + plain_words.SPACE + gate_object)
    assert gate.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


@pytest.mark.parametrize("stop_noun", gate.STOP_NOUNS)
def test_control_stop_before_the_word_gate_or_hook_is_a_noun(stop_noun: str) -> None:
    asked = around(gate.STOP_VERB + plain_words.SPACE + stop_noun)
    assert gate.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


@pytest.mark.parametrize("gate_ask_verb", gate.GATE_ASK_VERBS)
def test_control_a_gate_hook_is_no_gate(gate_ask_verb: str) -> None:
    noun = picks.first(gate.STOP_NOUNS) + plain_words.SPACE + gate.HOOK_NOUN
    asked = around(gate_ask_verb + plain_words.SPACE + noun)
    assert gate.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


@pytest.mark.parametrize("gate_ask_verb", gate.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_control_a_gate_word_beyond_the_span_is_no_ask(gate_ask_verb: str, gate_object: str) -> None:
    filler = words(gate.GATE_ASK_SPAN)
    asked = around(gate_ask_verb + plain_words.SPACE + filler + plain_words.SPACE + gate_object)
    assert gate.asks_to_run_a_gate(question_data(**{parking_lot_fields.QUESTION: asked})) is False


def test_control_a_question_asking_no_gate_run() -> None:
    assert gate.asks_to_run_a_gate(question_data()) is False


def test_must_find_a_repeat_sharing_a_run_with_the_answered_question() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    assert gate.answered_repeat(question_data(**{parking_lot_fields.QUESTION: around(run)}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_must_find_a_repeat_sharing_a_run_with_the_answer() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    row = answered(run)
    assert gate.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)]) == (doc, run)


def test_must_find_a_repeat_sharing_a_run_with_the_context() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.CONTEXT: run})
    assert gate.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_must_find_a_repeat_whatever_its_case() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    assert gate.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run.upper()}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_control_a_run_one_word_short_is_no_repeat() -> None:
    *short, _ = words(gate.REPEAT_RUN_WORDS).split()
    run = plain_words.SPACE.join(short)
    rows = [(question_id(), answered(**{parking_lot_fields.QUESTION: run}))]
    assert gate.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), rows) is None


def test_control_a_not_settled_sentence_naming_the_question_lets_it_stand() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    data = question_data(**{parking_lot_fields.QUESTION: run, parking_lot_fields.CONTEXT: around(not_settled(doc))})
    assert gate.answered_repeat(data, [(doc, answered(**{parking_lot_fields.QUESTION: run}))]) is None


def test_must_find_a_repeat_whose_not_settled_sentence_names_another_question() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    data = question_data(
        **{parking_lot_fields.QUESTION: run, parking_lot_fields.CONTEXT: around(not_settled(question_id()))}
    )
    assert gate.answered_repeat(data, [(doc, row)]) == (doc, row[parking_lot_fields.ANSWER])


def test_control_no_answered_rows_is_no_repeat() -> None:
    assert gate.answered_repeat(question_data(), None) is None


def test_must_find_the_item_a_question_quotes() -> None:
    item = words(gate.MADE_WORK_WORDS + gate.MADE_WORK_WORDS)
    _, *after_first = item.split()
    asked = question_data(
        **{parking_lot_fields.QUESTION: around(plain_words.SPACE.join(after_first[: gate.MADE_WORK_WORDS]))}
    )
    assert gate.quoted_item(asked, [generated.text(), item]) == item


def test_control_a_question_quoting_one_word_too_few_names_no_item() -> None:
    item = words(gate.MADE_WORK_WORDS + gate.MADE_WORK_WORDS)
    _, *after_first = item.split()
    *too_few, _ = after_first[: gate.MADE_WORK_WORDS]
    asked = question_data(**{parking_lot_fields.QUESTION: around(plain_words.SPACE.join(too_few))})
    assert gate.quoted_item(asked, [item]) is None


def test_must_find_a_short_item_quoted_whole() -> None:
    *short, _ = words(gate.MADE_WORK_WORDS).split()
    item = plain_words.SPACE.join(short)
    assert gate.quoted_item(question_data(**{parking_lot_fields.QUESTION: around(item)}), [item]) == item


def test_control_a_new_question_breaking_no_rule_is_parked() -> None:
    assert gate.new_question_problem(question_id(), question_data(), None, ()) is None


def test_must_refuse_a_question_id_not_shaped_qn_slug() -> None:
    doc = generated.lowercase_token()
    assert gate.new_question_problem(doc, question_data(), None, ()) == gate.BAD_QUESTION_ID.format(id=doc)


@pytest.mark.parametrize("question_text_field", gate.QUESTION_TEXT_FIELDS)
def test_must_refuse_a_question_missing_a_text_field(question_text_field: str) -> None:
    field = question_text_field
    data = question_data(**{field: generated.blank()})
    assert gate.new_question_problem(question_id(), data, None, ()) == gate.MISSING_QUESTION_FIELDS.format(fields=field)


def test_must_refuse_a_question_with_no_options() -> None:
    data = question_data(**{gate.OPTIONS: []})
    assert gate.new_question_problem(question_id(), data, None, ()) == gate.MISSING_QUESTION_FIELDS.format(
        fields=gate.OPTIONS
    )


def test_must_refuse_a_question_with_a_blank_option() -> None:
    data = question_data(**{gate.OPTIONS: [generated.text(), generated.blank()]})
    assert gate.new_question_problem(question_id(), data, None, ()) == gate.MISSING_QUESTION_FIELDS.format(
        fields=gate.OPTIONS
    )


def test_must_name_every_missing_field_at_once() -> None:
    data = question_data(**{parking_lot_fields.CONTEXT: None, gate.OPTIONS: None})
    expected = gate.MISSING_QUESTION_FIELDS.format(
        fields=gate.LIST_JOIN.join((parking_lot_fields.CONTEXT, gate.OPTIONS))
    )
    assert gate.new_question_problem(question_id(), data, None, ()) == expected


def test_must_refuse_a_new_question_naming_no_authority() -> None:
    data = question_data(**{parking_lot_fields.AUTHORITY: None, gate.ASKEDAT: generated.text()})
    assert gate.new_question_problem(question_id(), data, None, ()) == gate.authority_problem(data)


def test_must_refuse_an_unmeasured_asked_at() -> None:
    asked = generated.text()
    data = question_data(**{gate.ASKEDAT: asked})
    assert gate.new_question_problem(question_id(), data, None, ()) == gate.UNMEASURED_ASKED_AT.format(value=asked)


def test_must_refuse_a_new_question_whose_status_is_not_open() -> None:
    status = generated.lowercase_token()
    data = question_data(**{parking_lot_fields.STATUS: status})
    assert gate.new_question_problem(question_id(), data, None, ()) == gate.NEW_STATUS.format(status=status)


def test_must_refuse_a_new_question_repeating_an_answered_one_naming_its_answer() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    expected = already_answered(doc, row[parking_lot_fields.ANSWER])
    assert (
        gate.new_question_problem(question_id(), question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)], ())
        == expected
    )


def test_must_refuse_a_new_question_about_made_work_naming_the_item_cut() -> None:
    item = words(gate.MADE_WORK_ITEM_WIDTH)
    data = question_data(
        **{parking_lot_fields.QUESTION: around(plain_words.SPACE.join(item.split()[: gate.MADE_WORK_WORDS]))}
    )
    expected = gate.MADE_WORK_QUESTION_PROBLEM.format(item=item[: gate.MADE_WORK_ITEM_WIDTH])
    assert gate.new_question_problem(question_id(), data, None, [item]) == expected


@pytest.mark.parametrize("member", NOT_WITHDRAWN)
def test_must_refuse_a_status_other_than_withdrawn(member: str) -> None:
    status = member
    expected = gate.AGENT_STATUS.format(statuses=gate.LIST_JOIN.join(gate.QUESTION_STATUSES), status=status)
    assert gate.question_status_problem({parking_lot_fields.STATUS: status}) == expected


def test_must_refuse_a_withdrawal_with_no_reason() -> None:
    data = {
        parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN,
        parking_lot_fields.WITHDRAWN_REASON: generated.blank(),
    }
    assert gate.question_status_problem(data) == messages.text(gate.NO_WITHDRAWN_REASON)


def test_control_a_withdrawal_with_its_reason_is_accepted() -> None:
    data = {
        parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN,
        parking_lot_fields.WITHDRAWN_REASON: generated.text(),
    }
    assert gate.question_status_problem(data) is None


def test_control_an_update_setting_no_status_is_accepted() -> None:
    assert gate.question_status_problem({parking_lot_fields.CONTEXT: generated.text()}) is None


@pytest.mark.parametrize("member", [*gate.ANSWER_FIELDS, parking_lot_fields.STATUS])
def test_must_refuse_an_edit_in_place_of_the_answer_or_status(member: str) -> None:
    field = member
    assert gate.question_edit_problem(field, generated.text()) == gate.EDITED_IN_PLACE.format(field=field)


@pytest.mark.parametrize("question_ask_field", gate.QUESTION_ASK_FIELDS)
def test_must_refuse_an_edit_in_place_putting_a_landing_word_in_the_ask(question_ask_field: str) -> None:
    verb, field = landing_verb(), question_ask_field
    assert gate.question_edit_problem(field, around(verb)) == gate.committing_problem(verb, verb, field)


@pytest.mark.parametrize("question_ask_field", gate.QUESTION_ASK_FIELDS)
def test_must_refuse_an_edit_in_place_offering_a_defect(question_ask_field: str) -> None:
    word, field = defect_word(), question_ask_field
    assert gate.question_edit_problem(field, around(word)) == gate.defect_wording_problem(word, field)


@pytest.mark.parametrize("gate_ask_verb", gate.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_must_refuse_an_edit_in_place_asking_to_run_a_gate(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    assert gate.question_edit_problem(parking_lot_fields.QUESTION, asked) == messages.text(gate.GATE_QUESTION_PROBLEM)


def test_control_an_edit_in_place_of_the_context_is_not_judged() -> None:
    assert gate.question_edit_problem(parking_lot_fields.CONTEXT, around(landing_verb())) is None


def test_control_an_edit_in_place_with_no_text_is_not_judged() -> None:
    assert gate.question_edit_problem(parking_lot_fields.QUESTION, None) is None


@pytest.mark.parametrize("question_ask_field", gate.QUESTION_ASK_FIELDS)
def test_control_a_plain_edit_in_place_is_accepted(question_ask_field: str) -> None:
    assert gate.question_edit_problem(question_ask_field, generated.text()) is None


def test_must_refuse_deleting_a_question() -> None:
    assert gate.question_problem(claude_code_protocol.ARTIFACT_DELETE, question_id(), None, None) == messages.text(
        gate.DELETED_QUESTION
    )


def test_must_judge_a_string_replace_as_an_edit_in_place() -> None:
    problem = gate.question_problem(
        claude_code_protocol.STR_REPLACE, question_id(), None, parking_lot_fields.STATUS, generated.text()
    )
    assert problem == gate.EDITED_IN_PLACE.format(field=parking_lot_fields.STATUS)


def test_must_refuse_question_data_that_cannot_be_read() -> None:
    assert gate.question_problem(claude_code_protocol.ARTIFACT_SET, question_id(), None, None) == messages.text(
        gate.UNREADABLE_QUESTION
    )


@pytest.mark.parametrize("member", [claude_code_protocol.ARTIFACT_SET, claude_code_protocol.ARTIFACT_UPDATE])
def test_must_refuse_writing_an_answer_naming_each_field(member: str) -> None:
    data = question_data(**{parking_lot_fields.ANSWER: generated.text(), parking_lot_fields.ANSWERED_AT: instant()})
    expected = gate.ANSWER_WRITTEN.format(fields=gate.OR_JOIN.join(gate.ANSWER_FIELDS))
    assert (
        gate.question_problem(
            member,
            question_id(),
            data,
            None,
        )
        == expected
    )


@pytest.mark.parametrize("gate_ask_verb", gate.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_must_judge_a_landing_word_before_a_gate_ask(gate_ask_verb: str, gate_object: str) -> None:
    verb = landing_verb()
    asked = around(verb) + plain_words.SPACE + gate_ask_verb + plain_words.SPACE + gate_object
    data = question_data(**{parking_lot_fields.QUESTION: asked})
    assert gate.question_problem(
        claude_code_protocol.ARTIFACT_SET, question_id(), data, None
    ) == gate.committing_problem(verb, verb, parking_lot_fields.QUESTION)


@pytest.mark.parametrize("gate_ask_verb", gate.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", gate.GATE_OBJECTS)
def test_must_refuse_a_written_question_asking_to_run_a_gate(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    data = question_data(**{parking_lot_fields.QUESTION: asked})
    assert gate.question_problem(claude_code_protocol.ARTIFACT_UPDATE, question_id(), data, None) == messages.text(
        gate.GATE_QUESTION_PROBLEM
    )


def test_must_refuse_a_written_question_offering_a_defect() -> None:
    word = defect_word()
    data = question_data(**{gate.RECOMMENDATION: around(word)})
    expected = gate.defect_wording_problem(word, gate.RECOMMENDATION)
    assert gate.question_problem(claude_code_protocol.ARTIFACT_UPDATE, question_id(), data, None) == expected


def test_must_judge_a_set_as_a_new_question() -> None:
    doc = generated.lowercase_token()
    assert gate.question_problem(
        claude_code_protocol.ARTIFACT_SET, doc, question_data(), None
    ) == gate.BAD_QUESTION_ID.format(id=doc)


def test_must_judge_an_update_by_its_status() -> None:
    status = parking_lot_fields.ANSWERED
    expected = gate.AGENT_STATUS.format(statuses=gate.LIST_JOIN.join(gate.QUESTION_STATUSES), status=status)
    assert (
        gate.question_problem(
            claude_code_protocol.ARTIFACT_UPDATE, question_id(), {parking_lot_fields.STATUS: status}, None
        )
        == expected
    )


def test_must_hand_a_set_the_answered_rows_and_made_work() -> None:
    run, doc = words(gate.REPEAT_RUN_WORDS), question_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    problem = gate.question_problem(
        claude_code_protocol.ARTIFACT_SET,
        question_id(),
        question_data(**{parking_lot_fields.QUESTION: run}),
        None,
        None,
        [(doc, row)],
    )
    assert problem == already_answered(doc, row[parking_lot_fields.ANSWER])


def test_control_a_question_mark_alone_asks_nothing() -> None:
    assert gate.asks_to_run_a_gate({parking_lot_fields.QUESTION: stop_tokens.QUESTION_MARK}) is False
