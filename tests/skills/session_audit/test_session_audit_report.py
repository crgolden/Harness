import os
from typing import Any, NamedTuple

from harness.hooks import declaration_fields, declared_verdicts, parking_lot_fields
from harness.shared import claude_code_protocol, exit_codes, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests import picks
from tests.skills.session_audit.bench import Bench, said, typed, uid, words

UNDECLARED_REASONS = (audit.NO_ITEM_HOLDS, audit.NO_DECLARATION_HERE)


class ReportResult(NamedTuple):
    code: int
    lines: list[str]


class Reported:
    def __init__(self) -> None:
        self.bench = Bench()
        self.ask, self.reply, self.next = uid(), uid(), uid()
        self.next_text = words()
        self.open = [self.next]
        self.cache, _ = self.bench.synced(
            typed(self.ask, words()), said(self.reply, words()), typed(self.next, self.next_text)
        )
        self.bases = audit.audit_bases(self.bench.audit)
        audit.record_verdict(self.cache, self.ask, parking_lot_fields.ANSWERED, f"{words()} {self.reply}", self.bases)

    def report(self, declared: Any = None) -> ReportResult:
        return ReportResult(*audit.report(self.cache, self.bases, declared))

    def close_next(self) -> str:
        reason = picks.first(audit.NO_ACTION_REASONS)
        audit.record_verdict(self.cache, self.next, declared_verdicts.NO_ACTION, reason, self.bases)
        return reason

    def mark_open(self, evidence: str) -> None:
        self.cache.append_jsonl(
            self.cache.verdicts_path,
            [
                {
                    claude_code_protocol.BLOCK_ID: self.next,
                    audit.STATUS_FIELD: declared_verdicts.OUTSTANDING,
                    audit.EVIDENCE_FIELD: evidence,
                    audit.AT_FIELD: self.bench.audit.now(),
                }
            ],
        )

    def open_row(self) -> str:
        message = {m[claude_code_protocol.BLOCK_ID]: m for m in self.cache.messages()}[self.next]
        return audit.OPEN_ROW.format(
            status=declared_verdicts.OUTSTANDING,
            id=audit.short_id(self.next),
            seq=message[audit.SEQ_FIELD],
            ts=message[audit.TS_FIELD],
            text=self.next_text,
        )


def test_must_exit_1_while_a_message_is_open_and_count_it() -> None:
    seen = Reported()
    code, lines = seen.report()
    assert (code, audit.OPEN_VERDICT.format(count=len(seen.open)) in lines) == (exit_codes.FAILED, True)


def test_must_say_reconcile_has_not_run_since_the_last_sync() -> None:
    _, lines = Reported().report()
    assert audit.RECONCILE_NOT_RUN in lines


def test_must_stay_red_with_nothing_outstanding_until_reconcile_has_matched() -> None:
    seen = Reported()
    seen.close_next()
    code, lines = seen.report()
    assert (code, picks.last(lines)) == (exit_codes.FAILED, audit.NOTHING_OUTSTANDING)


def test_must_list_every_no_action_row_with_its_reason() -> None:
    seen = Reported()
    reason = seen.close_next()
    row = audit.NO_ACTION_ROW.format(
        id=audit.short_id(seen.next), text=seen.next_text, evidence=audit.excerpt(reason, audit.NO_ACTION_TEXT)
    )
    _, lines = seen.report()
    assert row in lines


def test_must_match_an_honest_catalog_ignoring_bytes_past_the_synced_offset() -> None:
    seen = Reported()
    seen.bench.append(seen.bench.transcript(), typed(uid(), words()))
    code, lines = audit.reconcile(seen.cache)
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, audit.RECONCILE_MATCH)


def test_must_exit_0_once_everything_is_closed_and_reconciled() -> None:
    seen = Reported()
    seen.close_next()
    audit.reconcile(seen.cache)
    code, lines = seen.report()
    assert (code, audit.RECONCILE_MATCHED in lines, picks.last(lines)) == (
        exit_codes.SUCCEEDED,
        True,
        audit.NOTHING_OUTSTANDING,
    )


def test_must_catch_a_catalog_row_no_transcript_record_holds() -> None:
    seen = Reported()
    row = dict(picks.first(seen.cache.messages()), id=generated.lowercase_token(), seq=generated.number())
    seen.cache.append_jsonl(seen.cache.messages_path, [row])
    code, lines = audit.reconcile(seen.cache)
    assert (code, picks.last(lines)) == (exit_codes.FAILED, audit.RECONCILE_MISMATCH)


def test_must_show_an_open_rows_evidence() -> None:
    seen = Reported()
    item = words()
    seen.mark_open(item)
    lines = seen.report([item]).lines
    assert (seen.open_row() in lines, audit.EVIDENCE_ROW.format(evidence=item) in lines) == (True, True)


def test_control_must_name_no_undeclared_row_while_its_item_is_declared() -> None:
    seen = Reported()
    item = words()
    seen.mark_open(item)
    lines = seen.report([item]).lines
    assert [r for r in UNDECLARED_REASONS if audit.UNDECLARED_ROW.format(reason=r) in lines] == []


def test_must_flag_an_open_row_whose_declared_item_is_gone() -> None:
    seen = Reported()
    seen.mark_open(words())
    code, lines = seen.report([words()])
    path = audit.declaration_file(seen.bench.audit, seen.bench.session)
    assert (code, audit.UNDECLARED_ROW.format(reason=audit.NO_ITEM_HOLDS) in lines, picks.last(lines)) == (
        exit_codes.FAILED,
        True,
        audit.UNDECLARED_ROWS.format(count=len(seen.open), path=path),
    )


def test_must_name_the_missing_declaration_file_for_an_open_row() -> None:
    seen = Reported()
    seen.mark_open(words())
    code, lines = seen.report(None)
    path = audit.declaration_file(seen.bench.audit, seen.bench.session)
    assert (code, audit.UNDECLARED_ROW.format(reason=audit.NO_DECLARATION_HERE) in lines, picks.last(lines)) == (
        exit_codes.FAILED,
        True,
        audit.UNDECLARED_ROWS_NO_FILE.format(count=len(seen.open), path=path),
    )


def test_must_read_the_declaration_when_none_is_handed_in() -> None:
    seen = Reported()
    item = words()
    seen.mark_open(item)
    path = audit.declaration_file(seen.bench.audit, seen.bench.session)
    seen.bench.files.write_text(path, generated.text())
    seen.bench.views[path] = {
        declaration_fields.REPOS: {
            generated.repo_name(): [{declaration_fields.ITEM: item, declaration_fields.DONE: False}]
        }
    }
    _, lines = audit.report(seen.cache, seen.bases)
    assert picks.last(lines) == audit.EVIDENCE_ROW.format(evidence=item)


class Stale:
    def __init__(self) -> None:
        self.bench = Bench()
        repo = self.bench.repo()
        self.before, self.cited_text = [words() for _ in range(generated.count())], words()
        self.lines = [*self.before, self.cited_text]
        self.path = self.bench.cited(repo, self.lines)
        self.at = max(dict(enumerate(self.lines, start=text_lines.FIRST_LINE)))
        relative = os.path.relpath(self.path, str(self.bench.workspace)).replace(os.sep, "/")
        self.cite = f"{relative}:{self.at}"
        self.ask, self.other = uid(), uid()
        self.cache, _ = self.bench.synced(typed(self.ask, words()), typed(self.other, words()))
        self.bases = audit.audit_bases(self.bench.audit)
        audit.record_verdict(self.cache, self.ask, declared_verdicts.ADDRESSED, self.cite, self.bases)
        audit.record_verdict(
            self.cache, self.other, declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS), self.bases
        )
        audit.reconcile(self.cache)

    def rewrite(self, lines: list[str]) -> None:
        self.bench.files.write_text(self.path, "".join(text + text_lines.LINE_END for text in lines))

    def report(self) -> ReportResult:
        return ReportResult(*audit.report(self.cache, self.bases, []))

    def verdict(self, message_id: str) -> dict[str, Any]:
        return self.cache.verdicts()[message_id]


def test_must_store_the_hash_of_each_cited_line() -> None:
    seen = Stale()
    assert seen.verdict(seen.ask)[audit.CITES_FIELD] == {seen.cite: audit.line_hash(seen.cited_text)}


def test_must_keep_the_report_clean_while_the_cited_line_holds() -> None:
    assert Stale().report().code == exit_codes.SUCCEEDED


def test_must_demote_a_verdict_whose_cited_line_changed() -> None:
    seen = Stale()
    changed = words()
    seen.rewrite([*seen.before, changed])
    code = seen.report().code
    verdict = seen.verdict(seen.ask)
    problem = audit.NOW_READS.format(cite=seen.cite, text=changed)
    reason = audit.STALE_REASON.format(problems=problem, evidence=seen.cite)
    assert (code, verdict[audit.STATUS_FIELD], verdict[audit.EVIDENCE_FIELD]) == (
        exit_codes.FAILED,
        declared_verdicts.STALE_EVIDENCE,
        reason,
    )


def test_must_demote_a_verdict_whose_cited_line_no_longer_resolves() -> None:
    seen = Stale()
    seen.rewrite(seen.before)
    code, lines = seen.report()
    problem = audit.NO_LONGER_RESOLVES.format(cites=seen.cite)
    reason = audit.STALE_REASON.format(problems=problem, evidence=seen.cite)
    assert (
        code,
        seen.verdict(seen.ask)[audit.EVIDENCE_FIELD],
        audit.DEMOTED.format(id=audit.short_id(seen.ask)) in lines,
    ) == (
        exit_codes.FAILED,
        reason,
        True,
    )


def test_must_demote_a_verdict_recorded_before_line_hashing() -> None:
    seen = Stale()
    seen.cache.append_jsonl(
        seen.cache.verdicts_path,
        [
            {
                claude_code_protocol.BLOCK_ID: seen.ask,
                audit.STATUS_FIELD: declared_verdicts.ADDRESSED,
                audit.EVIDENCE_FIELD: seen.cite,
                audit.AT_FIELD: seen.bench.audit.now(),
            }
        ],
    )
    code = seen.report().code
    reason = audit.STALE_REASON.format(problems=audit.NEVER_PINNED, evidence=seen.cite)
    assert (code, seen.verdict(seen.ask)[audit.EVIDENCE_FIELD]) == (exit_codes.FAILED, reason)


def test_must_say_the_written_page_no_longer_shows_a_demoted_verdict() -> None:
    seen = Stale()
    seen.bench.files.write_text(seen.cache.page_path, words())
    seen.rewrite([])
    _, lines = seen.report()
    assert audit.PAGE_STALE_DEMOTED.format(path=seen.cache.page_path) in lines


def test_control_a_demoted_verdict_names_no_stale_page_before_one_was_written() -> None:
    seen = Stale()
    seen.rewrite([])
    _, lines = seen.report()
    assert audit.PAGE_STALE_DEMOTED.format(path=seen.cache.page_path) not in lines


class Empty:
    def __init__(self) -> None:
        self.bench = Bench()
        self.cache, _ = self.bench.synced(said(uid(), words()))

    def report(self) -> ReportResult:
        return ReportResult(*audit.report(self.cache, audit.audit_bases(self.bench.audit), []))


def test_must_hold_zero_messages_unclean_before_reconcile() -> None:
    code, lines = Empty().report()
    assert (code, picks.last(lines)) == (exit_codes.FAILED, audit.NOTHING_CATALOGED)


def test_must_read_zero_messages_as_a_result_once_reconcile_has_matched() -> None:
    seen = Empty()
    audit.reconcile(seen.cache)
    assert seen.report().code == exit_codes.SUCCEEDED
