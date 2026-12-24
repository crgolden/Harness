import json
import os

from harness.hooks import declaration_fields, landing_claims, parking_lot_fields
from harness.hooks import work_product_closure as closure
from harness.shared import claude_temp, safe_names, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.closure_bench import Bench, folder, relative


def spoken(*words: str) -> str:
    return generated.blank().join((generated.text(), *words, generated.text()))


def test_must_name_a_session_peer_in_full_or_by_its_first_eight_characters() -> None:
    peer = generated.session_id()
    assert closure.peer_names(peer) == {peer, peer[: safe_names.SHORT_ID_LENGTH]}


def test_must_name_the_operator_as_a_peer() -> None:
    assert closure.peer_names(closure.OPERATOR_PEER) == {closure.OPERATOR_PEER}


def test_control_a_plain_word_names_no_peer() -> None:
    assert closure.peer_names(generated.lowercase_token()) == set()


def test_must_read_a_line_naming_the_peers_short_id_as_naming_it() -> None:
    peer = generated.session_id()
    assert closure.line_names_peer(spoken(peer[: safe_names.SHORT_ID_LENGTH]), peer) is True


def test_must_read_a_line_naming_the_peers_full_id_as_naming_it() -> None:
    peer = generated.session_id()
    assert closure.line_names_peer(spoken(peer), peer) is True


def test_control_a_line_naming_a_shorter_prefix_names_no_peer() -> None:
    peer = generated.session_id()
    assert closure.line_names_peer(spoken(peer[: generated.positive_below(safe_names.SHORT_ID_LENGTH)]), peer) is False


def entry(item: str, peer: str, done: object = False, key: str | None = None) -> closure.Record:
    found = {declaration_fields.ITEM: item, declaration_fields.PEER: peer, declaration_fields.DONE: done}
    return found if key is None else {**found, declaration_fields.ID: key}


def ledger_world(seen: object = None) -> tuple[Bench, str]:
    path = os.path.join(folder(), generated.lowercase_token())
    texts = {} if seen is None else {path: json.dumps(seen)}
    return Bench(files=FakeFiles(texts)), path


def open_standing(data: closure.Record, seen: object = None) -> list[tuple[str, str | None]]:
    bench, path = ledger_world(seen)
    return closure.open_standing(data, path, closure=bench.closure())


def test_must_count_an_open_standing_item_open_and_a_done_one_closed() -> None:
    item, peer = generated.text(), generated.session_id()
    data = {declaration_fields.STANDING: [entry(item, peer), entry(generated.text(), peer, done=True)]}
    assert open_standing(data) == [(item, peer)]


def test_must_count_an_item_the_ledger_saw_and_the_declaration_lost_open() -> None:
    item, peer = generated.text(), generated.session_id()
    assert open_standing({}, {item: peer}) == [(item, peer)]


def test_control_only_done_true_closes_an_item() -> None:
    item, peer = generated.text(), generated.session_id()
    assert open_standing({declaration_fields.STANDING: [entry(item, peer, done=generated.text())]}) == [(item, peer)]


def dropped(item: str, approval: str | None) -> closure.Record:
    drop = {
        declaration_fields.ID: generated.lowercase_token(),
        declaration_fields.ITEM: item,
        declaration_fields.APPROVAL: approval,
    }
    return {declaration_fields.DROPPED: {generated.repo_name(): [drop]}}


def test_must_close_an_item_the_operator_approved_dropping() -> None:
    item, peer = generated.text(), generated.session_id()
    assert open_standing(dropped(item, generated.text()), {item: peer}) == []


def test_control_a_drop_with_no_approval_leaves_the_item_open() -> None:
    item, peer = generated.text(), generated.session_id()
    assert open_standing(dropped(item, None), {item: peer}) == [(item, peer)]


def test_must_record_every_item_it_saw_in_the_ledger() -> None:
    item, peer, key = generated.text(), generated.session_id(), generated.lowercase_token()
    bench, path = ledger_world()
    closure.open_standing({declaration_fields.STANDING: [entry(item, peer, True, key)]}, path, closure=bench.closure())
    assert json.loads(bench.files.read_text(path)) == {key: closure.ledger_entry(item, peer, True)}


def cli_written(*entries: closure.Record) -> closure.Record:
    return {
        declaration_fields.REPOS: {},
        declaration_fields.STANDING: list(entries),
        declaration_fields.DROPPED: {},
        declaration_fields.ASKS: [],
    }


def test_must_read_a_reworded_item_under_its_newest_words() -> None:
    peer, key = generated.session_id(), generated.lowercase_token()
    seen = {key: closure.ledger_entry(generated.text(), peer, False)}
    assert open_standing(cli_written(entry(generated.text(), peer, True, key)), seen) == []


def test_must_retire_an_old_wording_held_by_text_in_a_cli_written_declaration() -> None:
    item, peer = generated.text(), generated.session_id()
    seen = {generated.text(): peer}
    assert open_standing(cli_written(entry(item, peer, False, generated.lowercase_token())), seen) == [(item, peer)]


def test_control_an_id_the_cli_written_declaration_no_longer_holds_stays_open() -> None:
    item, peer, key = generated.text(), generated.session_id(), generated.lowercase_token()
    assert open_standing(cli_written(), {key: closure.ledger_entry(item, peer, False)}) == [(item, peer)]


def test_must_close_a_text_entry_matching_a_current_item_marked_done() -> None:
    item, peer = generated.text(), generated.session_id()
    seen = {item: peer}
    assert open_standing(cli_written(entry(item, peer, True, generated.lowercase_token())), seen) == []


def test_must_start_an_unreadable_ledger_empty() -> None:
    item, peer = generated.text(), generated.session_id()
    bench, path = ledger_world()
    bench.files.write_text(path, generated.text())
    found = closure.open_standing({declaration_fields.STANDING: [entry(item, peer)]}, path, closure=bench.closure())
    assert found == [(item, peer)]


def test_must_name_the_standing_ledger_beside_the_work_products() -> None:
    root, stem = folder(), generated.session_id()
    expected = os.path.join(root, claude_temp.WORK_PRODUCTS, stem + claude_temp.STANDING_SUFFIX)
    assert closure.standing_ledger_path(root, stem) == expected


def test_must_park_an_open_item_whose_peer_has_nothing_left_but_a_gate() -> None:
    item, peer = generated.text(), generated.session_id()
    data = {declaration_fields.STANDING: [entry(item, peer), entry(generated.text(), generated.session_id())]}
    assert closure.gate_bound_standing(data, lambda judged: judged == peer) == {item}


def test_control_a_done_item_is_never_gate_bound() -> None:
    data = {declaration_fields.STANDING: [entry(generated.text(), generated.session_id(), done=True)]}
    assert closure.gate_bound_standing(data, lambda judged: True) == set()


def test_control_without_a_gate_bound_judge_nothing_is_parked() -> None:
    data = {declaration_fields.STANDING: [entry(generated.text(), generated.session_id())]}
    assert closure.gate_bound_standing(data, None) == set()


def test_must_park_an_open_item_pending_on_an_open_question() -> None:
    item = generated.text()
    data = {declaration_fields.STANDING: [entry(item, closure.OPERATOR_PEER)]}
    assert closure.parked_standing(data, lambda judged: judged[declaration_fields.ITEM] == item) == {item}


def test_control_without_a_question_judge_nothing_waits_on_the_operator() -> None:
    data = {declaration_fields.STANDING: [entry(generated.text(), closure.OPERATOR_PEER)]}
    assert closure.parked_standing(data, None) == set()


def repo_item(text: str, done: bool) -> closure.Record:
    return {declaration_fields.ITEM: text, declaration_fields.DONE: done}


def linked(after: str, target: closure.Record, repo: str) -> closure.Record:
    standing = {**entry(generated.text(), closure.OPERATOR_PEER), declaration_fields.AFTER: after}
    return {declaration_fields.REPOS: {repo: [target]}, declaration_fields.STANDING: [standing]}


def test_must_hold_a_link_to_a_done_item_whose_repo_holds_an_uncommitted_edit() -> None:
    repo, words = generated.repo_name(), generated.text() + generated.blank() + generated.text()
    data = linked(words, repo_item(spoken(words), True), repo)
    held = closure.after_held_standing(data, [(repo, folder(), relative())])
    assert held == {picks.first(data[declaration_fields.STANDING])[declaration_fields.ITEM]}


def test_control_an_uncommitted_edit_in_another_repo_holds_no_link() -> None:
    repo, words = generated.repo_name(), generated.text() + generated.blank() + generated.text()
    data = linked(words, repo_item(spoken(words), True), repo)
    assert closure.after_held_standing(data, [(generated.repo_name(), folder(), relative())]) == set()


def test_control_a_link_to_an_item_still_open_holds_nothing() -> None:
    repo, words = generated.repo_name(), generated.text() + generated.blank() + generated.text()
    data = linked(words, repo_item(spoken(words), False), repo)
    assert closure.after_held_standing(data, [(repo, folder(), relative())]) == set()


def test_control_a_link_of_fewer_than_four_words_names_no_item() -> None:
    words = generated.text()
    assert (
        closure.after_target(words, {declaration_fields.REPOS: {generated.repo_name(): [repo_item(words, True)]}})
        is None
    )


def test_control_a_done_standing_item_is_never_held() -> None:
    repo, words = generated.repo_name(), generated.text() + generated.blank() + generated.text()
    data = linked(words, repo_item(spoken(words), True), repo)
    picks.first(data[declaration_fields.STANDING])[declaration_fields.DONE] = True
    assert closure.after_held_standing(data, [(repo, folder(), relative())]) == set()


def test_control_a_link_quoting_no_declared_item_names_none() -> None:
    words = generated.text() + generated.blank() + generated.text()
    items = [repo_item(generated.text(), True)]
    assert closure.after_target(words, {declaration_fields.REPOS: {generated.repo_name(): items}}) is None


def test_control_a_link_matching_several_items_names_none() -> None:
    words = generated.text() + generated.blank() + generated.text()
    items = [repo_item(spoken(words), True), repo_item(spoken(words), True)]
    assert closure.after_target(words, {declaration_fields.REPOS: {generated.repo_name(): items}}) is None


def test_must_match_a_link_in_any_case_and_spacing() -> None:
    repo, words = generated.repo_name(), generated.text() + generated.blank() + generated.text()
    target = repo_item(spoken(words), True)
    assert closure.after_target(words.upper(), {declaration_fields.REPOS: {repo: [target]}}) == (repo, target)


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def pending(question: str) -> closure.Record:
    return {declaration_fields.PENDING: question + closure.SLUG_SEPARATOR + generated.lowercase_token()}


def test_must_read_a_needed_line_naming_the_pending_question_as_its_ask() -> None:
    question = question_id()
    assert closure.needed_names_pending(landing_claims.NEEDED + spoken(question), pending(question)) is True


def test_control_a_needed_line_naming_another_question_asks_nothing_pending() -> None:
    assert closure.needed_names_pending(landing_claims.NEEDED + spoken(question_id()), pending(question_id())) is False


def test_control_a_question_named_on_no_needed_line_asks_nothing() -> None:
    question = question_id()
    assert closure.needed_names_pending(spoken(question), pending(question)) is False


def test_control_a_pending_value_that_is_no_question_id_is_never_asked() -> None:
    word = generated.lowercase_token()
    assert closure.needed_names_pending(landing_claims.NEEDED + spoken(word), pending(word)) is False


def standing_data(*entries: closure.Record) -> closure.Record:
    return {declaration_fields.STANDING: list(entries)}


def test_must_list_a_standing_item_whose_approval_the_judge_refuses() -> None:
    item = generated.text()
    data = standing_data({**entry(item, closure.OPERATOR_PEER), declaration_fields.APPROVAL: generated.text()})
    assert closure.unapproved_standing(data, lambda words: False, (), None) == [item]


def test_must_list_a_standing_item_carrying_no_approval_as_judged_by_no_words() -> None:
    item = generated.text()
    data = standing_data(entry(item, closure.OPERATOR_PEER))
    assert closure.unapproved_standing(data, lambda words: bool(words.strip()), (), None) == [item]


def test_control_an_approval_the_judge_accepts_is_approved() -> None:
    data = standing_data(
        {**entry(generated.text(), closure.OPERATOR_PEER), declaration_fields.APPROVAL: generated.text()}
    )
    assert closure.unapproved_standing(data, lambda words: True, (), None) == []


def test_must_count_an_item_bound_to_an_answered_question_approved() -> None:
    bound = {**entry(generated.text(), closure.OPERATOR_PEER), declaration_fields.APPROVED_BY: question_id()}
    assert closure.unapproved_standing(standing_data(bound), lambda words: False, (), None) == []


def test_must_excuse_an_item_whose_own_pending_question_a_needed_line_asks() -> None:
    item, question = generated.text(), question_id()
    data = standing_data({**entry(item, closure.OPERATOR_PEER), **pending(question)})
    asked = landing_claims.NEEDED + spoken(question)
    assert closure.unapproved_standing(data, lambda words: False, {item}, asked) == []


def test_control_with_no_approval_judge_no_item_is_unapproved() -> None:
    assert (
        closure.unapproved_standing(standing_data(entry(generated.text(), generated.session_id())), None, (), None)
        == []
    )


def test_must_tell_a_session_peers_item_to_queue_on_it() -> None:
    item, peer = generated.text(), generated.session_id()
    expected = closure.STANDING_REASON.format(items=item, peers=peer)
    assert closure.standing_reason([(item, peer)]) == expected


def test_must_tell_an_operator_item_the_parked_question_route() -> None:
    item = generated.text()
    expected = closure.STANDING_OPERATOR_REASON.format(items=item)
    assert closure.standing_reason([(item, closure.OPERATOR_PEER)]) == expected


def test_must_tell_a_hand_off_naming_no_operator_that_the_missing_word_is_the_operator() -> None:
    item = generated.text()
    expected = closure.STANDING_OPERATOR_UNNAMED_REASON.format(items=item)
    assert closure.standing_reason([(item, closure.OPERATOR_PEER)], handoff=True) == expected


def test_must_tell_an_operator_item_an_after_link_holds_to_name_the_operator() -> None:
    item = generated.text()
    expected = closure.STANDING_AFTER_REASON.format(items=item)
    assert closure.standing_reason([(item, closure.OPERATOR_PEER)], {item}) == expected


def test_must_write_the_hand_off_line_naming_the_peer() -> None:
    item, peer, payload = generated.text(), generated.session_id(), generated.text()
    line = closure.HANDOFF_LINE.format(token=picks.first(stop_tokens.HANDOFF_TOKENS), payload=payload)
    token = picks.first(stop_tokens.HANDOFF_TOKENS) + closure.TOKEN_END
    expected = (
        closure.STANDING_UNNAMED_REASON.format(token=token, items=item, peers=peer)
        + text_lines.LINE_END
        + closure.WRITE_THIS_LINE
        + line
        + closure.PEER_NAMED_SUFFIX.format(peers=peer)
    )
    assert closure.standing_reason([(item, peer)], handoff=True, line=line) == expected


def test_must_name_the_word_hand_off_when_the_stop_has_no_hand_off_line() -> None:
    item, peer = generated.text(), generated.session_id()
    expected = closure.STANDING_UNNAMED_REASON.format(token=closure.HANDOFF_WORD, items=item, peers=peer)
    assert closure.standing_reason([(item, peer)], handoff=True) == expected


def test_must_say_how_many_standing_items_a_refusal_left_out() -> None:
    peer = generated.session_id()
    items = [generated.text(), generated.text(), generated.text(), generated.text(), generated.text()]
    shown = [*items[: closure.ITEMS_SHOWN], closure.MORE_FILES_TAIL.format(count=len(items) - closure.ITEMS_SHOWN)]
    expected = closure.STANDING_REASON.format(items=closure.ITEM_SEPARATOR.join(shown), peers=peer)
    assert closure.standing_reason(list(zip(items, [peer] * len(items), strict=True))) == expected


def test_must_name_the_session_peer_beside_an_operator_item() -> None:
    item, peer = generated.text(), generated.session_id()
    standing = [(generated.text(), closure.OPERATOR_PEER), (item, peer)]
    assert closure.standing_reason(standing) == closure.STANDING_REASON.format(items=item, peers=peer)


def test_must_read_the_first_hand_off_line_of_a_stop() -> None:
    first, second = generated.text(), generated.text()
    tokens = stop_tokens.HANDOFF_TOKENS
    text = text_lines.LINE_END.join(
        (
            generated.text(),
            picks.last(tokens) + closure.TOKEN_END + generated.blank() + first,
            picks.first(tokens) + closure.TOKEN_END + generated.blank() + second,
        )
    )
    assert closure.handoff_line(text) == closure.HANDOFF_LINE.format(token=picks.last(tokens), payload=first)


def test_control_a_stop_with_no_hand_off_line_has_none() -> None:
    assert closure.handoff_line(generated.text()) is None


def test_must_read_an_item_whose_every_named_file_was_edited_after_it_appeared_as_made_work() -> None:
    path, since = relative(), float(generated.number())
    assert closure.made_work_item(spoken(path), {path: since + generated.number()}, since) is True


def test_control_an_edit_before_the_item_appeared_makes_no_work() -> None:
    path, since = relative(), float(generated.number())
    assert closure.made_work_item(spoken(path), {path: float(generated.natural_below(int(since)))}, since) is False


def test_control_an_item_of_unknown_age_is_never_made_work() -> None:
    path = relative()
    assert closure.made_work_item(spoken(path), {path: float(generated.number())}, None) is False


def test_control_an_item_naming_no_file_is_never_made_work() -> None:
    assert (
        closure.made_work_item(generated.text(), {relative(): float(generated.number())}, float(generated.number()))
        is False
    )
