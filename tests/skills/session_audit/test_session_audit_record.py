import hashlib
import json
import os
from typing import Any

from harness.hooks import declaration_fields, declared_verdicts, parking_lot_fields
from harness.shared import claude_code_protocol, exit_codes, plain_words, text_lines, utc_marks
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from tests import picks
from tests.skills.session_audit.bench import Bench, said, typed, uid, words


class Verdicts:
    def __init__(self, answer: Any = None) -> None:
        self.sha = generated.commit_sha()
        self.asked: list[tuple[str | None, tuple[str, ...]]] = []
        self.bench = Bench(answer or self.git_answer)
        self.repo = self.bench.repo()
        self.lines = [words() for _ in range(generated.count())]
        self.numbered = dict(enumerate(self.lines, start=text_lines.FIRST_LINE))
        self.cited_file = self.bench.cited(self.repo, self.lines)
        self.first, self.reply, self.second = uid(), uid(), uid()
        self.first_text, self.second_text = words(), words()
        self.cache, _ = self.bench.synced(
            typed(self.first, self.first_text), said(self.reply, words()), typed(self.second, self.second_text)
        )

    def git_answer(self, checkout: str | None, arguments: tuple[str, ...]) -> tuple[int, str]:
        return (exit_codes.SUCCEEDED if any(self.sha in part for part in arguments) else exit_codes.FAILED), words()

    def cite(self, line: int) -> str:
        relative = os.path.relpath(self.cited_file, str(self.bench.workspace)).replace(os.sep, "/")
        return f"{relative}:{line}"

    def dead_cite(self) -> str:
        return f"{os.path.basename(self.repo)}/{generated.file_name(generated.extension())}:{generated.number()}"

    def record(self, prefix: str, status: str, evidence: str, declared: Any = audit.READ_DECLARATION) -> str | None:
        return audit.record_verdict(self.cache, prefix, status, evidence, audit.audit_bases(self.bench.audit), declared)

    def declaration(self) -> str:
        return audit.UNDECLARED_PROBLEM.format(path=audit.declaration_file(self.bench.audit, self.bench.session))

    def record_each(self, prefixes: tuple[str, ...], status: str, evidence: str) -> None:
        for prefix in prefixes:
            self.record(prefix, status, evidence)


def no_proof() -> str:
    return audit.NO_PROOF.format(cites=audit.NONE_CITED)


def test_must_refuse_addressed_evidence_holding_no_proof() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, words()) == no_proof()


def test_must_refuse_a_cited_line_past_the_end_of_the_file() -> None:
    seen = Verdicts()
    cite = seen.cite(max(seen.numbered) + generated.number())
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, cite) == audit.CITED_UNRESOLVED.format(cites=cite)


def test_must_refuse_a_cited_file_that_does_not_exist() -> None:
    seen = Verdicts()
    cite = seen.dead_cite()
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, cite) == audit.CITED_UNRESOLVED.format(cites=cite)


def test_must_refuse_a_url_with_a_port_as_a_cite_that_does_not_resolve() -> None:
    seen = Verdicts()
    host, port = generated.host(), generated.number()
    problem = seen.record(seen.first, declared_verdicts.ADDRESSED, f"{generated.URL_SCHEME}{host}:{port}")
    assert problem == audit.CITED_UNRESOLVED.format(cites=f"//{host}:{port}")


def test_must_refuse_a_command_with_no_output() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, f"$ {words()}") == no_proof()


def test_must_refuse_evidence_beside_one_dead_cite() -> None:
    seen = Verdicts()
    dead = seen.dead_cite()
    problem = seen.record(seen.first, declared_verdicts.ADDRESSED, f"{seen.cite(1)} {words()} {dead}")
    assert problem == audit.CITED_UNRESOLVED.format(cites=dead)


def test_must_refuse_answered_naming_no_reply() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, parking_lot_fields.ANSWERED, words()) == audit.NO_LATER_REPLY


def test_must_refuse_answered_naming_a_reply_before_the_message() -> None:
    seen = Verdicts()
    assert seen.record(seen.second, parking_lot_fields.ANSWERED, f"{words()} {seen.reply}") == audit.NO_LATER_REPLY


def test_must_refuse_superseded_by_an_earlier_message() -> None:
    seen = Verdicts()
    problem = seen.record(seen.second, declared_verdicts.SUPERSEDED, f"{words()} {audit.short_id(seen.first)}")
    assert problem == audit.NO_LATER_MESSAGE


def test_must_refuse_a_status_the_audit_does_not_record() -> None:
    seen = Verdicts()
    statuses = sorted(audit.STATUSES - {declared_verdicts.STALE_EVIDENCE})
    assert seen.record(seen.first, generated.lowercase_token(), words()) == audit.UNKNOWN_STATUS.format(
        statuses=statuses
    )


def test_must_refuse_stale_evidence_set_by_hand() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.STALE_EVIDENCE, words()) == audit.STALE_BY_HAND


def test_must_refuse_no_action_without_a_listed_reason() -> None:
    seen = Verdicts()
    reasons = audit.LIST_SEPARATOR.join(audit.NO_ACTION_REASONS)
    assert seen.record(seen.first, declared_verdicts.NO_ACTION, words()) == audit.NO_ACTION_REASON.format(
        reasons=reasons
    )


def test_must_refuse_blank_evidence() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.NO_ACTION, generated.blank()) == audit.NO_EVIDENCE


def test_must_accept_a_cited_line_the_file_holds() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, f"{seen.cite(len(seen.lines))} {words()}") is None


def test_must_accept_a_command_and_its_output() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, f"$ {words()} -> {words()}") is None


def test_must_accept_answered_naming_a_later_reply() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, parking_lot_fields.ANSWERED, f"{words()} {seen.reply}") is None


def test_must_accept_superseded_by_a_later_message() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.SUPERSEDED, f"{words()} {audit.short_id(seen.second)}") is None


def test_must_accept_no_action_opening_with_a_listed_reason() -> None:
    seen = Verdicts()
    assert (
        seen.record(seen.first, declared_verdicts.NO_ACTION, f"{picks.last(audit.NO_ACTION_REASONS)} {words()}") is None
    )


def test_must_record_the_hash_of_each_cited_line() -> None:
    seen = Verdicts()
    line = picks.first(seen.numbered)
    cite = seen.cite(line)
    seen.record(seen.first, declared_verdicts.ADDRESSED, cite)
    text = plain_words.spaced(seen.numbered[line])
    assert seen.cache.verdicts()[seen.first][audit.CITES_FIELD] == {cite: hashlib.sha256(text.encode()).hexdigest()}


def test_must_record_the_verdicts_moment_from_the_clock() -> None:
    seen = Verdicts()
    seen.record(seen.first, declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS))
    assert seen.cache.verdicts()[seen.first][audit.AT_FIELD] == seen.bench.moment.isoformat(timespec=utc_marks.SECONDS)


def test_must_leave_every_closed_verdict_out_of_the_open_set() -> None:
    seen = Verdicts()
    seen.record(seen.first, declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS))
    assert [m[claude_code_protocol.BLOCK_ID] for m, _ in audit.open_messages(seen.cache)] == [seen.second]


def test_must_keep_an_outstanding_verdict_in_the_open_set() -> None:
    seen = Verdicts()
    item = words() + " " + words()
    seen.record(seen.first, declared_verdicts.OUTSTANDING, item, declared=[item])
    assert [(m[claude_code_protocol.BLOCK_ID], status) for m, status in audit.open_messages(seen.cache)] == [
        (seen.first, declared_verdicts.OUTSTANDING),
        (seen.second, audit.UNEXAMINED),
    ]


def test_must_refuse_an_open_verdict_naming_no_declared_item() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.OUTSTANDING, words(), declared=[words()]) == seen.declaration()


def test_must_refuse_an_open_verdict_against_a_declaration_holding_no_open_item() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.OUTSTANDING, words(), declared=[]) == seen.declaration()


def test_must_refuse_an_open_verdict_quoting_only_stopwords_of_an_item() -> None:
    seen = Verdicts()
    shared = " ".join(sorted(declared_verdicts.ITEM_STOPWORDS)[: declared_verdicts.DECLARED_ITEM_WORDS])
    item = f"{words()} {shared} {words()}"
    assert (
        seen.record(seen.first, declared_verdicts.OUTSTANDING, f"{words()} {shared} {words()}", [item])
        == seen.declaration()
    )


def test_must_refuse_an_outstanding_verdict_naming_only_a_parked_question() -> None:
    seen = Verdicts()
    problem = seen.record(
        seen.first,
        declared_verdicts.OUTSTANDING,
        f"{words()} {parking_lot_fields.QUESTION_LETTER}{generated.number()}",
        declared=[],
    )
    assert problem == seen.declaration()


def test_must_refuse_needs_operator_naming_a_question_only_inside_a_word() -> None:
    seen = Verdicts()
    evidence = f"{words()} {generated.lowercase_token()}{parking_lot_fields.QUESTION_LETTER}{generated.number()}"
    assert seen.record(seen.first, declared_verdicts.NEEDS_OPERATOR, evidence, declared=[]) == seen.declaration()


def test_must_accept_an_open_verdict_across_an_items_trailing_comma() -> None:
    seen = Verdicts()
    first, second = generated.lowercase_token(), generated.lowercase_token()
    third, fourth = generated.lowercase_token(), generated.lowercase_token()
    item = f"{first} {second}, {third} {fourth} {words()}"
    evidence = f"{words()}: {first} {second} {third} {fourth}"
    assert seen.record(seen.first, declared_verdicts.OUTSTANDING, evidence, declared=[item]) is None


def test_must_accept_needs_operator_naming_an_items_words() -> None:
    seen = Verdicts()
    item = f"{words()} {words()}"
    assert seen.record(seen.first, declared_verdicts.NEEDS_OPERATOR, f"{words()} {item}", declared=[item]) is None


def test_must_accept_needs_operator_naming_a_parked_question() -> None:
    seen = Verdicts()
    evidence = f"{words()} {parking_lot_fields.QUESTION_LETTER}{generated.number()}"
    assert seen.record(seen.first, declared_verdicts.NEEDS_OPERATOR, evidence, declared=[]) is None


def test_must_accept_an_open_verdict_with_no_declaration_here() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.OUTSTANDING, words(), declared=None) is None


def test_must_read_the_declaration_the_session_keeps() -> None:
    seen = Verdicts()
    item = f"{words()} {words()}"
    path = audit.declaration_file(seen.bench.audit, seen.bench.session)
    seen.bench.files.write_text(path, json.dumps({}))
    seen.bench.views[path] = {
        declaration_fields.REPOS: {
            generated.repo_name(): [{declaration_fields.ITEM: item, declaration_fields.DONE: False}]
        }
    }
    assert seen.record(seen.first, declared_verdicts.OUTSTANDING, item) is None


def test_must_read_a_declaration_it_cannot_view_as_holding_no_open_item() -> None:
    seen = Verdicts()
    path = audit.declaration_file(seen.bench.audit, seen.bench.session)
    seen.bench.files.write_text(path, words())
    assert audit.declared_open_items(seen.bench.audit, seen.bench.session) == []


def test_must_read_a_missing_declaration_as_none() -> None:
    seen = Verdicts()
    assert audit.declared_open_items(seen.bench.audit, seen.bench.session) is None


def test_must_list_an_open_standing_item_and_an_open_ask_of_the_declaration() -> None:
    seen = Verdicts()
    standing, ask, done = words(), words(), words()
    path = audit.declaration_file(seen.bench.audit, seen.bench.session)
    seen.bench.files.write_text(path, json.dumps({}))
    seen.bench.views[path] = {
        declaration_fields.STANDING: [{declaration_fields.ITEM: standing, declaration_fields.DONE: False}],
        audit.ASKS_FIELD: [
            {declaration_fields.ITEM: ask, declaration_fields.DONE: False},
            {declaration_fields.ITEM: done, declaration_fields.DONE: True},
        ],
    }
    assert audit.declared_open_items(seen.bench.audit, seen.bench.session) == [standing, ask]


def test_must_refuse_a_status_the_audit_does_not_record_though_it_quotes_an_item() -> None:
    seen = Verdicts()
    item = f"{words()} {words()}"
    problem = seen.record(seen.first, generated.lowercase_token(), item, declared=[item])
    assert problem == audit.UNKNOWN_STATUS.format(statuses=sorted(audit.STATUSES - {declared_verdicts.STALE_EVIDENCE}))


def test_must_read_a_verdict_row_of_a_status_the_audit_does_not_record_as_outstanding() -> None:
    seen = Verdicts()
    row = {
        claude_code_protocol.BLOCK_ID: seen.first,
        audit.STATUS_FIELD: generated.lowercase_token(),
        audit.EVIDENCE_FIELD: words(),
    }
    seen.cache.append_jsonl(seen.cache.verdicts_path, [row])
    assert seen.cache.verdicts()[seen.first][audit.STATUS_FIELD] == declared_verdicts.OUTSTANDING


def test_must_accept_a_commit_a_workspace_repository_holds() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, f"{words()} {seen.sha}") is None


def test_must_refuse_a_commit_no_workspace_repository_holds() -> None:
    seen = Verdicts()
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, f"{words()} {generated.commit_sha()}") == no_proof()


def test_must_refuse_a_commit_git_answers_with_an_exit_code_below_zero() -> None:
    seen = Verdicts(lambda checkout, arguments: (-generated.number(), words()))
    assert seen.record(seen.first, declared_verdicts.ADDRESSED, f"{words()} {seen.sha}") == no_proof()


def test_must_ask_git_for_the_commit_in_each_repository() -> None:
    seen = Verdicts()
    sha = seen.sha
    seen.record(seen.first, declared_verdicts.ADDRESSED, f"{words()} {sha}")
    assert seen.bench.git.calls == [
        (seen.repo, (audit.CAT_FILE, audit.EXISTS_FLAG, audit.COMMIT_OBJECT.format(sha=sha)))
    ]


def test_control_a_resolving_cite_beside_a_sha_asks_git_nothing() -> None:
    seen = Verdicts()
    audit.proof_findings(f"{seen.cite(1)} {seen.sha}", audit.audit_bases(seen.bench.audit), seen.bench.audit)
    assert seen.bench.git.calls == []


def test_control_a_command_with_its_output_asks_git_nothing() -> None:
    seen = Verdicts()
    evidence = f"$ {words()} -> {seen.sha}"
    audit.proof_findings(evidence, audit.audit_bases(seen.bench.audit), seen.bench.audit)
    assert seen.bench.git.calls == []


def test_control_a_uuid_is_never_read_as_a_sha() -> None:
    seen = Verdicts()
    audit.proof_findings(f"{uid()} {uid()}", audit.audit_bases(seen.bench.audit), seen.bench.audit)
    assert seen.bench.git.calls == []


def test_must_ask_git_once_per_sha_per_run() -> None:
    seen = Verdicts()
    sha = seen.sha
    bases = audit.audit_bases(seen.bench.audit)
    audit.proof_findings(f"{sha} {words()} {sha}", bases, seen.bench.audit)
    audit.proof_findings(sha, bases, seen.bench.audit)
    (_, arguments), *more = seen.bench.git.calls
    assert (any(sha in part for part in arguments), more) == (True, [])


def test_must_take_the_evidence_from_the_evidence_file() -> None:
    seen = Verdicts()
    evidence = f"$ {words()} | {words()}; {words()} -> {words()}"
    path = os.path.join(seen.bench.home, generated.file_name(generated.extension()))
    seen.bench.files.write_text(path, evidence + text_lines.LINE_END)
    outcome = seen.bench.session_options(
        audit.RECORD_COMMAND, seen.first, audit.STATUS_FLAG, declared_verdicts.ADDRESSED, audit.EVIDENCE_FILE_FLAG, path
    )
    assert (outcome, seen.cache.verdicts()[seen.first][audit.EVIDENCE_FIELD]) == (
        audit.Outcome(exit_codes.SUCCEEDED, [audit.RECORDED.format(status=declared_verdicts.ADDRESSED, id=seen.first)]),
        evidence,
    )


def test_must_print_a_refused_verdicts_problem() -> None:
    seen = Verdicts()
    outcome = seen.bench.session_options(
        audit.RECORD_COMMAND,
        seen.first,
        audit.STATUS_FLAG,
        declared_verdicts.STALE_EVIDENCE,
        audit.EVIDENCE_FLAG,
        words(),
    )
    assert outcome == audit.Outcome(exit_codes.FAILED, [audit.REJECTED.format(problem=audit.STALE_BY_HAND)])


def close_first(seen: Verdicts) -> audit.Outcome:
    return seen.bench.session_options(
        audit.RECORD_COMMAND,
        seen.first,
        audit.STATUS_FLAG,
        declared_verdicts.NO_ACTION,
        audit.EVIDENCE_FLAG,
        picks.first(audit.NO_ACTION_REASONS),
    )


def test_must_name_the_written_page_a_recorded_verdict_leaves_stale() -> None:
    seen = Verdicts()
    seen.bench.files.write_text(seen.cache.page_path, words())
    stale = audit.PAGE_STALE_RECORDED.format(path=seen.cache.page_path)
    assert picks.last(close_first(seen).lines) == stale


def test_control_a_verdict_recorded_before_any_page_was_written_names_no_stale_page() -> None:
    seen = Verdicts()
    recorded = audit.RECORDED.format(status=declared_verdicts.NO_ACTION, id=seen.first)
    assert close_first(seen).lines == [recorded]


def published(seen: Verdicts) -> dict[str, Any]:
    record: dict[str, Any] = json.loads(seen.bench.files.read_text(audit.open_findings_path(seen.cache)))
    return record


def test_must_publish_every_message_with_no_verdict_as_an_open_finding() -> None:
    seen = Verdicts()
    audit.publish_open_findings(seen.cache)
    assert [row[audit.KEY_FIELD] for row in published(seen)[audit.ROWS_FIELD]] == [
        audit.FINDING_KEY.format(skill=audit.SKILL, session=seen.bench.session, id=audit.short_id(m))
        for m in (seen.first, seen.second)
    ]


def test_must_publish_the_open_findings_beside_the_cache_root() -> None:
    seen = Verdicts()
    expected = os.path.join(
        os.path.dirname(seen.bench.cache_root),
        audit.OPEN_FINDINGS_FOLDER,
        audit.OPEN_FINDINGS_FILE.format(session=seen.bench.session),
    )
    assert audit.open_findings_path(seen.cache) == expected


def test_must_publish_each_findings_status_and_excerpt() -> None:
    seen = Verdicts()
    audit.publish_open_findings(seen.cache)
    detail = audit.FINDING_DETAIL.format(
        status=audit.UNEXAMINED, text=audit.excerpt(seen.first_text, audit.FINDING_TEXT)
    )
    assert picks.first(published(seen)[audit.ROWS_FIELD])[audit.DETAIL_FIELD] == detail


def test_control_a_closed_message_is_no_open_finding() -> None:
    seen = Verdicts()
    seen.record_each((seen.first, seen.second), declared_verdicts.NO_ACTION, picks.first(audit.NO_ACTION_REASONS))
    audit.publish_open_findings(seen.cache)
    assert published(seen)[audit.ROWS_FIELD] == []


def test_must_stamp_the_open_findings_with_the_clock() -> None:
    seen = Verdicts()
    audit.publish_open_findings(seen.cache)
    assert (published(seen)[audit.SKILL_FIELD], published(seen)[audit.AT_FIELD]) == (
        audit.SKILL,
        seen.bench.moment.isoformat(),
    )


def test_must_list_unexamined_messages_before_open_ones() -> None:
    seen = Verdicts()
    seen.record(seen.first, declared_verdicts.OUTSTANDING, words(), declared=None)
    lines = seen.bench.session_options(audit.PENDING_COMMAND).lines
    rows = [text for text in lines if text.startswith("[")]
    assert [picks.first(row.split("]")) for row in rows] == [
        f"[{audit.UNEXAMINED}",
        f"[{declared_verdicts.OUTSTANDING}",
    ]
