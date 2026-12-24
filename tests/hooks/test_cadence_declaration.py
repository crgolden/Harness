import os
from typing import Any

from harness.hooks import declaration_fields, operator_approval, parking_lot_fields
from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_temp, plain_words, session_home, stop_tokens, workspace_names
from harness.testing import generated
from tests.hooks.cadence_bench import Bench
from tests.words import folder, line, word


def words(count: int) -> str:
    return line(*[word() for _ in range(count)])


def declared(bench: Bench, repos: dict[str, Any]) -> str:
    path = bench.declaration_path(generated.session_id())
    bench.views[path] = {declaration_fields.REPOS: repos}
    return path


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def products_folder() -> str:
    return folder(word(), claude_temp.WORK_PRODUCTS)


def edit_problem(path: object, products: str) -> str | None:
    return gate.work_product_edit_problem(path, products=lambda: [products])


def test_must_refuse_an_edit_of_a_declaration_naming_the_cli() -> None:
    products = products_folder()
    declaration_file = os.path.join(products, generated.file_name(session_home.JSON_SUFFIX))
    reason = gate.DECLARATION_CLI_REASON.format(path=declaration_file)
    assert edit_problem(declaration_file, products) == reason


def test_must_refuse_an_edit_of_a_declarations_event_log_naming_the_declaration() -> None:
    products = products_folder()
    declaration_file = os.path.join(products, generated.file_name(session_home.JSON_SUFFIX))
    events = declaration_file + claude_temp.EVENTS_SUFFIX
    assert edit_problem(events, products) == gate.DECLARATION_CLI_REASON.format(path=declaration_file)


def test_control_a_file_in_the_folder_that_is_no_json_is_never_refused() -> None:
    products = products_folder()
    assert edit_problem(os.path.join(products, generated.file_name(workspace_names.PYTHON_SUFFIX)), products) is None


def test_control_a_declaration_shaped_file_in_a_subfolder_is_never_refused() -> None:
    products = products_folder()
    assert edit_problem(os.path.join(products, word(), generated.file_name(session_home.JSON_SUFFIX)), products) is None


def test_control_a_path_that_is_no_string_is_never_refused() -> None:
    assert edit_problem(None, products_folder()) is None


def test_must_map_each_item_to_its_approval() -> None:
    bench = Bench()
    repo, item, approval = generated.repo_name(), words(gate.UNTIL_MIN_WORDS), words(operator_approval.MIN_QUOTED_WORDS)
    entries = [
        {declaration_fields.ITEM: item, declaration_fields.APPROVAL: approval},
        {declaration_fields.ITEM: words(gate.UNTIL_MIN_WORDS)},
    ]
    path = declared(bench, {repo: entries})
    assert gate.item_approvals(path, cadence=bench.cadence) == {repo: {item: approval}}


def test_must_map_each_item_stripped_to_the_question_that_approved_it() -> None:
    bench = Bench()
    repo, item, approver = generated.repo_name(), words(gate.UNTIL_MIN_WORDS), question_id()
    padded = plain_words.SPACE + item + plain_words.SPACE
    entries = [
        {declaration_fields.ITEM: padded, declaration_fields.APPROVED_BY: approver},
        {declaration_fields.ITEM: words(gate.UNTIL_MIN_WORDS)},
    ]
    path = declared(bench, {repo: entries})
    assert gate.item_approvers(path, cadence=bench.cadence) == {repo: {item: approver}}


def test_must_keep_an_until_link_whatever_its_value() -> None:
    bench = Bench()
    repo, item = generated.repo_name(), words(gate.UNTIL_MIN_WORDS)
    entries = [
        {declaration_fields.ITEM: item, declaration_fields.UNTIL: None},
        {declaration_fields.ITEM: words(gate.UNTIL_MIN_WORDS)},
    ]
    path = declared(bench, {repo: entries})
    assert gate.item_links(path, cadence=bench.cadence) == {repo: {item: None}}


def test_control_a_missing_declaration_reads_as_no_entries() -> None:
    bench = Bench()
    assert gate.declared_entries(bench.declaration_path(generated.session_id()), cadence=bench.cadence) == {}


def test_must_skip_a_repo_whose_entries_are_no_list() -> None:
    bench = Bench()
    path = declared(bench, {generated.repo_name(): words(gate.UNTIL_MIN_WORDS)})
    assert gate.declared_entries(path, cadence=bench.cadence) == {}


def test_must_skip_an_entry_with_no_text_item() -> None:
    bench = Bench()
    repo, kept = generated.repo_name(), {declaration_fields.ITEM: words(gate.UNTIL_MIN_WORDS)}
    path = declared(bench, {repo: [kept, {declaration_fields.ITEM: generated.number()}, words(gate.UNTIL_MIN_WORDS)]})
    assert gate.declared_entries(path, cadence=bench.cadence) == {repo: [kept]}


def test_control_a_view_with_no_repos_reads_as_no_entries() -> None:
    bench = Bench()
    path = bench.declaration_path(generated.session_id())
    bench.views[path] = {declaration_fields.REPOS: words(gate.UNTIL_MIN_WORDS)}
    assert gate.declared_entries(path, cadence=bench.cadence) == {}


def test_must_read_each_triple_stripped_with_its_flag_and_plant() -> None:
    first, second, plant = words(gate.UNTIL_MIN_WORDS), words(gate.UNTIL_MIN_WORDS), word()
    entries = [
        {declaration_fields.ITEM: plain_words.SPACE + first + plain_words.SPACE, declaration_fields.DONE: False},
        {declaration_fields.ITEM: second, declaration_fields.DONE: True, declaration_fields.PLANT: plant},
    ]
    assert gate.declared_triples(entries) == [(first, False, None), (second, True, plant)]


def test_must_refuse_triples_holding_a_blank_item() -> None:
    entries = [{declaration_fields.ITEM: plain_words.SPACE, declaration_fields.DONE: False}]
    assert gate.declared_triples(entries) is None


def test_must_refuse_triples_holding_a_done_flag_that_is_no_boolean() -> None:
    entries = [{declaration_fields.ITEM: words(gate.UNTIL_MIN_WORDS), declaration_fields.DONE: word()}]
    assert gate.declared_triples(entries) is None


def test_must_refuse_triples_holding_a_blank_plant() -> None:
    entries = [
        {
            declaration_fields.ITEM: words(gate.UNTIL_MIN_WORDS),
            declaration_fields.DONE: True,
            declaration_fields.PLANT: plain_words.SPACE,
        }
    ]
    assert gate.declared_triples(entries) is None


def test_must_refuse_triples_holding_an_entry_that_is_no_mapping() -> None:
    assert gate.declared_triples([words(gate.UNTIL_MIN_WORDS)]) is None


def test_must_refuse_triples_of_entries_that_are_no_list() -> None:
    assert gate.declared_triples(words(gate.UNTIL_MIN_WORDS)) is None


def test_must_read_each_dropped_item_stripped_with_its_approval() -> None:
    item, approval = words(gate.UNTIL_MIN_WORDS), words(operator_approval.MIN_QUOTED_WORDS)
    entries = [{declaration_fields.ITEM: item + plain_words.SPACE, declaration_fields.APPROVAL: approval}]
    assert gate.dropped_pairs(entries) == [(item, approval)]


def test_must_refuse_a_dropped_item_with_no_approval() -> None:
    assert gate.dropped_pairs([{declaration_fields.ITEM: words(gate.UNTIL_MIN_WORDS)}]) is None


def test_must_refuse_a_dropped_entry_with_no_item() -> None:
    assert gate.dropped_pairs([{declaration_fields.APPROVAL: words(operator_approval.MIN_QUOTED_WORDS)}]) is None


def test_must_refuse_a_dropped_entry_that_is_no_mapping() -> None:
    assert gate.dropped_pairs([words(gate.UNTIL_MIN_WORDS)]) is None


def test_must_refuse_dropped_entries_that_are_no_list() -> None:
    assert gate.dropped_pairs(words(gate.UNTIL_MIN_WORDS)) is None


def test_must_key_one_declaration_alike_under_two_homes() -> None:
    name = generated.session_id() + session_home.JSON_SUFFIX
    first = folder(word(), word(), claude_temp.WORK_PRODUCTS, name)
    second = folder(word(), claude_temp.WORK_PRODUCTS, name)
    assert gate.declaration_key(first) == gate.declaration_key(second)


def test_control_another_session_s_declaration_keys_apart() -> None:
    home = folder(word(), claude_temp.WORK_PRODUCTS)
    first = os.path.join(home, generated.session_id() + session_home.JSON_SUFFIX)
    second = os.path.join(home, generated.session_id() + session_home.JSON_SUFFIX)
    assert gate.declaration_key(first) != gate.declaration_key(second)


def test_must_find_the_item_whose_words_the_until_quotes() -> None:
    quote = words(gate.UNTIL_MIN_WORDS)
    target, linked = line(word(), quote, word()), words(gate.UNTIL_MIN_WORDS)
    assert gate.until_targets(quote, linked, [target, linked]) == [target]


def test_must_find_nothing_for_an_until_too_short() -> None:
    quote = words(generated.positive_below(gate.UNTIL_MIN_WORDS))
    linked = words(gate.UNTIL_MIN_WORDS)
    assert gate.until_targets(quote, linked, [line(quote, word()), linked]) == []


def test_must_find_nothing_for_an_until_that_is_no_text() -> None:
    linked = words(gate.UNTIL_MIN_WORDS)
    assert gate.until_targets(None, linked, [words(gate.UNTIL_MIN_WORDS), linked]) == []


def test_must_never_find_the_linked_item_itself() -> None:
    quote = words(gate.UNTIL_MIN_WORDS)
    linked = line(quote, word())
    assert gate.until_targets(quote, linked, [linked]) == []


def test_must_match_an_until_on_whole_words_only() -> None:
    quote = words(gate.UNTIL_MIN_WORDS)
    linked = words(gate.UNTIL_MIN_WORDS)
    assert gate.until_targets(quote, linked, [word() + quote + word(), linked]) == []


def test_must_hold_a_done_item_open_while_the_item_it_waits_on_is_open() -> None:
    quote = words(gate.UNTIL_MIN_WORDS)
    waited, held = line(quote, word()), words(gate.UNTIL_MIN_WORDS)
    entries: list[gate.DeclaredItem] = [(waited, False, None), (held, True, None)]
    assert gate.until_held(entries, {held: quote}) == {held}


def test_control_a_done_item_is_released_once_what_it_waits_on_is_done() -> None:
    quote = words(gate.UNTIL_MIN_WORDS)
    waited, held = line(quote, word()), words(gate.UNTIL_MIN_WORDS)
    entries: list[gate.DeclaredItem] = [(waited, True, None), (held, True, None)]
    assert gate.until_held(entries, {held: quote}) == set()


def test_must_follow_a_chain_of_until_links() -> None:
    first_quote, second_quote = words(gate.UNTIL_MIN_WORDS), words(gate.UNTIL_MIN_WORDS)
    waited, middle, last = line(first_quote, word()), line(second_quote, word()), words(gate.UNTIL_MIN_WORDS)
    entries: list[gate.DeclaredItem] = [(waited, False, None), (middle, True, None), (last, True, None)]
    assert gate.until_held(entries, {middle: first_quote, last: second_quote}) == {middle, last}


def test_control_a_link_of_an_undeclared_item_holds_nothing() -> None:
    quote = words(gate.UNTIL_MIN_WORDS)
    waited = line(quote, word())
    entries: list[gate.DeclaredItem] = [(waited, False, None)]
    assert gate.until_held(entries, {words(gate.UNTIL_MIN_WORDS): quote}) == set()


class Said:
    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.keys: list[str] = []

    def __call__(self, key: str) -> list[str]:
        self.keys.append(key)
        return self.texts


def test_must_approve_the_operator_s_words_quoted_verbatim() -> None:
    approval = words(operator_approval.MIN_QUOTED_WORDS)
    assert gate.operator_approved(approval, Said(line(word(), approval, word())))


def test_must_look_up_the_operator_s_words_by_the_approval_s_folded_words() -> None:
    approval = words(operator_approval.MIN_QUOTED_WORDS).upper()
    said = Said(line(word(), approval, word()))
    gate.operator_approved(approval, said)
    assert said.keys == [plain_words.normalised_words(approval)]


def test_must_look_up_nothing_for_a_quote_too_short() -> None:
    said = Said(generated.text())
    gate.operator_approved(words(generated.positive_below(operator_approval.MIN_QUOTED_WORDS)), said)
    assert said.keys == []


def test_must_refuse_the_operator_s_words_quoted_from_a_sentence_that_asks() -> None:
    approval = words(operator_approval.MIN_QUOTED_WORDS)
    assert not gate.operator_approved(approval, Said(line(word(), approval, word()) + stop_tokens.QUESTION_MARK))


def test_must_refuse_a_quote_too_short() -> None:
    approval = words(generated.positive_below(operator_approval.MIN_QUOTED_WORDS))
    assert not gate.operator_approved(approval, Said(line(word(), approval, word())))


def test_must_refuse_words_the_operator_never_wrote() -> None:
    assert not gate.operator_approved(words(operator_approval.MIN_QUOTED_WORDS), Said(words(gate.UNTIL_MIN_WORDS)))


def test_must_approve_a_short_answer_naming_and_approving_its_question() -> None:
    approval = line(operator_approval.APPROVE, question_id())
    assert gate.operator_approved(approval, Said(line(word(), approval, word())))


def test_must_refuse_a_short_answer_the_operator_negated() -> None:
    approval = line(operator_approval.APPROVE, question_id())
    assert not gate.operator_approved(approval, Said(line(operator_approval.NOT, approval)))


def long_question_approval() -> str:
    return line(operator_approval.APPROVE, question_id(), words(gate.BARE_APPROVAL_WORDS))


def test_must_refuse_a_long_quote_approving_a_question_taken_from_a_sentence_that_asks() -> None:
    approval = long_question_approval()
    assert not gate.operator_approved(approval, Said(line(word(), approval, word()) + stop_tokens.QUESTION_MARK))


def test_control_a_long_quote_approving_a_question_from_a_statement_is_approved() -> None:
    approval = long_question_approval()
    assert gate.operator_approved(approval, Said(line(word(), approval, word())))


def test_must_refuse_a_short_answer_no_message_holds() -> None:
    assert not gate.operator_approved(
        line(operator_approval.APPROVE, question_id()), Said(line(operator_approval.APPROVE, question_id()))
    )
