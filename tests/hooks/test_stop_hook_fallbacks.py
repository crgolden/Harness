import dataclasses
import os
import types
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import commit_blocks, gate_cadence_check, parking_lot_commits
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, gate_status, messages, plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, LoadedModules, RefusingListings, UnloadableModules, fake_adapters
from tests.hooks.stop_records import user
from tests.hooks.test_stop_hook_facts import facts, read
from tests.transcript_records import compact_line, tool_use
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

JSON_OPEN = "{"


def assistant_with(parts: Any) -> dict[str, Any]:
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
    record = list[BaseException]().append
    return check.read_facts(handle.EMPTY, files=FakeFiles(), lines=fake_adapters(), held=fake_adapters(), record=record)


def test_must_read_no_last_operator_record_with_no_transcript() -> None:
    assert check.last_operator_record(handle.EMPTY, adapters=fake_adapters()) is None


def test_must_read_no_quoted_sources_with_no_transcript() -> None:
    assert check.quoted_sources(handle.EMPTY, since=fake_adapters()) == []


def test_must_owe_no_peer_reply_with_no_transcript() -> None:
    assert check.peer_reply_owed(handle.EMPTY, adapters=fake_adapters()) is None


def test_must_skip_a_transcript_the_index_cannot_read() -> None:
    assert check.newest_matrix_request(handle.named(word()), raise_os) is None


def test_must_read_no_parked_subjects_when_the_store_cannot_be_read() -> None:
    session_id, adapters = word(), fake_adapters(RefusingListings())
    adapters.files.make_dirs(parking_lot_commits.commits_dir(session_id, commits=adapters))
    transcript = handle.named(transcript_fixtures.transcript_name(session_id))
    assert check.parked_subjects(transcript, commits=adapters) == {}


def test_control_a_held_message_gives_its_subject() -> None:
    subject = word()
    held = [(word(), {claude_code_protocol.MESSAGE: subject + text_lines.LINE_END + text_lines.LINE_END + word()})]
    assert list(check.parked_subjects(handle.named(word()), held, commits=fake_adapters()).values()) == [[subject]]


def newest_blocks(record: dict[str, Any]) -> object:
    return facts(user(word()), record)[check.NEWEST][check.BLOCKS]


def test_must_name_string_content_as_no_block_list() -> None:
    assert newest_blocks(assistant_with(word())) == check.STRING_BLOCKS


def test_must_name_missing_content_as_unknown_blocks() -> None:
    assert newest_blocks(assistant_with(None)) == session.UNKNOWN_LABEL


def test_control_a_block_list_names_its_types() -> None:
    record = tool_use(tool_id=generated.hex_token())
    message = record[claude_code_protocol.MESSAGE]
    message[claude_code_protocol.CONTENT] = [text_block(word()), *message[claude_code_protocol.CONTENT]]
    expected = check.BLOCK_TYPE_JOIN.join([claude_code_protocol.TEXT, claude_code_protocol.TOOL_USE])
    assert newest_blocks(record) == expected


def text_block(text: str) -> dict[str, str]:
    return {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: text}


def test_must_take_no_text_from_a_record_that_is_no_assistant_message() -> None:
    record = {
        claude_code_protocol.TYPE: claude_code_protocol.SYSTEM,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [text_block(word())]},
    }
    assert facts(user(word()), record)[check.ASSISTANT_TEXT] is None


def test_must_take_no_text_from_an_assistant_string_content() -> None:
    assert facts(user(word()), assistant_with(word()))[check.ASSISTANT_TEXT] is None


def test_control_an_assistant_block_list_gives_the_text() -> None:
    text = word()
    assert facts(user(word()), assistant_with([text_block(text)]))[check.ASSISTANT_TEXT] == text


def test_must_skip_a_blank_line_without_counting_it_unparsed() -> None:
    blank = (generated.blank() + text_lines.LINE_END).encode()
    assert read(compact_line(user(word())) + blank)[check.BAD_JSON] == check.NO_COUNT


def test_control_a_line_that_does_not_parse_is_counted() -> None:
    unparsed = [(JSON_OPEN + word() + text_lines.LINE_END).encode()]
    assert read(compact_line(user(word())) + b"".join(unparsed))[check.BAD_JSON] == len(unparsed)


def edit_call(target: str | None) -> session.Used:
    return session.Used(claude_code_protocol.EDIT, None, target, None, None, is_work=True)


def test_must_note_no_write_that_names_no_file() -> None:
    noted = empty_facts()
    check.note_tool_use(noted, edit_call(None))
    assert noted[check.EDITED] == set()


def test_control_a_write_naming_a_file_is_noted() -> None:
    noted, edited = empty_facts(), generated.file_name(generated.extension())
    check.note_tool_use(noted, edit_call(edited))
    assert noted[check.EDITED] == {edited}


def sent(body: str) -> session.Used:
    return session.Used(claude_code_protocol.SEND_MESSAGE, None, None, word(), body, is_work=True)


def test_must_note_no_message_body_that_says_nothing() -> None:
    noted = empty_facts()
    check.note_message(noted, sent(generated.blank()))
    assert noted[check.MESSAGES] == []


def test_control_a_message_body_that_says_something_is_noted() -> None:
    noted, body = empty_facts(), word()
    check.note_message(noted, sent(body))
    assert noted[check.MESSAGES] == [body]


def test_must_earn_no_stop_with_a_message_of_blank_lines() -> None:
    assert check.continuing_is_impossible(text_lines.LINE_END + generated.blank() + text_lines.LINE_END) is None


def filler_lines() -> list[str]:
    return [word() for _ in range(stop_tokens.CLOSING_WINDOW)]


def question() -> str:
    return word() + stop_tokens.QUESTION_MARK


def test_must_note_a_question_above_the_closing_lines() -> None:
    lines = [question(), *filler_lines()]
    expected = messages.render(messages.text(check.EARLY_QUESTION_NOTE, window=stop_tokens.CLOSING_WINDOW), {})
    assert check.question_note(text_lines.LINE_END.join(lines), lines) == expected


def test_control_a_question_among_the_closing_lines_earns_no_note() -> None:
    lines = [*filler_lines(), question()]
    assert check.question_note(text_lines.LINE_END.join(lines), lines) is None


def test_must_find_no_bugged_claim_in_no_text() -> None:
    assert check.bugged_claims(None) == []


def test_must_find_no_waiting_claim_in_no_text() -> None:
    assert check.waiting_claims(None) == []


def test_control_a_bugged_line_is_a_claim() -> None:
    payload = word()
    assert check.bugged_claims(stop_tokens.BUGGED + stop_tokens.TOKEN_COLON + plain_words.SPACE + payload) == [payload]


def test_must_disclose_every_landing_checkout() -> None:
    assert check.landing_discloses_the_gate(word(), word())


def test_control_no_ungated_checkout_is_excused_as_unable_to_start() -> None:
    assert not check.gate_can_start_now(word(), word())


def red_trees(state: str, recorded: str, current: str) -> check.RedTrees:
    tree = word()
    return check.RedTrees(
        merge_in_progress=lambda checkout: False,
        gate_state=lambda repo, workspace, session, checkout: (state, {tree: recorded}),
        checkouts=lambda repo, workspace: [],
        recorded_path=lambda record, known, checkout: word(),
        holds_gated_tree=lambda recorded_path, record: record[tree] == current,
    )


def failed_here(trees: check.RedTrees) -> bool:
    return check.failed_on_this_tree(word(), word(), word(), word(), adapters=trees)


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
    assert check.record_age_seconds(stamp, stamp + timedelta(seconds=seconds)) == seconds


def test_control_no_timestamp_has_no_age() -> None:
    assert check.record_age_seconds(None, moment()) is None


def test_must_load_a_sibling_from_the_folder_beside_the_hook() -> None:
    name, file_name, loaded = word(), generated.file_name(generated.extension()), types.ModuleType(word())
    loader = LoadedModules(loaded)
    adapters = dataclasses.replace(fake_adapters(), load=loader.load)
    assert check.sibling_module(adapters, name, file_name) is loaded
    assert loader.asked == [(name, os.path.join(os.path.dirname(os.path.abspath(check.__file__)), file_name))]


def peer_module(**members: object) -> types.ModuleType:
    module = types.ModuleType(word())
    vars(module).update(members)
    return module


def test_must_owe_no_peer_reply_when_the_peer_check_raises() -> None:
    errors: list[BaseException] = []
    loader = LoadedModules(peer_module(decide=raise_runtime))
    adapters = dataclasses.replace(fake_adapters(errors=errors), load=loader.load)
    assert (check.peer_reply_owed(handle.named(word()), adapters=adapters), [type(error) for error in errors]) == (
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
    check.peer_reply_owed(handle.named(word()), adapters=adapters)
    owed = check.peer_reply_owed(handle.named(word()), adapters=adapters)
    assert (owed, handed, loader.asked) == (reason, [adapters, adapters], [picks.first(loader.asked)])


def test_must_cache_no_cadence_hook_when_it_cannot_load() -> None:
    loader = UnloadableModules()
    adapters = dataclasses.replace(fake_adapters(), load=loader.load)
    check.cadence_module(adapters=adapters)
    assert (check.cadence_module(adapters=adapters), loader.asked) == (None, [picks.first(loader.asked)])


def no_work_product_problem() -> None:
    return None


def test_control_a_loaded_cadence_hook_is_reused() -> None:
    loaded = peer_module(work_product_problem=no_work_product_problem)
    loader = LoadedModules(loaded)
    adapters = dataclasses.replace(fake_adapters(), load=loader.load)
    check.loaded_cadence(adapters)
    assert (check.loaded_cadence(adapters), loader.asked) == (loaded, [picks.first(loader.asked)])


def test_must_load_the_cadence_copy_under_the_cadence_modules_own_name() -> None:
    loader = LoadedModules(peer_module(work_product_problem=no_work_product_problem))
    check.loaded_cadence(dataclasses.replace(fake_adapters(), load=loader.load))
    (name, path), *_ = loader.asked
    assert (name, os.path.basename(path)) == (gate_cadence_check.__name__, check.CADENCE_FILE)


def test_must_digest_no_file_that_cannot_be_read_and_record_why() -> None:
    errors: list[BaseException] = []
    digest = check.file_digest(word(), FakeFiles(), errors.append)
    assert (digest, [type(error) for error in errors]) == (None, [FileNotFoundError])


def test_control_a_readable_file_is_digested_by_its_bytes() -> None:
    path, text, files = word(), word(), FakeFiles()
    files.write_text(path, text)
    assert check.file_digest(path, files, list[BaseException]().append) == commit_blocks.content_digest(
        files.read_bytes(path)
    )


def commit_view(edited: list[str], errors: list[BaseException] | None = None) -> types.SimpleNamespace:
    adapters = fake_adapters()
    recorded = dataclasses.replace(adapters, record=errors.append) if errors is not None else adapters
    return types.SimpleNamespace(
        facts={check.EDITED: edited},
        hook_workspace=None,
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


def parked(problems: Any, remember: Any, located: dict[str, tuple[str, str]] | None = None) -> check.ParkedCommits:
    places = located or {}
    return check.ParkedCommits(
        checkout_of=lambda edited, workspace: places.get(edited),
        remember_worked=remember,
        problems=problems,
    )


def remembered(safe_id: str, this_turn: dict[str, list[str]], root: str | None) -> dict[str, list[str]]:
    return this_turn


def test_must_hand_on_no_worked_repos_when_they_cannot_be_read() -> None:
    errors: list[BaseException] = []
    problems = Problems([])
    check.parked_commit_problems(commit_view([], errors), parked(problems, raise_runtime))
    assert (problems.handed, [type(error) for error in errors]) == ([{}], [RuntimeError])


def test_control_the_worked_repos_read_are_handed_on() -> None:
    edited, repo, checkout = word(), word(), word()
    problems = Problems([])
    check.parked_commit_problems(commit_view([edited]), parked(problems, remembered, {edited: (repo, checkout)}))
    assert problems.handed == [{repo: [checkout]}]


def test_must_report_a_parking_lot_check_that_could_not_run() -> None:
    failure = RuntimeError(word())

    def failing(*_: object, **__: object) -> list[Any]:
        raise failure

    found = check.unparked_commit_messages(word(), word(), commits=parked(failing, remembered))
    assert found == [messages.render(messages.text(check.PARKING_CHECK_UNRUN, error=failure), {})]


def test_control_a_parking_lot_check_that_ran_reports_its_problems() -> None:
    problem = word()
    assert check.unparked_commit_messages(word(), word(), commits=parked(Problems([problem]), remembered)) == [problem]


def located_edits(checkouts: dict[str, str]) -> dict[str, list[str]]:
    repo = word()
    located = {edited: (repo, checkout) for edited, checkout in checkouts.items()}
    facts = {check.EDITED: list(checkouts)}
    return check.worked_repos(facts, word(), word(), word(), commits=parked(Problems([]), remembered, located))


def test_must_list_a_checkout_two_edits_share_once() -> None:
    checkout = word()
    assert list(located_edits({word(): checkout, word(): checkout}).values()) == [[checkout]]


def test_control_two_checkouts_are_both_listed() -> None:
    first, second = word(), word()
    assert list(located_edits({word(): first, word(): second}).values()) == [[first, second]]


def test_must_count_no_blocks_from_counts_that_are_no_numbers() -> None:
    assert check.block_counts({check.BLOCKS: word(), check.STATE_IDLE: word()}) == (check.NO_COUNT, check.NO_COUNT)


def test_control_numeric_counts_are_read() -> None:
    blocks, idle = generated.count(), generated.count()
    assert check.block_counts({check.BLOCKS: blocks, check.STATE_IDLE: idle}) == (blocks, idle)


def test_must_count_no_streak_from_a_streak_that_is_no_number() -> None:
    marker = word()
    assert check.refusal_streak({check.STREAKMARKER: marker, check.STREAK: word()}, marker) == check.NO_COUNT


def test_control_a_numeric_streak_is_read() -> None:
    marker, streak = word(), generated.count()
    assert check.refusal_streak({check.STREAKMARKER: marker, check.STREAK: str(streak)}, marker) == streak


def judged(signal: str, reason: str | None) -> bool:
    session_id, root, files = word(), folder(word()), FakeFiles()
    adapters = fake_adapters(files)
    deciding = dataclasses.replace(check.process_judging(adapters), decide=lambda *_, **__: (signal, reason))
    check.judged_stop(
        {claude_code_protocol.SESSION_ID: session_id},
        handle.EMPTY,
        root,
        generated.number(),
        load_cadence=no_cadence,
        stop=deciding,
    )
    return files.exists(os.path.join(root, session_id + check.REFUSAL_FILE_SUFFIX))


def test_must_save_a_routine_refusals_full_reason() -> None:
    assert judged(check.BLOCK_SIGNAL_PREFIX + word(), word())


def test_control_an_allowed_stop_saves_no_reason() -> None:
    assert not judged(check.ALLOW_PREFIX + word(), None)
