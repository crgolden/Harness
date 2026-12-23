from harness.hooks import declaration_fields, declared_verdicts, parking_lot_fields
from harness.shared import plain_words
from harness.testing import generated

ID_JOIN = "-"


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def words(count: int) -> list[str]:
    return [generated.lowercase_token() for _ in range(count)]


def phrase(count: int) -> str:
    return " ".join(words(count))


def test_must_list_every_open_repos_and_standing_item() -> None:
    repo_item = phrase(declared_verdicts.DECLARED_ITEM_WORDS)
    standing_item = phrase(declared_verdicts.DECLARED_ITEM_WORDS)
    data = {
        declaration_fields.REPOS: {generated.repo_name(): [{declaration_fields.ITEM: repo_item}]},
        declaration_fields.STANDING: [{declaration_fields.ITEM: standing_item}],
    }
    assert declared_verdicts.open_items(data) == [repo_item, standing_item]


def test_must_list_an_open_item_tied_to_no_repo_once_beside_its_scoped_copy() -> None:
    ask = phrase(declared_verdicts.DECLARED_ITEM_WORDS)
    data = {
        declaration_fields.REPOS: {generated.repo_name(): [{declaration_fields.ITEM: ask}]},
        declaration_fields.ASKS: [{declaration_fields.ITEM: ask}],
    }
    assert declared_verdicts.open_items(data) == [ask]


def test_control_a_done_item_tied_to_no_repo_is_not_open() -> None:
    data = {
        declaration_fields.ASKS: [
            {declaration_fields.ITEM: phrase(declared_verdicts.DECLARED_ITEM_WORDS), declaration_fields.DONE: True}
        ]
    }
    assert declared_verdicts.open_items(data) == []


def test_must_skip_a_done_item() -> None:
    data = {
        declaration_fields.REPOS: {
            generated.repo_name(): [
                {declaration_fields.ITEM: phrase(declared_verdicts.DECLARED_ITEM_WORDS), declaration_fields.DONE: True}
            ]
        }
    }
    assert declared_verdicts.open_items(data) == []


def test_must_skip_an_entry_that_is_no_item() -> None:
    data = {
        declaration_fields.REPOS: {
            generated.repo_name(): [generated.lowercase_token(), {declaration_fields.ITEM: generated.number()}]
        }
    }
    assert declared_verdicts.open_items(data) == []


def test_must_read_no_items_from_a_declaration_that_is_no_mapping() -> None:
    assert declared_verdicts.open_items([generated.lowercase_token()]) == []


def test_must_name_an_item_whose_words_the_evidence_quotes() -> None:
    item = words(declared_verdicts.DECLARED_ITEM_WORDS)
    evidence = " ".join([generated.lowercase_token(), *item, generated.lowercase_token()])
    assert declared_verdicts.names_declared_item(evidence, [" ".join(item)]) is True


def test_must_name_an_item_through_punctuation_and_case() -> None:
    item = words(declared_verdicts.DECLARED_ITEM_WORDS)
    evidence = " ".join(word.upper() + "," for word in item)
    assert declared_verdicts.names_declared_item(evidence, [" ".join(item)]) is True


def test_control_one_word_short_names_no_item() -> None:
    item = words(declared_verdicts.DECLARED_ITEM_WORDS)
    _, *rest = item
    assert declared_verdicts.names_declared_item(" ".join(rest), [" ".join(item)]) is False


def test_control_a_window_of_stopwords_names_no_item() -> None:
    stopwords = sorted(declared_verdicts.ITEM_STOPWORDS)[: declared_verdicts.DECLARED_ITEM_WORDS]
    item = " ".join([*stopwords, generated.lowercase_token()])
    assert declared_verdicts.names_declared_item(" ".join(stopwords), [item]) is False


def test_must_name_an_item_shorter_than_the_window_when_quoted_whole() -> None:
    *short, _ = words(declared_verdicts.DECLARED_ITEM_WORDS)
    item = " ".join(short)
    assert declared_verdicts.names_declared_item(item, [item]) is True


def test_must_wait_on_a_needs_operator_verdict_naming_a_parked_question() -> None:
    evidence = plain_words.SPACE.join((generated.lowercase_token(), question_id(), generated.lowercase_token()))
    assert declared_verdicts.waits_on_question(declared_verdicts.NEEDS_OPERATOR, evidence) is True


def test_control_an_outstanding_verdict_naming_a_question_waits_on_nothing() -> None:
    evidence = question_id()
    assert declared_verdicts.waits_on_question(declared_verdicts.OUTSTANDING, evidence) is False


def test_control_a_question_id_inside_a_word_is_no_question() -> None:
    evidence = generated.lowercase_token() + ID_JOIN + question_id()
    assert declared_verdicts.waits_on_question(declared_verdicts.NEEDS_OPERATOR, evidence) is False
