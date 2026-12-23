import json
from typing import Any

from harness.shared import audit_catalog, claude_code_protocol, exit_codes, plain_words, safe_names, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests import picks
from tests.fakes import narrowed
from tests.skills.session_audit.bench import (
    HUMAN,
    PEER,
    Bench,
    answer,
    assistant,
    blob,
    last_prompt,
    line,
    queued,
    rejection,
    said,
    slash,
    stamp,
    text_block,
    tool_result,
    tool_use,
    typed,
    uid,
    user,
    words,
)
from tests.transcripts import transcript_fixtures


def markup() -> str:
    tag = generated.lowercase_token()
    return f"<{tag}>{words()}</{tag}>"


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row[claude_code_protocol.BLOCK_ID] for row in rows]


def texts(rows: list[dict[str, Any]]) -> list[str]:
    return [row[claude_code_protocol.TEXT] for row in rows]


def counted(lines: list[str], channel: str, count: int) -> bool:
    entry = repr({channel: count}).strip("{}")
    return any(entry in text for text in lines)


def once(found: list[str], text: str) -> bool:
    return [each for each in found if each == text] == [text]


def appended(cache: audit.Cache, message: dict[str, Any]) -> None:
    cache.files.append_text(cache.messages_path, json.dumps(message) + text_lines.LINE_END)


class Channels:
    def __init__(self) -> None:
        self.bench = Bench()
        self.ask_tool, self.shell_tool, self.rejected_tool = uid(), uid(), uid()
        self.feedback = words()
        self.typed, self.mid, self.slash = uid(), uid(), uid()
        self.queued, self.skill, self.rider = uid(), uid(), uid()
        self.rejected, self.answered = uid(), uid()
        self.marker, self.markup_rider = uid(), uid()
        local = picks.first(sorted(claude_code_protocol.LOCAL_COMMANDS))
        early = [
            typed(self.typed, words()),
            queued(self.mid, words(), HUMAN),
        ]
        late = [
            user(self.slash, slash(generated.lowercase_token(), words())),
            user(self.queued, [text_block(words())], HUMAN, claude_code_protocol.QUEUED_SOURCE),
            user(self.skill, slash(generated.lowercase_token(), generated.blank())),
            user(self.rider, [tool_result(uid(), words()), text_block(words())]),
            rejection(self.rejected, self.rejected_tool, self.feedback),
            assistant(uid(), tool_use(self.ask_tool, claude_code_protocol.ASK_USER_QUESTION, {})),
            answer(self.answered, self.ask_tool, f"{picks.first(claude_code_protocol.ANSWER_PREFIXES)}: {words()}"),
        ]
        quoted = plain_words.SPACE.join(
            [
                words(),
                claude_code_protocol.REJECTION_SENTENCE,
                claude_code_protocol.REJECTION_SAID,
                picks.first(claude_code_protocol.ANSWER_PREFIXES),
            ]
        )
        skip = [
            user(uid(), markup(), PEER),
            user(
                uid(),
                markup(),
                {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.TASK_NOTIFICATION},
                claude_code_protocol.SYSTEM,
            ),
            user(uid(), words(), isMeta=True),
            user(uid(), words(), HUMAN, isCompactSummary=True),
            user(uid(), [tool_result(uid(), words())]),
            queued(uid(), markup(), PEER),
            queued(uid(), markup(), None),
            user(uid(), slash(local, generated.blank())),
            said(uid(), words()),
            assistant(uid(), tool_use(self.shell_tool, claude_code_protocol.POWERSHELL, {})),
            user(uid(), [tool_result(self.shell_tool, quoted, error=True)]),
            user(uid(), [tool_result(uid(), f"{claude_code_protocol.REJECTION_SENTENCE} {words()}", error=True)]),
            user(uid(), [tool_result(uid(), words()), text_block(words())], PEER),
        ]
        residue = [
            user(self.marker, [text_block(picks.first(claude_code_protocol.INTERRUPT_MARKERS))]),
            user(self.markup_rider, [tool_result(uid(), words()), text_block(markup())]),
        ]
        self.cache, self.result = self.bench.synced(*early, *skip, *late, *residue)
        self.rejected_key = self.rejected + audit_catalog.ID_SUFFIX_MARK + self.rejected_tool
        self.order = [
            self.typed,
            self.mid,
            self.slash,
            self.queued,
            self.skill,
            self.rider,
            self.rejected_key,
            self.answered + audit_catalog.ID_SUFFIX_MARK + self.ask_tool,
        ]
        self.counted = {
            claude_code_protocol.TYPED_SOURCE: [self.typed],
            audit_catalog.MID_TURN_CHANNEL: [self.mid],
            claude_code_protocol.QUEUED_SOURCE: [self.queued],
            audit_catalog.RIDER_CHANNEL: [self.rider],
            audit_catalog.REJECTION_CHANNEL: [self.rejected_key],
            audit_catalog.ANSWER_CHANNEL: [self.answered + audit_catalog.ID_SUFFIX_MARK + self.ask_tool],
        }

    def channel_of(self) -> dict[str, str]:
        return {m[claude_code_protocol.BLOCK_ID]: m[audit.CHANNEL_FIELD] for m in self.result[audit.NEW_FIELD]}

    def text_of(self, key: str) -> str:
        return narrowed(
            {m[claude_code_protocol.BLOCK_ID]: m[claude_code_protocol.TEXT] for m in self.result[audit.NEW_FIELD]}[key],
            str,
        )


def test_must_catalog_every_operator_channel_and_nothing_else() -> None:
    seen = Channels()
    assert sorted(ids(seen.result[audit.NEW_FIELD])) == sorted(seen.order)


def test_must_give_each_message_its_channel() -> None:
    seen = Channels()
    assert seen.channel_of() == dict(
        zip(
            seen.order,
            [
                claude_code_protocol.TYPED_SOURCE,
                audit_catalog.MID_TURN_CHANNEL,
                audit_catalog.SLASH_CHANNEL,
                claude_code_protocol.QUEUED_SOURCE,
                audit_catalog.SLASH_CHANNEL,
                audit_catalog.RIDER_CHANNEL,
                audit_catalog.REJECTION_CHANNEL,
                audit_catalog.ANSWER_CHANNEL,
            ],
            strict=True,
        )
    )


def test_must_keep_only_the_operators_words_of_rejection_feedback() -> None:
    seen = Channels()
    assert seen.text_of(seen.rejected_key) == seen.feedback


def test_must_catch_an_interrupt_marker_and_a_markup_rider_as_residue() -> None:
    seen = Channels()
    assert ids(seen.result[audit_catalog.RESIDUE_FIELD]) == [seen.marker, seen.markup_rider]


def test_must_number_each_message_by_its_transcript_position() -> None:
    seen = Channels()
    assert ids(sorted(seen.result[audit.NEW_FIELD], key=lambda m: m[audit.SEQ_FIELD])) == seen.order


def test_must_recount_every_channel_by_a_second_route_and_match() -> None:
    seen = Channels()
    code, lines = audit.reconcile(seen.cache)
    counts = {channel: len(keys) for channel, keys in seen.counted.items()}
    expected = audit.SECOND_COUNT.format(counts=dict(sorted(counts.items())))
    assert (code, expected in lines, picks.last(lines)) == (exit_codes.SUCCEEDED, True, audit.RECONCILE_MATCH)


def test_must_print_a_typed_records_shape_in_the_shape_table() -> None:
    seen = Channels()
    _, lines = audit.reconcile(seen.cache)
    shape = (
        claude_code_protocol.USER,
        claude_code_protocol.HUMAN,
        claude_code_protocol.TYPED_SOURCE,
        audit_catalog.NO_FIELD,
        audit_catalog.TEXT_SHAPE,
        audit_catalog.NO_FIELD,
        audit_catalog.NO_FIELD,
    )
    assert (
        audit.SHAPES_HEAD in lines,
        audit.SHAPE_ROW.format(count=len(seen.counted[claude_code_protocol.TYPED_SOURCE]), shape=shape) in lines,
    ) == (True, True)


def enqueued(content: str) -> bytes:
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.QUEUE_OPERATION,
            claude_code_protocol.OPERATION: claude_code_protocol.ENQUEUE,
            claude_code_protocol.TIMESTAMP: stamp(),
            claude_code_protocol.CONTENT: content,
        }
    )


def absorbed(content: str, command: str) -> bytes:
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.QUEUE_OPERATION,
            claude_code_protocol.OPERATION: claude_code_protocol.REMOVE,
            claude_code_protocol.TIMESTAMP: stamp(),
            claude_code_protocol.CONTENT: content,
            claude_code_protocol.OPERATION_REASON: claude_code_protocol.ABSORBED_MID_TURN,
            claude_code_protocol.COMMAND_UUID: command,
        }
    )


def surfaced(*shown: str) -> bytes:
    return blob(
        *(
            claude_code_protocol.MID_TURN_PREFIX + text + claude_code_protocol.MID_TURN_SUFFIX + " " + words()
            for text in shown
        )
    )


class MidTurn:
    def __init__(self) -> None:
        self.bench = Bench()
        self.absorbed, self.peer, self.unqueued, self.second, self.typed_text, self.after = (
            words(),
            markup(),
            words(),
            words(),
            words(),
            words(),
        )
        self.mid_turn = (self.absorbed, self.second, self.after)
        self.command = uid()
        self.transcript = self.bench.write(
            self.bench.transcript(),
            typed(uid(), self.typed_text),
            enqueued(self.absorbed),
            absorbed(self.absorbed, self.command),
            surfaced(self.absorbed),
            absorbed(self.peer, uid()),
            absorbed(self.second, uid()),
            surfaced(self.unqueued, self.second),
            enqueued(self.typed_text),
            absorbed(self.typed_text, uid()),
            absorbed(self.after, uid()),
            surfaced(self.typed_text, self.after),
            said(uid(), words()),
        )
        self.cache = self.bench.cache()
        self.first = audit.sync(self.cache)

    def land(self) -> dict[str, Any]:
        attachment = {
            claude_code_protocol.TYPE: claude_code_protocol.QUEUED_COMMAND,
            claude_code_protocol.PROMPT: self.absorbed,
            claude_code_protocol.ORIGIN: HUMAN,
            claude_code_protocol.SOURCE_UUID: self.command,
        }
        self.bench.append(
            self.transcript,
            line(
                {
                    claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT,
                    claude_code_protocol.UUID: uid(),
                    claude_code_protocol.ATTACHMENT: attachment,
                }
            ),
        )
        return audit.sync(self.cache)


def test_must_catalog_a_mid_turn_message_before_its_attachment_lands() -> None:
    seen = MidTurn()
    found = [
        (m[claude_code_protocol.TEXT], m[audit.HAS_IMAGE_FIELD])
        for m in seen.first[audit.NEW_FIELD]
        if m[audit.CHANNEL_FIELD] == audit_catalog.MID_TURN_CHANNEL
    ]
    assert found == [(seen.absorbed, False), (seen.second, False), (seen.after, False)]


def test_must_catalog_a_mid_turn_message_once_though_the_queue_also_recorded_its_enqueue() -> None:
    seen = MidTurn()
    assert once(texts(seen.first[audit.NEW_FIELD]), seen.absorbed)


def test_control_a_queued_peer_message_is_never_cataloged() -> None:
    seen = MidTurn()
    assert seen.peer not in texts(seen.first[audit.NEW_FIELD])


def test_control_a_surfaced_text_no_queue_operation_handed_over_is_never_cataloged() -> None:
    seen = MidTurn()
    assert seen.unqueued not in texts(seen.first[audit.NEW_FIELD])


def test_control_a_mid_turn_text_the_catalog_already_holds_adds_no_second_row() -> None:
    seen = MidTurn()
    assert once(texts(seen.first[audit.NEW_FIELD]), seen.typed_text)


def test_control_the_attachment_that_lands_later_adds_no_second_row() -> None:
    assert MidTurn().land()[audit.NEW_FIELD] == []


def mid_turn_count(seen: MidTurn) -> str:
    return f"{audit_catalog.MID_TURN_CHANNEL!r}: {len(seen.mid_turn)}"


def test_must_recount_each_mid_turn_message_once_before_it_lands() -> None:
    seen = MidTurn()
    code, lines = audit.reconcile(seen.cache)
    assert (code, any(mid_turn_count(seen) in text for text in lines)) == (exit_codes.SUCCEEDED, True)


def test_must_recount_each_mid_turn_message_once_after_it_lands() -> None:
    seen = MidTurn()
    seen.land()
    code, lines = audit.reconcile(seen.cache)
    assert (code, any(mid_turn_count(seen) in text for text in lines)) == (exit_codes.SUCCEEDED, True)


class Interrupted:
    def __init__(self) -> None:
        self.bench = Bench()
        self.marker_record, self.carried = uid(), uid()
        self.marker = picks.first(claude_code_protocol.INTERRUPT_MARKERS) + text_lines.LINE_END
        self.carried_text, self.after = words(), words() + ">"
        self.after_interrupt = [self.after]
        self.transcript = self.bench.write(
            self.bench.transcript(),
            typed(uid(), words()),
            user(self.marker_record, [text_block(self.marker)]),
            blob(self.marker, self.carried_text),
            typed(self.carried, self.carried_text),
            blob(self.marker, markup()),
            blob(self.marker, self.after),
            last_prompt(self.after),
        )
        self.cache = self.bench.cache()
        self.first = audit.sync(self.cache)
        self.size_before_reply = transcript_fixtures.size(self.bench.files, self.transcript)
        self.bench.append(self.transcript, said(uid(), words()))
        self.next = audit.sync(self.cache)

    def every(self) -> list[dict[str, Any]]:
        return narrowed(self.first[audit.NEW_FIELD] + self.next[audit.NEW_FIELD], list)

    def other(self, **fields: str) -> dict[str, Any]:
        return dict(picks.first(self.cache.messages()), **fields)


def test_must_resume_the_next_sync_at_the_line_of_an_unsettled_blob() -> None:
    before = (typed(uid(), words()), said(uid(), words()), typed(uid(), words()))
    marker = picks.first(claude_code_protocol.INTERRUPT_MARKERS) + text_lines.LINE_END
    cache, _ = Bench().synced(*before, blob(marker, words()))
    [held] = cache.state()[audit.FILES_FIELD].values()
    assert (held[audit.OFFSET_FIELD], held[audit.LINE_FIELD]) == (len(b"".join(before)), len(before))


def test_must_wait_for_the_reply_that_settles_a_blob_only_message() -> None:
    seen = Interrupted()
    assert (
        seen.after in texts(seen.first[audit.NEW_FIELD]),
        picks.first(seen.first[audit.SCANNED_FIELD])[audit.TO_FIELD] < seen.size_before_reply,
    ) == (
        False,
        True,
    )


def test_must_catalog_once_text_typed_after_an_interrupt_that_only_a_blob_carries() -> None:
    seen = Interrupted()
    assert [
        m[claude_code_protocol.TEXT]
        for m in seen.every()
        if m[audit.CHANNEL_FIELD] == audit_catalog.AFTER_INTERRUPT_CHANNEL
    ] == [seen.after]


def test_control_blob_text_a_user_record_carries_is_not_cataloged_again() -> None:
    seen = Interrupted()
    assert once(texts(seen.every()), seen.carried_text)


def test_control_harness_markup_after_an_interrupt_is_not_cataloged() -> None:
    seen = Interrupted()
    assert [m for m in seen.every() if m[claude_code_protocol.TEXT].startswith(claude_code_protocol.TAG_OPEN)] == []


def test_must_keep_an_interrupt_marker_alone_as_residue() -> None:
    seen = Interrupted()
    assert seen.marker_record in ids(seen.first[audit_catalog.RESIDUE_FIELD])


def test_control_a_resync_after_settling_adds_nothing() -> None:
    seen = Interrupted()
    assert audit.sync(seen.cache)[audit.NEW_FIELD] == []


def test_must_recount_the_after_interrupt_message_by_its_second_route() -> None:
    seen = Interrupted()
    code, lines = audit.reconcile(seen.cache)
    found = counted(lines, audit_catalog.AFTER_INTERRUPT_CHANNEL, len(seen.after_interrupt))
    assert (code, found) == (exit_codes.SUCCEEDED, True)


def test_must_list_a_message_from_a_transcript_outside_the_chain_and_not_recount_it() -> None:
    seen = Interrupted()
    elsewhere = generated.session_id()
    message = seen.other(id=uid(), session=elsewhere)
    added = [message]
    appended(seen.cache, message)
    code, lines = audit.reconcile(seen.cache)
    row = audit.ELSEWHERE_ROW.format(
        id=message[claude_code_protocol.BLOCK_ID][: safe_names.SHORT_ID_LENGTH],
        channel=message[audit.CHANNEL_FIELD],
        session=elsewhere,
    )
    head, first_row, *_ = lines
    assert (code, head, first_row) == (exit_codes.SUCCEEDED, audit.ELSEWHERE_HEAD.format(count=len(added)), row)


def test_must_list_a_message_whose_record_the_transcript_no_longer_holds_and_not_recount_it() -> None:
    seen = Interrupted()
    message = seen.other(id=uid(), session=seen.bench.session)
    added = [message]
    appended(seen.cache, message)
    code, lines = audit.reconcile(seen.cache)
    row = audit.LOST_ROW.format(
        id=message[claude_code_protocol.BLOCK_ID][: safe_names.SHORT_ID_LENGTH],
        channel=message[audit.CHANNEL_FIELD],
        text=audit.excerpt(message[claude_code_protocol.TEXT], audit.LOST_TEXT),
    )
    head, first_row, *_ = lines
    assert (code, head, first_row) == (exit_codes.SUCCEEDED, audit.LOST_HEAD.format(count=len(added)), row)


def test_control_an_extra_message_whose_record_the_transcript_holds_is_recounted_and_mismatches() -> None:
    seen = Interrupted()
    appended(
        seen.cache,
        seen.other(id=seen.carried + audit_catalog.ID_SUFFIX_MARK + uid(), session=seen.bench.session),
    )
    code, lines = audit.reconcile(seen.cache)
    assert (code, picks.last(lines)) == (exit_codes.FAILED, audit.RECONCILE_MISMATCH)


def test_control_an_invented_message_in_the_chains_transcript_mismatches() -> None:
    seen = Interrupted()
    appended(seen.cache, seen.other(id=generated.lowercase_token(), session=seen.bench.session))
    code, lines = audit.reconcile(seen.cache)
    assert (code, picks.last(lines)) == (exit_codes.FAILED, audit.RECONCILE_MISMATCH)


def cut_prompt(text: str) -> bytes:
    return last_prompt(text.removesuffix(picks.last(text)) + claude_code_protocol.LAST_PROMPT_ELLIPSIS)


class PromptOnly:
    def __init__(self) -> None:
        self.bench = Bench()
        self.typed_text = words()
        self.prompt = words()
        reminder = markup()
        self.cache, self.first = self.bench.synced(
            typed(uid(), self.typed_text),
            cut_prompt(self.typed_text),
            blob(reminder, reminder, self.prompt),
            cut_prompt(self.prompt),
            said(uid(), words()),
        )


def test_must_catalog_a_prompt_only_a_last_prompt_records_with_its_full_blob_text() -> None:
    seen = PromptOnly()
    assert [
        m[claude_code_protocol.TEXT]
        for m in seen.first[audit.NEW_FIELD]
        if m[audit.CHANNEL_FIELD] == audit.LAST_PROMPT_CHANNEL
    ] == [seen.prompt]


def test_control_a_last_prompt_naming_a_cataloged_message_adds_nothing() -> None:
    seen = PromptOnly()
    assert once(texts(seen.first[audit.NEW_FIELD]), seen.typed_text)


def test_control_a_resync_after_cataloging_a_prompt_only_message_adds_nothing() -> None:
    seen = PromptOnly()
    assert audit.sync(seen.cache)[audit.NEW_FIELD] == []


def test_must_match_once_the_prompt_only_message_is_cataloged() -> None:
    code, lines = audit.reconcile(PromptOnly().cache)
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, audit.RECONCILE_MATCH)


class Incremental:
    def __init__(self) -> None:
        self.bench = Bench()
        self.cache, _ = self.bench.synced(typed(uid(), words()))
        self.transcript = self.bench.transcript()
        self.again = audit.sync(self.cache)
        self.next, self.late = uid(), uid()
        partial = typed(self.late, words())
        cut = generated.positive_below(len(partial))
        head, self.rest = partial[:cut], partial[cut:]
        self.bench.append(self.transcript, typed(self.next, words()), head)
        self.grown = audit.sync(self.cache)
        self.complete_end = transcript_fixtures.size(self.bench.files, self.transcript) - len(head)

    def offset(self) -> int:
        held = self.cache.state()[audit.FILES_FIELD][self.bench.session]
        return int(held[audit.OFFSET_FIELD])

    def finish(self) -> dict[str, Any]:
        self.bench.append(self.transcript, self.rest)
        return audit.sync(self.cache)


def test_control_an_idempotent_resync_reads_nothing_and_adds_nothing() -> None:
    again = Incremental().again
    assert (again[audit.NEW_FIELD], [s[audit.FROM_FIELD] == s[audit.TO_FIELD] for s in again[audit.SCANNED_FIELD]]) == (
        [],
        [True],
    )


def test_must_find_only_the_new_complete_line() -> None:
    seen = Incremental()
    assert ids(seen.grown[audit.NEW_FIELD]) == [seen.next]


def test_must_leave_a_partial_trailing_line_unread() -> None:
    seen = Incremental()
    assert seen.offset() == seen.complete_end


def test_must_find_a_completed_partial_line_once() -> None:
    seen = Incremental()
    assert ids(seen.finish()[audit.NEW_FIELD]) == [seen.late]
