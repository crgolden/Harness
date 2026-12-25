from typing import Any

from harness.hooks import declaration_fields, parked_questions, parking_lot_fields
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, plain_words
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import bound, fake_adapters, original
from tests.hooks.items_bench import (
    Bench,
    Refusing,
    Unloadable,
    always,
    declaration,
    item,
    pending,
    question,
    waiting_on_a_peer,
)
from tests.hooks.stop_bench import Raising, Recorder
from tests.words import folder, word


def test_must_build_the_live_bundle_from_the_parked_question_readers() -> None:
    adapters = fake_adapters()
    items = check.process_items(adapters)
    assert [original(items.parked_questions), original(items.page_reads_this_turn), bound(items.gate_coverage)] == [
        (parked_questions.parked_questions, dict(parked=adapters)),
        (parked_questions.page_reads_this_turn, dict(parked=adapters)),
        (check.gate_coverage, dict(adapters=adapters)),
    ]


def test_must_judge_coverage_by_the_gate_s_own_matcher() -> None:
    bench = Bench()
    assert check.covered_by_gate(bench.items) is bench.coverage.answer


def test_must_count_every_path_and_record_the_error_when_coverage_cannot_be_read() -> None:
    bench = Bench()
    bench.coverage = Refusing(OSError)
    covered = check.covered_by_gate(bench.items)
    assert (covered(word()), [type(error) for error in bench.errors]) == (True, [OSError])


def test_must_list_an_open_item_that_waits_on_nothing() -> None:
    repo, entry = word(), item()
    assert check.unwaited_of({repo: [entry]}) == [(repo, entry[declaration_fields.ITEM])]


def test_control_a_done_item_waits_on_nothing_but_is_no_open_item() -> None:
    assert check.unwaited_of({word(): [item(done=True)]}) == []


def test_control_an_item_pending_on_a_question_is_no_unwaited_item() -> None:
    assert check.unwaited_of({word(): [pending(question())]}) == []


def test_control_an_item_waiting_on_a_peer_is_no_unwaited_item() -> None:
    assert check.unwaited_of({word(): [waiting_on_a_peer()]}) == []


def test_control_an_item_holding_no_text_is_no_unwaited_item() -> None:
    assert check.unwaited_of({word(): [{declaration_fields.DONE: False}]}) == []


def test_control_an_entry_that_is_no_mapping_is_passed_over() -> None:
    assert check.unwaited_of({word(): [word()]}) == []


def test_must_count_each_repo_s_open_items_that_wait_on_nothing() -> None:
    repo, other = word(), word()
    open_here, open_there = [item()], [item()]
    repos = {repo: [*open_here, item(done=True)], other: open_there}
    assert check.unpended_counts(repos, always(False)) == {repo: len(open_here), other: len(open_there)}


def test_control_an_item_waiting_on_an_open_question_is_not_counted() -> None:
    assert check.unpended_counts({word(): [pending(question())]}, always(True)) == {}


def test_must_name_a_repo_holding_an_open_item_that_waits_on_an_open_question() -> None:
    repo = word()
    assert check.waiting_repos({repo: [item(done=True), pending(question())], word(): []}, always(True)) == {repo}


def test_control_a_done_item_waiting_on_an_open_question_holds_no_repo() -> None:
    assert check.waiting_repos({word(): [pending(question(), done=True)]}, always(True)) == set()


def test_control_an_open_item_waiting_on_nothing_holds_no_repo() -> None:
    assert check.waiting_repos({word(): [item()]}, always(False)) == set()


def test_must_map_an_open_item_s_stripped_text_to_the_question_it_waits_on() -> None:
    doc, text = question(), word()
    entry = {**pending(doc), declaration_fields.ITEM: plain_words.SPACE + text + plain_words.SPACE}
    assert check.question_waits_of({word(): [entry]}, always(True)) == {text: doc}


def test_control_a_done_item_waits_on_no_question() -> None:
    assert check.question_waits_of({word(): [pending(question(), done=True)]}, always(True)) == {}


def test_control_an_item_whose_question_is_settled_waits_on_none() -> None:
    assert check.question_waits_of({word(): [pending(question())]}, always(False)) == {}


def test_control_a_pending_that_is_no_question_id_waits_on_none() -> None:
    assert check.question_waits_of({word(): [pending(word())]}, always(True)) == {}


def test_control_an_item_holding_no_text_waits_on_no_question() -> None:
    entry = {declaration_fields.DONE: False, declaration_fields.PENDING: question()}
    assert check.question_waits_of({word(): [entry]}, always(True)) == {}


def test_must_find_a_pending_question_parked_here_and_unsettled_open() -> None:
    doc = question()
    assert check.waits_on_open_question(pending(doc), lambda: set(), lambda: {doc}) is True


def test_control_a_settled_question_is_no_wait() -> None:
    doc = question()
    assert check.waits_on_open_question(pending(doc), lambda: {doc}, lambda: {doc}) is False


def test_control_a_question_never_parked_nor_read_open_is_no_wait() -> None:
    assert check.waits_on_open_question(pending(question()), lambda: set(), lambda: set()) is False


def test_control_an_item_pending_on_nothing_is_no_wait() -> None:
    assert check.waits_on_open_question(item(), lambda: set(), lambda: {question()}) is False


def test_must_match_a_pending_question_named_in_capitals() -> None:
    doc = question()
    assert check.waits_on_open_question(pending(doc.upper()), lambda: set(), lambda: {doc}) is True


def test_must_hold_a_declaration_whose_every_item_is_done_finished() -> None:
    assert check.every_item_done(declaration({word(): [item(done=True)], word(): [item(done=True)]})) is True


def test_control_an_open_item_leaves_the_declaration_unfinished() -> None:
    assert check.every_item_done(declaration({word(): [item(done=True)], word(): [item()]})) is False


def test_control_a_declaration_holding_no_item_is_not_finished() -> None:
    assert check.every_item_done(declaration({word(): []})) is False


def test_control_a_declaration_with_no_repos_map_is_not_finished() -> None:
    assert check.every_item_done({declaration_fields.REPOS: [word()]}) is False


def test_must_read_the_declaration_the_cadence_hook_names_for_this_transcript() -> None:
    bench, repo, entry = Bench(), word(), item()
    bench.data = declaration({repo: [entry]})
    found = check.open_unwaited_items(bench.transcript, items=bench.items)
    assert (found, bench.cadence.asked, bench.reads) == (
        [(repo, entry[declaration_fields.ITEM])],
        [bench.transcript],
        [bench.cadence.path],
    )


def test_control_no_transcript_reads_no_declaration() -> None:
    bench = Bench()
    assert (check.open_unwaited_items(handle.EMPTY, items=bench.items), bench.reads) == ([], [])


def test_control_no_cadence_hook_lists_no_item() -> None:
    bench = Bench()
    bench.cadence = None
    assert check.open_unwaited_items(bench.transcript, items=bench.items) == []


def test_control_a_cadence_hook_with_no_declaration_path_lists_no_item() -> None:
    bench = Bench()
    bench.cadence = Unloadable()
    assert check.open_unwaited_items(bench.transcript, items=bench.items) == []


def test_control_a_declaration_that_cannot_be_opened_lists_no_item() -> None:
    bench = Bench()
    bench.reader = Refusing(OSError)
    assert check.open_unwaited_items(bench.transcript, items=bench.items) == []


def test_control_no_declaration_lists_no_item() -> None:
    bench = Bench()
    bench.reader = Refusing(ValueError)
    assert check.open_unwaited_items(bench.transcript, items=bench.items) == []


def test_control_a_declaration_whose_repos_are_no_mapping_lists_no_item() -> None:
    bench = Bench()
    bench.data = {declaration_fields.REPOS: [word()]}
    assert check.open_unwaited_items(bench.transcript, items=bench.items) == []


def test_must_name_every_declared_repo_lowercased() -> None:
    bench, repo = Bench(), word()
    bench.data = declaration({repo.upper(): [item()]})
    assert check.declared_repo_names(bench.transcript, items=bench.items) == {repo}


def test_control_no_declaration_names_no_repo() -> None:
    bench = Bench()
    bench.reader = Refusing(ValueError)
    assert check.declared_repo_names(bench.transcript, items=bench.items) == set()


def unblocked(bench: Bench, text: str | None = None, settled: Any = None, workspace: str | None = None) -> int:
    return check.unblocked_open_items(bench.transcript, workspace, text, settled, items=bench.items)


def test_must_count_an_open_item_that_waits_on_nothing_as_left_by_a_landing() -> None:
    bench = Bench()
    opened = [item()]
    bench.data = declaration({word(): [item(done=True), *opened]})
    assert unblocked(bench) == len(opened)


def test_control_an_item_pending_on_an_open_question_is_not_left() -> None:
    bench, doc = Bench(), question()
    bench.data = declaration({word(): [pending(doc)]})
    bench.known(doc)
    assert unblocked(bench) == check.NO_COUNT


def test_must_count_an_item_pending_on_a_settled_question_as_left() -> None:
    bench, doc = Bench(), question()
    settled = [pending(doc)]
    bench.data = declaration({word(): settled})
    bench.known(doc)
    assert unblocked(bench, settled={doc}) == len(settled)


def test_control_a_repo_a_peer_green_holds_leaves_nothing() -> None:
    bench, repo = Bench(), word()
    bench.data = declaration({repo: [item()], word(): [item()]})
    bench.held = Recorder(True)
    assert unblocked(bench) == check.NO_COUNT


def test_must_ask_whether_a_peer_green_holds_only_a_repo_with_items_left() -> None:
    bench, repo, text = Bench(), word(), word()
    bench.data = declaration({word(): [item(done=True)], repo: [item()]})
    unblocked(bench, text)
    assert (bench.held.calls, bench.held.args) == (
        [bench.held.last_call],
        (bench.cadence, repo, bench.workspace, bench.session, text),
    )


def test_must_judge_a_peer_green_in_the_workspace_handed_in() -> None:
    bench, workspace, repo, text = Bench(), folder(word()), word(), word()
    bench.data = declaration({repo: [item()]})
    unblocked(bench, text, workspace=workspace)
    assert bench.held.args == (bench.cadence, repo, workspace, bench.session, text)


def test_control_no_declaration_leaves_nothing() -> None:
    bench = Bench()
    bench.reader = Refusing(OSError)
    assert unblocked(bench) == check.NO_COUNT


def test_must_name_the_repo_whose_open_item_waits_on_an_open_question() -> None:
    bench, repo, doc = Bench(), word(), question()
    bench.data = declaration({repo: [pending(doc)], word(): [item(done=True)]})
    bench.known(doc)
    assert check.repos_waiting_on_answers(bench.transcript, items=bench.items) == {repo}


def test_control_a_repo_whose_question_was_answered_waits_on_nothing() -> None:
    bench, doc = Bench(), question()
    bench.data = declaration({word(): [pending(doc)]})
    bench.known(doc)
    assert check.repos_waiting_on_answers(bench.transcript, {doc}, items=bench.items) == set()


def test_control_no_declaration_holds_no_repo_waiting() -> None:
    bench = Bench()
    bench.reader = Refusing(ValueError)
    assert check.repos_waiting_on_answers(bench.transcript, items=bench.items) == set()


def test_must_map_each_item_to_the_open_question_it_waits_on() -> None:
    bench, doc = Bench(), question()
    entry = pending(doc)
    bench.data = declaration({word(): [entry]})
    bench.known(doc)
    assert check.open_question_waits(bench.transcript, items=bench.items) == {entry[declaration_fields.ITEM]: doc}


def test_must_record_a_read_that_raises_and_map_no_item() -> None:
    bench, raising = Bench(), Raising()
    bench.data = declaration({word(): [pending(question())]})
    bench.parked = raising
    found = check.open_question_waits(bench.transcript, items=bench.items)
    assert (found, [str(error) for error in bench.errors]) == ({}, [raising.message])


def test_control_no_declaration_maps_no_item() -> None:
    bench = Bench()
    bench.reader = Refusing(ValueError)
    assert check.open_question_waits(bench.transcript, items=bench.items) == {}


def test_must_settle_every_answered_withdrawn_and_read_settled_question() -> None:
    bench, answered, withdrawn, read_answered, read_withdrawn = Bench(), question(), question(), question(), question()
    bench.answered.answer = [(answered.upper(), word())]
    bench.withdrawn.answer = {withdrawn}
    bench.read(
        {
            read_answered: parking_lot_fields.ANSWERED,
            read_withdrawn: parking_lot_fields.WITHDRAWN,
            question(): parking_lot_fields.OPEN,
        }
    )
    found = check.settled_question_ids(bench.transcript, items=bench.items)
    assert found == {answered, withdrawn, read_answered, read_withdrawn}


def test_must_ask_each_settled_read_for_this_transcript() -> None:
    bench = Bench()
    check.settled_question_ids(bench.transcript, items=bench.items)
    asked = (bench.transcript,)
    assert (bench.answered.args, bench.withdrawn.args, bench.page_reads.args) == (asked, asked, asked)


def test_must_record_page_answers_that_cannot_be_read_and_keep_the_rest() -> None:
    bench, raising, withdrawn = Bench(), Raising(), question()
    bench.answered = raising
    bench.withdrawn.answer = {withdrawn}
    found = check.settled_question_ids(bench.transcript, items=bench.items)
    assert (found, [str(error) for error in bench.errors]) == ({withdrawn}, [raising.message])


def test_must_hand_back_a_settled_reader_the_caller_holds() -> None:
    reader = Recorder(set())
    assert check.settled_lookup(handle.named(word()), reader, items=Bench().items) is reader


def test_must_read_a_settled_set_the_caller_holds() -> None:
    held = {question()}
    assert check.settled_lookup(handle.named(word()), held, items=Bench().items)() == held


def test_must_read_the_settled_ids_once_however_often_asked() -> None:
    bench = Bench()
    settled = check.settled_lookup(bench.transcript, items=bench.items)
    settled()
    settled()
    assert bench.answered.calls == [bench.answered.last_call]


def test_control_no_settled_read_runs_until_asked() -> None:
    bench = Bench()
    check.settled_lookup(bench.transcript, items=bench.items)
    assert bench.answered.asked is False


def test_must_know_each_question_parked_here_and_each_read_open_this_attempt() -> None:
    bench, parked, read_open = Bench(), question(), question()
    bench.known(parked.upper())
    bench.read({read_open: parking_lot_fields.OPEN, question(): parking_lot_fields.ANSWERED})
    assert check.known_lookup(bench.transcript, items=bench.items)() == {parked, read_open}


def test_must_read_the_known_ids_once_however_often_asked() -> None:
    bench = Bench()
    known = check.known_lookup(bench.transcript, items=bench.items)
    known()
    known()
    assert (bench.parked.calls, bench.parked.args) == ([bench.parked.last_call], (bench.transcript,))


def test_must_record_a_settled_read_that_raises_and_settle_nothing() -> None:
    bench, raising = Bench(), Raising()
    bench.page_reads = raising
    settled = check.settled_reader(bench.transcript, items=bench.items)
    assert (settled(), [str(error) for error in bench.errors]) == (set(), [raising.message])


def test_control_a_settled_reader_reads_once() -> None:
    bench = Bench()
    settled = check.settled_reader(bench.transcript, items=bench.items)
    settled()
    settled()
    assert bench.page_reads.calls == [bench.page_reads.last_call]


def peer_bound(bench: Bench, peer: str) -> bool:
    return check.standing_peer_gate_bound(bench.transcript, items=bench.items)(peer)


def test_must_bind_a_running_peer_whose_every_item_is_done() -> None:
    bench, peer = Bench(), generated.session_id()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: peer}]
    bench.data = declaration({word(): [item(done=True)]})
    assert peer_bound(bench, peer.upper()) is True


def test_must_read_the_peer_s_own_declaration() -> None:
    bench, peer = Bench(), generated.session_id()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: peer}]
    peer_bound(bench, peer)
    assert (bench.peer_declaration.args, bench.reads, bench.peers.args) == (
        (peer,),
        [bench.peer_declaration.answer],
        (bench.transcript,),
    )


def test_control_a_peer_not_running_here_is_not_bound() -> None:
    bench = Bench()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: generated.session_id()}]
    bench.data = declaration({word(): [item(done=True)]})
    assert (peer_bound(bench, generated.session_id()), bench.reads) == (False, [])


def test_control_a_peer_with_an_open_item_is_not_bound() -> None:
    bench, peer = Bench(), generated.session_id()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: peer}]
    bench.data = declaration({word(): [item()]})
    assert peer_bound(bench, peer) is False


def test_control_a_peer_with_no_declaration_is_not_bound() -> None:
    bench, peer = Bench(), generated.session_id()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: peer}]
    bench.reader = Refusing(ValueError)
    assert peer_bound(bench, peer) is False


def test_control_a_peer_whose_declaration_cannot_be_opened_is_not_bound() -> None:
    bench, peer = Bench(), generated.session_id()
    bench.peers.answer = [{claude_code_protocol.REGISTRY_SESSION_ID: peer}]
    bench.reader = Refusing(OSError)
    assert peer_bound(bench, peer) is False
