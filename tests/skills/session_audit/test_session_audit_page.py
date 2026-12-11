import json
import os
from typing import Any

from harness.hooks import declared_verdicts, parking_lot_fields, stop_tokens
from harness.shared import claude_code_protocol, exit_codes, page_markup, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests import picks
from tests.skills.session_audit.bench import Bench, refused_stop, said, typed, uid, words
from tests.words import drive

LOWEST_WIDE, HIGHEST_WIDE = 0x100, 0x2000
TAG_OPEN, TAG_CLOSE = "<", ">"


def payload(page: str) -> str:
    _, _, after = page.partition(audit.DATA_OPEN)
    body, _, _ = after.partition(audit.DATA_CLOSE)
    return body


class Paged:
    def __init__(self) -> None:
        self.bench = Bench()
        self.ask, self.closed, self.left = uid(), uid(), uid()
        tag = generated.lowercase_token()
        self.markup = f"{words()} {audit.DATA_CLOSE}<{tag}>{words()}</{tag}>"
        asked = words() + stop_tokens.QUESTION_MARK
        self.times = generated.count()
        repeats = [record for _ in range(self.times) for record in (said(uid(), asked), refused_stop())]
        self.typed_ids = (self.ask, self.closed, self.left)
        self.closed_ids, self.unexamined = (self.closed,), (self.ask, self.left)
        self.cache, _ = self.bench.synced(
            typed(self.ask, self.markup),
            *repeats,
            typed(self.closed, words()),
            typed(self.left, words()),
        )
        audit.record_verdict(
            self.cache, self.closed, declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS), []
        )

    def page(self) -> str:
        return audit.render_page(audit.page_data(self.cache))

    def run(self, *arguments: str) -> audit.Outcome:
        return self.bench.session_options(audit.PAGE_COMMAND, *arguments)

    def close_all(self) -> None:
        for message in (self.ask, self.left):
            audit.record_verdict(
                self.cache, message, declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS), []
            )

    def page_file(self) -> str:
        return os.path.join(self.cache.dir, audit.PAGE_FILE)


def embedded_ids(data: dict[str, Any]) -> list[str]:
    return [m[claude_code_protocol.BLOCK_ID] for m in data[audit.MESSAGES_FIELD]]


def repeat_shape(data: dict[str, Any]) -> tuple[list[int], int, list[int]]:
    return (
        [q[audit.COUNT_FIELD] for q in data[audit.QUESTIONS_FIELD]],
        data[audit.QUESTION_TOTAL_FIELD],
        [len(s) for s in data[audit.STREAKS_FIELD]],
    )


def test_must_count_a_closed_message_but_never_embed_it() -> None:
    seen = Paged()
    data = audit.page_data(seen.cache)
    shape = (data[audit.TOTAL_FIELD], data[audit.COUNTS_FIELD][audit.CLOSED_GROUP], embedded_ids(data))
    assert shape == (len(seen.typed_ids), len(seen.closed_ids), [audit.short_id(seen.ask), audit.short_id(seen.left)])


def test_control_an_open_message_is_embedded_by_its_short_id() -> None:
    seen = Paged()
    ids = [m[claude_code_protocol.BLOCK_ID] for m in audit.page_data(seen.cache)[audit.MESSAGES_FIELD]]
    assert ids == [audit.short_id(seen.ask), audit.short_id(seen.left)]


def test_must_escape_transcript_text_so_it_cannot_close_the_data_block() -> None:
    page = Paged().page()
    body = payload(page)
    shape = (page.count(audit.DATA_CLOSE), TAG_OPEN in body, TAG_CLOSE in body)
    assert shape == (audit.PAGE_TEMPLATE.count(audit.DATA_CLOSE), False, False)


def test_must_carry_the_transcript_text_whole_in_the_data_block() -> None:
    seen = Paged()
    texts = [m[claude_code_protocol.TEXT] for m in json.loads(payload(seen.page()))[audit.MESSAGES_FIELD]]
    assert seen.markup in texts


def test_must_carry_the_repeated_question_and_its_run_of_stops() -> None:
    seen = Paged()
    assert repeat_shape(audit.page_data(seen.cache)) == ([seen.times], seen.times, [seen.times])


def test_must_name_the_page_for_its_session() -> None:
    seen = Paged()
    title = audit.PAGE_TITLE.format(session=seen.bench.session[: audit.TITLE_ID_WIDTH])
    assert audit.TITLE_OPEN + title + audit.TITLE_CLOSE in seen.page()


def test_must_carry_no_document_skeleton() -> None:
    lower = Paged().page().lower()
    assert [tag for tag in page_markup.SKELETON_MARKS if tag in lower] == []


def test_must_keep_non_ascii_text_literal() -> None:
    text = chr(generated.number(LOWEST_WIDE, HIGHEST_WIDE)) + generated.lowercase_token()
    assert text in audit.render_page({audit.SESSION_FIELD: uid(), words(): text})


def test_must_put_a_nested_key_on_its_own_line_one_space_deeper() -> None:
    key, value = generated.lowercase_token(), generated.lowercase_token()
    page = audit.render_page({audit.SESSION_FIELD: uid(), words(): {key: value}})
    assert f'{text_lines.LINE_END}  "{key}": "{value}"' in page


def test_must_refuse_the_page_while_a_message_has_no_verdict_and_reconcile_has_not_matched() -> None:
    seen = Paged()
    unexamined = audit.UNEXAMINED_LEFT.format(count=len(seen.unexamined))
    missing = audit.PROBLEM_SEPARATOR.join([unexamined, audit.NOT_RECONCILED])
    outcome = seen.run()
    assert (outcome.code, outcome.lines, seen.bench.files.is_file(seen.page_file())) == (
        exit_codes.FAILED,
        [audit.PAGE_NOT_WRITTEN.format(missing=missing)],
        False,
    )


def test_must_refuse_an_examined_audit_until_reconcile_has_matched() -> None:
    seen = Paged()
    seen.close_all()
    assert seen.run().lines == [audit.PAGE_NOT_WRITTEN.format(missing=audit.NOT_RECONCILED)]


def test_must_write_the_page_into_the_session_cache_and_say_it_is_unpublished() -> None:
    seen = Paged()
    seen.close_all()
    audit.reconcile(seen.cache)
    outcome = seen.run()
    written = seen.bench.files.read_text(seen.page_file())
    assert (outcome.code, outcome.lines, written) == (
        exit_codes.SUCCEEDED,
        [audit.PAGE_LINE.format(path=seen.page_file()), audit.NOT_PUBLISHED],
        seen.page(),
    )


def test_must_write_the_page_where_out_names() -> None:
    seen = Paged()
    seen.close_all()
    audit.reconcile(seen.cache)
    out = os.path.join(seen.bench.scratch_folder, generated.file_name(generated.extension()))
    outcome = seen.run(audit.OUT_FLAG, out)
    assert (picks.first(outcome.lines), seen.bench.files.is_file(out)) == (audit.PAGE_LINE.format(path=out), True)


def test_must_record_a_page_url_and_offer_it_on_the_next_run() -> None:
    seen = Paged()
    seen.close_all()
    audit.reconcile(seen.cache)
    url = generated.url(generated.host(), generated.lowercase_token())
    recorded = seen.run(audit.RECORD_URL_FLAG, url)
    assert (recorded.lines, picks.last(seen.run().lines)) == (
        [audit.RECORDED_URL.format(url=url)],
        audit.PUBLISHED_BEFORE.format(url=url),
    )


def profile_path(*parts: str) -> str:
    return os.path.join(drive(), audit.PROFILES_FOLDER, generated.lowercase_token(), *parts)


def test_must_spell_a_profile_path_portably() -> None:
    rest = os.path.join(audit.CONFIG_FOLDER, generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX))
    assert audit.portable(profile_path(rest)) == os.path.join(audit.PROFILE_TOKEN, rest)


def test_control_a_portable_path_is_kept() -> None:
    path = os.path.join(audit.PROFILE_TOKEN, generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX))
    assert audit.portable(path) == path


def test_control_a_path_outside_every_profile_is_kept() -> None:
    path = os.path.join(
        drive(), generated.lowercase_token(), generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)
    )
    assert audit.portable(path) == path


def test_control_a_folder_named_like_the_profiles_folder_is_kept() -> None:
    lookalike = audit.PROFILES_FOLDER + generated.lowercase_token()
    path = os.path.join(
        drive(), lookalike, generated.lowercase_token(), generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)
    )
    assert audit.portable(path) == path


class Moved:
    def __init__(self) -> None:
        self.bench = Bench()
        self.project = generated.lowercase_token()
        self.name = generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)
        self.rest = os.path.join(audit.CONFIG_FOLDER, claude_code_protocol.PROJECTS_FOLDER, self.project, self.name)
        self.foreign = profile_path(self.rest)
        self.local = os.path.join(self.bench.home, self.rest)
        self.ask, self.reply, self.reply_text = uid(), uid(), words()
        self.bench.write(self.local, typed(self.ask, words()), said(self.reply, self.reply_text))
        self.cache = self.bench.cache()
        self.result = audit.sync(self.foreign, self.cache)

    def portable(self) -> str:
        return os.path.join(audit.PROFILE_TOKEN, self.rest)

    def leave_one_behind(self) -> str:
        behind = os.path.join(
            audit.PROFILE_TOKEN,
            audit.CONFIG_FOLDER,
            claude_code_protocol.PROJECTS_FOLDER,
            self.project,
            generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX),
        )
        state = self.cache.state()
        state[audit.FILES_FIELD][behind] = {audit.OFFSET_FIELD: generated.number()}
        self.cache.write_state(state)
        audit.sync(self.foreign, self.cache)
        audit.reconcile(self.cache)
        return behind


def test_must_resolve_another_profiles_path_through_this_ones() -> None:
    seen = Moved()
    assert seen.bench.audit.resolve(audit.portable(seen.foreign)) == seen.local


def test_must_catalog_a_transcript_synced_from_another_profile() -> None:
    seen = Moved()
    assert [m[claude_code_protocol.BLOCK_ID] for m in seen.result[audit.NEW_FIELD]] == [seen.ask]


def test_must_key_the_synced_transcript_by_its_portable_path() -> None:
    seen = Moved()
    state = seen.cache.state()
    files = [m[audit.FILE_FIELD] for m in seen.cache.messages()]
    assert (state[audit.TRANSCRIPT_FIELD], list(state[audit.FILES_FIELD]), files) == (
        seen.portable(),
        [seen.portable()],
        [seen.portable()],
    )


def test_must_read_the_moved_transcript_in_the_context_window() -> None:
    seen = Moved()
    lines = audit.context(seen.cache, seen.ask, audit.DEFAULT_MAX_CHARS)
    assert audit.ASSISTANT_LINE.format(uuid=seen.reply, text=seen.reply_text) in lines


def test_must_accept_answered_citing_a_reply_in_the_moved_transcript() -> None:
    seen = Moved()
    assert (
        audit.record_verdict(seen.cache, seen.ask, parking_lot_fields.ANSWERED, f"{words()} {seen.reply}", []) is None
    )


def test_must_not_let_a_transcript_that_left_the_chain_block_the_reconcile_check() -> None:
    seen = Moved()
    behind = seen.leave_one_behind()
    state = seen.cache.state()
    assert (list(state[audit.FILES_FIELD]), audit.reconciled_now(state)) == ([seen.portable(), behind], True)


def test_must_unmatch_the_reconcile_check_once_bytes_sync_after_its_stamp() -> None:
    seen = Moved()
    seen.leave_one_behind()
    seen.bench.append(seen.local, typed(uid(), words()))
    audit.sync(seen.foreign, seen.cache)
    assert audit.reconciled_now(seen.cache.state()) is False


def test_control_a_profile_path_naming_no_file_here_stays_missing() -> None:
    seen = Moved()
    gone = profile_path(
        audit.CONFIG_FOLDER,
        claude_code_protocol.PROJECTS_FOLDER,
        seen.project,
        generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX),
    )
    assert seen.bench.files.is_file(seen.bench.audit.resolve(audit.portable(gone))) is False


def chain_state(*paths: str) -> dict[str, Any]:
    return {audit.CHAIN_FIELD: [{audit.PATH_FIELD: path, audit.LIMIT_FIELD: None} for path in paths]}


def test_must_order_a_row_cataloged_under_another_profile_by_its_byte_offset() -> None:
    name = generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)
    link = os.path.join(audit.PROFILE_TOKEN, generated.lowercase_token(), name)
    key = audit.position_key(chain_state(link))
    early: dict[str, Any] = {
        audit.FILE_FIELD: os.path.join(drive(), generated.lowercase_token(), name),
        audit.START_FIELD: generated.number(),
    }
    assert key(early) < key({audit.FILE_FIELD: link, audit.START_FIELD: early[audit.START_FIELD] + generated.number()})


def test_control_a_row_from_a_transcript_no_chain_link_names_sorts_after_the_chain() -> None:
    link = os.path.join(audit.PROFILE_TOKEN, generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX))
    key = audit.position_key(chain_state(link))
    stranger = {
        audit.FILE_FIELD: os.path.join(drive(), generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)),
        audit.START_FIELD: generated.number(),
    }
    assert key(stranger) > key({audit.FILE_FIELD: link, audit.START_FIELD: generated.number()})


def test_must_match_a_row_from_another_machine_by_its_file_name_in_any_case() -> None:
    name = generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)
    own = os.path.join(drive(), name)
    paths = [os.path.join(drive(), generated.file_name(claude_code_protocol.TRANSCRIPT_SUFFIX)), own]
    assert audit.chain_index(os.path.join(drive(), name.upper()), paths) == paths.index(own)
