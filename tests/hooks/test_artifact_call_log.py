import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from harness.hooks import artifact_call_log as log
from harness.shared import artifact_db_calls, exit_codes, safe_names, session_home
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.artifact_results import as_text, fetched, listed, notice, text_block, written
from tests.fakes import FakeFiles

type Record = dict[str, Any]


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.session = generated.session_id()
        self.moment = datetime.fromtimestamp(generated.number(), UTC)
        self.transcript_path = os.path.join(self.files.temp, self.session + protocol.TRANSCRIPT_SUFFIX)
        self.files.write_text(self.transcript_path, generated.text())
        self.transcript: list[Record] = []
        self.asked: list[tuple[str, str, tuple[bytes, ...]]] = []
        self.held: dict[str, str] = {}
        self.released: list[tuple[str, str]] = []

    def fold(self, path: str, kind: str, needles: Any, initial: Any, step: Any) -> dict[str, Any]:
        self.asked.append((path, kind, tuple(needles)))
        state = initial()
        for record in self.transcript:
            state = step(state, record)
        return dict(state)

    def claim(self, name: str) -> str | None:
        if name in self.held:
            return None
        token = self.held[name] = generated.lowercase_token()
        return token

    def release(self, name: str, token: str) -> None:
        self.released.append((name, token))
        self.held.pop(name)

    def log(self) -> log.CallLog:
        return log.CallLog(self.root, self.files, lambda: self.moment, self.fold, self.claim, self.release)

    def claim_name(self) -> str:
        return os.path.join(log.log_directory(self.session, self.root), log.BACKFILL_CLAIM)

    def batch_payload(self) -> Record:
        return {protocol.SESSION_ID: self.session, protocol.TRANSCRIPT_PATH: self.transcript_path}

    def fill(self) -> int | None:
        return log.filled(self.batch_payload(), log=self.log())

    def later(self) -> datetime:
        self.moment += timedelta(seconds=generated.number())
        return self.moment

    def batch(self, *calls: Record) -> int:
        payload = {protocol.SESSION_ID: self.session, protocol.TOOL_CALLS: list(calls)}
        return log.record_batch(payload, log=self.log())

    def complete(self, call: Record) -> bool:
        payload = {
            protocol.SESSION_ID: self.session,
            protocol.TOOL_NAME: call[protocol.TOOL_NAME],
            protocol.TOOL_USE_ID: call[protocol.TOOL_USE_ID],
        }
        return log.record_completion(payload, log=self.log())

    def calls(self) -> list[Record]:
        return log.calls(self.session, log=self.log())

    def exchange(
        self,
        tool_use_id: str,
        response: object,
        stamp: str | None,
        tool_name: str = protocol.ARTIFACT_DATA,
        tool_input: Record | None = None,
    ) -> None:
        use = {
            protocol.TYPE: protocol.TOOL_USE,
            protocol.TOOL_NAME_FIELD: tool_name,
            log.ID: tool_use_id,
            protocol.TOOL_INPUT_FIELD: tool_input or {generated.lowercase_token(): generated.lowercase_token()},
        }
        result = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: tool_use_id, protocol.CONTENT: response}
        self.transcript.append({protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [use]}})
        landed_record: Record = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [result]}}
        if stamp is not None:
            landed_record[protocol.TIMESTAMP] = stamp
        self.transcript.append(landed_record)


def call(tool_name: str = protocol.ARTIFACT_DATA, response: object = None) -> Record:
    return {
        protocol.TOOL_NAME: tool_name,
        protocol.TOOL_INPUT: {generated.lowercase_token(): generated.lowercase_token()},
        protocol.TOOL_USE_ID: generated.lowercase_token(),
        protocol.TOOL_RESPONSE: generated.text() if response is None else response,
    }


def committed() -> str:
    return as_text(written())


def failed_fold(path: str, kind: str, needles: Any, initial: Any, step: Any) -> dict[str, Any]:
    raise LookupError(path)


def test_must_keep_an_artifact_call_with_the_result_the_model_received() -> None:
    bench, kept = Bench(), call(response=committed())
    bench.batch(kept)
    record = json.loads(bench.files.read_text(log.call_file(bench.session, kept[protocol.TOOL_USE_ID], bench.root)))
    assert record == {
        log.ID: kept[protocol.TOOL_USE_ID],
        protocol.TOOL_NAME_FIELD: kept[protocol.TOOL_NAME],
        protocol.TOOL_INPUT_FIELD: kept[protocol.TOOL_INPUT],
        log.RESPONSE: kept[protocol.TOOL_RESPONSE],
        log.AT: bench.moment.isoformat(),
        log.SEQ: log.FIRST_SEQ,
    }


def test_must_read_a_committed_call_back_as_landed() -> None:
    bench, kept = Bench(), call(response=committed())
    bench.batch(kept)
    assert picks.first(bench.calls())[log.IS_ERROR] is False


def test_must_count_a_call_whose_result_is_no_success_shape_as_not_landed() -> None:
    bench = Bench()
    bench.batch(call(response=generated.text()))
    assert picks.first(bench.calls())[log.IS_ERROR] is True


def test_must_count_a_listed_read_as_landed() -> None:
    assert log.landed({log.RESPONSE: listed([(generated.lowercase_token(), {})])})


def test_must_count_a_fetched_document_as_landed() -> None:
    assert log.landed({log.RESPONSE: fetched({})})


def test_must_count_a_read_that_matched_nothing_as_landed() -> None:
    matched: list[str] = []
    assert log.landed({log.RESPONSE: notice(**{artifact_db_calls.DB_COUNT: len(matched)})})


def test_must_judge_the_text_blocks_of_a_content_array() -> None:
    assert log.landed({log.RESPONSE: [*written(), text_block(generated.text())]})


def test_control_a_json_summary_of_no_db_result_is_not_landed() -> None:
    assert not log.landed({log.RESPONSE: json.dumps({generated.lowercase_token(): generated.text()})})


def test_control_a_result_of_no_text_or_list_is_not_landed() -> None:
    assert not log.landed({log.RESPONSE: generated.number()})


def test_control_another_tools_call_is_not_kept() -> None:
    bench = Bench()
    assert (bench.batch(call(generated.uppercase_token())), bench.calls()) == (log.NONE_WRITTEN, [])


def test_control_a_call_with_no_tool_use_id_is_not_kept() -> None:
    bench = Bench()
    assert bench.batch(dict(call(), **{protocol.TOOL_USE_ID: None})) == log.NONE_WRITTEN


def test_control_a_payload_with_no_session_keeps_nothing() -> None:
    bench = Bench()
    payload = {protocol.SESSION_ID: None, protocol.TOOL_CALLS: [call()]}
    assert log.record_batch(payload, log=bench.log()) == log.NONE_WRITTEN


def test_control_a_payload_whose_calls_are_no_list_keeps_nothing() -> None:
    bench = Bench()
    payload = {protocol.SESSION_ID: bench.session, protocol.TOOL_CALLS: generated.text()}
    assert log.record_batch(payload, log=bench.log()) == log.NONE_WRITTEN


def test_must_keep_the_first_record_when_a_batch_is_recorded_again() -> None:
    bench, kept = Bench(), call()
    bench.batch(kept)
    bench.later()
    replayed = dict(kept, **{protocol.TOOL_RESPONSE: generated.text()})
    assert (bench.batch(replayed), picks.first(bench.calls())[log.RESPONSE]) == (
        log.NONE_WRITTEN,
        kept[protocol.TOOL_RESPONSE],
    )


def test_must_read_the_calls_back_in_the_order_they_were_recorded() -> None:
    bench = Bench()
    first, second, third = call(), call(), call(protocol.ARTIFACT)
    bench.batch(first, second)
    bench.later()
    bench.batch(third)
    ids = [record[log.ID] for record in bench.calls()]
    assert ids == [first[protocol.TOOL_USE_ID], second[protocol.TOOL_USE_ID], third[protocol.TOOL_USE_ID]]


def test_must_order_calls_by_their_own_completion_stamp() -> None:
    bench, slow, quick = Bench(), call(), call()
    bench.complete(quick)
    bench.later()
    bench.complete(slow)
    bench.later()
    bench.batch(slow, quick)
    assert [record[log.ID] for record in bench.calls()] == [quick[protocol.TOOL_USE_ID], slow[protocol.TOOL_USE_ID]]


def test_must_read_a_calls_completion_stamp_back() -> None:
    bench, kept = Bench(), call()
    bench.complete(kept)
    stamped = bench.moment
    bench.later()
    bench.batch(kept)
    assert picks.first(bench.calls())[log.COMPLETED_AT] == stamped.isoformat()


def test_control_a_call_with_no_completion_stamp_knows_only_its_batch_time() -> None:
    bench = Bench()
    bench.batch(call())
    assert picks.first(bench.calls())[log.COMPLETED_AT] is None


def test_control_another_tools_completion_is_not_stamped() -> None:
    bench = Bench()
    assert bench.complete(call(generated.uppercase_token())) is False


def test_control_a_completion_with_no_session_is_not_stamped() -> None:
    bench, kept = Bench(), call()
    payload = {protocol.TOOL_NAME: kept[protocol.TOOL_NAME], protocol.TOOL_USE_ID: kept[protocol.TOOL_USE_ID]}
    assert log.record_completion(payload, log=bench.log()) is False


def test_control_a_completion_with_no_tool_use_id_is_not_stamped() -> None:
    bench = Bench()
    payload = {protocol.SESSION_ID: bench.session, protocol.TOOL_NAME: protocol.ARTIFACT}
    assert log.record_completion(payload, log=bench.log()) is False


def test_must_skip_a_record_that_does_not_parse() -> None:
    bench = Bench()
    folder = log.log_directory(bench.session, bench.root)
    bench.files.write_text(os.path.join(folder, generated.file_name(session_home.JSON_SUFFIX)), generated.text())
    assert bench.calls() == []


def test_must_read_the_log_once_while_its_folder_is_unchanged() -> None:
    bench, kept = Bench(), call()
    bench.batch(kept)
    first = bench.calls()
    path = log.call_file(bench.session, kept[protocol.TOOL_USE_ID], bench.root)
    bench.files.write_text(path, json.dumps({log.ID: generated.lowercase_token()}))
    assert bench.calls() == first


def test_control_a_session_with_no_log_has_no_calls() -> None:
    assert Bench().calls() == []


def test_must_spell_an_unsafe_session_id_safely() -> None:
    root, first, second = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    expected = os.path.join(root, log.LOG_FOLDER, first + safe_names.SAFE_REPLACEMENT + second)
    assert log.log_directory(first + os.sep + second, root) == expected


def test_must_read_the_session_from_a_transcripts_file_name() -> None:
    session = generated.session_id()
    path = os.path.join(generated.lowercase_token(), session + protocol.TRANSCRIPT_SUFFIX)
    assert log.session_of(path) == session


def test_control_a_file_that_is_no_transcript_names_no_session() -> None:
    assert log.session_of(generated.file_name(session_home.JSON_SUFFIX)) is None


def test_control_no_transcript_path_names_no_session() -> None:
    assert log.session_of(None) is None


def test_must_backfill_every_artifact_call_stamped_with_its_results_time() -> None:
    bench = Bench()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    first_at, second_at = bench.moment.isoformat(), bench.later().isoformat()
    bench.exchange(first, committed(), first_at)
    bench.exchange(second, committed(), second_at)
    log.backfill(bench.transcript_path, log=bench.log())
    assert [(record[log.ID], record[log.COMPLETED_AT]) for record in bench.calls()] == [
        (first, first_at),
        (second, second_at),
    ]


def test_must_count_the_calls_a_backfill_wrote() -> None:
    bench = Bench()
    bench.exchange(generated.lowercase_token(), committed(), bench.moment.isoformat())
    bench.exchange(generated.lowercase_token(), committed(), bench.later().isoformat())
    assert log.backfill(bench.transcript_path, log=bench.log()) == len(bench.calls())


def test_must_ask_the_fold_for_the_artifact_needles() -> None:
    bench = Bench()
    log.backfill(bench.transcript_path, log=bench.log())
    assert bench.asked == [(bench.transcript_path, log.BACKFILL_KIND, log.BACKFILL_NEEDLES)]


def test_must_mark_the_log_complete_at_the_transcripts_size() -> None:
    bench = Bench()
    log.backfill(bench.transcript_path, log=bench.log())
    marker = os.path.join(log.log_directory(bench.session, bench.root), log.COMPLETE_MARKER)
    assert json.loads(bench.files.read_text(marker)) == {
        log.OFFSET: bench.files.size(bench.transcript_path),
        log.AT: bench.moment.isoformat(),
    }


def test_must_read_a_backfilled_log_as_complete() -> None:
    bench = Bench()
    log.backfill(bench.transcript_path, log=bench.log())
    assert log.is_complete(bench.session, log=bench.log())


def test_control_a_backfill_keeps_the_record_and_stamp_the_hook_already_wrote() -> None:
    bench, kept = Bench(), call(response=committed())
    bench.complete(kept)
    stamped = bench.moment.isoformat()
    bench.batch(kept)
    bench.exchange(kept[protocol.TOOL_USE_ID], committed(), bench.later().isoformat())
    assert (log.backfill(bench.transcript_path, log=bench.log()), picks.first(bench.calls())[log.COMPLETED_AT]) == (
        log.NONE_WRITTEN,
        stamped,
    )


def test_must_backfill_a_request_copys_result_with_no_completion_stamp() -> None:
    bench, copied = Bench(), generated.lowercase_token()
    bench.exchange(copied, committed(), None)
    log.backfill(bench.transcript_path, log=bench.log())
    [record] = bench.calls()
    assert (record[log.ID], record[log.COMPLETED_AT], record[log.IS_ERROR]) == (copied, None, False)


def test_must_time_a_request_copy_by_the_newest_stamp_seen_before_it() -> None:
    bench, copied = Bench(), generated.lowercase_token()
    seen = bench.moment.isoformat()
    bench.transcript.append({protocol.TYPE: protocol.USER, protocol.TIMESTAMP: seen})
    bench.exchange(copied, committed(), None)
    log.backfill(bench.transcript_path, log=bench.log())
    assert picks.first(bench.calls())[log.AT] == seen


def test_control_a_call_with_no_result_is_not_backfilled() -> None:
    bench = Bench()
    bench.exchange(generated.lowercase_token(), committed(), bench.moment.isoformat())
    bench.transcript.pop()
    assert log.backfill(bench.transcript_path, log=bench.log()) == log.NONE_WRITTEN


def test_control_a_backfill_of_a_file_that_is_no_transcript_writes_nothing() -> None:
    bench = Bench()
    path = os.path.join(bench.files.temp, generated.file_name(session_home.JSON_SUFFIX))
    bench.files.write_text(path, generated.text())
    assert (log.backfill(path, log=bench.log()), bench.asked) == (log.NONE_WRITTEN, [])


def test_control_a_backfill_of_a_missing_transcript_writes_nothing() -> None:
    bench = Bench()
    missing = os.path.join(bench.files.temp, generated.session_id() + protocol.TRANSCRIPT_SUFFIX)
    assert (log.backfill(missing, log=bench.log()), bench.asked) == (log.NONE_WRITTEN, [])


def test_control_a_log_no_backfill_ran_for_is_not_complete() -> None:
    bench = Bench()
    assert log.is_complete(bench.session, log=bench.log()) is False


def test_control_no_session_is_never_complete() -> None:
    assert log.is_complete(None, log=Bench().log()) is False


def test_must_fill_an_incomplete_log_from_the_transcript_and_mark_it_complete() -> None:
    bench, copied = Bench(), generated.lowercase_token()
    bench.exchange(copied, committed(), bench.moment.isoformat())
    bench.fill()
    assert ([record[log.ID] for record in bench.calls()], log.is_complete(bench.session, log=bench.log())) == (
        [copied],
        True,
    )


def test_must_count_the_calls_a_fill_wrote() -> None:
    bench = Bench()
    bench.exchange(generated.lowercase_token(), committed(), bench.moment.isoformat())
    assert bench.fill() == len(bench.calls())


def test_must_release_the_claim_a_fill_took() -> None:
    bench = Bench()
    bench.fill()
    assert ([name for name, _ in bench.released], bench.held) == ([bench.claim_name()], {})


def test_must_release_the_claim_when_a_fill_fails() -> None:
    bench = Bench()
    failing = log.CallLog(bench.root, bench.files, lambda: bench.moment, failed_fold, bench.claim, bench.release)
    payload = bench.batch_payload()
    with pytest.raises(LookupError):
        log.filled(payload, log=failing)
    assert bench.held == {}


def test_control_a_complete_log_is_not_filled_again() -> None:
    bench = Bench()
    bench.fill()
    bench.asked.clear()
    assert (bench.fill(), bench.asked) == (None, [])


def test_control_a_log_another_process_is_filling_is_left_to_it() -> None:
    bench = Bench()
    bench.held[bench.claim_name()] = generated.lowercase_token()
    assert (bench.fill(), bench.asked, log.is_complete(bench.session, log=bench.log())) == (None, [], False)


def test_control_a_batch_with_no_transcript_fills_nothing() -> None:
    bench = Bench()
    payload = {protocol.SESSION_ID: bench.session}
    assert (log.filled(payload, log=bench.log()), bench.asked) == (None, [])


def test_control_a_batch_whose_transcript_names_no_session_fills_nothing() -> None:
    bench = Bench()
    payload = {protocol.TRANSCRIPT_PATH: os.path.join(bench.files.temp, generated.file_name(session_home.JSON_SUFFIX))}
    assert (log.filled(payload, log=bench.log()), bench.asked) == (None, [])


def test_must_print_one_line_per_transcript_backfilled() -> None:
    bench = Bench()
    bench.exchange(generated.lowercase_token(), committed(), bench.moment.isoformat())
    assert log.run_backfill([bench.transcript_path], bench.log()) == (
        exit_codes.SUCCEEDED,
        [log.WRITTEN.format(path=bench.transcript_path, written=len(bench.calls()))],
    )


def test_must_print_the_usage_when_no_transcript_is_named() -> None:
    assert log.run_backfill([], Bench().log()) == (log.USAGE_EXIT, [log.USAGE])


def test_must_give_a_logged_call_the_transcripts_tool_use_shape() -> None:
    record = {
        log.ID: generated.lowercase_token(),
        protocol.TOOL_NAME_FIELD: protocol.ARTIFACT,
        protocol.TOOL_INPUT_FIELD: generated.text(),
    }
    assert log.tool_use_part(record) == {protocol.TYPE: protocol.TOOL_USE, **record}


def test_must_backfill_a_db_tool_call_in_the_form_the_hooks_judge() -> None:
    bench, tool_use_id, slug = Bench(), generated.lowercase_token(), generated.lowercase_token()
    path = protocol.DB_PATH_SEPARATOR.join((generated.lowercase_token(), generated.lowercase_token()))
    tool_input = {
        protocol.DB_SLUG: slug,
        protocol.DB_OPS: [{protocol.WRITE_OP: protocol.ARTIFACT_SET, protocol.DB_PATH: path}],
    }
    bench.exchange(tool_use_id, written(), bench.moment.isoformat(), protocol.DB_WRITE, tool_input)
    log.backfill(bench.transcript_path, log=bench.log())
    logged = picks.first(bench.calls())
    assert (logged[protocol.TOOL_NAME_FIELD], logged[protocol.TOOL_INPUT_FIELD][protocol.ARTIFACT_URL]) == (
        protocol.ARTIFACT_DATA,
        protocol.ARTIFACT_PAGE_URL + slug,
    )


def test_must_order_a_call_with_no_moment_before_one_with_a_moment() -> None:
    timed = {log.AT: generated.text(), log.SEQ: generated.number()}
    untimed = {log.SEQ: generated.number()}
    rows: list[dict[str, Any]] = [timed, untimed]
    assert sorted(rows, key=log.call_order) == [untimed, timed]
