import functools
import json
import os
from typing import Any

from harness.hooks import peer_message_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import (
    claude_temp,
    env_names,
    messages,
    plain_words,
    session_home,
    stop_tokens,
    text_lines,
)
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import (
    NOTHING_COUNTED,
    FakeFiles,
    FakeStores,
    RefusingOpens,
    fake_adapters,
    generated_environ,
    narrowed,
)
from tests.transcripts import transcript_fixtures
from tests.transcripts.growth_traffic import last_sorting

type Record = dict[str, Any]


def address() -> str:
    return protocol.UDS_SCHEME + generated.lowercase_token()


def question() -> str:
    return generated.text() + stop_tokens.QUESTION_MARK


def any_tool() -> str:
    return generated.uppercase_token()


def tag(sender: str, body: str, name: str) -> str:
    return (
        f'<{protocol.PEER_MESSAGE_TAG} {protocol.PEER_FROM_ATTRIBUTE}="{sender}" '
        f'{protocol.PEER_NAME_ATTRIBUTE}="{name}">{body}</{protocol.PEER_MESSAGE_TAG}>'
    )


def unnamed_tag(sender: str, body: str) -> str:
    return (
        f'<{protocol.PEER_MESSAGE_TAG} {protocol.PEER_FROM_ATTRIBUTE}="{sender}">{body}</{protocol.PEER_MESSAGE_TAG}>'
    )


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


def absorbed(text: str, command: str) -> Record:
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: protocol.REMOVE,
        protocol.OPERATION_REASON: protocol.ABSORBED_MID_TURN,
        protocol.CONTENT: text,
        protocol.COMMAND_UUID: command,
    }


def echoed(text: str, source: str) -> Record:
    record = queued(text)
    record[protocol.ATTACHMENT][protocol.SOURCE_UUID] = source
    return record


def assistant(*blocks: object, kind: str = protocol.ASSISTANT) -> Record:
    return {protocol.TYPE: kind, protocol.MESSAGE: {protocol.CONTENT: list(blocks)}}


def sent(to: object) -> Record:
    return assistant(block(protocol.SEND_MESSAGE, {check.TO: to, protocol.MESSAGE: generated.text()}))


def replay(*records: Record) -> dict[str, session.PeerMessage]:
    bench = Bench()
    bench.write(*records)
    return bench.scan()


def compact(record: Record) -> str:
    return json.dumps(record, separators=protocol.RECORD_SEPARATORS)


def holder(owner: str | None = None) -> Record:
    return {
        claude_temp.GATE_SLOT_OWNER: owner or generated.text(),
        check.PID: generated.number(),
        claude_temp.GATE_SLOT_ACQUIRED_AT: generated.hex_token(),
    }


def announcement(text: str) -> Record:
    return {check.TO: address(), protocol.MESSAGE: text}


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = FakeFiles() if files is None else files
        self.transcript = transcript_fixtures.placed(self.files.temp)
        self.registry = os.path.join(self.files.temp, generated.lowercase_token())
        self.stores = FakeStores()
        self.adapters = fake_adapters(files=self.files, stores=self.stores)
        self.holder: Record | None = None

    def slot(self) -> Record | None:
        return self.holder

    def peers(self) -> check.Peers:
        return check.Peers(
            self.files, self.slot, self.registry, functools.partial(check.unanswered_messages, adapters=self.adapters)
        )

    def write(self, *records: Record) -> None:
        transcript_fixtures.write_text(
            self.files,
            self.transcript,
            text_lines.LINE_END.join(compact(record) for record in records) + text_lines.LINE_END,
        )

    def append(self, text: str) -> None:
        transcript_fixtures.append_text(self.files, self.transcript, text)

    def scan(self) -> dict[str, session.PeerMessage]:
        return self.peers().unanswered(self.transcript)

    def decide(
        self, tool: str, tool_input: object = None, session_id: str | None = None, agent_id: object = None
    ) -> tuple[str, messages.Text | None]:
        return check.decide(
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


def test_must_scan_every_peer_question_in_the_transcript() -> None:
    bench, first, second = Bench(), address(), address()
    bench.write(asked(first), asked(second))
    assert list(bench.scan()) == [first, second]


def test_must_owe_a_reply_to_a_peers_question() -> None:
    sender = address()
    assert sender in replay(asked(sender))


def test_must_keep_the_senders_name_and_the_question() -> None:
    sender, body, name = address(), question(), generated.lowercase_token()
    assert replay(said(sender, body, name)) == {sender: session.PeerMessage(sender, name, body)}


def test_must_owe_a_reply_to_a_question_mark_before_a_closing_quote() -> None:
    sender = address()
    body = question() + check.CLOSERS + generated.blank() + generated.text()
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
    body = check.CODE_SPAN_MARK + question() + check.CODE_SPAN_MARK + generated.blank() + generated.text()
    assert replay(said(sender, body)) == {}


def test_must_owe_a_reply_to_the_same_question_outside_a_code_span() -> None:
    sender = address()
    body = check.CODE_SPAN_MARK + generated.text() + check.CODE_SPAN_MARK + generated.blank() + question()
    assert sender in replay(said(sender, body))


def test_control_a_question_saying_no_reply_is_needed_asks_nothing() -> None:
    body = question() + generated.blank() + plain_words.SPACE.join(check.NO_REPLY_WORDS)
    assert replay(said(address(), body)) == {}


def test_control_no_reply_is_needed_with_its_verb_also_waives_it() -> None:
    waiver = plain_words.SPACE.join(
        (
            picks.first(check.NO_REPLY_WORDS),
            check.NO_REPLY_VERB,
            picks.second(check.NO_REPLY_WORDS),
        )
    )
    assert replay(said(address(), question() + generated.blank() + waiver)) == {}


def test_control_a_waiver_in_capitals_still_waives_it() -> None:
    waiver = plain_words.SPACE.join(check.NO_REPLY_WORDS).upper()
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
    assert replay(record) == {}


def test_control_an_origin_that_is_no_mapping_carries_no_peer_message() -> None:
    record = user(tag(address(), question(), generated.lowercase_token()))
    record[protocol.ORIGIN] = generated.text()
    assert replay(record) == {}


def test_must_read_every_message_one_record_carries() -> None:
    first, first_body, first_name = address(), question(), generated.lowercase_token()
    second, second_body, second_name = address(), question(), generated.lowercase_token()
    content = tag(first, first_body, first_name) + generated.blank() + tag(second, second_body, second_name)
    assert replay(user(content)) == {
        first: session.PeerMessage(first, first_name, first_body),
        second: session.PeerMessage(second, second_name, second_body),
    }


def test_must_strip_the_whitespace_around_a_body() -> None:
    sender, body, name = address(), question(), generated.lowercase_token()
    padded = generated.blank() + text_lines.LINE_END + body + text_lines.LINE_END + generated.blank()
    assert replay(user(tag(sender, padded, name))) == {sender: session.PeerMessage(sender, name, body)}


def test_must_read_a_message_that_names_no_sender_name() -> None:
    sender, body = address(), question()
    assert replay(user(unnamed_tag(sender, body))) == {sender: session.PeerMessage(sender, None, body)}


def test_control_a_content_that_is_no_text_carries_no_peer_message() -> None:
    assert replay(user([generated.text()])) == {}


def test_must_clear_a_question_on_a_reply_to_its_address() -> None:
    sender = address()
    assert replay(asked(sender), sent(sender)) == {}


ONE_EXCHANGE = 1


def answered_traffic(sender: str, times: int) -> list[Record]:
    return [record for _ in range(times) for record in (asked(sender), sent(sender))]


def steps_to_scan(*records: Record) -> int:
    bench = Bench()
    bench.write(*records)
    bench.scan()
    bench.stores.steps, bench.stores.counting = NOTHING_COUNTED, True
    bench.scan()
    return bench.stores.steps


def test_must_scan_grown_answered_peer_traffic_in_the_same_steps() -> None:
    sender, times = address(), generated.count()
    small = steps_to_scan(*answered_traffic(sender, times), asked(sender))
    assert steps_to_scan(*answered_traffic(sender, times * session.WALK_ROWS), asked(sender)) == small


def answered_peers(times: int) -> list[Record]:
    sorted_last = answered_traffic(protocol.UDS_SCHEME + last_sorting(), ONE_EXCHANGE)
    return [*sorted_last, *(record for _ in range(times) for record in answered_traffic(address(), ONE_EXCHANGE))]


def test_must_scan_grown_answered_peers_in_the_same_steps() -> None:
    sender, times = address(), generated.count()
    small = steps_to_scan(*answered_peers(times), asked(sender))
    assert steps_to_scan(*answered_peers(times * session.WALK_ROWS), asked(sender)) == small


def resent_traffic(sender: str, times: int) -> list[Record]:
    records: list[Record] = []
    for _ in range(times):
        send = sent(sender)
        records.extend((asked(sender), send, send))
    return records


def test_must_scan_grown_answered_traffic_with_resent_copies_in_the_same_steps() -> None:
    sender, times = address(), generated.count()
    small = steps_to_scan(*resent_traffic(sender, times), asked(sender))
    assert steps_to_scan(*resent_traffic(sender, times * session.WALK_ROWS), asked(sender)) == small


def test_control_grown_unanswered_peers_cost_more_steps() -> None:
    times = generated.count()
    small = steps_to_scan(*(asked(address()) for _ in range(times)))
    assert steps_to_scan(*(asked(address()) for _ in range(times * session.WALK_ROWS))) > small


def test_must_scan_grown_open_questions_of_one_peer_in_the_same_steps() -> None:
    sender, times = address(), generated.count()
    small = steps_to_scan(*(asked(sender) for _ in range(times)))
    assert steps_to_scan(*(asked(sender) for _ in range(times * session.WALK_ROWS))) == small


def test_must_clear_a_question_on_a_reply_whose_address_has_whitespace_around() -> None:
    sender = address()
    assert replay(asked(sender), sent(generated.blank() + sender + generated.blank())) == {}


def test_control_a_send_naming_no_text_address_answers_nothing() -> None:
    sender = address()
    assert sender in replay(asked(sender), sent([sender]))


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


def test_must_owe_a_reply_to_a_peer_question_absorbed_mid_turn() -> None:
    sender = address()
    assert sender in replay(absorbed(tag(sender, question(), generated.lowercase_token()), generated.hex_token()))


def test_control_the_attachment_echoing_an_answered_absorbed_question_owes_nothing() -> None:
    sender, command = address(), generated.hex_token()
    text = tag(sender, question(), generated.lowercase_token())
    assert replay(absorbed(text, command), sent(sender), echoed(text, command)) == {}


def test_must_owe_a_reply_to_a_second_echo_of_one_absorbed_question() -> None:
    sender, command = address(), generated.hex_token()
    text = tag(sender, question(), generated.lowercase_token())
    assert sender in replay(absorbed(text, command), sent(sender), echoed(text, command), echoed(text, command))


def test_control_an_absorbed_peer_record_with_no_block_still_skips_its_echo() -> None:
    sender, command = address(), generated.hex_token()
    unread = protocol.PEER_MESSAGE_OPEN + generated.text()
    assert (
        replay(absorbed(unread, command), echoed(tag(sender, question(), generated.lowercase_token()), command)) == {}
    )


def test_must_owe_a_reply_to_an_unrelated_attachment_after_an_absorbed_question() -> None:
    sender, command = address(), generated.hex_token()
    text = tag(sender, question(), generated.lowercase_token())
    assert sender in replay(absorbed(text, command), sent(sender), echoed(text, generated.hex_token()))


def test_control_a_copy_of_an_earlier_send_after_the_question_is_no_reply() -> None:
    sender = address()
    send = assistant(block(protocol.SEND_MESSAGE, {check.TO: sender}))
    assert sender in replay(send, asked(sender), send)


def test_must_list_owed_peers_in_the_order_of_their_first_unanswered_question() -> None:
    first, second = address(), address()
    assert list(replay(asked(first), asked(second), sent(first), asked(first))) == [second, first]


def test_must_clear_every_send_one_record_makes() -> None:
    first, second = address(), address()
    record = assistant(
        block(protocol.SEND_MESSAGE, {check.TO: first}), block(protocol.SEND_MESSAGE, {check.TO: second})
    )
    assert replay(asked(first), asked(second), record) == {}


def test_control_another_tool_naming_an_address_is_no_reply() -> None:
    sender = address()
    assert sender in replay(asked(sender), assistant(block(any_tool(), {check.TO: sender})))


def test_control_a_user_record_holding_a_send_is_no_reply() -> None:
    sender = address()
    record = assistant(block(protocol.SEND_MESSAGE, {check.TO: sender}), kind=protocol.USER)
    assert sender in replay(asked(sender), record)


def test_control_a_send_with_no_address_is_no_reply() -> None:
    sender = address()
    record = assistant(block(protocol.SEND_MESSAGE, {protocol.MESSAGE: generated.text()}))
    assert sender in replay(asked(sender), record)


def test_control_a_send_whose_address_is_no_text_is_no_reply() -> None:
    sender = address()
    assert sender in replay(asked(sender), assistant(block(protocol.SEND_MESSAGE, {check.TO: generated.number()})))


def test_control_a_send_whose_input_is_no_mapping_is_no_reply() -> None:
    sender = address()
    assert sender in replay(asked(sender), assistant(block(protocol.SEND_MESSAGE, generated.text())))


def test_control_a_block_that_is_no_mapping_is_no_reply() -> None:
    sender = address()
    assert sender in replay(asked(sender), assistant(generated.text()))


def test_control_a_content_that_is_no_list_is_no_reply() -> None:
    sender = address()
    record = {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: generated.text()}}
    assert sender in replay(asked(sender), record)


def test_must_owe_the_peer_a_reply_while_the_transcript_holds_its_question() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    assert list(bench.scan()) == [sender]


def test_must_step_only_over_the_rows_appended_since_its_last_call() -> None:
    bench, first, second = Bench(), address(), address()
    bench.write(asked(first))
    bench.scan()
    bench.append(compact(asked(second)) + text_lines.LINE_END)
    assert list(bench.scan()) == [first, second]


def test_must_never_see_a_half_written_line() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    bench.append(compact(sent(sender)))
    assert list(bench.scan()) == [sender]


def test_must_read_the_half_written_line_once_it_ends() -> None:
    bench = Bench()
    sender = address()
    bench.write(asked(sender))
    bench.append(compact(sent(sender)))
    bench.scan()
    bench.append(text_lines.LINE_END)
    assert bench.scan() == {}


def test_control_an_unparsable_line_naming_the_tag_is_skipped() -> None:
    bench = Bench()
    sender = address()
    unparsable = protocol.PEER_MESSAGE_TAG + generated.text() + text_lines.LINE_END
    lines = unparsable + compact(asked(sender)) + text_lines.LINE_END
    transcript_fixtures.write_text(bench.files, bench.transcript, lines)
    assert list(bench.scan()) == [sender]


def test_must_deny_a_tool_while_a_peers_question_has_no_reply() -> None:
    bench = Bench()
    sender, session = bench.registered()
    body = question()
    bench.write(said(sender, body))
    line = check.PENDING_LINE.format(session=session, address=sender, text=body)
    assert bench.decide(any_tool()) == (check.DENY, check.PENDING_REASON.format(pending=line))


def test_must_name_a_peer_the_registry_does_not_know() -> None:
    bench = Bench()
    sender, body = address(), question()
    bench.write(said(sender, body))
    line = check.PENDING_LINE.format(session=check.UNKNOWN_SESSION, address=sender, text=body)
    assert picks.second(bench.decide(any_tool())) == check.PENDING_REASON.format(pending=line)


def test_must_list_every_owed_peer_on_its_own_line() -> None:
    first, second = address(), address()
    pending = {
        first: session.PeerMessage(first, None, question()),
        second: session.PeerMessage(second, None, question()),
    }
    lines = check.pending_lines(pending, {}).split(text_lines.LINE_END)
    assert first in picks.first(lines)
    assert second in picks.last(lines)


def test_must_flatten_a_questions_whitespace_in_the_reason() -> None:
    words = [generated.lowercase_token(), generated.lowercase_token()]
    assert check.quote(
        picks.first(words) + text_lines.LINE_END + generated.blank() + picks.second(words)
    ) == plain_words.SPACE.join(words)


def test_must_cut_a_question_past_the_quote_limit() -> None:
    long = generated.lowercase_token(check.QUOTE_LIMIT + generated.count())
    assert check.quote(long) == long[: check.QUOTE_LIMIT] + check.ELLIPSIS


def test_control_a_question_at_the_quote_limit_is_quoted_whole() -> None:
    exact = generated.lowercase_token(check.QUOTE_LIMIT)
    assert check.quote(exact) == exact


def test_control_nothing_owed_lets_the_call_run() -> None:
    bench = Bench()
    bench.write(said(address(), generated.text()))
    decision, reason = bench.decide(any_tool())
    assert decision == check.DEFER
    assert not reason


def test_must_never_hold_a_sendmessage() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(generated.text()))) == check.DEFER


def test_must_never_hold_listagents() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(protocol.LIST_AGENTS)) == check.DEFER


def test_must_never_hold_toolsearch() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(protocol.TOOL_SEARCH)) == check.DEFER


def test_must_never_hold_a_call_inside_a_subagent_for_its_parents_peers() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool(), agent_id=generated.hex_token())) == check.DEFER


def test_control_a_blank_agent_id_is_still_a_main_session_call() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool(), agent_id=generated.blank())) == check.DENY


def test_control_an_agent_id_that_is_no_text_is_still_a_main_session_call() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool(), agent_id=generated.number())) == check.DENY


def test_control_a_missing_transcript_defers() -> None:
    assert picks.first(Bench().decide(any_tool())) == check.DEFER


def test_control_no_transcript_defers() -> None:
    assert picks.first(check.decide(handle.EMPTY, any_tool(), peers=Bench().peers())) == check.DEFER


def test_must_build_the_live_peers_over_the_handed_adapters() -> None:
    profile = os.path.join(FakeFiles().temp, generated.lowercase_token())
    adapters = fake_adapters(environ={**generated_environ(FakeFiles()), env_names.USERPROFILE: profile})
    peers = check.process_peers(adapters)
    registry = os.path.join(profile, claude_temp.CLAUDE_FOLDER, protocol.SESSIONS_FOLDER)
    unanswered = narrowed(peers.unanswered, functools.partial)
    assert (peers.files, peers.registry, unanswered.func, tuple(unanswered.keywords.values())) == (
        adapters.files,
        registry,
        check.unanswered_messages,
        (adapters,),
    )


def test_must_scan_through_live_peers_built_from_handed_adapters() -> None:
    bench = Bench()
    bench.write(asked(address()))
    assert picks.first(check.decide(bench.transcript, any_tool(), peers=fake_adapters(bench.files))) == check.DENY


def test_control_an_unreadable_transcript_defers() -> None:
    bench = Bench(RefusingOpens())
    bench.write(asked(address()))
    assert picks.first(bench.decide(any_tool())) == check.DEFER


def test_must_deny_gate_starting_while_another_session_holds_the_slot() -> None:
    bench = Bench()
    bench.holder = holder()
    text = check.GATE_STARTING + generated.blank() + generated.text()
    expected = check.SLOT_HELD_REASON.format(
        owner=bench.holder[claude_temp.GATE_SLOT_OWNER],
        pid=bench.holder[check.PID],
        since=bench.holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )
    assert bench.decide(protocol.SEND_MESSAGE, announcement(text)) == (check.DENY, expected)


def test_control_gate_starting_with_the_slot_free_is_sent() -> None:
    bench = Bench()
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(check.GATE_STARTING))) == check.DEFER


def test_control_gate_starting_while_this_session_holds_the_slot_is_sent() -> None:
    bench = Bench()
    session = generated.session_id()
    bench.holder = holder(generated.text() + generated.blank() + check.SESSION + session)
    decision = picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(check.GATE_STARTING), session_id=session))
    assert decision == check.DEFER


def test_must_deny_gate_starting_when_the_sender_names_no_session() -> None:
    bench = Bench()
    bench.holder = holder(check.SESSION + generated.session_id())
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(check.GATE_STARTING))) == check.DENY


def test_must_deny_gate_starting_while_a_holder_that_names_no_owner_holds_the_slot() -> None:
    bench = Bench()
    bench.holder = {check.PID: generated.number()}
    decision = bench.decide(protocol.SEND_MESSAGE, announcement(check.GATE_STARTING), session_id=generated.session_id())
    assert picks.first(decision) == check.DENY


def test_control_gate_starting_mid_line_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    text = generated.text() + generated.blank() + check.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == check.DEFER


def test_must_deny_gate_starting_opening_a_later_line() -> None:
    bench = Bench()
    bench.holder = holder()
    text = generated.text() + text_lines.LINE_END + generated.blank() + check.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == check.DENY


def test_must_deny_a_signed_gate_starting() -> None:
    bench = Bench()
    bench.holder = holder()
    text = generated.hex_token() + check.SIGN_OFF_END + generated.blank() + check.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == check.DENY


def test_must_deny_an_addressed_gate_starting() -> None:
    bench = Bench()
    bench.holder = holder()
    to = generated.blank() + check.ADDRESSED_TO + generated.blank()
    text = generated.hex_token() + to + generated.hex_token() + check.SIGN_OFF_END + check.GATE_STARTING
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, announcement(text))) == check.DENY


def test_control_a_send_whose_message_is_no_text_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    tool_input = {check.TO: address(), protocol.MESSAGE: generated.number()}
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, tool_input)) == check.DEFER


def test_control_a_send_whose_input_is_no_mapping_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    assert picks.first(bench.decide(protocol.SEND_MESSAGE, check.GATE_STARTING)) == check.DEFER


def test_control_another_tool_carrying_gate_starting_announces_nothing() -> None:
    bench = Bench()
    bench.holder = holder()
    assert picks.first(bench.decide(any_tool(), announcement(check.GATE_STARTING))) == check.DEFER


def test_must_judge_a_subagents_send_as_an_announcement() -> None:
    bench = Bench()
    bench.holder = holder()
    decision = bench.decide(protocol.SEND_MESSAGE, announcement(check.GATE_STARTING), agent_id=generated.hex_token())
    assert picks.first(decision) == check.DENY


def test_must_read_each_registered_session_by_its_address() -> None:
    bench = Bench()
    first, second = bench.registered(), bench.registered()
    assert check.session_ids_by_address(bench.registry, bench.files) == dict([first, second])


def test_control_an_entry_with_no_socket_names_no_address() -> None:
    bench = Bench()
    bench.register({protocol.REGISTRY_SESSION_ID: generated.session_id()})
    assert check.session_ids_by_address(bench.registry, bench.files) == {}


def test_control_an_entry_with_no_session_id_names_no_address() -> None:
    bench = Bench()
    bench.register({protocol.REGISTRY_SOCKET: generated.lowercase_token()})
    assert check.session_ids_by_address(bench.registry, bench.files) == {}


def test_control_a_missing_registry_names_no_address() -> None:
    bench = Bench()
    assert check.session_ids_by_address(bench.registry, bench.files) == {}
