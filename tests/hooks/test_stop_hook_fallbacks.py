import dataclasses
import json
import os
import types
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import commit_blocks, gate_cadence_check, parking_lot_commits, stop_tokens
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol, gate_status, messages, text_lines, utc_marks
from harness.testing import generated
from tests import picks, words
from tests.fakes import FakeFiles, LoadedModules, RefusingListings, UnloadableModules, fake_adapters
from tests.hooks.stop_records import user
from tests.words import folder, word

JSON_OPEN = "{"


def assistant_with(parts: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: parts},
    }


def raise_runtime(*_: object, **__: object) -> Any:
    raise RuntimeError(word())


def raise_os(*_: object, **__: object) -> Any:
    raise OSError(word())


def no_cadence() -> None:
    return None


def empty_facts() -> dict[str, Any]:
    return gate.read_facts(
        None, files=FakeFiles(), lines=fake_adapters(), held=fake_adapters(), record=list[BaseException]().append
    )


def test_must_read_no_last_operator_record_with_no_transcript() -> None:
    assert gate.last_operator_record(None, adapters=fake_adapters()) is None


def test_must_read_no_quoted_sources_with_no_transcript() -> None:
    assert gate.quoted_sources(None, since=fake_adapters()) == []


def test_must_owe_no_peer_reply_with_no_transcript() -> None:
    assert gate.peer_reply_owed(None, adapters=fake_adapters()) is None


def test_must_skip_a_transcript_the_index_cannot_read() -> None:
    assert gate.newest_matrix_request([word()], raise_os) is None


def test_must_read_no_parked_subjects_when_the_store_cannot_be_read() -> None:
    session, adapters = word(), fake_adapters(RefusingListings())
    adapters.files.make_dirs(parking_lot_commits.commits_dir(session, commits=adapters))
    assert gate.parked_subjects(session, commits=adapters) == {}


def test_control_a_held_message_gives_its_subject() -> None:
    subject = word()
    held = [(word(), {claude_code_protocol.MESSAGE: subject + text_lines.LINE_END + text_lines.LINE_END + word()})]
    assert list(gate.parked_subjects(word(), held, commits=fake_adapters()).values()) == [[subject]]


def test_must_name_string_content_as_no_block_list() -> None:
    assert gate.block_types(word()) == gate.STRING_BLOCKS


def test_must_name_missing_content_as_unknown_blocks() -> None:
    assert gate.block_types(None) == gate.UNKNOWN_BLOCKS


def test_control_a_block_list_names_its_types() -> None:
    blocks = [
        {claude_code_protocol.TYPE: claude_code_protocol.TEXT},
        {claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE},
    ]
    expected = gate.BLOCK_TYPE_JOIN.join([claude_code_protocol.TEXT, claude_code_protocol.TOOL_USE])
    assert gate.block_types(blocks) == expected


def text_block(text: str) -> dict[str, str]:
    return {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: text}


def test_must_take_no_text_from_a_record_that_is_no_assistant_message() -> None:
    facts = empty_facts()
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.SYSTEM,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [text_block(word())]},
    }
    gate.update_fact(facts, json.dumps(record), record=list[BaseException]().append)
    assert facts[gate.ASSISTANT_TEXT] is None


def test_must_take_no_text_from_an_assistant_string_content() -> None:
    facts = empty_facts()
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: word()},
    }
    gate.update_fact(facts, json.dumps(record), record=list[BaseException]().append)
    assert facts[gate.ASSISTANT_TEXT] is None


def test_control_an_assistant_block_list_gives_the_text() -> None:
    facts, text = empty_facts(), word()
    gate.update_fact(facts, json.dumps(assistant_with([text_block(text)])), record=list[BaseException]().append)
    assert facts[gate.ASSISTANT_TEXT] == text


def test_must_skip_a_blank_line_without_counting_it_unparsed() -> None:
    facts = empty_facts()
    parsed = gate.parsed_line(facts, generated.blank(), record=list[BaseException]().append)
    assert (parsed, facts[gate.BAD_JSON]) == (None, gate.NO_COUNT)


def test_control_a_line_that_does_not_parse_is_counted() -> None:
    facts, unparsed = empty_facts(), [JSON_OPEN + word()]
    parsed = gate.parsed_line(facts, picks.first(unparsed), record=list[BaseException]().append)
    assert (parsed, facts[gate.BAD_JSON]) == (None, len(unparsed))


def test_must_count_a_tool_call_whose_content_is_no_list() -> None:
    facts, calls = empty_facts(), [word()]
    gate.count_tool_uses(facts, picks.first(calls))
    assert (facts[gate.TOOL_CALLS], facts[gate.TOOL_USES]) == (len(calls), gate.NO_COUNT)


def edit_call(target: str | None) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: word(),
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.EDIT,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.FILE_PATH: target},
    }


def test_must_note_no_write_that_names_no_file() -> None:
    facts = empty_facts()
    gate.note_tool_use(facts, edit_call(None))
    assert facts[gate.EDITED] == set()


def test_control_a_write_naming_a_file_is_noted() -> None:
    facts, edited = empty_facts(), generated.file_name(generated.extension())
    gate.note_tool_use(facts, edit_call(edited))
    assert facts[gate.EDITED] == {edited}


def sent(body: str) -> dict[str, str]:
    return {claude_code_protocol.SEND_TO: word(), claude_code_protocol.MESSAGE: body}


def test_must_note_no_message_body_that_says_nothing() -> None:
    facts = empty_facts()
    gate.note_message(facts, sent(generated.blank()))
    assert facts[gate.MESSAGES] == []


def test_control_a_message_body_that_says_something_is_noted() -> None:
    facts, body = empty_facts(), word()
    gate.note_message(facts, sent(body))
    assert facts[gate.MESSAGES] == [body]


def test_must_earn_no_stop_with_a_message_of_blank_lines() -> None:
    assert gate.continuing_is_impossible(text_lines.LINE_END + generated.blank() + text_lines.LINE_END) is None


def filler_lines() -> list[str]:
    return [word() for _ in range(stop_tokens.CLOSING_WINDOW)]


def question() -> str:
    return word() + stop_tokens.QUESTION_MARK


def test_must_note_a_question_above_the_closing_lines() -> None:
    lines = [question(), *filler_lines()]
    expected = messages.render(messages.text(gate.EARLY_QUESTION_NOTE, window=stop_tokens.CLOSING_WINDOW), {})
    assert gate.question_note(text_lines.LINE_END.join(lines), lines) == expected


def test_control_a_question_among_the_closing_lines_earns_no_note() -> None:
    lines = [*filler_lines(), question()]
    assert gate.question_note(text_lines.LINE_END.join(lines), lines) is None


def test_must_find_no_tool_call_in_a_line_that_does_not_parse() -> None:
    assert gate.entry_tool_calls((JSON_OPEN + word()).encode()) == []


def test_control_a_tool_call_line_gives_its_call() -> None:
    call = {claude_code_protocol.COMMAND: word()}
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: word(),
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.POWERSHELL,
        claude_code_protocol.TOOL_INPUT_FIELD: call,
    }
    assert picks.second(picks.first(gate.entry_tool_calls(json.dumps(assistant_with([block])).encode()))) == call


def operator_record(text: Any, prompt_id: str) -> dict[str, Any]:
    record = user(word(), prompt_id)
    record[claude_code_protocol.MESSAGE][claude_code_protocol.CONTENT] = text
    return record


def without_uuid(record: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in record.items() if key != claude_code_protocol.UUID}


def test_must_mark_an_operator_record_with_no_uuid_by_its_prompt_id() -> None:
    prompt = word()
    record = without_uuid(operator_record(word(), prompt))
    assert gate.record_marker(record, generated.number()) == gate.PROMPT_2 + prompt


def test_must_mark_an_operator_record_with_no_uuid_or_prompt_by_its_offset() -> None:
    offset = generated.number()
    assert gate.record_marker({}, offset) == gate.OFFSET_MARKER + str(offset)


def test_control_an_operator_record_with_a_uuid_is_marked_by_it() -> None:
    record = operator_record(word(), word())
    assert gate.record_marker(record, generated.number()) == record[claude_code_protocol.UUID]


def test_must_flatten_an_operator_block_list_to_its_text() -> None:
    first, second = word(), word()
    record = operator_record([text_block(first), text_block(second)], word())
    assert gate.record_text(record) == gate.BLOCK_TEXT_JOIN.join([first, second])


def test_must_read_a_queued_operation_by_its_content() -> None:
    queued = word()
    record = {claude_code_protocol.TYPE: claude_code_protocol.QUEUE_OPERATION, claude_code_protocol.CONTENT: queued}
    assert gate.record_text(record) == queued


def test_must_read_an_attachment_prompt_when_the_message_holds_no_text() -> None:
    prompt = word()
    record = {claude_code_protocol.ATTACHMENT: {claude_code_protocol.PROMPT: prompt}}
    assert gate.record_text(record) == prompt


def test_control_a_record_holding_no_text_reads_as_none() -> None:
    assert gate.record_text({claude_code_protocol.MESSAGE: word()}) is None


def test_must_find_no_bugged_claim_in_no_text() -> None:
    assert gate.bugged_claims(None) == []


def test_must_find_no_waiting_claim_in_no_text() -> None:
    assert gate.waiting_claims(None) == []


def test_control_a_bugged_line_is_a_claim() -> None:
    payload = word()
    assert gate.bugged_claims(stop_tokens.BUGGED + stop_tokens.TOKEN_COLON + words.SPACE + payload) == [payload]


def test_must_disclose_every_landing_checkout() -> None:
    assert gate.landing_discloses_the_gate(word(), word())


def test_control_no_ungated_checkout_is_excused_as_unable_to_start() -> None:
    assert not gate.gate_can_start_now(word(), word())


def red_trees(state: str, recorded: str, current: str) -> gate.RedTrees:
    tree = word()
    return gate.RedTrees(
        merge_in_progress=lambda checkout: False,
        gate_state=lambda repo, workspace, session, checkout: (state, {tree: recorded}),
        checkouts=lambda repo, workspace: [],
        recorded_path=lambda record, known, checkout: word(),
        holds_gated_tree=lambda recorded_path, record: record[tree] == current,
    )


def failed_here(trees: gate.RedTrees) -> bool:
    return gate.failed_on_this_tree(word(), word(), word(), word(), adapters=trees)


def test_must_owe_a_fix_for_a_gate_that_failed_on_this_tree() -> None:
    tree = word()
    assert failed_here(red_trees(gate_status.RED, tree, tree)) is True


def test_control_a_gate_that_failed_on_another_tree_owes_a_gate() -> None:
    assert failed_here(red_trees(gate_status.RED, word(), word())) is False


def test_control_a_gate_that_did_not_fail_owes_no_fix() -> None:
    tree = word()
    assert failed_here(red_trees(word(), tree, tree)) is False


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def test_must_age_a_record_from_its_timestamp_to_the_moment() -> None:
    stamp, seconds = moment(), generated.number()
    assert gate.record_age_seconds(stamp.isoformat(), stamp + timedelta(seconds=seconds)) == seconds


def test_must_read_a_zulu_timestamp_as_utc() -> None:
    stamp, seconds = moment(), generated.number()
    zulu = stamp.replace(tzinfo=None).isoformat() + utc_marks.ZULU
    assert gate.record_age_seconds(zulu, stamp + timedelta(seconds=seconds)) == seconds


def test_must_read_a_timestamp_with_no_zone_as_utc() -> None:
    stamp, seconds = moment(), generated.number()
    naive = stamp.replace(tzinfo=None).isoformat()
    assert gate.record_age_seconds(naive, stamp + timedelta(seconds=seconds)) == seconds


def test_control_a_timestamp_that_does_not_parse_has_no_age() -> None:
    assert gate.record_age_seconds(word(), moment()) is None


def test_control_no_timestamp_has_no_age() -> None:
    assert gate.record_age_seconds(None, moment()) is None


def test_must_load_a_sibling_from_the_folder_beside_the_gate() -> None:
    name, file_name, loaded = word(), generated.file_name(generated.extension()), types.ModuleType(word())
    loader = LoadedModules(loaded)
    adapters = dataclasses.replace(fake_adapters(), load=loader.load)
    assert gate.sibling_module(adapters, name, file_name) is loaded
    assert loader.asked == [(name, os.path.join(os.path.dirname(os.path.abspath(gate.__file__)), file_name))]


def peer_module(**members: object) -> types.ModuleType:
    module = types.ModuleType(word())
    vars(module).update(members)
    return module


def test_must_owe_no_peer_reply_when_the_peer_check_raises() -> None:
    errors: list[BaseException] = []
    loader = LoadedModules(peer_module(decide=raise_runtime))
    adapters = dataclasses.replace(fake_adapters(errors=errors), load=loader.load)
    assert (gate.peer_reply_owed(word(), adapters=adapters), [type(error) for error in errors]) == (
        None,
        [RuntimeError],
    )


def test_control_a_denied_peer_message_is_owed_and_the_check_loaded_once() -> None:
    reason, deny, handed = word(), word(), []

    def decide(*_: object, peers: object) -> tuple[str, str]:
        handed.append(peers)
        return deny, reason

    loader = LoadedModules(peer_module(DENY=deny, decide=decide))
    adapters = dataclasses.replace(fake_adapters(), load=loader.load)
    gate.peer_reply_owed(word(), adapters=adapters)
    owed = gate.peer_reply_owed(word(), adapters=adapters)
    assert (owed, handed, loader.asked) == (reason, [adapters, adapters], [picks.first(loader.asked)])


def test_must_cache_no_cadence_hook_when_it_cannot_load() -> None:
    loader = UnloadableModules()
    adapters = dataclasses.replace(fake_adapters(), load=loader.load)
    gate.cadence_module(adapters=adapters)
    assert (gate.cadence_module(adapters=adapters), loader.asked) == (None, [picks.first(loader.asked)])


def no_work_product_problem() -> None:
    return None


def test_control_a_loaded_cadence_hook_is_reused() -> None:
    loaded = peer_module(work_product_problem=no_work_product_problem)
    loader = LoadedModules(loaded)
    adapters = dataclasses.replace(fake_adapters(), load=loader.load)
    gate.loaded_cadence(adapters)
    assert (gate.loaded_cadence(adapters), loader.asked) == (loaded, [picks.first(loader.asked)])


def test_must_load_the_cadence_copy_under_the_cadence_modules_own_name() -> None:
    loader = LoadedModules(peer_module(work_product_problem=no_work_product_problem))
    gate.loaded_cadence(dataclasses.replace(fake_adapters(), load=loader.load))
    (name, path), *_ = loader.asked
    assert (name, os.path.basename(path)) == (gate_cadence_check.__name__, gate.CADENCE_FILE)


def send_record(to: str, stamp: str) -> dict[str, Any]:
    block = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.SEND_MESSAGE,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.SEND_TO: to},
    }
    return {**assistant_with([block]), claude_code_protocol.TIMESTAMP: stamp}


def test_must_take_no_send_from_a_message_stamp_that_does_not_parse() -> None:
    assert gate.fold_sent_message({}, send_record(word(), word())) == {}


def test_control_a_send_with_a_stamp_is_folded_under_its_recipient() -> None:
    to = word().upper()
    assert list(gate.fold_sent_message({}, send_record(to, moment().isoformat()))) == [to.lower()]


def working_call() -> dict[str, Any]:
    return assistant_with([edit_call(folder(word(), generated.file_name(generated.extension())))])


def test_must_clear_a_worked_request_at_the_operator_s_next_message() -> None:
    state = gate.fold_worked_request(gate.fold_worked_request({gate.WORKED_STATE: False}, working_call()), user(word()))
    assert state == {gate.WORKED_STATE: False}


def test_control_a_working_call_after_the_operator_s_message_works_it() -> None:
    state = gate.fold_worked_request(gate.fold_worked_request({gate.WORKED_STATE: False}, user(word())), working_call())
    assert state == {gate.WORKED_STATE: True}


def test_must_digest_no_file_that_cannot_be_read_and_record_why() -> None:
    errors: list[BaseException] = []
    digest = gate.file_digest(word(), FakeFiles(), errors.append)
    assert (digest, [type(error) for error in errors]) == (None, [FileNotFoundError])


def test_control_a_readable_file_is_digested_by_its_bytes() -> None:
    path, text, files = word(), word(), FakeFiles()
    files.write_text(path, text)
    assert gate.file_digest(path, files, list[BaseException]().append) == commit_blocks.content_digest(
        files.read_bytes(path)
    )


def commit_view(edited: list[str], errors: list[BaseException] | None = None) -> types.SimpleNamespace:
    adapters = fake_adapters()
    recorded = dataclasses.replace(adapters, record=errors.append) if errors is not None else adapters
    return types.SimpleNamespace(
        facts={gate.EDITED: edited},
        gate_workspace=None,
        workspace=folder(word()),
        state_root=folder(word()),
        safe_id=word(),
        session_id=word(),
        adapters=recorded,
    )


@dataclasses.dataclass
class Problems:
    found: list[Any]
    handed: list[dict[str, Any]] = dataclasses.field(default_factory=list)

    def __call__(self, workspace: str, session_id: str, *, worked: Any, state_root: Any) -> list[Any]:
        self.handed.append(worked)
        return self.found


def parked(problems: Any, remember: Any, located: dict[str, tuple[str, str]] | None = None) -> gate.ParkedCommits:
    places = located or {}
    return gate.ParkedCommits(
        checkout_of=lambda edited, workspace: places.get(edited),
        remember_worked=remember,
        problems=problems,
    )


def remembered(safe_id: str, this_turn: dict[str, list[str]], root: str | None) -> dict[str, list[str]]:
    return this_turn


def test_must_hand_on_no_worked_repos_when_they_cannot_be_read() -> None:
    errors: list[BaseException] = []
    problems = Problems([])
    gate.parked_commit_problems(commit_view([], errors), parked(problems, raise_runtime))
    assert (problems.handed, [type(error) for error in errors]) == ([{}], [RuntimeError])


def test_control_the_worked_repos_read_are_handed_on() -> None:
    edited, repo, checkout = word(), word(), word()
    problems = Problems([])
    gate.parked_commit_problems(commit_view([edited]), parked(problems, remembered, {edited: (repo, checkout)}))
    assert problems.handed == [{repo: [checkout]}]


def test_must_report_a_parking_lot_check_that_could_not_run() -> None:
    failure = RuntimeError(word())

    def failing(*_: object, **__: object) -> list[Any]:
        raise failure

    found = gate.unparked_commit_messages(word(), word(), commits=parked(failing, remembered))
    assert found == [messages.render(messages.text(gate.PARKING_CHECK_UNRUN, error=failure), {})]


def test_control_a_parking_lot_check_that_ran_reports_its_problems() -> None:
    problem = word()
    assert gate.unparked_commit_messages(word(), word(), commits=parked(Problems([problem]), remembered)) == [problem]


def located_edits(checkouts: dict[str, str]) -> dict[str, list[str]]:
    repo = word()
    located = {edited: (repo, checkout) for edited, checkout in checkouts.items()}
    facts = {gate.EDITED: list(checkouts)}
    return gate.worked_repos(facts, word(), word(), word(), commits=parked(Problems([]), remembered, located))


def test_must_list_a_checkout_two_edits_share_once() -> None:
    checkout = word()
    assert list(located_edits({word(): checkout, word(): checkout}).values()) == [[checkout]]


def test_control_two_checkouts_are_both_listed() -> None:
    first, second = word(), word()
    assert list(located_edits({word(): first, word(): second}).values()) == [[first, second]]


def test_must_count_no_blocks_from_counts_that_are_no_numbers() -> None:
    assert gate.block_counts({gate.BLOCKS: word(), gate.STATE_IDLE: word()}) == (gate.NO_COUNT, gate.NO_COUNT)


def test_control_numeric_counts_are_read() -> None:
    blocks, idle = generated.count(), generated.count()
    assert gate.block_counts({gate.BLOCKS: blocks, gate.STATE_IDLE: idle}) == (blocks, idle)


def test_must_count_no_streak_from_a_streak_that_is_no_number() -> None:
    marker = word()
    assert gate.refusal_streak({gate.STREAKMARKER: marker, gate.STREAK: word()}, marker) == gate.NO_COUNT


def test_control_a_numeric_streak_is_read() -> None:
    marker, streak = word(), generated.count()
    assert gate.refusal_streak({gate.STREAKMARKER: marker, gate.STREAK: str(streak)}, marker) == streak


def judged(signal: str, reason: str | None) -> bool:
    session, root, files = word(), folder(word()), FakeFiles()
    adapters = fake_adapters(files)
    deciding = dataclasses.replace(gate.process_judging(adapters), decide=lambda *_, **__: (signal, reason))
    gate.judged_stop(
        {claude_code_protocol.SESSION_ID: session},
        None,
        root,
        generated.number(),
        load_cadence=no_cadence,
        stop=deciding,
    )
    return files.exists(os.path.join(root, session + gate.REFUSAL_FILE_SUFFIX))


def test_must_save_a_routine_refusals_full_reason() -> None:
    assert judged(gate.BLOCK_SIGNAL_PREFIX + word(), word())


def test_control_an_allowed_stop_saves_no_reason() -> None:
    assert not judged(gate.ALLOW_PREFIX + word(), None)
