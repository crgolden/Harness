import hashlib
import json
import os
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from harness.hooks import stop_bugged
from harness.shared import claude_code_protocol
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, RefusingOpens, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

ROOT = folder(word())
STATE = os.path.join(ROOT, generated.lowercase_token())
REVIEWER = generated.session_id()
CLAIMANT = generated.session_id()
TRANSCRIPT = transcript_fixtures.placed(ROOT, CLAIMANT)
REVIEWER_TRANSCRIPT = transcript_fixtures.placed(ROOT, REVIEWER)
CLAIM = generated.text()
OPERATOR_AT = float(generated.number(generated.LARGEST_NUMBER, generated.LARGEST_NUMBER * generated.LARGEST_NUMBER))
DECLARATION = hashlib.sha256(generated.text().encode()).hexdigest()
REFUSAL = generated.text()


def stamp(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, tz=UTC).isoformat()


def later() -> str:
    return stamp(OPERATOR_AT + generated.number())


def earlier() -> str:
    return stamp(OPERATOR_AT - generated.number())


def other_digest() -> str:
    return hashlib.sha256(generated.text().encode()).hexdigest()


def entry(**changes: object) -> dict[str, Any]:
    verdict: dict[str, object] = {
        stop_bugged.CLAIMSHA256: stop_bugged.claim_digest([CLAIM]),
        stop_bugged.VERDICT: stop_bugged.BUGGED_AGREE,
        stop_bugged.REVIEWERSESSIONID: REVIEWER,
        stop_bugged.REVIEWEDAT: later(),
        stop_bugged.REASONS: generated.text(),
        stop_bugged.DECLARATIONSHA256: DECLARATION,
        stop_bugged.REFUSALS: [REFUSAL],
    }
    verdict.update(changes)
    return verdict


def prompt(claim: str = CLAIM, sentinel: bool = True) -> str:
    head = generated.text() + " " + (stop_bugged.BUGGED_REVIEW_SENTINEL if sentinel else generated.text())
    return "\n".join((head, stop_bugged.BUGGED_CLAIM_OPEN, claim, stop_bugged.BUGGED_CLAIM_CLOSE, generated.text()))


def user_row(text: str) -> dict[str, Any]:
    message = {claude_code_protocol.ROLE: stop_bugged.USER, claude_code_protocol.CONTENT: text}
    return {claude_code_protocol.TYPE: stop_bugged.USER, claude_code_protocol.MESSAGE: message}


def assistant_row(text: str | None = None, tool: bool = False) -> dict[str, Any]:
    use = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: generated.hex_token(),
        claude_code_protocol.TOOL_NAME_FIELD: generated.lowercase_token(),
        claude_code_protocol.TOOL_INPUT_FIELD: {},
    }
    content = [use] if tool else []
    content += [{claude_code_protocol.TYPE: stop_bugged.TEXT, stop_bugged.TEXT: text}] if text else []
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: content},
    }


def agreeing() -> str:
    return stop_bugged.BUGGED_AGREE + "\n" + generated.text()


def jsonl(rows: Iterable[dict[str, Any]]) -> str:
    return compact_lines(*rows).decode()


def reviewer_files(rows: Iterable[dict[str, Any]], files: FakeFiles | None = None) -> FakeFiles:
    held = FakeFiles() if files is None else files
    transcript_fixtures.write_text(held, REVIEWER_TRANSCRIPT, jsonl(rows))
    return held


def reviewer_read(files: FakeFiles) -> stop_bugged.ReviewerRead:
    return stop_bugged.process_reviewer(fake_adapters(files=files))


class AskedReviewer:
    def __init__(self, files: FakeFiles) -> None:
        self.read = reviewer_read(files)
        self.asked: list[handle.Session] = []

    def __call__(self, transcript: handle.Session) -> session.ReviewerSession | None:
        self.asked.append(transcript)
        return self.read(transcript)


def judge(
    verdicts: list[dict[str, Any]] | None = None,
    payloads: list[str] | None = None,
    reviewer: Iterable[dict[str, Any]] | None = None,
    work_left: bool = False,
    uncovered_edit: str | None = None,
) -> str | None:
    files = reviewer_files(reviewer if reviewer is not None else [user_row(prompt()), assistant_row(agreeing())])
    files.write_text(os.path.join(STATE, stop_bugged.DECISIONS_LOG), REFUSAL + "\n")
    if verdicts is not None:
        files.write_text(stop_bugged.verdict_path(STATE, CLAIMANT), json.dumps({stop_bugged.VERDICTS: verdicts}))
    return stop_bugged.bugged_problem(
        [CLAIM] if payloads is None else payloads,
        TRANSCRIPT,
        STATE,
        CLAIMANT,
        CLAIMANT,
        work_left=lambda: work_left,
        uncovered_edit=lambda: uncovered_edit,
        operator_time=lambda: OPERATOR_AT,
        declaration_sha=lambda: DECLARATION,
        files=files,
        read_reviewer=reviewer_read(files),
    )


def verdict_file() -> str:
    return stop_bugged.verdict_path(STATE, CLAIMANT)


def test_an_agreed_verdict_for_this_claim_passes() -> None:
    assert judge([entry()]) is None


def test_a_message_with_no_bugged_line_is_refused() -> None:
    assert judge([entry()], payloads=[]) == stop_bugged.NO_LINE


def test_an_open_item_waiting_on_nothing_refuses_before_any_verdict_is_read() -> None:
    assert judge(None, work_left=True) == stop_bugged.OPEN_WORK


def test_an_uncommitted_edit_no_item_names_refuses() -> None:
    uncovered = generated.text()
    assert judge([entry()], uncovered_edit=uncovered) == uncovered


def test_no_verdict_file_refuses() -> None:
    assert judge(None) == stop_bugged.NO_VERDICT.format(path=verdict_file())


def test_a_verdict_file_with_no_reviews_refuses() -> None:
    assert judge([]) == stop_bugged.NO_REVIEWS.format(path=verdict_file())


def test_a_disagreement_since_the_operator_wrote_refuses() -> None:
    reasons = generated.text()
    found = judge([entry(**{stop_bugged.VERDICT: stop_bugged.BUGGED_DISAGREE, stop_bugged.REASONS: reasons})])
    assert found == stop_bugged.DISAGREED.format(reasons=reasons)


def test_a_disagreement_stands_even_with_a_later_agreement() -> None:
    reasons = generated.text()
    disagreed = entry(**{stop_bugged.VERDICT: stop_bugged.BUGGED_DISAGREE, stop_bugged.REASONS: reasons})
    assert judge([disagreed, entry()]) == stop_bugged.DISAGREED.format(reasons=reasons)


def test_control_a_disagreement_before_the_operator_wrote_does_not_stand() -> None:
    disagreed = entry(**{stop_bugged.VERDICT: stop_bugged.BUGGED_DISAGREE, stop_bugged.REVIEWEDAT: earlier()})
    assert judge([disagreed, entry()]) is None


def test_a_verdict_for_another_claim_refuses() -> None:
    found = judge([entry(**{stop_bugged.CLAIMSHA256: other_digest()})])
    assert found == stop_bugged.OTHER_CLAIM.format(path=verdict_file())


def test_a_verdict_reviewed_against_another_declaration_refuses() -> None:
    assert judge([entry(**{stop_bugged.DECLARATIONSHA256: other_digest()})]) == stop_bugged.DECLARATION_CHANGED


def test_a_verdict_quoting_a_refusal_the_hook_never_logged_refuses() -> None:
    assert judge([entry(**{stop_bugged.REFUSALS: [generated.text()]})]) == stop_bugged.UNLOGGED_REFUSAL


def test_a_verdict_carrying_no_refusal_list_refuses() -> None:
    assert judge([entry(**{stop_bugged.REFUSALS: None})]) == stop_bugged.UNLOGGED_REFUSAL


def test_a_verdict_naming_this_session_as_its_reviewer_refuses() -> None:
    assert judge([entry(**{stop_bugged.REVIEWERSESSIONID: CLAIMANT})]) == stop_bugged.NO_OTHER_REVIEWER


def test_a_verdict_naming_no_reviewer_refuses() -> None:
    assert judge([entry(**{stop_bugged.REVIEWERSESSIONID: None})]) == stop_bugged.NO_OTHER_REVIEWER


def test_a_reviewer_transcript_problem_refuses_with_its_reason() -> None:
    tool_rows = [assistant_row(tool=True)]
    found = judge([entry()], reviewer=[user_row(prompt()), *tool_rows, assistant_row(agreeing())])
    assert found == stop_bugged.USED_TOOLS.format(count=len(tool_rows))


def test_a_verdict_older_than_the_operators_newest_message_refuses() -> None:
    assert judge([entry(**{stop_bugged.REVIEWEDAT: earlier()})]) == stop_bugged.PREDATES


def test_a_verdict_with_no_readable_review_time_refuses() -> None:
    expected = stop_bugged.NO_REVIEW_TIME.format(field=stop_bugged.REVIEWEDAT)
    assert judge([entry(**{stop_bugged.REVIEWEDAT: generated.text()})]) == expected


def review(rows: Iterable[dict[str, Any]]) -> str | None:
    files = reviewer_files(rows)
    return stop_bugged.reviewer_transcript_problem(TRANSCRIPT, REVIEWER, [CLAIM], files, reviewer_read(files))


def test_reviewer_transcript_that_carries_the_claim_and_agrees_passes() -> None:
    assert review([user_row(prompt()), assistant_row(agreeing())]) is None


def test_reviewer_transcript_that_is_missing_refuses() -> None:
    files = FakeFiles()
    found = stop_bugged.reviewer_transcript_problem(TRANSCRIPT, REVIEWER, [CLAIM], files, reviewer_read(files))
    assert found == stop_bugged.NO_TRANSCRIPT.format(reviewer=REVIEWER)


def test_must_read_the_reviewer_s_own_transcript() -> None:
    files = reviewer_files([user_row(prompt()), assistant_row(agreeing())])
    asked = AskedReviewer(files)
    stop_bugged.reviewer_transcript_problem(TRANSCRIPT, REVIEWER, [CLAIM], files, asked)
    assert asked.asked == [REVIEWER_TRANSCRIPT]


def test_must_refuse_a_reviewer_named_outside_the_claimants_project_folder() -> None:
    escaping = os.path.join(os.pardir, word(), REVIEWER)
    files = FakeFiles()
    transcript_fixtures.written(files, ROOT, jsonl([user_row(prompt()), assistant_row(agreeing())]), escaping)
    found = stop_bugged.reviewer_transcript_problem(TRANSCRIPT, escaping, [CLAIM], files, reviewer_read(files))
    assert found == stop_bugged.NO_TRANSCRIPT.format(reviewer=escaping)


def test_must_refuse_a_reviewer_transcript_the_store_cannot_read() -> None:
    files = reviewer_files([user_row(prompt()), assistant_row(agreeing())], RefusingOpens())
    found = stop_bugged.reviewer_transcript_problem(TRANSCRIPT, REVIEWER, [CLAIM], files, reviewer_read(files))
    assert found == stop_bugged.UNREADABLE_TRANSCRIPT.format(reviewer=REVIEWER)


def test_reviewer_prompt_without_the_review_instructions_refuses() -> None:
    assert review([user_row(prompt(sentinel=False)), assistant_row(agreeing())]) == stop_bugged.NO_INSTRUCTIONS


def test_reviewer_prompt_carrying_another_claim_refuses() -> None:
    assert review([user_row(prompt(generated.text())), assistant_row(agreeing())]) == stop_bugged.NO_FENCE


def test_reviewer_that_used_a_tool_refuses() -> None:
    tool_rows = [assistant_row(tool=True)]
    rows = [user_row(prompt()), *tool_rows, assistant_row(agreeing())]
    assert review(rows) == stop_bugged.USED_TOOLS.format(count=len(tool_rows))


def test_reviewer_that_ends_in_disagree_refuses() -> None:
    disagreeing = stop_bugged.BUGGED_DISAGREE + "\n" + generated.text()
    expected = stop_bugged.NO_AGREE_END.format(agree=stop_bugged.BUGGED_AGREE)
    assert review([user_row(prompt()), assistant_row(disagreeing)]) == expected


def test_control_claim_digest_ignores_whitespace_but_not_words() -> None:
    first, second, last = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    spaced = first + generated.blank() + second + "\n" + last
    whole, shorter = " ".join((first, second, last)), " ".join((first, second))
    assert stop_bugged.claim_digest([spaced]) == stop_bugged.claim_digest([whole])
    assert stop_bugged.claim_digest([whole]) != stop_bugged.claim_digest([shorter])
    assert stop_bugged.claim_digest([whole]) == hashlib.sha256(whole.encode()).hexdigest()
