import os
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime

import pytest

from harness.hooks import declaration, declaration_fields, operator_approval, parking_lot_fields
from harness.shared import claude_code_protocol, plain_words, text_lines, utc_marks, workspace_names
from harness.shared.stop_tokens import GOAL_TOKEN, TOKEN_COLON
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.declaration_bench import moment, repo_file
from tests.words import line, word


def instant() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def message(said: session.Said, text: str, at: datetime | None = None) -> session.OperatorMessage:
    return session.OperatorMessage(said=said, text=text, uuid=generated.lowercase_token(), at=at)


TIMED = instant()


def typed(text: str) -> session.OperatorMessage:
    return message(session.Said.TYPED, text, TIMED)


def stamped(found: session.OperatorMessage, text: str) -> declaration.OperatorRecord:
    return found.uuid, utc_marks.record_stamp(TIMED), text


def records_of(
    *messages: session.OperatorMessage, answers: Iterable[declaration.Answer] = ()
) -> list[declaration.OperatorRecord]:
    return declaration.records_of(list(messages), answers)


def test_must_gather_typed_rejected_answered_queued_and_last_prompt_words_then_page_answers_in_order() -> None:
    written, rejected = typed(generated.text()), message(session.Said.REJECTED, generated.text(), TIMED)
    answered, at = message(session.Said.ANSWERED, generated.text(), TIMED), instant()
    queued, prompt = message(session.Said.MID_TURN, generated.text(), at), message(session.Said.PROMPT_ONLY, word())
    page = {
        declaration_fields.ID: generated.lowercase_token(),
        parking_lot_fields.ANSWERED_AT: moment(),
        parking_lot_fields.ANSWER: generated.text(),
    }
    assert records_of(written, rejected, answered, queued, prompt, answers=[page]) == [
        stamped(written, written.text),
        stamped(rejected, rejected.text),
        stamped(answered, answered.text),
        (declaration.QUEUED_MESSAGE_ID, declaration.moment_of(at.timestamp()), queued.text),
        (claude_code_protocol.LAST_PROMPT, None, prompt.text),
        (page[declaration_fields.ID], page[parking_lot_fields.ANSWERED_AT], page[parking_lot_fields.ANSWER]),
    ]


def goal_line() -> str:
    return GOAL_TOKEN + TOKEN_COLON + plain_words.SPACE + generated.text()


def test_must_drop_a_typed_message_holding_only_its_goal_line() -> None:
    assert records_of(typed(goal_line())) == []


def test_must_keep_a_typed_message_s_words_beside_its_goal_line() -> None:
    other = generated.text()
    written = typed(goal_line() + text_lines.LINE_END + other)
    assert records_of(written) == [stamped(written, other)]


def test_must_drop_a_rejection_holding_only_its_goal_line() -> None:
    assert records_of(message(session.Said.REJECTED, goal_line(), instant())) == []


def test_must_skip_a_timed_message_a_record_already_carries() -> None:
    written = typed(generated.text())
    assert records_of(written, message(session.Said.MID_TURN, written.text, instant())) == [
        stamped(written, written.text)
    ]


def test_must_skip_a_last_prompt_a_timed_message_already_holds() -> None:
    said, at = generated.text(), instant()
    found = records_of(message(session.Said.MID_TURN, said, at), message(session.Said.PROMPT_ONLY, said))
    assert found == [(declaration.QUEUED_MESSAGE_ID, declaration.moment_of(at.timestamp()), said)]


def test_must_drop_a_queued_message_holding_only_its_goal_line() -> None:
    assert records_of(message(session.Said.MID_TURN, goal_line(), instant())) == []


def test_must_drop_a_last_prompt_holding_only_its_goal_line() -> None:
    assert records_of(message(session.Said.PROMPT_ONLY, goal_line())) == []


def goal(condition: str, at: datetime | None) -> session.OperatorMessage:
    return message(session.Said.GOAL, condition, at)


def test_must_read_each_pinned_goal_at_its_earliest_record() -> None:
    condition, earlier = generated.text(), instant()
    later = datetime.fromtimestamp(earlier.timestamp() + generated.number(), UTC)
    assert declaration.goals_of([goal(condition, later), goal(condition, earlier)]) == [
        (declaration.GOAL_MESSAGE_ID, declaration.moment_of(earlier.timestamp()), condition)
    ]


def test_must_take_a_timed_record_of_a_goal_first_seen_with_no_time() -> None:
    condition, at = generated.text(), instant()
    assert declaration.goals_of([goal(condition, None), goal(condition, at)]) == [
        (declaration.GOAL_MESSAGE_ID, declaration.moment_of(at.timestamp()), condition)
    ]


def test_control_a_goal_with_no_timed_record_carries_no_time() -> None:
    condition = generated.text()
    assert declaration.goals_of([goal(condition, None)]) == [(declaration.GOAL_MESSAGE_ID, None, condition)]


def test_must_keep_each_distinct_goal() -> None:
    first, second, at = generated.text(), generated.text(), instant()
    goals = declaration.goals_of([goal(first, at), goal(second, at)])
    assert [condition for _, _, condition in goals] == [first, second]


def test_control_an_operator_message_is_no_goal() -> None:
    assert declaration.goals_of([typed(generated.text())]) == []


def test_must_judge_a_short_approval_without_the_goal_line_beside_it() -> None:
    approval = line(operator_approval.APPROVE, parking_lot_fields.QUESTION_LETTER + str(generated.number()))
    negated_goal = GOAL_TOKEN + TOKEN_COLON + plain_words.SPACE + line(operator_approval.NOT, word())
    assert declaration.says_quoted(negated_goal + text_lines.LINE_END + approval, approval)


def test_control_a_message_not_quoting_the_approval_says_nothing() -> None:
    assert not declaration.says_quoted(generated.text(), generated.text())


@dataclass
class Gate:
    docs_key: str | None = field(default_factory=generated.uppercase_token)
    workspace: str = field(default_factory=generated.lowercase_token)
    repos: set[str] = field(default_factory=set)
    checkouts: list[tuple[str, str]] = field(default_factory=list)
    tracked: set[tuple[str, str]] = field(default_factory=set)
    questions: dict[str, str] = field(default_factory=dict)
    problem: str | None = None
    declines: bool = False
    asked: list[tuple[object, ...]] = field(default_factory=list)
    adding: list[bool] = field(default_factory=list)

    def directive(
        self, text: str, approval: str, messages: list[str], questions: dict[str, str], adding: bool
    ) -> str | None:
        self.asked.append((text, approval, messages, questions))
        self.adding.append(adding)
        return self.problem

    def refuses(self, answer: str, options: Iterable[str]) -> bool:
        self.asked.append((answer, list(options)))
        return self.declines

    def cadence(self) -> declaration.CadenceGate:
        return declaration.CadenceGate(
            docs_key=self.docs_key,
            workspace=lambda: self.workspace,
            workspace_repo=self.repos.__contains__,
            workspace_checkouts=lambda workspace: list(self.checkouts),
            tracked_at_head=lambda checkout, name: (checkout, name) in self.tracked,
            parked_question_texts=lambda transcript, approval: self.questions,
            directive_problem=self.directive,
            refuses=self.refuses,
        )


def with_checkout(gate: Gate) -> tuple[str, str]:
    repo = generated.repo_name()
    checkout = os.path.join(gate.workspace, repo)
    gate.repos.add(repo)
    gate.checkouts.append((checkout, repo))
    return repo, checkout


def judge(gate: Gate, files: FakeFiles | None = None) -> declaration.ShapeProblem:
    return declaration.shape_judge(gate.cadence(), files or FakeFiles())


def docs_only(key: str, stray: str) -> str:
    return declaration.DOCS_ONLY.format(
        key=key, index=workspace_names.AGENTS_MD, suffix=workspace_names.MARKDOWN_SUFFIX, names=stray
    )


def test_must_refuse_a_docs_item_naming_a_file_outside_the_docs() -> None:
    gate, stray = Gate(), repo_file()
    assert judge(gate)(str(gate.docs_key), [stray], set()) == docs_only(str(gate.docs_key), stray)


def test_control_a_docs_item_naming_the_index_or_a_doc_in_the_docs_folder_passes() -> None:
    gate = Gate()
    doc = str(gate.docs_key) + declaration.PATH_SEPARATOR + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    assert judge(gate)(str(gate.docs_key), [workspace_names.AGENTS_MD, doc], set()) is None


def test_control_a_file_in_the_docs_folder_that_is_no_markdown_is_refused() -> None:
    gate = Gate()
    stray = str(gate.docs_key) + declaration.PATH_SEPARATOR + generated.lowercase_token()
    assert judge(gate)(str(gate.docs_key), [stray], set()) == docs_only(str(gate.docs_key), stray)


def test_must_judge_a_key_as_a_repo_when_no_docs_folder_is_configured() -> None:
    gate, key = Gate(docs_key=None), generated.uppercase_token()
    assert judge(gate)(key, [workspace_names.AGENTS_MD], set()) == declaration.NOT_A_WORKSPACE_REPO_ERROR.format(key)


def test_must_refuse_an_item_whose_repo_is_no_workspace_repo() -> None:
    gate, repo = Gate(), generated.repo_name()
    assert judge(gate)(repo, [], set()) == declaration.NOT_A_WORKSPACE_REPO_ERROR.format(repo)


def test_must_refuse_a_file_in_no_checkout_of_the_repo() -> None:
    gate, named = Gate(), repo_file()
    repo, _ = with_checkout(gate)
    assert judge(gate)(repo, [named], set()) == declaration.NOT_IN_CHECKOUT.format(named, repo)


def test_control_a_file_on_disk_in_a_checkout_passes() -> None:
    gate, files, named = Gate(), FakeFiles(), repo_file()
    repo, checkout = with_checkout(gate)
    files.write_text(os.path.join(checkout, *named.split(declaration.PATH_SEPARATOR)), generated.text())
    assert judge(gate, files)(repo, [named], set()) is None


def test_control_a_file_another_checkout_of_the_repo_holds_passes() -> None:
    gate, files, named = Gate(), FakeFiles(), repo_file()
    repo, _ = with_checkout(gate)
    other = os.path.join(gate.workspace, generated.lowercase_token())
    gate.checkouts.append((other, repo))
    files.write_text(os.path.join(other, *named.split(declaration.PATH_SEPARATOR)), generated.text())
    assert judge(gate, files)(repo, [named], set()) is None


def test_control_a_file_tracked_at_head_passes() -> None:
    gate, named = Gate(), repo_file()
    repo, checkout = with_checkout(gate)
    gate.tracked.add((checkout, named))
    assert judge(gate)(repo, [named], set()) is None


def test_control_a_file_marked_new_passes() -> None:
    gate, named = Gate(), repo_file()
    repo, _ = with_checkout(gate)
    assert judge(gate)(repo, [named], {named}) is None


def test_control_a_repo_with_no_checkout_listed_passes_its_files() -> None:
    gate, repo = Gate(), generated.repo_name()
    gate.repos.add(repo)
    assert judge(gate)(repo, [repo_file()], set()) is None


def test_must_name_only_the_absent_files() -> None:
    gate, files, present, absent = Gate(), FakeFiles(), repo_file(), repo_file()
    repo, checkout = with_checkout(gate)
    files.write_text(os.path.join(checkout, *present.split(declaration.PATH_SEPARATOR)), generated.text())
    assert judge(gate, files)(repo, [present, absent], set()) == declaration.NOT_IN_CHECKOUT.format(absent, repo)


def asked_with(approval: str, adding: bool = False) -> tuple[Gate, str, str, str | None]:
    gate, text, message = Gate(), generated.text(), generated.text()
    gate.questions = {generated.lowercase_token(): generated.text()}
    gate.problem = generated.text()
    directive = declaration.directive_judge(handle.named(generated.lowercase_token()), gate.cadence())
    found = directive(text, approval, message, adding)
    return gate, text, message, found


@pytest.mark.parametrize("adding", [True, False])
def test_must_tell_the_cadence_hook_whether_the_change_adds_an_item(adding: bool) -> None:
    gate, *_ = asked_with(generated.text(), adding)
    assert gate.adding == [adding]


def test_must_ask_the_cadence_hook_with_the_parked_questions_when_the_approval_names_one() -> None:
    approval = plain_words.SPACE.join(
        (operator_approval.APPROVE, parking_lot_fields.QUESTION_LETTER + str(generated.number()))
    )
    gate, text, message, found = asked_with(approval)
    assert (found, gate.asked) == (gate.problem, [(text, approval, [message], gate.questions)])


def test_control_an_approval_naming_no_question_reads_no_parked_questions() -> None:
    approval = generated.text()
    gate, text, message, found = asked_with(approval)
    assert (found, gate.asked) == (gate.problem, [(text, approval, [message], {})])


def test_control_a_message_that_directs_the_item_has_no_problem() -> None:
    gate = Gate()
    found = declaration.directive_judge(handle.named(generated.lowercase_token()), gate.cadence())(
        generated.text(), generated.text(), generated.text(), False
    )
    assert found is None


def test_must_judge_with_no_parked_questions_when_there_is_no_transcript() -> None:
    gate = Gate()
    gate.questions = {generated.lowercase_token(): generated.text()}
    judged = declaration.directive_judge(handle.EMPTY, gate.cadence())
    judged(generated.text(), generated.text(), generated.text(), False)
    assert picks.last(picks.first(gate.asked)) == {}


def test_must_ask_the_cadence_hook_whether_an_answer_declines() -> None:
    gate, answer, option = Gate(), generated.text(), generated.text()
    gate.declines = True
    assert (declaration.answer_declines(gate.cadence())(answer, [option]), gate.asked) == (True, [(answer, [option])])


def test_control_an_answer_the_cadence_hook_reads_as_approving_does_not_decline() -> None:
    gate = Gate()
    assert declaration.answer_declines(gate.cadence())(generated.text(), []) is False
