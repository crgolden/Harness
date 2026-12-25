from typing import Any

from harness.hooks import declaration_fields, parking_lot_fields
from harness.hooks import stop_check as check
from harness.hooks import work_product_closure as closure
from harness.shared import plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.items_bench import Bench, Refusing, Unloadable, declaration, item, question
from tests.hooks.stop_bench import Raising
from tests.words import line, quoted, word

NEEDED = stop_tokens.NEEDED + stop_tokens.TOKEN_COLON


def needed(*words: str) -> str:
    return line(NEEDED, *words)


def held(text: str, doc_id: str) -> dict[str, Any]:
    return {declaration_fields.ITEM: text, declaration_fields.DONE: False, declaration_fields.PENDING: doc_id}


def approved(text: str, approval: dict[str, str]) -> dict[str, Any]:
    return {declaration_fields.ITEM: text, declaration_fields.DONE: False, declaration_fields.APPROVAL: approval}


def test_must_find_an_item_named_with_a_mark_on_its_last_word() -> None:
    named = line(word(), word())
    text = line(NEEDED, word(), named + stop_tokens.QUESTION_MARK)
    assert check.names_item(check.stop_words(text), named)


def test_must_find_the_last_four_words_of_a_longer_item() -> None:
    first, second, third, fourth, fifth = word(), word(), word(), word(), word()
    spoken = check.stop_words(needed(word(), second, third, fourth, fifth))
    assert check.names_item(spoken, line(first, second, third, fourth, fifth))


def test_control_three_words_of_a_longer_item_name_nothing() -> None:
    first, second, third, fourth, fifth = word(), word(), word(), word(), word()
    spoken = check.stop_words(needed(word(), first, second, third))
    assert not check.names_item(spoken, line(first, second, third, fourth, fifth))


def test_control_a_word_run_into_another_names_nothing() -> None:
    first, second = word(), word()
    assert not check.names_item(check.stop_words(needed(first, second + word())), line(first, second))


def test_must_read_the_item_s_words_in_capitals() -> None:
    first, second = word(), word()
    assert check.names_item(check.stop_words(needed(first.upper(), second.upper())), line(first, second))


def test_must_read_the_closing_question() -> None:
    first, second = word(), word()
    text = line(word(), first, second) + stop_tokens.QUESTION_MARK
    assert check.names_item(check.stop_words(text), line(first, second))


def test_control_an_item_named_only_inside_a_fence_is_not_named() -> None:
    first, second = word(), word()
    fenced = plain_words.FENCE + text_lines.LINE_END + needed(first, second) + text_lines.LINE_END + plain_words.FENCE
    assert not check.names_item(check.stop_words(fenced + text_lines.LINE_END + needed(word())), line(first, second))


def test_control_an_item_named_in_a_plain_line_is_not_named() -> None:
    first, second = word(), word()
    assert not check.names_item(check.stop_words(line(first, second)), line(first, second))


def test_must_list_every_open_item_when_the_stop_names_none() -> None:
    first, second = word(), word()
    declared = {word(): [(first, False, None), (second, False, None)]}
    assert check.unworked_of(needed(word()), declared, set()) == [first, second]


def test_control_a_stop_naming_one_open_item_lists_none() -> None:
    first, second = word(), word()
    declared = {word(): [(first, False, None), (second, False, None)]}
    assert check.unworked_of(needed(second), declared, set()) == []


def test_control_a_done_item_is_no_unworked_item() -> None:
    assert check.unworked_of(needed(word()), {word(): [(word(), True, None)]}, set()) == []


def test_control_an_item_pending_on_a_question_is_no_unworked_item() -> None:
    text = word()
    assert check.unworked_of(needed(word()), {word(): [(text, False, None)]}, {text}) == []


def test_must_hold_the_stripped_text_of_an_item_pending_on_a_question() -> None:
    text = word()
    data = declaration({word(): [held(plain_words.SPACE + text + plain_words.SPACE, question())]})
    assert check.pending_item_texts(data) == {text}


def test_control_an_item_pending_on_nothing_is_not_held() -> None:
    assert check.pending_item_texts(declaration({word(): [item()]})) == set()


def test_control_no_declaration_holds_no_pending_item() -> None:
    assert check.pending_item_texts(None) == set()


def test_must_name_no_unworked_item_with_no_transcript() -> None:
    bench = Bench()
    assert check.unworked_open_items(needed(word()), handle.EMPTY, items=bench.items) == []
    assert bench.cadence.asked == []


def test_must_list_the_open_items_of_the_parsed_work_product() -> None:
    bench, text = Bench(), word()
    bench.cadence.declare({word(): [(text, False)]})
    assert check.unworked_open_items(needed(word()), bench.transcript, items=bench.items) == [text]


def test_must_read_the_work_product_and_declaration_at_the_path_the_cadence_names() -> None:
    bench = Bench()
    bench.cadence.declare({word(): [(word(), False)]})
    check.unworked_open_items(needed(word()), bench.transcript, items=bench.items)
    assert (bench.cadence.asked, bench.cadence.parsed_paths, bench.reads) == (
        [bench.transcript],
        [bench.cadence.path],
        [bench.cadence.path],
    )


def test_control_an_item_the_declaration_holds_pending_is_no_unworked_item() -> None:
    bench, text = Bench(), word()
    bench.data = declaration({word(): [held(text, question())]})
    bench.cadence.declare({word(): [(text, False)]})
    assert check.unworked_open_items(needed(word()), bench.transcript, items=bench.items) == []


def test_must_name_no_unworked_item_when_no_cadence_loads() -> None:
    bench = Bench()
    bench.cadence = None
    assert check.unworked_open_items(needed(word()), bench.transcript, items=bench.items) == []


def test_must_name_no_unworked_item_when_no_work_product_parses() -> None:
    bench = Bench()
    assert check.unworked_open_items(needed(word()), bench.transcript, items=bench.items) == []


def test_must_read_a_declaration_that_cannot_open_as_holding_nothing_pending() -> None:
    bench, text = Bench(), word()
    bench.reader = Refusing(OSError)
    bench.cadence.declare({word(): [(text, False)]})
    assert check.unworked_open_items(needed(word()), bench.transcript, items=bench.items) == [text]
    assert bench.errors == []


def test_must_record_a_failure_and_name_no_unworked_item() -> None:
    bench = Bench()
    bench.cadence = Unloadable()
    assert check.unworked_open_items(needed(word()), bench.transcript, items=bench.items) == []
    assert bench.errors


def test_must_quote_the_operator_s_words_behind_an_item() -> None:
    words = word()
    assert check.approval_sentence({declaration_fields.WORDS: words}) == check.said(
        check.APPROVED_BY_WORDS, words=words
    )


def test_must_name_the_question_whose_answer_approved_an_item() -> None:
    asked = question()
    expected = check.said(check.APPROVED_BY_ANSWER, question=asked)
    assert check.approval_sentence({parking_lot_fields.QUESTION: asked}) == expected


def test_must_quote_the_words_over_the_question() -> None:
    words = word()
    approval = {declaration_fields.WORDS: words, parking_lot_fields.QUESTION: question()}
    assert check.approval_sentence(approval) == check.said(check.APPROVED_BY_WORDS, words=words)


def test_control_an_approval_that_is_no_mapping_quotes_nothing() -> None:
    assert check.approval_sentence(word()) is None


def test_control_an_approval_with_neither_quotes_nothing() -> None:
    assert check.approval_sentence({word(): word()}) is None


def test_must_find_the_entry_whose_flattened_item_is_the_one_quoted() -> None:
    first, second = word(), word()
    entry = item()
    entry[declaration_fields.ITEM] = first + text_lines.LINE_END + second
    assert check.declared_entry(declaration({word(): [entry]}), line(first, second)) is entry


def test_control_no_entry_holds_an_item_never_declared() -> None:
    assert check.declared_entry(declaration({word(): [item()]}), word()) is None


def test_control_a_declaration_with_no_repos_holds_no_entry() -> None:
    assert check.declared_entry(None, word()) is None


def test_must_name_the_approval_of_the_item_in_the_session_s_declaration() -> None:
    bench, text, words = Bench(), word(), word()
    bench.data = declaration({word(): [approved(text, {declaration_fields.WORDS: words})]})
    expected = check.said(check.APPROVED_BY_WORDS, words=words)
    assert check.item_approval(bench.transcript, text, items=bench.items) == expected
    assert bench.reads == [bench.cadence.path]


def test_must_name_no_approval_when_the_declaration_cannot_open() -> None:
    bench = Bench()
    bench.reader = Refusing(OSError)
    assert check.item_approval(bench.transcript, word(), items=bench.items) is None
    assert bench.errors == []


def test_must_record_a_failure_and_name_no_approval() -> None:
    bench = Bench()
    bench.reader = Raising()
    assert check.item_approval(bench.transcript, word(), items=bench.items) is None
    assert bench.errors


def test_must_send_the_session_to_its_next_item_with_its_approval() -> None:
    bench, text, words = Bench(), word(), word()
    bench.data = declaration({word(): [approved(text, {declaration_fields.WORDS: words})]})
    expected = check.next_item_text(text, check.said(check.APPROVED_BY_WORDS, words=words))
    assert check.next_item_action(text, bench.transcript, items=bench.items) == expected


def test_must_quote_the_next_item_then_its_approval_then_the_work() -> None:
    text, approval = word(), word()
    expected = check.said(check.NEXT_ITEM_QUOTE, item=text) + approval + check.said(check.NEXT_ITEM_WORK)
    assert check.next_item_text(text, approval) == expected


def test_control_an_item_with_no_approval_names_none_between_quote_and_work() -> None:
    text = word()
    assert check.next_item_text(text, None) == check.said(check.NEXT_ITEM_QUOTE, item=text) + check.said(
        check.NEXT_ITEM_WORK
    )


def test_must_answer_first_when_the_operator_only_asks() -> None:
    bench, text = Bench(), word()
    bench.operator.answer = word() + stop_tokens.QUESTION_MARK
    assert check.next_item_action(text, bench.transcript, items=bench.items) == check.said(
        check.ASKED_ITEM_ACTION, item=text
    )


def test_must_read_the_operator_s_newest_words_of_this_transcript() -> None:
    bench = Bench()
    check.next_item_action(word(), bench.transcript, items=bench.items)
    assert bench.operator.args == (bench.transcript,)


def test_must_send_an_item_whose_wait_expired_to_fetch_and_rebase() -> None:
    bench, text, detail = Bench(), word(), word()
    expected = check.said(check.EXPIRED_WAIT_ACTION, item=text, detail=detail)
    assert check.next_item_action(text, bench.transcript, detail, items=bench.items) == expected


def test_must_list_each_undone_item_outside_the_repos_a_gate_runs_on() -> None:
    repo, gated, first = word(), word(), word()
    repos = {repo: [(first, False, None), (word(), True, None)], gated: [(word(), False, None)]}
    assert check.undone_items(repos, {gated}) == [first]


def peer_waits(bench: Bench, text: str, state: str, detail: str) -> None:
    bench.peer_waits.answer = ([(word(), text, state, detail, generated.session_id())], [])


def test_control_an_item_whose_peer_wait_is_verified_is_not_workable() -> None:
    bench, text = Bench(), word()
    peer_waits(bench, text, closure.WAITING, word())
    assert check.workable_detail(check.ItemWaits(bench.transcript, bench.items), text) is None


def test_must_hand_back_the_detail_of_an_expired_wait() -> None:
    bench, text, detail = Bench(), word(), word()
    peer_waits(bench, text, closure.EXPIRED, detail)
    assert check.workable_detail(check.ItemWaits(bench.transcript, bench.items), text) == (detail,)


def test_must_hand_back_no_detail_for_an_item_declaring_no_wait() -> None:
    bench = Bench()
    assert check.workable_detail(check.ItemWaits(bench.transcript, bench.items), word()) == (None,)


def test_must_name_no_workable_item_with_no_transcript() -> None:
    bench = Bench()
    assert check.workable_item_or_holds(handle.EMPTY, items=bench.items) == (None, None, [])
    assert bench.cadence.asked == []


def test_must_name_the_first_undone_item() -> None:
    bench, first = Bench(), word()
    bench.cadence.declare({word(): [(first, False), (word(), False)]})
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (first, None, [])


def test_must_skip_an_item_pending_on_an_open_question_and_hold_its_id() -> None:
    bench, waiting, workable, asked = Bench(), word(), word(), question()
    bench.data = declaration({word(): [held(waiting, asked)]})
    bench.known(asked)
    bench.cadence.declare({word(): [(waiting, False), (workable, False)]})
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (workable, None, [asked])


def test_must_hold_the_id_when_every_item_waits_on_an_open_question() -> None:
    bench, waiting, asked = Bench(), word(), question()
    bench.data = declaration({word(): [held(waiting, asked)]})
    bench.known(asked)
    bench.cadence.declare({word(): [(waiting, False)]})
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (None, None, [asked])


def test_must_skip_an_item_whose_peer_wait_is_verified() -> None:
    bench, waiting, workable = Bench(), word(), word()
    peer_waits(bench, waiting, closure.WAITING, word())
    bench.cadence.declare({word(): [(waiting, False), (workable, False)]})
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (workable, None, [])


def test_must_name_an_item_whose_wait_expired_with_its_detail() -> None:
    bench, waiting, detail = Bench(), word(), word()
    peer_waits(bench, waiting, closure.EXPIRED, detail)
    bench.cadence.declare({word(): [(waiting, False)]})
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (waiting, detail, [])


def test_must_name_an_item_whose_wait_is_invalid_with_no_detail() -> None:
    bench, waiting = Bench(), word()
    peer_waits(bench, waiting, closure.INVALID, word())
    bench.cadence.declare({word(): [(waiting, False)]})
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (waiting, None, [])


def test_control_an_item_of_a_repo_the_session_s_gate_runs_on_is_not_workable() -> None:
    bench, repo = Bench(), word()
    bench.gating.answer = {repo}
    bench.cadence.declare({repo: [(word(), False)]})
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (None, None, [])


def test_must_ask_which_repos_the_session_s_gate_runs_on_in_the_stop_s_workspace() -> None:
    bench = Bench()
    bench.cadence.declare({word(): [(word(), False)]})
    check.workable_item_or_holds(bench.transcript, items=bench.items)
    transcript, cadence, workspace_root, record = bench.gating.args
    found = (transcript, cadence, workspace_root(), record)
    assert found == (bench.transcript, bench.cadence, bench.workspace, bench.errors.append)


def test_must_quote_the_item_flattened_with_no_double_quote() -> None:
    bench, text = Bench(), word()
    bench.cadence.declare({word(): [(quoted(text), False)]})
    expected = plain_words.APOSTROPHE + text + plain_words.APOSTROPHE
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (expected, None, [])


def test_must_record_a_failure_and_name_no_workable_item() -> None:
    bench = Bench()
    bench.cadence = Unloadable()
    assert check.workable_item_or_holds(bench.transcript, items=bench.items) == (None, None, [])
    assert bench.errors
