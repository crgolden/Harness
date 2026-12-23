import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import declaration_fields, goal_clear, parking_lot_fields
from harness.hooks import declared_items as items
from harness.hooks import declared_verdicts as verdicts
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, text_lines, utc_marks
from harness.testing import generated
from harness.transcripts import handle
from tests import picks, words
from tests.fakes import FakeFiles, fake_adapters
from tests.transcripts import transcript_fixtures

type Record = dict[str, Any]


class Bench:
    def __init__(self, transcribed: bool = True) -> None:
        self.files = FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.session = generated.session_id()
        self.config = words.folder(words.word())
        self.project = os.path.join(self.config, protocol.PROJECTS_FOLDER, generated.lowercase_token())
        self.moment = datetime.fromtimestamp(generated.number(), UTC)
        if transcribed:
            self.transcript([], self.session)

    def audits(self) -> items.Audits:
        adapters = fake_adapters(files=self.files, environ={protocol.CONFIG_DIR_ENV: self.config})
        return items.process_audits(adapters, self.root)

    def path(self, token: str) -> handle.Session:
        return transcript_fixtures.placed(self.project, token)

    def published(self, token: str, since: datetime) -> list[str]:
        own = self.path(self.session)
        return [call.id for call in items.timed_publishes([token], own, since, self.audits())]

    def since(self, token: str, since: str | None) -> list[tuple[str, str]]:
        return items.messages_since(self.path(token), text_lines.FILE_START, since, self.audits())

    def later(self) -> str:
        self.moment += timedelta(seconds=generated.number())
        return self.moment.isoformat()

    def folder(self) -> str:
        return os.path.join(self.root, self.session)

    def write_rows(self, name: str, rows: list[Record]) -> str:
        path = os.path.join(self.folder(), name)
        self.files.write_text(path, "".join(json.dumps(row) + text_lines.LINE_END for row in rows))
        return path

    def transcript(self, records: list[Record], token: str | None = None, folder: str | None = None) -> str:
        named = token or generated.session_id()
        lines = "".join(json.dumps(record, separators=(",", ":")) + text_lines.LINE_END for record in records)
        transcript_fixtures.written(self.files, folder or self.project, lines, named)
        return named

    def message(self, message_id: str | None, stamp: str | None) -> Record:
        record: Record = {
            protocol.TYPE: protocol.USER,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
            protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: generated.text()},
        }
        if message_id is not None:
            record[protocol.UUID] = message_id
        if stamp is not None:
            record[protocol.TIMESTAMP] = stamp
        return record

    def state(self, token: str, offset: int, page_url: str | None = None) -> None:
        state: Record = {items.FILES: {token: {goal_clear.MARKER_OFFSET: offset}}}
        if page_url is not None:
            state[items.PAGE_URL] = page_url
        self.files.write_text(os.path.join(self.folder(), parking_lot_fields.STATE_FILE), json.dumps(state))

    def unrecorded(self) -> list[str]:
        return items.unrecorded_messages(self.session, audits=self.audits())

    def stale(self) -> datetime | None:
        return items.stale_page(self.session, audits=self.audits())


def verdict(message_id: str, status: str, evidence: str | None = None, at: str | None = None) -> Record:
    row: Record = {protocol.BLOCK_ID: message_id, items.STATUS: status}
    if evidence is not None:
        row[items.EVIDENCE] = evidence
    if at is not None:
        row[items.AT] = at
    return row


def cataloged(message_id: str, stamp: str) -> Record:
    return {protocol.BLOCK_ID: message_id, items.TS: stamp}


def item_text() -> str:
    return " ".join(generated.lowercase_token() for _ in range(verdicts.DECLARED_ITEM_WORDS + generated.count()))


def quoted(item: str) -> str:
    window = " ".join(item.split()[: verdicts.DECLARED_ITEM_WORDS])
    return generated.text() + generated.blank() + window + generated.blank() + generated.text()


def declaration(item: str, done: bool = False) -> Record:
    entry = {declaration_fields.ITEM: item, declaration_fields.DONE: done}
    return {declaration_fields.REPOS: {generated.repo_name(): [entry]}}


def parked_question() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def publish(stamp: str | None, arguments: Record, call_id: str | None = None) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call_id or generated.lowercase_token(),
        protocol.TOOL_NAME_FIELD: protocol.ARTIFACT,
        protocol.TOOL_INPUT_FIELD: arguments,
    }
    record: Record = {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}
    if stamp is not None:
        record[protocol.TIMESTAMP] = stamp
    return record


def failed(call_id: str, stamp: str) -> Record:
    part = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: call_id, protocol.IS_ERROR: True}
    return {protocol.TYPE: protocol.USER, protocol.TIMESTAMP: stamp, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def published_bench(records_of: Any) -> Bench:
    bench, url = Bench(), generated.host()
    before = bench.moment.isoformat()
    bench.write_rows(
        claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.ADDRESSED, at=bench.later())]
    )
    bench.state(bench.transcript(records_of(bench, url, before)), text_lines.FILE_START, url)
    return bench


def test_must_spell_the_verdicts_path_under_the_session_folder() -> None:
    root, session = generated.lowercase_token(), generated.session_id()
    assert items.audit_verdicts_path(session, root) == os.path.join(root, session, claude_temp.AUDIT_VERDICTS)


def test_must_spell_the_swept_marker_beside_the_session_folder() -> None:
    root, session = generated.lowercase_token(), generated.session_id()
    assert items.swept_marker_path(session, root) == os.path.join(root, session + goal_clear.SWEPT_JSON)


def test_must_keep_the_latest_row_for_a_message() -> None:
    bench, message = Bench(), generated.lowercase_token()
    latest = verdict(message, verdicts.ADDRESSED, generated.text())
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(message, verdicts.OUTSTANDING), latest])
    assert items.latest_verdicts(path, bench.files) == {message: latest}


def test_must_read_a_status_the_audit_does_not_record_as_outstanding() -> None:
    bench, message = Bench(), generated.lowercase_token()
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(message, generated.lowercase_token())])
    assert items.latest_verdicts(path, bench.files)[message][items.STATUS] == verdicts.OUTSTANDING


def test_control_a_recorded_status_keeps_its_value() -> None:
    bench, message = Bench(), generated.lowercase_token()
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(message, verdicts.NO_ACTION)])
    assert items.latest_verdicts(path, bench.files)[message][items.STATUS] == verdicts.NO_ACTION


def test_must_pass_over_a_row_with_no_message_id() -> None:
    bench = Bench()
    path = bench.write_rows(
        claude_temp.AUDIT_VERDICTS, [{protocol.BLOCK_ID: generated.number(), items.STATUS: verdicts.ADDRESSED}]
    )
    assert items.latest_verdicts(path, bench.files) == {}


def test_must_pass_over_a_line_that_is_no_object() -> None:
    rows = [
        generated.text(),
        json.dumps([generated.lowercase_token()]),
        json.dumps({protocol.BLOCK_ID: generated.text()}),
    ]
    assert items.object_rows(rows) == [json.loads(picks.last(rows))]


def test_control_a_session_never_audited_has_no_verdicts() -> None:
    bench = Bench()
    assert items.latest_verdicts(os.path.join(bench.folder(), claude_temp.AUDIT_VERDICTS), bench.files) == {}


def test_must_read_a_jsonl_file_that_cannot_be_read_as_none() -> None:
    bench = Bench()
    assert items.read_jsonl(os.path.join(bench.folder(), claude_temp.MESSAGES_JSONL), bench.files) is None


def test_must_name_a_message_by_its_uuid_and_time() -> None:
    bench, message = Bench(), generated.lowercase_token()
    stamp = bench.later()
    assert bench.since(bench.transcript([bench.message(message, stamp)]), None) == [(stamp, message)]


def test_must_leave_out_a_message_at_or_before_the_time_given() -> None:
    bench = Bench()
    first = bench.later()
    second, message = bench.later(), generated.lowercase_token()
    token = bench.transcript([bench.message(generated.lowercase_token(), first), bench.message(message, second)])
    assert bench.since(token, first) == [(second, message)]


def test_control_a_record_the_audit_calls_no_message_is_left_out() -> None:
    bench = Bench()
    record = bench.message(generated.lowercase_token(), bench.later())
    record[protocol.ORIGIN] = {protocol.ORIGIN_KIND: protocol.PEER}
    assert bench.since(bench.transcript([record]), None) == []


def test_must_leave_out_a_message_with_no_time() -> None:
    bench = Bench()
    assert bench.since(bench.transcript([bench.message(generated.lowercase_token(), None)]), None) == []


def test_must_leave_out_a_message_with_no_id() -> None:
    bench = Bench()
    assert bench.since(bench.transcript([bench.message(None, bench.later())]), None) == []


def test_control_a_transcript_that_cannot_be_read_names_no_message() -> None:
    assert Bench().since(generated.session_id(), None) == []


def test_must_owe_a_verdict_for_a_cataloged_message_that_is_not_the_newest() -> None:
    bench = Bench()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    bench.write_rows(claude_temp.MESSAGES_JSONL, [cataloged(first, bench.later()), cataloged(second, bench.later())])
    bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(second, verdicts.NO_ACTION)])
    assert bench.unrecorded() == [first]


def test_control_the_newest_message_owes_no_verdict() -> None:
    bench = Bench()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    bench.write_rows(claude_temp.MESSAGES_JSONL, [cataloged(first, bench.later()), cataloged(second, bench.later())])
    bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(first, verdicts.NO_ACTION)])
    assert bench.unrecorded() == []


def test_must_owe_a_verdict_for_the_old_newest_once_messages_follow_the_sync() -> None:
    bench = Bench()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    third, fourth = generated.lowercase_token(), generated.lowercase_token()
    bench.write_rows(claude_temp.MESSAGES_JSONL, [cataloged(first, bench.later()), cataloged(second, bench.later())])
    bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(first, verdicts.NO_ACTION)])
    bench.state(
        bench.transcript([bench.message(third, bench.later()), bench.message(fourth, bench.later())]),
        text_lines.FILE_START,
    )
    assert bench.unrecorded() == [second, third]


def test_control_a_message_before_the_synced_offset_is_no_later_message() -> None:
    bench = Bench()
    first, second, synced = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    bench.write_rows(claude_temp.MESSAGES_JSONL, [cataloged(first, bench.later()), cataloged(second, bench.later())])
    bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(first, verdicts.NO_ACTION)])
    record = bench.message(synced, bench.later())
    token = bench.transcript([record])
    bench.state(token, transcript_fixtures.size(bench.files, bench.path(token)))
    assert bench.unrecorded() == []


def test_must_read_a_synced_transcript_that_is_gone_as_holding_no_later_message() -> None:
    bench = Bench()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    bench.write_rows(claude_temp.MESSAGES_JSONL, [cataloged(first, bench.later()), cataloged(second, bench.later())])
    bench.state(generated.session_id(), text_lines.FILE_START)
    assert bench.unrecorded() == [first]


def test_control_a_session_with_no_catalog_and_no_sweep_owes_nothing() -> None:
    assert Bench().unrecorded() == []


def swept(bench: Bench, records: list[Record], offset: int, cleared: str) -> None:
    bench.transcript(records, bench.session)
    marker = {goal_clear.MARKER_OFFSET: offset, goal_clear.MARKER_CLEARED_AT: cleared}
    bench.files.write_text(items.swept_marker_path(bench.session, bench.root), json.dumps(marker))


def test_must_owe_a_verdict_for_every_message_since_a_sweep_but_the_newest() -> None:
    bench = Bench()
    before = bench.message(generated.lowercase_token(), bench.later())
    cleared = bench.later()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    earlier = [bench.message(first, bench.later()), bench.message(second, bench.later())]
    newest = bench.message(generated.lowercase_token(), bench.later())
    swept(bench, [before, *earlier, newest], text_lines.FILE_START, cleared)
    assert bench.unrecorded() == [first, second]


def test_control_a_sweep_followed_only_by_the_newest_message_owes_nothing() -> None:
    bench = Bench()
    before = bench.message(generated.lowercase_token(), bench.later())
    cleared = bench.later()
    swept(bench, [before, bench.message(generated.lowercase_token(), bench.later())], text_lines.FILE_START, cleared)
    assert bench.unrecorded() == []


def test_must_read_a_swept_transcript_from_the_marker_offset() -> None:
    bench = Bench()
    cleared = bench.later()
    skipped = bench.message(generated.lowercase_token(), bench.later())
    first, second = generated.lowercase_token(), generated.lowercase_token()
    records = [skipped, bench.message(first, bench.later()), bench.message(second, bench.later())]
    swept(bench, records, len(json.dumps(skipped, separators=(",", ":")) + text_lines.LINE_END), cleared)
    assert bench.unrecorded() == [first]


def test_control_a_sweep_of_a_session_no_project_folder_holds_owes_nothing() -> None:
    bench = Bench(transcribed=False)
    owed = bench.message(generated.lowercase_token(), bench.later())
    newest = bench.message(generated.lowercase_token(), bench.later())
    bench.transcript([owed, newest], bench.session, folder=words.folder(words.word()))
    bench.files.write_text(items.swept_marker_path(bench.session, bench.root), json.dumps({}))
    assert bench.unrecorded() == []


def test_must_read_a_page_older_than_the_newest_verdict_as_stale() -> None:
    bench = published_bench(lambda bench, url, before: [publish(before, {items.URL: url})])
    assert bench.stale() == bench.moment


def test_control_a_publish_after_the_newest_verdict_leaves_the_page_current() -> None:
    bench = published_bench(lambda bench, url, at: [publish(bench.later(), {items.URL: url})])
    assert bench.stale() is None


def test_must_count_a_publish_of_the_page_file_as_one_to_its_url() -> None:
    def records(bench: Bench, url: str, at: str) -> list[Record]:
        page = os.path.join(bench.folder(), items.AUDIT_PAGE_NAME)
        return [publish(bench.later(), {protocol.FILE_PATH: page})]

    assert published_bench(records).stale() is None


def test_must_count_a_publish_that_errored_as_none() -> None:
    def records(bench: Bench, url: str, at: str) -> list[Record]:
        call = generated.lowercase_token()
        return [publish(bench.later(), {items.URL: url}, call), failed(call, bench.later())]

    assert published_bench(records).stale() is not None


def test_must_count_a_publish_of_another_file_as_none() -> None:
    def records(bench: Bench, url: str, at: str) -> list[Record]:
        other = os.path.join(bench.folder(), generated.file_name(items.AUDIT_PAGE_NAME))
        return [publish(bench.later(), {protocol.FILE_PATH: other})]

    assert published_bench(records).stale() is not None


def test_must_count_an_asset_upload_as_no_publish() -> None:
    assert (
        published_bench(
            lambda bench, url, at: [publish(bench.later(), {items.URL: url, protocol.ARTIFACT_ASSET: True})]
        ).stale()
        is not None
    )


def test_must_count_another_action_as_no_publish() -> None:
    action = generated.lowercase_token()
    bench = published_bench(lambda bench, url, at: [publish(bench.later(), {items.URL: url, items.ACTION: action})])
    assert bench.stale() is not None


def test_must_skip_a_request_copy_with_no_timestamp() -> None:
    assert published_bench(lambda bench, url, at: [publish(None, {items.URL: url})]).stale() is not None


def test_must_skip_a_chain_token_naming_a_transcript_outside_the_sessions_project_folder() -> None:
    bench, url, beside = Bench(), generated.host(), generated.lowercase_token()
    at = bench.later()
    bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.ADDRESSED, at=at)])
    outside = os.path.join(os.path.dirname(bench.project), beside)
    token = bench.transcript([publish(bench.later(), {items.URL: url})], folder=outside)
    bench.state(os.path.join(os.pardir, beside, token), text_lines.FILE_START, url)
    assert bench.stale() is not None


def test_control_a_page_never_published_is_never_stale() -> None:
    bench = Bench()
    bench.write_rows(
        claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.ADDRESSED, at=bench.later())]
    )
    bench.state(bench.transcript([]), text_lines.FILE_START)
    assert bench.stale() is None


def test_control_a_page_with_no_timed_verdict_is_never_stale() -> None:
    bench = Bench()
    bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.ADDRESSED)])
    bench.state(bench.transcript([]), text_lines.FILE_START, generated.host())
    assert bench.stale() is None


def test_must_read_the_publishes_at_or_after_a_time_in_order() -> None:
    bench = Bench()
    old = publish(bench.later(), {items.URL: generated.host()})
    since = bench.moment + timedelta.resolution
    kept = [generated.lowercase_token(), generated.lowercase_token()]
    later = [publish(bench.later(), {items.URL: generated.host()}, call_id) for call_id in kept]
    assert bench.published(bench.transcript([old, *later]), since) == kept


def test_control_a_record_making_no_artifact_call_is_no_publish() -> None:
    bench = Bench()
    since = bench.moment
    message = bench.message(generated.lowercase_token(), bench.later())
    assert bench.published(bench.transcript([message]), since) == []


def test_control_a_missing_transcript_holds_no_publishes() -> None:
    bench = Bench()
    assert bench.published(generated.session_id(), bench.moment) == []


def test_must_parse_a_transcripts_zulu_spelling() -> None:
    moment = datetime.fromtimestamp(generated.number(), UTC)
    assert items.parse_time(moment.isoformat().replace(utc_marks.UTC_OFFSET, utc_marks.ZULU)) == moment


def test_must_read_a_time_with_no_zone_as_utc() -> None:
    moment = datetime.fromtimestamp(generated.number(), UTC)
    assert items.parse_time(moment.replace(tzinfo=None).isoformat()) == moment


def test_control_an_unreadable_time_parses_as_none() -> None:
    assert items.parse_time(generated.text()) is None


def test_must_list_an_open_verdict_naming_no_open_item() -> None:
    bench, message = Bench(), generated.lowercase_token()
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(message, verdicts.OUTSTANDING, generated.text())])
    assert items.undeclared_open_rows(declaration(item_text()), path, bench.files) == [(message, verdicts.OUTSTANDING)]


def test_control_an_open_verdict_naming_an_open_item_is_declared() -> None:
    bench, item = Bench(), item_text()
    path = bench.write_rows(
        claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.OUTSTANDING, quoted(item))]
    )
    assert items.undeclared_open_rows(declaration(item), path, bench.files) == []


def test_must_list_a_verdict_naming_an_item_once_it_is_done() -> None:
    bench, item, message = Bench(), item_text(), generated.lowercase_token()
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(message, verdicts.OUTSTANDING, quoted(item))])
    assert items.undeclared_open_rows(declaration(item, True), path, bench.files) == [(message, verdicts.OUTSTANDING)]


def test_control_a_verdict_quoting_an_open_standing_item_is_declared() -> None:
    bench, item = Bench(), item_text()
    data = {declaration_fields.STANDING: [{declaration_fields.ITEM: item, declaration_fields.DONE: False}]}
    path = bench.write_rows(
        claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.OUTSTANDING, quoted(item))]
    )
    assert items.undeclared_open_rows(data, path, bench.files) == []


def test_control_a_needs_operator_verdict_naming_a_parked_question_is_held_by_it() -> None:
    bench = Bench()
    evidence = generated.text() + generated.blank() + parked_question()
    path = bench.write_rows(
        claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.NEEDS_OPERATOR, evidence)]
    )
    assert items.undeclared_open_rows(declaration(item_text()), path, bench.files) == []


def test_must_list_a_needs_operator_verdict_naming_no_question() -> None:
    bench, message = Bench(), generated.lowercase_token()
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(message, verdicts.NEEDS_OPERATOR, generated.text())])
    expected = [(message, verdicts.NEEDS_OPERATOR)]
    assert items.undeclared_open_rows(declaration(item_text()), path, bench.files) == expected


def test_must_list_an_outstanding_verdict_naming_a_question() -> None:
    bench, message = Bench(), generated.lowercase_token()
    evidence = generated.text() + generated.blank() + parked_question()
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(message, verdicts.OUTSTANDING, evidence)])
    assert items.undeclared_open_rows(declaration(item_text()), path, bench.files) == [(message, verdicts.OUTSTANDING)]


def test_control_a_closed_verdict_is_never_listed() -> None:
    bench = Bench()
    path = bench.write_rows(claude_temp.AUDIT_VERDICTS, [verdict(generated.lowercase_token(), verdicts.STALE_EVIDENCE)])
    assert items.undeclared_open_rows(declaration(item_text()), path, bench.files) == []
