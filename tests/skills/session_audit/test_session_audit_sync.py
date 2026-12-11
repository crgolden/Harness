import os
from typing import Any

from harness.hooks import declared_verdicts
from harness.shared import claude_code_protocol, exit_codes, plain_words, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.skills.session_audit.bench import (
    HUMAN,
    Bench,
    assistant,
    compact_boundary,
    last_prompt,
    line,
    said,
    slash,
    text_block,
    tool_result,
    tool_use,
    typed,
    uid,
    user,
    words,
)


def ids(rows: list[dict[str, Any]]) -> list[str]:
    return [row[claude_code_protocol.BLOCK_ID] for row in rows]


def rewrite(files: FakeFiles, path: str, rows: list[dict[str, Any]]) -> None:
    files.write_text(path, audit.jsonl(rows))


class Rescan:
    def __init__(self) -> None:
        self.bench = Bench()
        self.first, self.second, self.third = uid(), uid(), uid()
        self.first_reply, self.second_reply = uid(), uid()
        self.first_text, self.reply_text, self.second_reply_text = words(), words(), words()
        self.stale = words()
        self.transcript = self.bench.write(
            self.bench.transcript(),
            typed(self.first, self.first_text),
            said(self.first_reply, self.reply_text),
            typed(self.second, words()),
            said(self.second_reply, self.second_reply_text),
            typed(self.third, words()),
        )
        self.cache = self.bench.cache()
        audit.sync(self.transcript, self.cache)
        rewrite(
            self.bench.files,
            self.cache.messages_path,
            [m for m in self.cache.messages() if m[claude_code_protocol.BLOCK_ID] != self.second],
        )
        audit.record_verdict(
            self.cache, self.first, declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS), []
        )

    def tamper(self) -> None:
        rows = self.cache.read_jsonl(self.cache.messages_path)
        rewrite(
            self.bench.files,
            self.cache.messages_path,
            [dict(m, text=self.stale) if m[claude_code_protocol.BLOCK_ID] == self.first else m for m in rows],
        )

    def text_of(self, message_id: str) -> str:
        return str(
            {m[claude_code_protocol.BLOCK_ID]: m[claude_code_protocol.TEXT] for m in self.cache.messages()}[message_id]
        )


def test_control_an_incremental_sync_cannot_recover_a_message_before_the_offset() -> None:
    seen = Rescan()
    assert audit.sync(seen.transcript, seen.cache)[audit.NEW_FIELD] == []


def test_must_recover_the_missed_message_once_on_a_rescan() -> None:
    seen = Rescan()
    assert ids(audit.sync(seen.transcript, seen.cache, rescan=True)[audit.NEW_FIELD]) == [seen.second]


def test_must_keep_every_verdict_through_a_rescan() -> None:
    seen = Rescan()
    audit.sync(seen.transcript, seen.cache, rescan=True)
    assert seen.cache.verdicts()[seen.first][audit.STATUS_FIELD] == declared_verdicts.NO_ACTION


def test_control_an_incremental_sync_leaves_a_cataloged_row_alone() -> None:
    seen = Rescan()
    seen.tamper()
    audit.sync(seen.transcript, seen.cache)
    assert seen.text_of(seen.first) == seen.stale


def test_must_print_old_to_new_and_flag_a_closed_verdict_judged_on_the_old_text() -> None:
    seen = Rescan()
    seen.tamper()
    lines = seen.bench.session_options(audit.SYNC_COMMAND, audit.TRANSCRIPT, seen.transcript, audit.RESCAN_FLAG).lines
    row = audit.REFRESHED_ROW.format(
        id=audit.short_id(seen.first),
        status=declared_verdicts.NO_ACTION,
        old=audit.excerpt(seen.stale, audit.REFRESHED_TEXT),
        new=audit.excerpt(seen.first_text, audit.REFRESHED_TEXT),
    )
    assert row + audit.JUDGED_ON_OLD in lines


def test_must_refresh_a_cataloged_row_on_a_rescan_keeping_its_seq() -> None:
    seen = Rescan()
    held = {m[claude_code_protocol.BLOCK_ID]: m[audit.SEQ_FIELD] for m in seen.cache.messages()}
    seen.tamper()
    refreshed = audit.sync(seen.transcript, seen.cache, rescan=True)[audit.REFRESHED_FIELD]
    rows = {
        m[claude_code_protocol.BLOCK_ID]: (m[claude_code_protocol.TEXT], m[audit.SEQ_FIELD])
        for m in seen.cache.messages()
    }
    typed_ids = sorted([seen.first, seen.second, seen.third])
    assert (ids(refreshed), rows[seen.first], sorted(rows)) == (
        [seen.first],
        (seen.first_text, held[seen.first]),
        typed_ids,
    )


def test_must_order_the_context_window_by_transcript_position_not_seq() -> None:
    seen = Rescan()
    audit.sync(seen.transcript, seen.cache, rescan=True)
    lines = audit.context(seen.cache, seen.first, audit.DEFAULT_MAX_CHARS)
    reply = audit.ASSISTANT_LINE.format(uuid=seen.first_reply, text=seen.reply_text)
    later = audit.ASSISTANT_LINE.format(uuid=seen.second_reply, text=seen.second_reply_text)
    stop = audit.NEXT_MESSAGE.format(id=audit.short_id(seen.second))
    assert (reply in lines, later in lines, stop in lines) == (True, False, True)


def test_must_judge_superseded_later_by_position_not_seq() -> None:
    seen = Rescan()
    audit.sync(seen.transcript, seen.cache, rescan=True)
    evidence = f"{words()} {audit.short_id(seen.third)}"
    assert audit.record_verdict(seen.cache, seen.second, declared_verdicts.SUPERSEDED, evidence, []) is None


class Rewound:
    def __init__(self) -> None:
        self.bench = Bench()
        self.first, self.first_text = uid(), words()
        self.typed_ids = (self.first, uid(), uid())
        first, second, third = self.typed_ids
        kept = [typed(first, self.first_text), said(uid(), words())]
        records = [*kept, typed(second, words()), said(uid(), words()), typed(third, words())]
        self.cache, _ = self.bench.synced(*records)
        self.transcript = self.bench.transcript()
        audit.record_verdict(
            self.cache, self.first, declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS), []
        )
        self.full_size = self.bench.files.size(self.transcript)
        self.bench.write(self.transcript, *kept)
        self.cut_size = self.bench.files.size(self.transcript)
        self.shrunk = audit.sync(self.transcript, self.cache)
        held = self.bench.files.read_bytes(self.transcript)
        self.bench.write(self.transcript, held.replace(self.first_text.encode(), self.first_text.upper().encode()))
        self.changed = audit.sync(self.transcript, self.cache)


def test_must_rewind_a_transcript_shorter_than_its_cached_offset() -> None:
    seen = Rewound()
    assert seen.shrunk[audit.REWIND_FIELD] == audit.SHRANK.format(size=seen.cut_size, offset=seen.full_size)


def test_must_add_no_message_when_a_shrunk_transcript_is_read_again() -> None:
    assert Rewound().shrunk[audit.NEW_FIELD] == []


def test_must_keep_every_verdict_through_a_rewind() -> None:
    seen = Rewound()
    assert seen.cache.verdicts()[seen.first][audit.STATUS_FIELD] == declared_verdicts.NO_ACTION


def test_must_rewind_a_same_size_rewrite_before_the_offset() -> None:
    assert Rewound().changed[audit.REWIND_FIELD] == audit.BYTES_CHANGED


def test_must_hold_no_duplicate_id_after_rewinds() -> None:
    seen = Rewound()
    assert sorted(ids(seen.cache.messages())) == sorted(seen.typed_ids)


ATTRIBUTE_VALUE = "="


def pasted(link: str) -> str:
    attribute = (
        plain_words.SPACE
        + generated.lowercase_token()
        + ATTRIBUTE_VALUE
        + plain_words.DOUBLE_QUOTE
        + generated.hex_token()
        + plain_words.DOUBLE_QUOTE
    )
    opened = (
        claude_code_protocol.TAG_OPEN + claude_code_protocol.PASTED_CONTENT + attribute + claude_code_protocol.TAG_CLOSE
    )
    closed = (
        claude_code_protocol.CLOSING_TAG_OPEN
        + claude_code_protocol.PASTED_CONTENT
        + attribute
        + claude_code_protocol.TAG_CLOSE
    )
    body = opened + text_lines.LINE_END + link + text_lines.LINE_END + closed
    return plain_words.DOUBLE_QUOTE + plain_words.SPACE + body + plain_words.SPACE + plain_words.DOUBLE_QUOTE


class LastPrompts:
    def __init__(self) -> None:
        self.bench = Bench()
        short, long_ask = generated.lowercase_token(), words()
        name, arguments = generated.lowercase_token(), words()
        lead, link, tail = generated.lowercase_token(), generated.url(generated.host()), generated.lowercase_token()
        self.sdk, self.shell, self.sdk_text, command = uid(), uid(), words(), words()
        self.uncarried, self.goal, self.loose_goal = f"{short}, {words()}", words(), words()
        self.long_goal = words()
        self.cut_goal = self.long_goal.removesuffix(picks.last(self.long_goal))
        cut = long_ask.removesuffix(picks.last(long_ask)) + claude_code_protocol.LAST_PROMPT_ELLIPSIS
        self.unmatched: list[str] = []
        own = {claude_code_protocol.ORIGIN_KIND: audit.AUTO_CONTINUATION_ORIGIN}
        slash_prompt, pasted_prompt, shell_prompt = f"/{name} {arguments}", f'{lead} "{link}" {tail}', f"! {command}"
        self.prompts = [
            short,
            cut,
            slash_prompt,
            pasted_prompt,
            self.sdk_text,
            shell_prompt,
            self.uncarried,
            self.loose_goal,
        ]
        self.cache, self.result = self.bench.synced(
            typed(uid(), short),
            typed(uid(), long_ask),
            last_prompt(short),
            last_prompt(cut),
            user(uid(), slash(name, arguments)),
            last_prompt(slash_prompt),
            last_prompt("/" + picks.first(sorted(audit.LOCAL_COMMANDS))),
            typed(uid(), f"{lead} {pasted(link)} {tail}"),
            last_prompt(pasted_prompt),
            user(self.sdk, self.sdk_text, source=claude_code_protocol.SDK_SOURCE),
            last_prompt(self.sdk_text),
            user(
                self.shell,
                claude_code_protocol.opening(claude_code_protocol.BASH_INPUT_TAG)
                + command
                + claude_code_protocol.closing(claude_code_protocol.BASH_INPUT_TAG),
            ),
            last_prompt(shell_prompt),
            last_prompt(self.uncarried),
            user(uid(), self.goal, own, claude_code_protocol.SYSTEM),
            last_prompt(self.goal),
            last_prompt(self.loose_goal),
            user(uid(), self.long_goal, own, claude_code_protocol.SYSTEM),
            last_prompt(self.cut_goal + claude_code_protocol.LAST_PROMPT_ELLIPSIS),
        )
        self.transcript = self.bench.transcript()

    def channel_of(self, message_id: str) -> str:
        return str(
            {m[claude_code_protocol.BLOCK_ID]: m[audit.CHANNEL_FIELD] for m in self.cache.messages()}[message_id]
        )

    def prompt_only(self) -> list[str]:
        return [
            m[claude_code_protocol.TEXT]
            for m in self.cache.messages()
            if m[audit.CHANNEL_FIELD] == audit.LAST_PROMPT_CHANNEL
        ]

    def residue(self) -> list[dict[str, Any]]:
        return self.cache.read_jsonl(self.cache.residue_path)

    def listed(self, row: dict[str, Any]) -> str:
        return audit.RESIDUE_LISTED.format(
            name=os.path.basename(self.transcript),
            line=row[audit.LINE_FIELD],
            ts=row[audit.TS_FIELD],
            text=audit.excerpt(row[claude_code_protocol.TEXT], audit.LISTED_TEXT),
        )


def test_must_catalog_a_claude_p_prompt_as_sdk() -> None:
    seen = LastPrompts()
    assert seen.channel_of(seen.sdk) == claude_code_protocol.SDK_SOURCE


def test_must_keep_a_shell_escape_as_residue() -> None:
    seen = LastPrompts()
    assert ids(seen.residue()) == [seen.shell]


def test_must_catalog_a_last_prompt_no_record_carried_and_nothing_else() -> None:
    seen = LastPrompts()
    assert seen.prompt_only() == [seen.uncarried, seen.loose_goal]


def test_must_reconcile_every_last_prompt_against_the_catalog() -> None:
    seen = LastPrompts()
    code, lines = audit.reconcile(seen.cache)
    assert (code, audit.PROMPT_COUNT.format(count=len(seen.prompts), unmatched=len(seen.unmatched)) in lines) == (
        exit_codes.SUCCEEDED,
        True,
    )


def test_must_leave_claude_codes_own_goal_prompt_out_of_reconcile() -> None:
    seen = LastPrompts()
    _, lines = audit.reconcile(seen.cache)
    assert [text for text in lines if seen.goal in text] == []


def test_must_leave_claude_codes_own_cut_goal_prompt_out_of_reconcile() -> None:
    seen = LastPrompts()
    _, lines = audit.reconcile(seen.cache)
    assert [text for text in lines if seen.cut_goal in text] == []


def test_must_list_every_unclassified_record_as_residue() -> None:
    seen = LastPrompts()
    lines = seen.bench.session_options(audit.RESIDUE_COMMAND).lines
    residue = seen.residue()
    assert lines == [audit.RESIDUE_HEAD.format(count=len(residue)), *[seen.listed(row) for row in residue]]


def without_files(seen: LastPrompts) -> None:
    rewrite(
        seen.bench.files,
        seen.cache.residue_path,
        [{k: v for k, v in r.items() if k != audit.FILE_FIELD} for r in seen.residue()],
    )


def unnamed(row: dict[str, Any]) -> str:
    return audit.RESIDUE_LISTED.format(
        name=audit.UNNAMED_FILE,
        line=row[audit.LINE_FIELD],
        ts=row[audit.TS_FIELD],
        text=audit.excerpt(row[claude_code_protocol.TEXT], audit.LISTED_TEXT),
    )


def test_must_backfill_the_file_of_residue_rows_cataloged_without_one_on_a_rescan() -> None:
    seen = LastPrompts()
    without_files(seen)
    audit.sync(seen.transcript, seen.cache, rescan=True)
    assert [r.get(audit.FILE_FIELD) for r in seen.residue()] == [seen.bench.audit.portable(seen.transcript)]


def test_must_name_the_backfilled_file_in_the_residue_listing() -> None:
    seen = LastPrompts()
    without_files(seen)
    audit.sync(seen.transcript, seen.cache, rescan=True)
    assert seen.listed(picks.first(seen.residue())) in seen.bench.session_options(audit.RESIDUE_COMMAND).lines


def test_must_list_a_residue_row_cataloged_without_a_file_as_unnamed() -> None:
    seen = LastPrompts()
    row = picks.first(seen.residue())
    without_files(seen)
    assert unnamed(row) in seen.bench.session_options(audit.RESIDUE_COMMAND).lines


class Pair:
    def __init__(self) -> None:
        self.bench = Bench()
        self.record, self.tool = uid(), uid()
        self.blocks = [tool_result(self.tool, f"{picks.second(audit.ANSWER_PREFIXES)}: {words()}"), text_block(words())]
        transcript = self.bench.write(
            self.bench.transcript(),
            assistant(uid(), tool_use(self.tool, audit.QUESTION_TOOL, {})),
            user(self.record, self.blocks),
        )
        self.lines = self.bench.session_options(audit.SYNC_COMMAND, audit.TRANSCRIPT, transcript).lines
        self.cache = self.bench.cache()


def test_must_print_a_record_yielding_two_messages_under_distinct_ids() -> None:
    seen = Pair()
    rows = [
        audit.NEW_ROW.format(
            id=audit.short_id(m[claude_code_protocol.BLOCK_ID]),
            seq=m[audit.SEQ_FIELD],
            ts=m[audit.TS_FIELD],
            channel=m[audit.CHANNEL_FIELD],
            text=audit.excerpt(m[claude_code_protocol.TEXT], audit.NEW_TEXT),
        )
        for m in seen.cache.messages()
    ]
    assert (len(rows), all(row in seen.lines for row in rows)) == (len(seen.blocks), True)


def test_must_resolve_the_answers_printed_id_to_the_answer() -> None:
    seen = Pair()
    found = audit.resolve_message(seen.cache, audit.short_id(f"{seen.record}:{seen.tool}"))
    assert found[audit.CHANNEL_FIELD] == audit.ANSWER_CHANNEL


def test_must_resolve_the_records_printed_id_to_the_rider() -> None:
    seen = Pair()
    assert audit.resolve_message(seen.cache, audit.short_id(seen.record))[audit.CHANNEL_FIELD] == audit.RIDER_CHANNEL


class Chain:
    def __init__(self) -> None:
        self.bench = Bench()
        self.fork, self.early, self.after, self.late = uid(), uid(), uid(), uid()
        self.early_text, self.after_text, self.fork_text = words(), words(), words()
        child_records = (
            line(
                {
                    claude_code_protocol.TYPE: claude_code_protocol.AI_TITLE_RECORD,
                    claude_code_protocol.AI_TITLE: words(),
                }
            ),
            compact_boundary(uid(), self.fork),
            said(self.fork, self.fork_text),
            typed(self.early, self.early_text),
            user(uid(), words(), HUMAN, isCompactSummary=True),
            typed(self.late, words()),
        )
        padding = generated.lowercase_token(len(b"".join(child_records)))
        self.parent = self.bench.write(
            self.bench.transcript(generated.lowercase_token()),
            said(uid(), padding),
            typed(self.early, self.early_text),
            said(self.fork, self.fork_text),
            typed(self.after, self.after_text),
        )
        self.child = self.bench.write(self.bench.transcript(), *child_records)
        self.cache = self.bench.cache()
        self.result = audit.sync(self.child, self.cache)

    def rows(self) -> dict[str, dict[str, Any]]:
        return {m[claude_code_protocol.BLOCK_ID]: m for m in self.cache.messages()}


def test_must_chain_a_continued_transcript_to_its_parent() -> None:
    seen = Chain()
    chained = [link[audit.PATH_FIELD] for link in seen.result[audit.CHAIN_FIELD]]
    assert chained == [seen.bench.audit.portable(seen.parent), seen.bench.audit.portable(seen.child)]


def test_must_catalog_the_parent_only_up_to_the_fork_point() -> None:
    seen = Chain()
    assert sorted(seen.rows()) == sorted([seen.early, seen.late])


def test_must_recount_a_record_copied_into_the_child_once() -> None:
    seen = Chain()
    code, lines = audit.reconcile(seen.cache)
    counts = audit.SECOND_COUNT.format(counts={claude_code_protocol.TYPED_SOURCE: len(seen.rows())})
    assert (code, counts in lines) == (exit_codes.SUCCEEDED, True)


def test_must_judge_superseded_later_across_the_chain_from_a_larger_byte_offset() -> None:
    seen = Chain()
    rows = seen.rows()
    evidence = f"{words()} {audit.short_id(seen.late)}"
    problem = audit.record_verdict(seen.cache, seen.early, declared_verdicts.SUPERSEDED, evidence, [])
    assert (rows[seen.early][audit.START_FIELD] > rows[seen.late][audit.START_FIELD], problem) == (True, None)


def test_must_cross_from_the_parent_into_the_child_once_in_the_context_window() -> None:
    seen = Chain()
    lines = audit.context(seen.cache, seen.early, audit.DEFAULT_MAX_CHARS)
    reply = audit.ASSISTANT_LINE.format(uuid=seen.fork, text=seen.fork_text)
    stop = audit.NEXT_MESSAGE.format(id=audit.short_id(seen.late))
    after = [text for text in lines if seen.after_text in text]
    assert ([text for text in lines if text == reply], stop in lines, after) == ([reply], True, [])


class Orphan:
    def __init__(self) -> None:
        self.bench = Bench()
        self.missing, self.parent_ask = uid(), uid()
        self.orphan = self.bench.write(
            self.bench.transcript(), compact_boundary(uid(), self.missing), typed(uid(), words())
        )
        self.lines = self.bench.session_options(audit.SYNC_COMMAND, audit.TRANSCRIPT, self.orphan).lines

    def land_parent(self) -> dict[str, Any]:
        self.bench.write(
            self.bench.transcript(generated.lowercase_token()),
            typed(self.parent_ask, words()),
            said(self.missing, words()),
        )
        return audit.sync(self.orphan, self.bench.cache())


def test_must_report_a_chain_whose_parent_no_transcript_holds_as_broken() -> None:
    seen = Orphan()
    assert audit.CHAIN_BROKEN.format(uuid=seen.missing) in seen.lines


def test_must_retry_a_broken_chain_on_the_next_sync() -> None:
    seen = Orphan()
    result = seen.land_parent()
    assert (result[audit.UNRESOLVED_PARENT_FIELD], seen.parent_ask in ids(seen.bench.cache().messages())) == (
        None,
        True,
    )
