import json
import os
from typing import Any

from harness.hooks import declaration_fields, stop_tokens, transcript_index
from harness.hooks import peer_message_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, messages, session_home, text_lines
from harness.testing import generated
from tests import picks, transcript_records
from tests.fakes import FakeFiles, RefusingFolders, RefusingOpens, fake_adapters, generated_environ, narrowed

type Record = dict[str, Any]


def address() -> str:
    return protocol.UDS_SCHEME + generated.lowercase_token()


def question() -> str:
    return generated.text() + stop_tokens.QUESTION_MARK


def any_tool() -> str:
    return generated.uppercase_token()


def tag(sender: str, body: str, name: str) -> str:
    return (
        f'<{gate.MESSAGE_TAG} {gate.FROM_ATTRIBUTE}="{sender}" {gate.NAME_ATTRIBUTE}="{name}">'
        f"{body}</{gate.MESSAGE_TAG}>"
    )


def unnamed_tag(sender: str, body: str) -> str:
    return f'<{gate.MESSAGE_TAG} {gate.FROM_ATTRIBUTE}="{sender}">{body}</{gate.MESSAGE_TAG}>'


def user(text: object, kind: object = protocol.PEER) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: kind},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def said(sender: str, body: str, name: str | None = None) -> Record:
    return user(tag(sender, body, name or generated.lowercase_token()))


def asked(sender: str) -> Record:
    return said(sender, question())


def queued(text: str) -> Record:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.PEER},
            protocol.PROMPT: text,
        },
    }


def block(name: str, tool_input: object) -> Record:
    return {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: generated.hex_token(),
        protocol.TOOL_NAME_FIELD: name,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }


def assistant(*blocks: object, kind: str = protocol.ASSISTANT) -> Record:
    return {protocol.TYPE: kind, protocol.MESSAGE: {protocol.CONTENT: list(blocks)}}


def sent(to: object) -> Record:
    return assistant(block(protocol.SEND_MESSAGE, {gate.TO: to, protocol.MESSAGE: generated.text()}))


def replay(*records: Record) -> dict[str, Any]:
    state = gate.fresh_state(None)
    for record in records:
        gate.apply(state, record)
    return narrowed(state[declaration_fields.PENDING], dict)


def compact(record: Record) -> str:
    return json.dumps(record, separators=protocol.RECORD_SEPARATORS)


def holder(owner: str | None = None) -> Record:
    return {
        claude_temp.GATE_SLOT_OWNER: owner or generated.text(),
        gate.PID: generated.number(),
        claude_temp.GATE_SLOT_ACQUIRED_AT: generated.hex_token(),
    }


def announcement(text: str) -> Record:
    return {gate.TO: address(), protocol.MESSAGE: text}


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = FakeFiles() if files is None else files
        self.transcript = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.registry = os.path.join(self.files.temp, generated.lowercase_token())
        self.cache = os.path.join(self.files.temp, generated.lowercase_token())
        self.holder: Record | None = None

    def slot(self) -> Record | None:
        return self.holder

    def peers(self) -> gate.Peers:
        return gate.Peers(self.files, self.slot, self.registry, self.cache)

    def write(self, *records: Record) -> None:
        self.files.texts[self.transcript] = (
            text_lines.LINE_END.join(compact(record) for record in records) + text_lines.LINE_END
        )

    def append(self, text: str) -> None:
        self.files.texts[self.transcript] += text

    def scan(self) -> dict[str, Any]:
        return gate.scan(self.transcript, self.peers())

    def decide(
        self, tool: str, tool_input: object = None, session_id: str | None = None, agent_id: object = None
    ) -> tuple[str, messages.Text | None]:
        return gate.decide(
            self.transcript,
            tool,
            tool_input=tool_input,
            session_id=session_id,
            agent_id=agent_id,
            peers=self.peers(),
        )

    def register(self, entry: Record) -> None:
        name = generated.file_name(session_home.JSON_SUFFIX)
        self.files.texts[os.path.join(self.registry, name)] = json.dumps(entry)

    def registered(self) -> tuple[str, str]:
        socket, session = generated.lowercase_token(), generated.session_id()
        self.register({protocol.REGISTRY_SOCKET: socket, protocol.REGISTRY_SESSION_ID: session})
        return protocol.UDS_SCHEME + socket, session

    def cache_file(self) -> str:
        return gate.cache_path(self.transcript, self.cache)

    def save(self, state: object) -> None:
        self.files.texts[self.cache_file()] = json.dumps(state)


def budgeted_scan(budget_of: Any) -> tuple[list[str], str, str, list[str]]:
    bench, first, second = Bench(), address(), address()
    first_record = asked(first)
    bench.write(first_record, asked(second))
    size = len(bench.files.texts[bench.transcript].encode())
    with transcript_index.watched(budget_of(len(compact(first_record).encode()), size)) as watch:
        pending = list(bench.scan()[declaration_fields.PENDING])
    return pending, first, second, watch.behind


def test_must_stop_the_peer_scan_at_the_watch_budget_and_mark_it_behind() -> None:
    pending, first, _, behind = budgeted_scan(lambda first, _size: first)
    assert (pending, behind) == ([first], [gate.PEER_KIND])


def test_control_a_peer_scan_whose_budget_covers_the_transcript_marks_nothing() -> None:
    pending, first, second, behind = budgeted_scan(lambda _first, size: size)
    assert (pending, behind) == ([first, second], [])


def test_must_owe_a_reply_to_a_peers_question() -> None:
    sender = address()
    assert sender in replay(asked(sender))


def test_must_skip_a_line_opening_as_bookkeeping_whatever_it_holds() -> None:
    bench, sender = Bench(), address()
    bench.files.texts[bench.transcript] = transcript_records.bookkeeping_opened_where_json_loads_keeps_the_last_type(
        asked(sender)
    ).decode()
    assert bench.scan()[declaration_fields.PENDING] == {}


def test_control_the_same_record_opening_as_itself_is_owed() -> None:
    bench, sender = Bench(), address()
    bench.files.texts[bench.transcript] = transcript_records.compact_line(asked(sender)).decode()
    assert sender in bench.scan()[declaration_fields.PENDING]


def test_must_keep_the_senders_name_and_the_question() -> None:
    sender, body, name = address(), question(), generated.lowercase_token()
    assert replay(said(sender, body, name)) == {sender: {protocol.TOOL_NAME_FIELD: name, protocol.TEXT: body}}


def test_must_owe_a_reply_to_a_question_mark_before_a_closing_quote() -> None:
    sender = address()
    body = question() + gate.CLOSERS + generated.blank() + generated.text()
    assert sender in replay(said(sender, body))


def test_must_owe_a_reply_to_a_question_mark_before_more_words() -> None:
    sender = address()
    assert sender in replay(said(sender, question() + generated.blank() + generated.text()))


def test_control_a_question_mark_inside_a_token_asks_nothing() -> None:
    sender = address()
    body = generated.lowercase_token() + stop_tokens.QUESTION_MARK + generated.lowercase_token()
    assert replay(said(sender, body)) == {}


def test_control_a_message_with_no_question_mark_asks_nothing() -> None:
    assert replay(said(address(), generated.text())) == {}


def test_control_a_question_mark_inside_a_code_span_asks_nothing() -> None:
    sender = address()
    body = gate.CODE_SPAN_MARK + question() + gate.CODE_SPAN_MARK + generated.blank() + generated.text()
    assert replay(said(sender, body)) == {}


def test_must_owe_a_reply_to_the_same_question_outside_a_code_span() -> None:
    sender = address()
    body = gate.CODE_SPAN_MARK + generated.text() + gate.CODE_SPAN_MARK + generated.blank() + question()
    assert sender in replay(said(sender, body))


def test_control_a_question_saying_no_reply_is_needed_asks_nothing() -> None:
    body = question() + generated.blank() + gate.WORD_JOIN.join(gate.NO_REPLY_WORDS)
    assert replay(said(address(), body)) == {}


def test_control_no_reply_is_needed_with_its_verb_also_waives_it() -> None:
    waiver = gate.WORD_JOIN.join(
        (picks.first(gate.NO_REPLY_WORDS), gate.NO_REPLY_VERB, picks.second(gate.NO_REPLY_WORDS))
    )
    assert replay(said(address(), question() + generated.blank() + waiver)) == {}


def test_control_a_waiver_in_capitals_still_waives_it() -> None:
    waiver = gate.WORD_JOIN.join(gate.NO_REPLY_WORDS).upper()
    assert replay(said(address(), question() + generated.blank() + waiver)) == {}


def test_must_owe_a_reply_to_a_peers_queued_attachment() -> None:
    sender = address()
    assert sender in replay(queued(tag(sender, question(), generated.lowercase_token())))


def test_control_a_human_record_quoting_a_peer_question_is_owed_nothing() -> None:
    record = user(tag(address(), question(), generated.lowercase_token()), kind=protocol.HUMAN)
    assert replay(record) == {}


def test_control_a_record_with_no_origin_carries_no_peer_message() -> None:
    record = user(tag(address(), question(), generated.lowercase_token()))
    del record[protocol.ORIGIN]
    assert gate.peer_messages(record) == []


def test_control_an_origin_that_is_no_mapping_carries_no_peer_message() -> None:
    record = user(tag(address(), question(), generated.lowercase_token()))
    record[protocol.ORIGIN] = generated.text()
    assert gate.peer_messages(record) == []


def test_must_read_every_message_one_record_carries() -> None:
    first, first_body, first_name = address(), question(), generated.lowercase_token()
    second, second_body, second_name = address(), question(), generated.lowercase_token()
    content = tag(first, first_body, first_name) + generated.blank() + tag(second, second_body, second_name)
    found = gate.peer_messages(user(content))
    assert found == [(first, first_name, first_body), (second, second_name, second_body)]


def test_must_strip_the_whitespace_around_a_body() -> None:
    sender, body, name = address(), question(), generated.lowercase_token()
    padded = generated.blank() + text_lines.LINE_END + body + text_lines.LINE_END + generated.blank()
    assert gate.peer_messages(user(tag(sender, padded, name))) == [(sender, name, body)]


def test_must_read_a_message_that_names_no_sender_name() -> None:
    sender, body = address(), question()
    assert gate.peer_messages(user(unnamed_tag(sender, body))) == [(sender, None, body)]


def test_control_a_content_that_is_no_text_carries_no_peer_message() -> None:
    assert gate.peer_messages(user([generated.text()])) == []


def test_must_clear_a_question_on_a_reply_to_its_address() -> None:
    sender = address()
    assert replay(asked(sender), sent(sender)) == {}


def test_must_clear_a_question_on_a_reply_whose_address_has_whitespace_around() -> None:
    sender = address()
    assert replay(asked(sender), sent(generated.blank() + sender + generated.blank())) == {}


def test_control_a_reply_to_another_address_leaves_it_owed() -> None:
    sender = address()
    assert sender in replay(asked(sender), sent(address()))


def test_control_a_reply_before_the_question_answers_nothing() -> None:
    sender = address()
    assert sender in replay(sent(sender), asked(sender))


def test_must_track_two_senders_apart() -> None:
    first, second = address(), address()
    assert list(replay(asked(first), asked(second), sent(first))) == [second]


def test_must_clear_every_earlier_question_from_one_sender_with_one_reply() -> None:
    sender = address()
    assert replay(asked(sender), asked(sender), sent(sender)) == {}


def test_must_name_every_send_one_record_makes() -> None:
    first, second = address(), address()
    record = assistant(block(protocol.SEND_MESSAGE, {gate.TO: first}), block(protocol.SEND_MESSAGE, {gate.TO: second}))
    assert gate.reply_targets(record) == [first, second]


def test_control_another_tool_naming_an_address_is_no_reply() -> None:
    assert gate.reply_targets(assistant(block(any_tool(), {gate.TO: address()}))) == []


def test_control_a_user_record_holding_a_send_is_no_reply() -> None:
    record = assistant(block(protocol.SEND_MESSAGE, {gate.TO: address()}), kind=protocol.USER)
    assert gate.reply_targets(record) == []


def test_control_a_send_with_no_address_is_no_reply() -> None:
    assert gate.reply_targets(assistant(block(protocol.SEND_MESSAGE, {protocol.MESSAGE: generated.text()}))) == []


def test_control_a_send_whose_address_is_no_text_is_no_reply() -> None:
    assert gate.reply_targets(assistant(block(protocol.SEND_MESSAGE, {gate.TO: generated.number()}))) == []


def test_control_a_send_whose_input_is_no_mapping_is_no_reply() -> None:
    assert gate.reply_targets(assistant(block(protocol.SEND_MESSAGE, generated.text()))) == []


def test_control_a_block_that_is_no_mapping_is_no_reply() -> None:
    assert gate.reply_targets(assistant(generated.text())) == []


def test_control_a_content_that_is_no_list_is_no_reply() -> None:
    record = {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: generated.text()}}
    assert gate.reply_targets(record) == []


def test_must_owe_the_peer_a_reply_while_the_transcript_holds_its_question() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    assert list(bench.scan()[declaration_fields.PENDING]) == [sender]


def test_must_count_every_complete_line_in_the_offset() -> None:
    bench = Bench()
    bench.write(asked(address()), said(address(), generated.text()))
    assert bench.scan()[gate.OFFSET] == len(bench.files.read_bytes(bench.transcript))


def test_must_resume_from_the_offset_its_cache_saved() -> None:
    bench = Bench()
    bench.write(asked(address()))
    state = bench.scan()
    bench.save({**state, declaration_fields.PENDING: {}})
    assert bench.scan()[declaration_fields.PENDING] == {}


def test_must_read_from_the_start_when_the_transcripts_first_bytes_changed() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    state = bench.scan()
    bench.save({**state, gate.HEAD: generated.hex_token(), declaration_fields.PENDING: {}})
    assert list(bench.scan()[declaration_fields.PENDING]) == [sender]


def test_must_read_from_the_start_when_the_transcript_shrank() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    state = bench.scan()
    bench.save({**state, gate.OFFSET: state[gate.OFFSET] + generated.number(), declaration_fields.PENDING: {}})
    assert list(bench.scan()[declaration_fields.PENDING]) == [sender]


def test_must_stop_before_a_half_written_line() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    whole = len(bench.files.read_bytes(bench.transcript))
    bench.append(compact(sent(sender)))
    state = bench.scan()
    assert (list(state[declaration_fields.PENDING]), state[gate.OFFSET]) == ([sender], whole)


def test_must_read_the_half_written_line_once_it_ends() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    bench.append(compact(sent(sender)))
    bench.scan()
    bench.append(text_lines.LINE_END)
    assert bench.scan()[declaration_fields.PENDING] == {}


def test_must_save_its_state_in_the_cache() -> None:
    bench = Bench()
    bench.write(asked(address()))
    state = bench.scan()
    assert json.loads(bench.files.read_text(bench.cache_file())) == state


def test_control_a_cache_that_cannot_be_kept_still_judges_the_call() -> None:
    bench = Bench(RefusingFolders())
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool())) == gate.DENY


def test_control_an_unparsable_cache_starts_over() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    bench.files.texts[bench.cache_file()] = generated.text()
    assert list(bench.scan()[declaration_fields.PENDING]) == [sender]


def test_control_a_cache_whose_offset_is_no_number_starts_over() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    bench.save({gate.OFFSET: generated.text(), declaration_fields.PENDING: {}})
    assert list(bench.scan()[declaration_fields.PENDING]) == [sender]


def test_control_a_cache_whose_pending_is_no_mapping_starts_over() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    bench.save({gate.OFFSET: text_lines.FILE_START, declaration_fields.PENDING: generated.text()})
    assert list(bench.scan()[declaration_fields.PENDING]) == [sender]


def test_control_an_unparsable_line_naming_the_tag_is_skipped() -> None:
    bench = Bench()
    sender = address()
    bench.files.texts[bench.transcript] = (
        gate.MESSAGE_TAG + generated.text() + text_lines.LINE_END + compact(asked(sender)) + text_lines.LINE_END
    )
    state = bench.scan()
    assert (list(state[declaration_fields.PENDING]), state[gate.OFFSET]) == (
        [sender],
        len(bench.files.read_bytes(bench.transcript)),
    )


def test_must_name_one_cache_for_either_case_of_a_transcript_path() -> None:
    folder, path = generated.lowercase_token(), os.path.join(generated.lowercase_token(), generated.lowercase_token())
    assert gate.cache_path(path.upper(), folder) == gate.cache_path(path, folder)


def test_control_two_transcripts_keep_two_caches() -> None:
    folder = generated.lowercase_token()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert gate.cache_path(first, folder) != gate.cache_path(second, folder)


def test_must_deny_a_tool_while_a_peers_question_has_no_reply() -> None:
    bench = Bench()
    sender, session = bench.registered()
    body = question()
    bench.write(said(sender, body))
    line = gate.PENDING_LINE.format(session=session, address=sender, text=body)
    assert bench.decide(any_tool()) == (gate.DENY, gate.PENDING_REASON.format(pending=line))


def test_must_name_a_peer_the_registry_does_not_know() -> None:
    bench = Bench()
    sender, body = address(), question()
    bench.write(said(sender, body))
    line = gate.PENDING_LINE.format(session=gate.UNKNOWN_SESSION, address=sender, text=body)
    assert picks.second(bench.decide(any_tool())) == gate.PENDING_REASON.format(pending=line)


def test_must_list_every_owed_peer_on_its_own_line() -> None:
    first, second = address(), address()
    pending = {first: {protocol.TEXT: question()}, second: {protocol.TEXT: question()}}
    lines = gate.pending_lines(pending, {}).split(text_lines.LINE_END)
    assert first in picks.first(lines)
    assert second in picks.last(lines)


def test_must_flatten_a_questions_whitespace_in_the_reason() -> None:
    words = [generated.lowercase_token(), generated.lowercase_token()]
    assert gate.quote(
        picks.first(words) + text_lines.LINE_END + generated.blank() + picks.second(words)
    ) == gate.WORD_JOIN.join(words)


def test_must_cut_a_question_past_the_quote_limit() -> None:
    long = generated.lowercase_token(gate.QUOTE_LIMIT + generated.count())
    assert gate.quote(long) == long[: gate.QUOTE_LIMIT] + gate.ELLIPSIS


def test_control_a_question_at_the_quote_limit_is_quoted_whole() -> None:
    exact = generated.lowercase_token(gate.QUOTE_LIMIT)
    assert gate.quote(exact) == exact


def test_control_nothing_owed_lets_the_call_run() -> None:
    bench = Bench()
    bench.write(said(address(), generated.text()))
    decision, reason = bench.decide(any_tool())
    assert decision == gate.DEFER
    assert not reason


def test_must_never_hold_a_sendmessage() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(generated.text()))) == gate.DEFER


def test_must_never_hold_listagents() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(protocol.LIST_AGENTS)) == gate.DEFER


def test_must_never_hold_toolsearch() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(protocol.TOOL_SEARCH)) == gate.DEFER


def test_must_never_hold_a_call_inside_a_subagent_for_its_parents_peers() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool(), agent_id=generated.hex_token())) == gate.DEFER


def test_control_a_blank_agent_id_is_still_a_main_session_call() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool(), agent_id=generated.blank())) == gate.DENY


def test_control_an_agent_id_that_is_no_text_is_still_a_main_session_call() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool(), agent_id=generated.number())) == gate.DENY


def test_control_a_missing_transcript_defers() -> None:
    assert picks.first(Bench().decide(any_tool())) == gate.DEFER


def test_control_no_transcript_path_defers() -> None:
    assert picks.first(gate.decide(None, any_tool(), peers=Bench().peers())) == gate.DEFER


def test_must_build_the_live_peers_over_the_handed_adapters() -> None:
    profile = os.path.join(FakeFiles().temp, generated.lowercase_token())
    adapters = fake_adapters(environ={**generated_environ(FakeFiles()), env_names.USERPROFILE: profile})
    peers = gate.process_peers(adapters)
    registry = os.path.join(profile, claude_temp.CLAUDE_FOLDER, protocol.SESSIONS_FOLDER)
    cache = os.path.join(claude_temp.account_root_of(adapters), gate.CACHE_FOLDER)
    assert (peers.files, peers.registry, peers.cache) == (adapters.files, registry, cache)


def test_must_scan_through_live_peers_built_from_handed_adapters() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(gate.decide(bench.transcript, any_tool(), peers=fake_adapters(bench.files))) == gate.DENY


def test_control_an_unreadable_transcript_defers() -> None:
    bench = Bench(RefusingOpens())
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool())) == gate.DEFER


def test_must_deny_gate_starting_while_another_session_holds_the_slot() -> None:
    bench = Bench()
    bench.holder = holder()
    text = gate.GATE_STARTING + generated.blank() + generated.text()
    expected = gate.SLOT_HELD_REASON.format(
        owner=bench.holder[claude_temp.GATE_SLOT_OWNER],
        pid=bench.holder[gate.PID],
        since=bench.holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )
    assert bench.decide(protocol.SEND_MESSAGE, announcement(text)) == (gate.DENY, expected)


def test_control_gate_starting_with_the_slot_free_is_sent() -> None:
    bench = Bench()
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(gate.GATE_STARTING))) == gate.DEFER


def test_control_gate_starting_while_this_session_holds_the_slot_is_sent() -> None:
    bench = Bench()
    session = generated.session_id()
    bench.holder = holder(generated.text() + generated.blank() + gate.SESSION + session)
    decision = picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(gate.GATE_STARTING), session_id=session))
    assert decision == gate.DEFER


def test_must_deny_gate_starting_when_the_sender_names_no_session() -> None:
    bench = Bench()
    bench.holder = holder(gate.SESSION + generated.session_id())
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(gate.GATE_STARTING))) == gate.DENY


def test_must_deny_gate_starting_while_a_holder_that_names_no_owner_holds_the_slot() -> None:
    bench = Bench()
    bench.holder = {gate.PID: generated.number()}
    decision = bench.decide(protocol.SEND_MESSAGE, announcement(gate.GATE_STARTING), session_id=generated.session_id())
    assert picks.first(decision) == gate.DENY


def test_control_gate_starting_mid_line_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    text = generated.text() + generated.blank() + gate.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == gate.DEFER


def test_must_deny_gate_starting_opening_a_later_line() -> None:
    bench = Bench()
    bench.holder = holder()
    text = generated.text() + text_lines.LINE_END + generated.blank() + gate.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == gate.DENY


def test_must_deny_a_signed_gate_starting() -> None:
    bench = Bench()
    bench.holder = holder()
    text = generated.hex_token() + gate.SIGN_OFF_END + generated.blank() + gate.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == gate.DENY


def test_must_deny_an_addressed_gate_starting() -> None:
    bench = Bench()
    bench.holder = holder()
    to = generated.blank() + gate.ADDRESSED_TO + generated.blank()
    text = generated.hex_token() + to + generated.hex_token() + gate.SIGN_OFF_END + gate.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == gate.DENY


def test_control_a_send_whose_message_is_no_text_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    tool_input = {gate.TO: address(), protocol.MESSAGE: generated.number()}
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, tool_input)) == gate.DEFER


def test_control_a_send_whose_input_is_no_mapping_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, gate.GATE_STARTING)) == gate.DEFER


def test_control_another_tool_carrying_gate_starting_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    assert picks.first(bench.decide(any_tool(), announcement(gate.GATE_STARTING))) == gate.DEFER


def test_must_judge_a_subagents_send_as_an_announcement() -> None:
    bench = Bench()
    bench.holder = holder()
    decision = bench.decide(protocol.SEND_MESSAGE, announcement(gate.GATE_STARTING), agent_id=generated.hex_token())
    assert picks.first(decision) == gate.DENY


def test_must_read_each_registered_session_by_its_address() -> None:
    bench = Bench()
    first, second = bench.registered(), bench.registered()
    assert gate.session_ids_by_address(bench.registry, bench.files) == dict([first, second])


def test_control_an_entry_with_no_socket_names_no_address() -> None:
    bench = Bench()
    bench.register({protocol.REGISTRY_SESSION_ID: generated.session_id()})
    assert gate.session_ids_by_address(bench.registry, bench.files) == {}


def test_control_an_entry_with_no_session_id_names_no_address() -> None:
    bench = Bench()
    bench.register({protocol.REGISTRY_SOCKET: generated.lowercase_token()})
    assert gate.session_ids_by_address(bench.registry, bench.files) == {}


def test_control_a_missing_registry_names_no_address() -> None:
    bench = Bench()
    assert gate.session_ids_by_address(bench.registry, bench.files) == {}


def test_must_answer_a_peer_with_whitespace_around_its_address() -> None:
    sender = address()
    assert gate.answers(generated.blank() + sender + generated.blank(), sender)


def test_control_another_address_answers_nothing() -> None:
    assert not gate.answers(address(), address())
