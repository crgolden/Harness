import pytest

from harness.hooks import landing_words, parking_lot_fields, question_authority
from harness.hooks import record_rules as check
from harness.shared import messages, plain_words, stop_tokens
from harness.testing import generated
from tests import picks
from tests.hooks.parked_bench import Record, doc_id, moment, stamp, words


def log_id() -> str:
    return str(generated.number()).zfill(check.LOG_ID_DIGITS) + parking_lot_fields.ID_JOIN + generated.lowercase_token()


def landing_verb(landing_verb_member: str = picks.first(landing_words.LANDING_VERBS)) -> str:
    return landing_verb_member


def defect_word(plain_defect_word: str = picks.first(question_authority.PLAIN_DEFECT_WORDS)) -> str:
    return plain_defect_word


def not_settled(document: str) -> str:
    return check.NOT_SETTLED + plain_words.SPACE + check.short_id(document) + stop_tokens.TOKEN_COLON


def question_data(**changes: object) -> Record:
    data: Record = {
        parking_lot_fields.QUESTION: words(check.REPEAT_RUN_WORDS) + stop_tokens.QUESTION_MARK,
        parking_lot_fields.CONTEXT: generated.text(),
        parking_lot_fields.RECOMMENDATION: generated.text(),
        parking_lot_fields.OPTIONS: [generated.text()],
        parking_lot_fields.AUTHORITY: picks.first(question_authority.AUTHORITIES),
    }
    return {**data, **changes}


def answered(answer: str | None = None, **changes: object) -> Record:
    data: Record = {
        parking_lot_fields.QUESTION: generated.text(),
        parking_lot_fields.ANSWER: answer or generated.text(),
        parking_lot_fields.ANSWERED_AT: stamp(moment()),
    }
    return {**data, **changes}


def log_data(**changes: object) -> Record:
    return {check.SUMMARY: generated.text(), check.EVIDENCE: generated.text(), **changes}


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
    data = question_data(**{parking_lot_fields.RECOMMENDATION: around(verb)})
    assert check.asks_about_committing(data) == check.committing_problem(verb, verb, parking_lot_fields.RECOMMENDATION)


def test_must_refuse_a_landing_word_in_an_option_naming_it_an_option() -> None:
    verb = landing_verb()
    data = question_data(**{parking_lot_fields.OPTIONS: [generated.text(), around(verb)]})
    problem = check.asks_about_committing(data)
    assert (problem, check.AN_OPTION in str(problem)) == (
        check.committing_problem(verb, verb, parking_lot_fields.OPTIONS),
        True,
    )


def test_must_name_the_whole_word_a_landing_word_sits_in() -> None:
    word = generated.lowercase_token() + parking_lot_fields.ID_JOIN + landing_words.COMMIT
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
    data = question_data(**{parking_lot_fields.RECOMMENDATION: around(word)})
    assert check.offers_a_defect(data) == check.defect_wording_problem(word, parking_lot_fields.RECOMMENDATION)


def test_must_refuse_a_defect_offer_in_an_option() -> None:
    word = defect_word()
    data = question_data(**{parking_lot_fields.OPTIONS: [around(word)]})
    assert check.offers_a_defect(data) == check.defect_wording_problem(word, parking_lot_fields.OPTIONS)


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
    assert check.asks_to_run_a_gate(question_data(**{parking_lot_fields.OPTIONS: [asked]})) is True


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
    run, doc = words(check.REPEAT_RUN_WORDS), doc_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: around(run)}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_must_find_a_repeat_sharing_a_run_with_the_answer() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), doc_id()
    row = answered(run)
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)]) == (doc, run)


def test_must_find_a_repeat_sharing_a_run_with_the_context() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), doc_id()
    row = answered(**{parking_lot_fields.CONTEXT: run})
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_must_find_a_repeat_whatever_its_case() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), doc_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run.upper()}), [(doc, row)]) == (
        doc,
        row[parking_lot_fields.ANSWER],
    )


def test_control_a_run_one_word_short_is_no_repeat() -> None:
    *short, _ = words(check.REPEAT_RUN_WORDS).split()
    run = plain_words.SPACE.join(short)
    rows = [(doc_id(), answered(**{parking_lot_fields.QUESTION: run}))]
    assert check.answered_repeat(question_data(**{parking_lot_fields.QUESTION: run}), rows) is None


def test_control_a_not_settled_sentence_naming_the_question_lets_it_stand() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), doc_id()
    data = question_data(**{parking_lot_fields.QUESTION: run, parking_lot_fields.CONTEXT: around(not_settled(doc))})
    assert check.answered_repeat(data, [(doc, answered(**{parking_lot_fields.QUESTION: run}))]) is None


def test_must_find_a_repeat_whose_not_settled_sentence_names_another_question() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), doc_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    data = question_data(
        **{parking_lot_fields.QUESTION: run, parking_lot_fields.CONTEXT: around(not_settled(doc_id()))}
    )
    assert check.answered_repeat(data, [(doc, row)]) == (doc, row[parking_lot_fields.ANSWER])


def test_control_no_answered_rows_is_no_repeat() -> None:
    assert check.answered_repeat(question_data(), ()) is None


def test_control_a_new_question_breaking_no_rule_is_parked() -> None:
    assert check.question_problem(doc_id(), question_data(), ()) is None


def test_must_refuse_a_question_id_not_shaped_qn_slug() -> None:
    doc = generated.lowercase_token()
    assert check.question_problem(doc, question_data(), ()) == check.BAD_QUESTION_ID.format(id=doc)


@pytest.mark.parametrize("question_text_field", check.QUESTION_TEXT_FIELDS)
def test_must_refuse_a_question_missing_a_text_field(question_text_field: str) -> None:
    field = question_text_field
    data = question_data(**{field: generated.blank()})
    assert check.question_problem(doc_id(), data, ()) == check.MISSING_QUESTION_FIELDS.format(fields=field)


def test_must_refuse_a_question_with_no_options() -> None:
    data = question_data(**{parking_lot_fields.OPTIONS: []})
    assert check.question_problem(doc_id(), data, ()) == check.MISSING_QUESTION_FIELDS.format(
        fields=parking_lot_fields.OPTIONS
    )


def test_must_refuse_a_question_with_a_blank_option() -> None:
    data = question_data(**{parking_lot_fields.OPTIONS: [generated.text(), generated.blank()]})
    assert check.question_problem(doc_id(), data, ()) == check.MISSING_QUESTION_FIELDS.format(
        fields=parking_lot_fields.OPTIONS
    )


def test_must_name_every_missing_field_at_once() -> None:
    data = question_data(**{parking_lot_fields.CONTEXT: None, parking_lot_fields.OPTIONS: None})
    expected = check.MISSING_QUESTION_FIELDS.format(
        fields=check.LIST_JOIN.join((parking_lot_fields.CONTEXT, parking_lot_fields.OPTIONS))
    )
    assert check.question_problem(doc_id(), data, ()) == expected


def test_must_refuse_a_new_question_naming_no_authority() -> None:
    data = question_data(**{parking_lot_fields.AUTHORITY: None})
    assert check.question_problem(doc_id(), data, ()) == check.authority_problem(data)


def test_must_refuse_a_new_question_repeating_an_answered_one_naming_its_answer() -> None:
    run, doc = words(check.REPEAT_RUN_WORDS), doc_id()
    row = answered(**{parking_lot_fields.QUESTION: run})
    expected = already_answered(doc, row[parking_lot_fields.ANSWER])
    assert (
        check.question_problem(doc_id(), question_data(**{parking_lot_fields.QUESTION: run}), [(doc, row)]) == expected
    )


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_judge_a_landing_word_before_a_gate_ask(gate_ask_verb: str, gate_object: str) -> None:
    verb = landing_verb()
    asked = around(verb) + plain_words.SPACE + gate_ask_verb + plain_words.SPACE + gate_object
    data = question_data(**{parking_lot_fields.QUESTION: asked})
    expected = check.committing_problem(verb, verb, parking_lot_fields.QUESTION)
    assert check.question_problem(doc_id(), data, ()) == expected


@pytest.mark.parametrize("gate_ask_verb", check.GATE_ASK_VERBS)
@pytest.mark.parametrize("gate_object", check.GATE_OBJECTS)
def test_must_refuse_a_question_asking_to_run_a_gate(gate_ask_verb: str, gate_object: str) -> None:
    asked = around(gate_ask_verb + plain_words.SPACE + gate_object)
    data = question_data(**{parking_lot_fields.QUESTION: asked})
    assert check.question_problem(doc_id(), data, ()) == messages.text(check.GATE_QUESTION_PROBLEM)


def test_must_refuse_a_question_offering_a_defect() -> None:
    word = defect_word()
    data = question_data(**{parking_lot_fields.RECOMMENDATION: around(word)})
    expected = check.defect_wording_problem(word, parking_lot_fields.RECOMMENDATION)
    assert check.question_problem(doc_id(), data, ()) == expected


def test_control_a_question_mark_alone_asks_nothing() -> None:
    assert check.asks_to_run_a_gate({parking_lot_fields.QUESTION: stop_tokens.QUESTION_MARK}) is False


def test_must_refuse_a_reply_holding_no_text() -> None:
    assert check.reply_problem(generated.blank()) == messages.text(check.NO_REPLY)


def test_control_a_reply_holding_text_is_accepted() -> None:
    assert check.reply_problem(generated.text()) is None


@pytest.mark.parametrize("log_text_field", check.LOG_TEXT_FIELDS)
def test_must_refuse_a_ledger_entry_missing_a_text_field(log_text_field: str) -> None:
    field = log_text_field
    entry = log_data(**{field: generated.blank()})
    assert check.log_problem(log_id(), entry) == check.MISSING_LOG_FIELDS.format(fields=field)


def test_must_refuse_a_ledger_id_not_shaped_nn_slug() -> None:
    entry_id = generated.lowercase_token()
    assert check.log_problem(entry_id, log_data()) == check.BAD_LOG_ID.format(id=entry_id)


def test_control_a_whole_ledger_entry_is_accepted() -> None:
    assert check.log_problem(log_id(), log_data()) is None
