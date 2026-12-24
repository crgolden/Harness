import json
import os
import re
import string
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import pytest

from harness.ports import StoreError
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, hook_marks, plain_words, safe_names, session_home, text_lines
from harness.shared import recover_claude_files as recovery
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import columns, handle, session, store, transcript_file
from tests import picks
from tests.fakes import FakeFiles, FakeStores, RecordedFiles, RefusingLines, fake_adapters, generated_environ
from tests.transcript_records import (
    TOOL_ID,
    Record,
    assistant,
    background_launch,
    compact_line,
    compact_lines,
    task_notification,
    tool_result,
    tool_use,
    user,
)
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


def held(*records: Record) -> tuple[str, Adapters, FakeStores]:
    files, stores, path = RecordedFiles(transcript_file.CHUNK_BYTES), FakeStores(), folder(word())
    files.write_bytes(path, compact_lines(*records))
    return path, fake_adapters(files, stores=stores), stores


def refused(path: str, transcripts: Adapters, stores: FakeStores) -> None:
    held_store = store.store_file(store.process_transcripts(transcripts).root, path, transcripts.files)
    stores.fail(held_store, store.SELECT_CANDIDATES, StoreError(word(), corrupt=False))


EVERY_CALL = session.CallsAfter(session.TranscriptOrder(store.NO_ROW))


def calls(path: str, transcripts: Adapters, *names: str) -> list[session.ToolCall]:
    found = session.tool_calls(handle.named(path), frozenset(names), EVERY_CALL, transcripts=transcripts)
    assert not isinstance(found, session.Unavailable)
    return found


def work(path: str, transcripts: Adapters, *others: str) -> dict[str, str | None]:
    held_files = [handle.named(found) for found in (path, *others)]
    return session.known(session.running_tasks(held_files, transcripts=transcripts))


def test_control_a_tool_use_quoted_inside_a_user_record_is_no_call() -> None:
    name = word()
    path, transcripts, _ = held({**tool_use(name), protocol.TYPE: protocol.USER})
    assert calls(path, transcripts, name) == []


def test_must_answer_a_named_call_with_its_kept_input_and_landed_result() -> None:
    name, tool_id, command = word(), generated.lowercase_token(), word()
    path, transcripts, _ = held(tool_use(name, {protocol.COMMAND: command}, tool_id), tool_result(tool_id=tool_id))
    [call] = calls(path, transcripts, name)
    assert (call.id, call.name, call.input, call.result is not None and call.result.landed) == (
        tool_id,
        name,
        {protocol.COMMAND: command},
        True,
    )


def test_must_list_calls_in_the_order_the_transcript_holds_them() -> None:
    name, first, second, third = word(), generated.lowercase_token(), generated.lowercase_token(), word()
    path, transcripts, _ = held(
        tool_use(name, None, third),
        tool_result(tool_id=first),
        tool_use(name, None, first),
        tool_use(name, None, second),
    )
    assert [call.id for call in calls(path, transcripts, name)] == [third, first, second]


def test_control_a_call_of_another_name_is_not_answered() -> None:
    tool_id = generated.lowercase_token()
    path, transcripts, _ = held(tool_use(word(), tool_id=tool_id), tool_result(tool_id=tool_id))
    assert calls(path, transcripts, word()) == []


def test_must_keep_no_bulk_input_field() -> None:
    name, tool_id = word(), generated.lowercase_token()
    path, transcripts, _ = held(tool_use(name, {protocol.CONTENT: word()}, tool_id))
    [call] = calls(path, transcripts, name)
    assert call.input == {}


def test_must_answer_a_call_with_no_result_yet_as_unresolved() -> None:
    name = word()
    path, transcripts, _ = held(tool_use(name, tool_id=generated.lowercase_token()))
    [call] = calls(path, transcripts, name)
    assert call.result is None


def test_must_answer_a_failed_result_as_not_landed() -> None:
    name, tool_id = word(), generated.lowercase_token()
    failed = tool_result(tool_id=tool_id)
    failed[protocol.MESSAGE][protocol.CONTENT][0][protocol.IS_ERROR] = True
    path, transcripts, _ = held(tool_use(name, tool_id=tool_id), failed)
    [call] = calls(path, transcripts, name)
    assert call.result is not None
    assert not call.result.landed


def test_must_answer_unavailable_when_the_store_cannot_be_read() -> None:
    name = word()
    path, transcripts, stores = held(tool_use(name, tool_id=generated.lowercase_token()))
    calls(path, transcripts, name)
    refused(path, transcripts, stores)
    found = session.tool_calls(handle.named(path), frozenset({name}), EVERY_CALL, transcripts=transcripts)
    assert found is session.Unavailable.STORE


def accept(command: str) -> bool:
    return True


def decline(command: str) -> bool:
    return False


def judged(
    path: str, transcripts: Adapters, judge: str, ids: list[str], verdict_of: Callable[[str], object]
) -> dict[str, bool]:
    asked = {call_id: word() for call_id in ids}
    found = session.judged_calls(handle.named(path), judge, asked, verdict_of, transcripts=transcripts)
    assert not isinstance(found, session.Unavailable)
    return found


def test_must_keep_the_verdict_a_judge_first_gave_a_call() -> None:
    path, transcripts, _ = held(tool_use(word(), tool_id=generated.lowercase_token()))
    judge, call_id = word(), generated.lowercase_token()
    judged(path, transcripts, judge, [call_id], accept)
    assert judged(path, transcripts, judge, [call_id], decline) == {call_id: True}


def test_control_a_call_first_asked_about_later_is_judged_by_the_judge_now() -> None:
    path, transcripts, _ = held(tool_use(word(), tool_id=generated.lowercase_token()))
    judge, first, later = word(), generated.lowercase_token(), generated.lowercase_token()
    judged(path, transcripts, judge, [first], accept)
    assert judged(path, transcripts, judge, [first, later], decline) == {first: True, later: False}


def test_control_another_judge_judges_a_call_afresh() -> None:
    path, transcripts, _ = held(tool_use(word(), tool_id=generated.lowercase_token()))
    call_id = generated.lowercase_token()
    judged(path, transcripts, word(), [call_id], accept)
    assert judged(path, transcripts, word(), [call_id], decline) == {call_id: False}


def shell_judging(target: str) -> session.EditJudging:
    return session.EditJudging((), (protocol.POWERSHELL,), lambda _call: (target,), word())


def test_must_answer_a_judged_target_twice_inside_one_read() -> None:
    target = folder(word())
    path, transcripts, _ = held(tool_use(), tool_result())
    judging = shell_judging(target)
    with session.one_read():
        session.judged_targets(handle.named(path), judging, transcripts=transcripts)
        found = session.known(session.judged_targets(handle.named(path), judging, transcripts=transcripts))
    assert list(found) == [target]


def test_must_find_an_earlier_judged_call_twice_inside_one_read() -> None:
    target = folder(word())
    path, transcripts, _ = held(tool_use(), tool_result())
    judging = shell_judging(target)
    with session.one_read():
        session.judged_before(handle.named(path), judging, target, None, transcripts=transcripts)
        assert session.judged_before(handle.named(path), judging, target, None, transcripts=transcripts) is True


def test_control_the_current_call_is_no_earlier_judged_call_inside_one_read() -> None:
    target = folder(word())
    path, transcripts, _ = held(tool_use(), tool_result())
    judging = shell_judging(target)
    with session.one_read():
        assert session.judged_before(handle.named(path), judging, target, TOOL_ID, transcripts=transcripts) is False


def test_must_judge_a_call_again_once_its_transcript_was_rewritten() -> None:
    path, transcripts, _ = held(tool_use(word(), tool_id=generated.lowercase_token()))
    judge, call_id = word(), generated.lowercase_token()
    judged(path, transcripts, judge, [call_id], accept)
    transcripts.files.write_bytes(path, compact_line(tool_use(word(), tool_id=generated.lowercase_token())))
    assert judged(path, transcripts, judge, [call_id], decline) == {call_id: False}


def test_must_answer_a_launched_task_with_no_notice_as_running() -> None:
    records, task_id, output_file = background_launch(folder(word()), word())
    path, transcripts, _ = held(*records)
    assert work(path, transcripts) == {task_id: output_file}


def test_control_a_launched_task_whose_notice_arrived_is_not_running() -> None:
    records, task_id, _ = background_launch(folder(word()), word())
    path, transcripts, _ = held(*records, task_notification(task_id))
    assert work(path, transcripts) == {}


def launched_again(task_id: str, output_file: str) -> list[Record]:
    tool_id = generated.lowercase_token()
    text = protocol.BACKGROUND_LAUNCH_TEXT.format(task_id, output_file)
    result = tool_result(text, tool_id, **{protocol.TOOL_USE_RESULT: {protocol.BACKGROUND_TASK_ID: task_id}})
    return [tool_use(protocol.POWERSHELL, {protocol.RUN_IN_BACKGROUND: True}, tool_id), result]


def test_must_answer_a_task_launched_again_after_its_notice_as_running() -> None:
    first, task_id, _ = background_launch(folder(word()), word())
    output_file = folder(word(), word() + protocol.OUTPUT_SUFFIX)
    path, transcripts, _ = held(*first, task_notification(task_id), *launched_again(task_id, output_file))
    assert work(path, transcripts) == {task_id: output_file}


def test_control_a_request_copy_of_a_finished_launch_leaves_it_finished() -> None:
    records, task_id, _ = background_launch(folder(word()), word())
    copy = {**picks.last(records), protocol.TYPE: protocol.API_REQUEST_BLOB}
    path, transcripts, _ = held(*records, task_notification(task_id), copy)
    assert work(path, transcripts) == {}


def test_must_drop_a_task_another_file_of_the_session_ended() -> None:
    records, task_id, _ = background_launch(folder(word()), word())
    path, transcripts, _ = held(*records)
    other = folder(word())
    transcripts.files.write_bytes(other, compact_line(task_notification(task_id)))
    assert work(path, transcripts, other) == {}


def test_control_a_launched_task_stopped_by_a_landed_stop_is_not_running() -> None:
    records, task_id, _ = background_launch(folder(word()), word())
    stop_id = generated.lowercase_token()
    stop = tool_use(protocol.TASK_STOP, {protocol.TASK_ID: task_id}, stop_id)
    path, transcripts, _ = held(*records, stop, tool_result(tool_id=stop_id))
    assert work(path, transcripts) == {}


def test_must_answer_a_task_whose_stop_failed_as_still_running() -> None:
    records, task_id, output_file = background_launch(folder(word()), word())
    stop_id = generated.lowercase_token()
    failed = tool_result(tool_id=stop_id)
    failed[protocol.MESSAGE][protocol.CONTENT][0][protocol.IS_ERROR] = True
    stop = tool_use(protocol.TASK_STOP, {protocol.TASK_ID: task_id}, stop_id)
    path, transcripts, _ = held(*records, stop, failed)
    assert work(path, transcripts) == {task_id: output_file}


def test_must_read_no_line_when_answering_background_work_warm() -> None:
    records, _, _ = background_launch(folder(word()), word())
    path, transcripts, _ = held(*records, user(word()))
    work(path, transcripts)
    recorded = transcripts.files
    assert isinstance(recorded, RecordedFiles)
    recorded.chunks.clear()
    work(path, transcripts)
    assert not any(recorded.chunks)


def edit_of(path: str, tool_id: str) -> list[Record]:
    return [tool_use(protocol.EDIT, {protocol.FILE_PATH: path}, tool_id), tool_result(word(), tool_id)]


def file_edit_ids(file: str, *records: Record) -> list[str] | session.Unavailable:
    path, transcripts, _ = held(*records)
    found = session.file_edit_calls(handle.named(path), file, (protocol.EDIT,), transcripts=transcripts)
    return found if isinstance(found, session.Unavailable) else [call.id for call in found]


def test_must_find_every_edit_of_the_named_file_in_order() -> None:
    file, first, second = folder(word(), word()), generated.lowercase_token(), generated.lowercase_token()
    assert file_edit_ids(file, *edit_of(file, first), *edit_of(file, second)) == [first, second]


def test_control_an_edit_of_a_file_of_the_same_name_in_another_folder_is_no_edit_of_it() -> None:
    name = word()
    file, other = folder(word(), name), folder(word(), name)
    assert file_edit_ids(file, *edit_of(other, generated.lowercase_token())) == []


def matrix_file(stamp: str) -> str:
    return folder(word(), hook_marks.MATRIX_FILE_PREFIX + stamp + session_home.JSON_SUFFIX)


def matrix_asked(said: str) -> list[tuple[str, str]] | session.Unavailable:
    path, transcripts, _ = held(user(hook_marks.MATRIX_REQUEST_WORDS + plain_words.SPACE + said))
    found = session.matrix_requests(handle.named(path), transcripts=transcripts)
    return found if isinstance(found, session.Unavailable) else [(request.stamp, request.path) for request in found]


def test_must_read_the_stamp_and_path_of_a_matrix_request() -> None:
    stamp = generated.drawn(string.digits, session.MATRIX_STAMP_DIGITS)
    requested = matrix_file(stamp)
    assert matrix_asked(requested + plain_words.SPACE + word()) == [(stamp, requested)]


def test_control_a_request_cut_before_its_file_names_no_matrix() -> None:
    stamp = generated.drawn(string.digits, session.MATRIX_STAMP_DIGITS)
    assert matrix_asked(word() + session.MATRIX_PATH_END + matrix_file(stamp)) == []


def test_control_a_matrix_file_whose_stamp_is_not_digits_names_no_matrix() -> None:
    assert matrix_asked(matrix_file(generated.lowercase_token(session.MATRIX_STAMP_DIGITS))) == []


def worked(*records: Record) -> bool | session.Unavailable:
    path, transcripts, _ = held(*records)
    return session.worked_since_operator(handle.named(path), transcripts=transcripts)


def test_must_answer_a_work_call_after_the_operators_newest_line_as_worked() -> None:
    assert worked(user(word()), tool_use(protocol.EDIT, tool_id=generated.lowercase_token())) is True


def test_must_answer_a_work_call_in_a_transcript_holding_no_operator_line_as_worked() -> None:
    assert worked(tool_use(protocol.EDIT, tool_id=generated.lowercase_token())) is True


def test_control_a_work_call_before_the_operators_newest_line_is_not_worked() -> None:
    assert worked(tool_use(protocol.EDIT, tool_id=generated.lowercase_token()), user(word())) is False


def test_control_a_read_after_the_operators_newest_line_is_not_worked() -> None:
    assert worked(user(word()), tool_use(protocol.READ, tool_id=generated.lowercase_token())) is False


def test_must_raise_unreadable_for_a_known_answer_the_store_could_not_give() -> None:
    with pytest.raises(session.Unreadable, match=re.escape(session.Unavailable.STORE.value)):
        session.known(session.Unavailable.STORE)


def test_control_a_known_answer_the_store_gave_is_returned() -> None:
    found = word()
    assert session.known(found) == found


def test_must_answer_the_stated_default_for_an_answer_the_store_could_not_give() -> None:
    default = word()
    assert session.otherwise(session.Unavailable.STORE, default) == default


def test_control_an_answer_the_store_gave_outranks_the_default() -> None:
    found = word()
    assert session.otherwise(found, word()) == found


KEY = generated.lowercase_token()


def spoken() -> str:
    return plain_words.SPACE.join((KEY, word()))


def says_anything(text: str, key: str) -> bool:
    return True


def ends_saying(text: str, key: str) -> bool:
    return text.endswith(key)


def saying(
    path: str, transcripts: Adapters, says: session.Says = says_anything, key: str = KEY
) -> list[tuple[session.Said, str]]:
    found = session.known(session.operator_messages_saying(handle.named(path), says, key, transcripts=transcripts))
    return [(message.said, message.text) for message in found]


def said(path: str, transcripts: Adapters) -> list[tuple[session.Said, str]]:
    return saying(path, transcripts)


def peer(text: str) -> Record:
    return {**user(text), protocol.ORIGIN: {protocol.ORIGIN_KIND: word()}}


def rejection(text: str) -> Record:
    parts = (protocol.REJECTION_RESULT, protocol.REJECTION_SAID, text + protocol.REJECTION_NOTE)
    return rejected_result(plain_words.SPACE.join(parts))


def rejected_result(result: str) -> Record:
    return tool_result(result, generated.lowercase_token(), **{protocol.TOOL_USE_RESULT: result})


def answer(text: str) -> list[Record]:
    tool_id = generated.lowercase_token()
    result = {protocol.QUESTION_PROMPTS: [word()], protocol.QUESTION_ANSWERS: {word(): text}}
    answered = tool_result(tool_id=tool_id)
    answered[protocol.TOOL_USE_RESULT] = result
    return [tool_use(protocol.ASK_USER_QUESTION, tool_id=tool_id), answered]


def goal_pin(condition: str) -> Record:
    attachment = {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_SENTINEL: True, protocol.GOAL_CONDITION: condition}
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def absorbed(text: str, command: str | None = None) -> Record:
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: protocol.REMOVE,
        protocol.OPERATION_REASON: protocol.ABSORBED_MID_TURN,
        protocol.CONTENT: text,
        protocol.COMMAND_UUID: command,
    }


def queued(text: str, source: str, origin: str = protocol.HUMAN) -> Record:
    attachment = {
        protocol.TYPE: protocol.QUEUED_COMMAND,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: origin},
        protocol.PROMPT: text,
        protocol.SOURCE_UUID: source,
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def surfaced(text: str) -> Record:
    block = {protocol.TYPE: protocol.TEXT, protocol.TEXT: protocol.MID_TURN_PREFIX + text + protocol.MID_TURN_SUFFIX}
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]}
    return {protocol.TYPE: protocol.API_REQUEST_BLOB, protocol.MESSAGE: message}


def last_prompt(text: str) -> Record:
    return {protocol.TYPE: protocol.LAST_PROMPT_RECORD, protocol.LAST_PROMPT: text}


def test_must_answer_each_kind_of_operator_message_in_transcript_order() -> None:
    typed, refused, answered, pinned, mid = spoken(), spoken(), spoken(), spoken(), spoken()
    path, transcripts, _ = held(
        user(typed), rejection(refused), *answer(answered), goal_pin(pinned), absorbed(mid), surfaced(mid)
    )
    assert said(path, transcripts) == [
        (session.Said.TYPED, typed),
        (session.Said.REJECTED, refused),
        (session.Said.ANSWERED, answered),
        (session.Said.GOAL, pinned),
        (session.Said.MID_TURN, mid),
    ]


def test_must_place_a_mid_turn_message_between_the_typed_messages_around_it() -> None:
    before, mid, after = spoken(), spoken(), spoken()
    path, transcripts, _ = held(user(before), absorbed(mid), surfaced(mid), user(after))
    assert [text for _, text in said(path, transcripts)] == [before, mid, after]


def test_control_a_peer_message_and_an_assistant_line_are_no_operator_message() -> None:
    path, transcripts, _ = held(peer(spoken()), tool_use(spoken(), tool_id=generated.lowercase_token()))
    assert said(path, transcripts) == []


def test_control_an_absorbed_message_never_surfaced_as_the_operator_s_is_none() -> None:
    path, transcripts, _ = held(absorbed(spoken()))
    assert said(path, transcripts) == []


def test_must_answer_once_an_absorbed_message_whose_attachment_lands_later_in_other_words() -> None:
    absorbed_text, attached_text, command = spoken(), spoken(), generated.lowercase_token()
    records = (absorbed(absorbed_text, command), surfaced(absorbed_text), queued(attached_text, command))
    path, transcripts, _ = held(*records)
    assert [text for _, text in said(path, transcripts)] == [attached_text]


def test_control_an_absorbed_message_also_typed_is_answered_once() -> None:
    text = spoken()
    path, transcripts, _ = held(user(text), absorbed(text), surfaced(text))
    assert said(path, transcripts) == [(session.Said.TYPED, text)]


def test_must_answer_a_prompt_recorded_only_as_the_last_prompt() -> None:
    text = spoken()
    path, transcripts, _ = held(last_prompt(text))
    assert said(path, transcripts) == [(session.Said.PROMPT_ONLY, text)]


def test_control_a_last_prompt_that_opens_a_typed_message_is_not_answered_again() -> None:
    opening = spoken()
    typed = plain_words.SPACE.join((opening, spoken()))
    path, transcripts, _ = held(user(typed), last_prompt(opening))
    assert said(path, transcripts) == [(session.Said.TYPED, typed)]


def keyed() -> str:
    return plain_words.SPACE.join((word(), KEY))


def test_control_a_message_not_saying_the_key_is_left_out() -> None:
    text = keyed()
    path, transcripts, _ = held(user(word()), user(text))
    assert saying(path, transcripts, ends_saying) == [(session.Said.TYPED, text)]


def test_must_answer_an_absorbed_message_by_the_attachment_saying_the_key() -> None:
    attached, command = keyed(), generated.lowercase_token()
    absorbed_text = word()
    path, transcripts, _ = held(absorbed(absorbed_text, command), surfaced(absorbed_text), queued(attached, command))
    assert [text for _, text in saying(path, transcripts, ends_saying)] == [attached]


def test_control_an_absorbed_message_saying_the_key_answers_nothing_once_its_attachment_does_not() -> None:
    absorbed_text, command = keyed(), generated.lowercase_token()
    path, transcripts, _ = held(absorbed(absorbed_text, command), surfaced(absorbed_text), queued(word(), command))
    assert saying(path, transcripts, ends_saying) == []


def test_must_answer_a_last_prompt_saying_the_key_that_opens_no_message() -> None:
    opening = keyed()
    path, transcripts, _ = held(user(word()), last_prompt(opening))
    assert saying(path, transcripts, ends_saying) == [(session.Said.PROMPT_ONLY, opening)]


def test_control_a_last_prompt_saying_the_key_that_opens_a_typed_message_not_saying_it_answers_nothing() -> None:
    opening = keyed()
    path, transcripts, _ = held(user(plain_words.SPACE.join((opening, word()))), last_prompt(opening))
    assert saying(path, transcripts, ends_saying) == []


def test_control_a_last_prompt_that_opens_a_harness_continuation_is_no_operator_message() -> None:
    opening = keyed()
    continuation = queued(
        plain_words.SPACE.join((opening, word())), generated.lowercase_token(), protocol.AUTO_CONTINUATION
    )
    path, transcripts, _ = held(continuation, last_prompt(opening))
    assert saying(path, transcripts, ends_saying) == []


def holds_phrase(text: str, key: str) -> bool:
    return key in plain_words.normalised_words(text)


def phrase_said(text: str, key: str) -> list[str]:
    path, transcripts, _ = held(user(word()), user(text))
    return [said_text for _, said_text in saying(path, transcripts, holds_phrase, key)]


def test_must_answer_a_phrase_written_across_punctuation_and_a_line_break() -> None:
    first, second = word(), word()
    text = first.upper() + plain_words.FULL_STOP + text_lines.LINE_END + second
    assert phrase_said(text, plain_words.SPACE.join((first, second))) == [text]


def test_must_answer_a_phrase_quoted_in_apostrophes() -> None:
    phrase = plain_words.SPACE.join((word(), word()))
    text = plain_words.SPACE.join((word(), plain_words.APOSTROPHE + phrase + plain_words.APOSTROPHE))
    assert phrase_said(text, phrase) == [text]


def test_control_a_phrase_found_only_inside_a_longer_word_is_not_answered() -> None:
    key = word()
    assert phrase_said(word() + key, key) == []


def cut_lead() -> str:
    return plain_words.SPACE.join(word() for _ in range(columns.LEAD_CHARS))


def test_control_a_key_sharing_the_cut_lead_and_differing_after_it_is_not_answered() -> None:
    lead = cut_lead()
    assert phrase_said(plain_words.SPACE.join((lead, word())), plain_words.SPACE.join((lead, word()))) == []


def test_must_answer_a_key_longer_than_the_cut_lead_that_the_message_holds() -> None:
    text = plain_words.SPACE.join((cut_lead(), word()))
    assert phrase_said(text, text) == [text]


def stamped_user(text: str, at: datetime) -> Record:
    return {**user(text), protocol.TIMESTAMP: at.isoformat()}


def said_since(since: datetime, *records: Record) -> list[str]:
    path, transcripts, _ = held(*records)
    found = session.known(session.operator_messages_since(handle.named(path), since, transcripts=transcripts))
    return [message.text for message in found]


def test_must_answer_the_operator_messages_stamped_at_or_after_the_moment() -> None:
    since, at, later = moment(), word(), word()
    before = since - timedelta(seconds=generated.count())
    after = since + timedelta(seconds=generated.count())
    records = (stamped_user(word(), before), stamped_user(at, since), stamped_user(later, after))
    assert said_since(since, *records) == [at, later]


def test_control_operator_messages_stamped_before_the_moment_answer_nothing() -> None:
    since = moment()
    assert said_since(since, stamped_user(word(), since - timedelta(seconds=generated.count()))) == []


def newest_of(kinds: frozenset[session.Said], *records: Record) -> tuple[session.Said, str] | None:
    path, transcripts, _ = held(*records)
    found = session.known(session.newest_said(handle.named(path), kinds, transcripts=transcripts))
    return None if found is None else (found.said, found.text)


def test_must_answer_the_newest_operator_message_of_an_asked_kind() -> None:
    typed = word()
    assert newest_of(frozenset({session.Said.TYPED}), user(typed), rider(word())) == (session.Said.TYPED, typed)


def test_must_answer_the_newest_operator_message_of_any_asked_kind() -> None:
    text = word()
    kinds = frozenset({session.Said.TYPED, session.Said.RIDER})
    assert newest_of(kinds, user(word()), rider(text)) == (session.Said.RIDER, text)


def test_control_no_operator_message_of_an_asked_kind_answers_none() -> None:
    assert newest_of(frozenset({session.Said.TYPED}), rider(word())) is None


def stop_feedback(text: str) -> Record:
    said = protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + text
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: said}
    return {protocol.TYPE: protocol.USER, protocol.IS_META: True, protocol.MESSAGE: message}


def marked_count(marker: str, most: int, *records: Record) -> int:
    path, transcripts, _ = held(*records)
    return session.known(session.marked_feedback_count(handle.named(path), marker, most, transcripts=transcripts))


def test_must_count_the_stop_feedback_carrying_the_marker() -> None:
    marker = generated.lowercase_token()
    marked = (stop_feedback(marker), stop_feedback(marker))
    records = (marked[0], stop_feedback(word()), marked[1])
    assert marked_count(marker, len(records), *records) == len(marked)


def test_must_count_no_more_marked_feedback_than_asked() -> None:
    marker = generated.lowercase_token()
    assert marked_count(marker, store.NEWEST, stop_feedback(marker), stop_feedback(marker)) == store.NEWEST


def test_control_feedback_without_the_marker_counts_nothing() -> None:
    assert marked_count(generated.lowercase_token(), store.NEWEST, stop_feedback(word())) == 0


def test_control_a_rejection_with_nothing_typed_is_no_operator_message() -> None:
    path, transcripts, _ = held(rejected_result(protocol.REJECTION_RESULT))
    assert said(path, transcripts) == []


def rider(text: str, origin: str | None = None) -> Record:
    found = tool_result(spoken(), generated.lowercase_token())
    found[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: text})
    if origin is not None:
        found[protocol.ORIGIN] = {protocol.ORIGIN_KIND: origin}
    return found


def test_must_answer_words_sent_while_a_tool_ran_as_a_rider() -> None:
    text = spoken()
    path, transcripts, _ = held(rider(text))
    assert said(path, transcripts) == [(session.Said.RIDER, text)]


def test_must_answer_a_rider_of_human_origin() -> None:
    text = spoken()
    path, transcripts, _ = held(rider(text, protocol.HUMAN))
    assert said(path, transcripts) == [(session.Said.RIDER, text)]


def test_control_a_rider_that_opens_as_a_harness_notice_is_no_operator_message() -> None:
    path, transcripts, _ = held(rider(protocol.TAG_OPEN + spoken()))
    assert said(path, transcripts) == []


def test_control_a_rider_in_a_record_of_another_origin_is_no_operator_message() -> None:
    path, transcripts, _ = held(rider(spoken(), spoken()))
    assert said(path, transcripts) == []


def test_control_a_result_quoting_the_rejection_phrase_mid_text_is_no_operator_message() -> None:
    quoted = plain_words.SPACE.join((spoken(), protocol.REJECTION_SAID, spoken()))
    failed = tool_result(quoted, generated.lowercase_token())
    failed[protocol.MESSAGE][protocol.CONTENT][0][protocol.IS_ERROR] = True
    path, transcripts, _ = held(failed)
    assert said(path, transcripts) == []


def test_control_a_bare_tool_result_is_no_operator_message() -> None:
    path, transcripts, _ = held(tool_result(spoken(), generated.lowercase_token()))
    assert said(path, transcripts) == []


def test_must_answer_operator_messages_unavailable_when_the_store_cannot_be_read() -> None:
    path, transcripts, stores = held(user(spoken()))
    said(path, transcripts)
    refused(path, transcripts, stores)
    found = session.operator_messages_saying(handle.named(path), says_anything, KEY, transcripts=transcripts)
    assert found is session.Unavailable.STORE


def test_control_a_cold_answer_reads_the_transcript() -> None:
    records, _, _ = background_launch(folder(word()), word())
    path, transcripts, _ = held(*records, user(word()))
    work(path, transcripts)
    recorded = transcripts.files
    assert isinstance(recorded, RecordedFiles)
    assert any(recorded.chunks)


def tail_written(content: bytes) -> tuple[FakeFiles, str]:
    files, path = FakeFiles(), folder(word())
    files.write_bytes(path, content)
    return files, path


def tail_events(records: list[session.TailRecord]) -> list[tuple[session.TailEvent, ...]]:
    return [record.events for record in records]


def test_must_drop_a_tails_partial_first_line_when_it_starts_past_the_file_start() -> None:
    piece, second = word(), word()
    first = piece * (session._TAIL_BYTES // len(piece) + 1)
    files, path = tail_written(word().encode() + compact_line(assistant(first)) + compact_line(assistant(second)))
    assert tail_events(session.transcript_tail(handle.named(path), files=files)) == [(session.SaidText(second),)]


def test_control_a_tail_covering_the_whole_file_reads_every_record() -> None:
    first, second = word(), word()
    files, path = tail_written(compact_line(assistant(first)) + compact_line(assistant(second)))
    assert tail_events(session.transcript_tail(handle.named(path), files=files)) == [
        (session.SaidText(first),),
        (session.SaidText(second),),
    ]


def test_must_read_a_missing_transcript_as_no_tail() -> None:
    assert session.transcript_tail(handle.named(folder(word())), files=FakeFiles()) == []


def replied(*records: Record) -> session.FirstReply | None:
    files, path = tail_written(compact_lines(*records))
    return session.known(session.first_reply_after(handle.named(path), text_lines.FILE_START, None, files=files))


def test_must_answer_missing_for_a_reply_in_a_transcript_never_written() -> None:
    found = session.first_reply_after(handle.named(folder(word())), text_lines.FILE_START, None, files=FakeFiles())
    assert found is session.Unavailable.MISSING


def test_must_answer_missing_for_a_question_about_a_transcript_never_written() -> None:
    files = FakeFiles()
    path = os.path.join(files.temp, transcript_fixtures.transcript_name())
    found = session.operator_messages_saying(handle.named(path), says_anything, KEY, transcripts=fake_adapters(files))
    assert found is session.Unavailable.MISSING


def test_must_answer_unreadable_for_a_swept_transcript_that_cannot_be_read() -> None:
    files, path = RefusingLines(), folder(word())
    files.write_bytes(path, compact_line(user(word())))
    assert session.swept_operator_messages(handle.named(path), files=files) is session.Unavailable.UNREADABLE


def test_must_answer_missing_for_a_swept_transcript_never_written() -> None:
    found = session.swept_operator_messages(handle.named(folder(word())), files=FakeFiles())
    assert found is session.Unavailable.MISSING


def test_must_answer_missing_for_the_end_of_a_transcript_never_written() -> None:
    assert session.end_mark(handle.named(folder(word())), files=FakeFiles()) is session.Unavailable.MISSING


def test_must_find_a_written_transcript_present() -> None:
    files, path = FakeFiles(), folder(word())
    files.write_text(path, word())
    assert session.transcript_present(handle.named(path), files=files) is True


def test_control_a_transcript_never_written_is_not_present() -> None:
    assert session.transcript_present(handle.named(folder(word())), files=FakeFiles()) is False


def test_must_confine_a_transcript_under_a_root_it_was_handed() -> None:
    root = folder(word())
    path = os.path.join(root, word())
    assert session.confined(handle.named(path), [root], files=FakeFiles()) == handle.named(path)


def test_control_a_transcript_outside_every_root_is_not_confined() -> None:
    path = os.path.join(folder(word()), word())
    assert session.confined(handle.named(path), [folder(word())], files=FakeFiles()) == handle.EMPTY


def failed_result(said: str) -> bytes:
    record = tool_result(said)
    picks.first(record[protocol.MESSAGE][protocol.CONTENT])[protocol.IS_ERROR] = True
    return compact_line(record)


def window_errors(walk: session.WindowWalk, path: str) -> list[session.ToolError]:
    lines = walk.lines(handle.named(path), text_lines.FILE_START)
    return [error for line in lines if line.record is not None for error in line.record.errors]


def test_must_name_a_failed_result_by_the_tool_its_call_named_in_an_earlier_transcript() -> None:
    files, called, answered, name, said = FakeFiles(), folder(word()), folder(word()), word(), word()
    files.write_bytes(called, compact_line(tool_use(name)))
    files.write_bytes(answered, failed_result(said))
    walk = session.WindowWalk(files=files)
    window_errors(walk, called)
    assert window_errors(walk, answered) == [session.ToolError(TOOL_ID, name, said)]


def test_control_a_failed_result_whose_call_another_walk_saw_is_named_unknown() -> None:
    files, called, answered, said = FakeFiles(), folder(word()), folder(word()), word()
    files.write_bytes(called, compact_line(tool_use(word())))
    files.write_bytes(answered, failed_result(said))
    window_errors(session.WindowWalk(files=files), called)
    assert window_errors(session.WindowWalk(files=files), answered) == [
        session.ToolError(TOOL_ID, session.UNKNOWN_LABEL, said)
    ]


def test_must_find_no_reply_in_an_assistant_record_holding_no_text_block() -> None:
    record = {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [{protocol.TYPE: word()}]}}
    assert replied(record) is None


def test_must_join_a_replys_text_blocks_with_a_space() -> None:
    first, second = word(), word()
    blocks = [
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: first},
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: second},
    ]
    reply = replied({protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: blocks}})
    assert reply is not None
    assert reply.text == f"{first} {second}"


def test_must_skip_tail_lines_that_are_unparsable_blank_or_no_object() -> None:
    text = word()
    lines = [word().encode(), generated.blank().encode(), json.dumps([generated.lowercase_token()]).encode()]
    content = text_lines.LINE_END.encode().join(lines) + text_lines.LINE_END.encode()
    files, path = tail_written(content + compact_line(assistant(text)))
    assert tail_events(session.transcript_tail(handle.named(path), files=files)) == [(session.SaidText(text),)]


def asked_twice(first: Adapters, second: Adapters, files: RecordedFiles, path: str) -> tuple[bytes, bytes]:
    added = compact_line(user(word()))
    session.pinned_goal(handle.named(path), transcripts=first)
    files.write_bytes(path, files.read_bytes(path) + added)
    files.chunks.clear()
    session.pinned_goal(handle.named(path), transcripts=second)
    return b"".join(files.chunks), added


def test_must_read_only_the_bytes_appended_since_the_last_question() -> None:
    files, path = RecordedFiles(transcript_file.CHUNK_BYTES), folder(word())
    files.write_bytes(path, compact_line(user(word())))
    adapters = fake_adapters(files)
    read, added = asked_twice(adapters, adapters, files, path)
    assert read == added


def test_control_another_accounts_question_reads_the_whole_transcript() -> None:
    files, path, stores = RecordedFiles(transcript_file.CHUNK_BYTES), folder(word()), FakeStores()
    files.write_bytes(path, compact_line(user(word())))
    first = fake_adapters(files, stores=stores)
    elsewhere = fake_adapters(files, stores=stores, environ=generated_environ(files))
    read, _ = asked_twice(first, elsewhere, files, path)
    assert read == files.read_bytes(path)


def swept_mark(size: int | None) -> session.TranscriptMark:
    files, path = FakeFiles(), folder(word())
    if size is not None:
        files.write_text(path, generated.lowercase_token(size))
    return session.sweep_mark(handle.named(path), transcripts=fake_adapters(files))


def test_must_mark_a_sweep_a_margin_before_the_transcript_s_end() -> None:
    past = generated.number()
    assert swept_mark(session._SWEEP_MARGIN_BYTES + past) == past


def test_must_mark_a_sweep_of_a_transcript_shorter_than_the_margin_at_its_start() -> None:
    assert swept_mark(session._SWEEP_MARGIN_BYTES - generated.number()) == text_lines.FILE_START


def test_must_mark_a_sweep_of_a_missing_transcript_at_its_start() -> None:
    assert swept_mark(None) == text_lines.FILE_START


def test_must_read_a_persisted_mark_written_as_a_number_or_as_digits() -> None:
    mark = generated.number()
    assert [session.persisted_mark(mark), session.persisted_mark(str(mark))] == [mark, mark]


def test_control_a_persisted_mark_below_the_start_is_no_mark() -> None:
    assert session.persisted_mark(-generated.number()) is None


def test_control_a_persisted_mark_that_is_no_number_is_no_mark() -> None:
    assert [
        session.persisted_mark(word()),
        session.persisted_mark([generated.number()]),
        session.persisted_mark(None),
    ] == [
        None,
        None,
        None,
    ]


def transcript_in(place: str, files: FakeFiles) -> str:
    path = os.path.join(place, transcript_fixtures.transcript_name())
    files.write_text(path, generated.text())
    return path


def test_must_list_the_transcripts_in_a_folder_with_when_each_was_written() -> None:
    files, place, written = FakeFiles(), folder(word()), float(generated.number())
    path = transcript_in(place, files)
    files.write_text(os.path.join(place, generated.file_name(generated.extension())), generated.text())
    files.stamps[os.path.normpath(path)] = written
    found = session.known(session.transcripts_in(place, files=files))
    assert [(transcript.transcript, transcript.modified.timestamp()) for transcript in found] == [
        (handle.named(path), written)
    ]


def test_must_answer_a_missing_folder_as_missing() -> None:
    assert session.transcripts_in(folder(word()), files=FakeFiles()) is session.Unavailable.MISSING


def test_control_an_empty_folder_lists_no_transcript() -> None:
    files, place = FakeFiles(), folder(word())
    files.make_dirs(place)
    assert session.transcripts_in(place, files=files) == []


def test_must_find_a_transcript_in_a_nested_folder() -> None:
    files, root = FakeFiles(), folder(word())
    path = transcript_in(os.path.join(root, word(), word()), files)
    found = session.transcripts_under(root, files=files)
    assert [transcript.transcript for transcript in found] == [handle.named(path)]


def session_transcript_in(projects: str, session_id: str, files: FakeFiles) -> str:
    path = os.path.join(projects, word(), transcript_fixtures.transcript_name(session_id))
    files.write_text(path, generated.text())
    return path


def configured_projects() -> tuple[dict[str, str], str]:
    config = folder(word())
    return {protocol.CONFIG_DIR_ENV: config}, os.path.join(config, protocol.PROJECTS_FOLDER)


def test_must_name_the_memory_folder_beside_a_transcript_in_its_project_folder() -> None:
    project = os.path.abspath(folder(word()))
    expected = os.path.join(project, protocol.MEMORY_FOLDER)
    assert session.memory_folder(transcript_fixtures.placed(project)) == expected


def test_must_find_the_newest_transcript_of_a_session_among_the_project_folders() -> None:
    (environ, projects), files, session_id = configured_projects(), FakeFiles(), generated.session_id()
    older, newer = sorted(
        [session_transcript_in(projects, session_id, files), session_transcript_in(projects, session_id, files)]
    )
    files.stamps[os.path.normpath(older)] = float(generated.number())
    files.stamps[os.path.normpath(newer)] = files.stamps[os.path.normpath(older)] + generated.count()
    assert session.by_id(session_id, environ, files=files) == handle.named(newer)


def test_must_find_no_transcript_when_the_projects_folder_is_missing() -> None:
    environ, _ = configured_projects()
    assert not session.by_id(generated.session_id(), environ, files=FakeFiles())


def test_control_a_session_no_project_folder_holds_has_no_transcript() -> None:
    (environ, projects), files = configured_projects(), FakeFiles()
    session_transcript_in(projects, generated.session_id(), files)
    assert not session.by_id(generated.session_id(), environ, files=files)


def test_must_name_a_workspaces_projects_folder_under_the_configured_folder_by_its_slug() -> None:
    (environ, projects), name = configured_projects(), word()
    workspace = folder(word(), name)
    found = session.workspace_projects(workspace, environ)
    assert os.path.dirname(found) == projects
    assert os.path.basename(found).endswith(session._PROJECT_SLUG_REPLACEMENT + name)
    assert os.sep not in os.path.basename(found)


def test_control_a_workspace_of_letters_and_digits_alone_is_its_own_slug() -> None:
    environ, projects = configured_projects()
    workspace = word()
    assert session.workspace_projects(workspace, environ) == os.path.join(projects, workspace)


def named_session(session_id: str) -> handle.Session:
    return transcript_fixtures.placed(folder(word()), session_id)


def test_must_know_a_transcripts_session_id_from_its_name() -> None:
    session_id = generated.session_id()
    assert session.known_session_id(named_session(session_id)) == session_id


def test_must_prefer_a_given_session_id_to_the_transcripts() -> None:
    given = generated.session_id()
    assert session.known_session_id(named_session(generated.session_id()), given) == given


def test_control_an_empty_handle_with_no_given_id_knows_no_session_id() -> None:
    assert session.known_session_id(handle.EMPTY) is None


def test_must_name_a_session_safely_by_its_known_id() -> None:
    session_id = generated.session_id()
    assert session.safe_id(named_session(session_id)) == safe_names.safe_name(session_id)


def test_control_a_session_with_no_known_id_is_named_unknown() -> None:
    assert session.safe_id(handle.EMPTY) == safe_names.UNKNOWN


def test_must_find_a_sessions_transcript_under_the_home_folder_with_no_config_folder_set() -> None:
    home, files, session_id = folder(word()), FakeFiles(), generated.session_id()
    projects = os.path.join(home, claude_temp.CLAUDE_FOLDER, protocol.PROJECTS_FOLDER)
    path = session_transcript_in(projects, session_id, files)
    assert session.by_id(session_id, {}, files=files, home=home) == handle.named(path)


def test_must_take_a_named_transcript_ahead_of_the_session_ids() -> None:
    (environ, projects), files, session_id = configured_projects(), FakeFiles(), generated.session_id()
    session_transcript_in(projects, session_id, files)
    named = folder(word(), word())
    assert session.transcript_for(named, session_id, environ, files=files) == handle.named(named)


def test_control_with_no_transcript_named_the_session_ids_transcript_is_found() -> None:
    (environ, projects), files, session_id = configured_projects(), FakeFiles(), generated.session_id()
    path = session_transcript_in(projects, session_id, files)
    assert session.transcript_for(None, session_id, environ, files=files) == handle.named(path)


def test_control_with_neither_a_name_nor_a_session_id_there_is_no_transcript() -> None:
    environ, _ = configured_projects()
    assert session.transcript_for(None, None, environ, files=FakeFiles()) == handle.EMPTY


def subagent_session(owner: str) -> tuple[str, handle.Session]:
    project = folder(word())
    path = os.path.join(project, owner, protocol.SUBAGENTS, transcript_fixtures.transcript_name(word()))
    return project, handle.named(path)


def test_must_own_a_main_transcript_by_its_own_session_id() -> None:
    session_id = generated.session_id()
    assert session.owner_id(named_session(session_id)) == session_id


def test_must_own_a_subagent_transcript_by_its_parent_session() -> None:
    owner = generated.session_id()
    _, transcript = subagent_session(owner)
    assert session.owner_id(transcript) == owner


def test_must_keep_a_main_transcripts_temp_under_its_project_and_session_id() -> None:
    temp_root, project, session_id = folder(word()), word(), generated.session_id()
    transcript = transcript_fixtures.placed(folder(word(), project), session_id)
    assert session.temp_folder(transcript, temp_root) == os.path.join(temp_root, project, session_id)


def test_must_keep_a_subagent_transcripts_temp_under_its_parent_sessions() -> None:
    temp_root, owner = folder(word()), generated.session_id()
    project, transcript = subagent_session(owner)
    expected = os.path.join(temp_root, os.path.basename(project), owner)
    assert session.temp_folder(transcript, temp_root) == expected


def test_must_give_a_transcript_a_new_stamp_once_it_grows() -> None:
    files, path, text = FakeFiles(), folder(word()), generated.text()
    files.write_text(path, text)
    before = session.transcript_stamp(handle.named(path), files=files)
    files.write_text(path, text + generated.text())
    assert session.transcript_stamp(handle.named(path), files=files) not in (None, before)


def test_control_a_missing_transcript_has_no_stamp() -> None:
    assert session.transcript_stamp(handle.named(folder(word())), files=FakeFiles()) is None


def nested(node: object, depth: int) -> object:
    wrapped = node
    for _ in range(depth):
        wrapped = [wrapped]
    return wrapped


def files_seen_at(depth: int, path: str, content: str) -> list[session.FileSeen]:
    use = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: generated.session_id(),
        protocol.TOOL_INPUT_FIELD: {protocol.FILE_PATH: path, protocol.CONTENT: content},
    }
    files, transcript = FakeFiles(), handle.named(folder(word()))
    record = compact_line({protocol.MESSAGE: {protocol.CONTENT: [nested(use, depth)]}})
    transcript_fixtures.write_bytes(files, transcript, record)
    keys = session.FileKeys([protocol.FILE_PATH], [protocol.CONTENT])
    return session.files_seen(transcript, keys, files=files)


def test_must_stop_walking_a_record_nested_past_the_depth_limit() -> None:
    assert files_seen_at(session._NESTING_LIMIT + session._NESTING_LIMIT, folder(word()), word()) == []


def test_control_a_record_nested_within_the_depth_limit_is_walked() -> None:
    path, content = folder(word()), word()
    within = generated.positive_below(session._NESTING_LIMIT // recovery.HALF)
    assert files_seen_at(within, path, content) == [session.FileSeen(path, content, False)]


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)
