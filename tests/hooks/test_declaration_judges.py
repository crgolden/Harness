import os
from collections.abc import Iterable
from dataclasses import dataclass, field

from harness.hooks import declaration, declaration_fields, parking_lot_fields
from harness.hooks.stop_tokens import GOAL_TOKEN, TOKEN_COLON
from harness.shared import claude_code_protocol, text_lines, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.declaration_bench import moment, repo_file

OPERATOR: tuple[bytes, ...] = (generated.lowercase_token().encode(),)
REJECTION: tuple[bytes, ...] = (generated.lowercase_token().encode(),)
ANSWERS: tuple[bytes, ...] = (generated.lowercase_token().encode(),)


@dataclass
class Transcript:
    typed: list[declaration.Record] = field(default_factory=list)
    rejected: list[declaration.Record] = field(default_factory=list)
    answered: list[declaration.Record] = field(default_factory=list)
    said: declaration.Timed = field(default_factory=list)
    pinned: declaration.Timed = field(default_factory=list)

    def spoken(self) -> declaration.Spoken:
        groups = {OPERATOR: self.typed, REJECTION: self.rejected, ANSWERS: self.answered}
        return declaration.Spoken(
            records=lambda path, needles: groups[needles],
            operator_needles=OPERATOR,
            rejection_needles=REJECTION,
            answer_needles=ANSWERS,
            human_text=lambda record: record[declaration_fields.TEXT],
            rejection_text=lambda record: record[declaration_fields.TEXT],
            answer_texts=lambda record: list(record[declaration_fields.TEXT]),
            timed=lambda path: (self.said, self.pinned, []),
        )


def record(text: object) -> declaration.Record:
    return {
        claude_code_protocol.UUID: generated.lowercase_token(),
        claude_code_protocol.TIMESTAMP: moment(),
        declaration_fields.TEXT: text,
    }


def as_operator_record(found: declaration.Record, text: str) -> declaration.OperatorRecord:
    return found[claude_code_protocol.UUID], found[claude_code_protocol.TIMESTAMP], text


def records_of(transcript: Transcript, answers: Iterable[declaration.Answer] = ()) -> list[declaration.OperatorRecord]:
    return declaration.records_of(generated.lowercase_token(), transcript.spoken(), answers)


def instant() -> float:
    return float(generated.number())


def test_must_gather_typed_rejected_answered_queued_and_last_prompt_words_then_page_answers_in_order() -> None:
    typed, rejected, answer = generated.text(), generated.text(), generated.text()
    queued, prompt, at = generated.text(), generated.text(), instant()
    transcript = Transcript(
        typed=[record(typed)],
        rejected=[record(rejected)],
        answered=[record([answer])],
        said=[(at, queued), (None, prompt)],
    )
    page = {
        declaration_fields.ID: generated.lowercase_token(),
        parking_lot_fields.ANSWERED_AT: moment(),
        parking_lot_fields.ANSWER: generated.text(),
    }
    assert records_of(transcript, [page]) == [
        as_operator_record(picks.first(transcript.typed), typed),
        as_operator_record(picks.first(transcript.rejected), rejected),
        as_operator_record(picks.first(transcript.answered), answer),
        (declaration.QUEUED_MESSAGE_ID, declaration.moment_of(at), queued),
        (claude_code_protocol.LAST_PROMPT, None, prompt),
        (page[declaration_fields.ID], page[parking_lot_fields.ANSWERED_AT], page[parking_lot_fields.ANSWER]),
    ]


def goal_line() -> str:
    return GOAL_TOKEN + TOKEN_COLON + declaration.SPACE + generated.text()


def test_must_drop_a_typed_message_holding_only_its_goal_line() -> None:
    assert records_of(Transcript(typed=[record(goal_line())])) == []


def test_must_keep_a_typed_message_s_words_beside_its_goal_line() -> None:
    other = generated.text()
    transcript = Transcript(typed=[record(goal_line() + text_lines.LINE_END + other)])
    assert records_of(transcript) == [as_operator_record(picks.first(transcript.typed), other)]


def test_must_drop_a_rejection_holding_only_its_goal_line() -> None:
    assert records_of(Transcript(rejected=[record(goal_line())])) == []


def test_must_skip_a_rejection_with_no_feedback() -> None:
    assert records_of(Transcript(rejected=[record(None)])) == []


def test_must_skip_a_timed_message_a_record_already_carries() -> None:
    typed = generated.text()
    transcript = Transcript(typed=[record(typed)], said=[(instant(), typed)])
    assert records_of(transcript) == [as_operator_record(picks.first(transcript.typed), typed)]


def test_must_skip_a_last_prompt_a_timed_message_already_holds() -> None:
    said, at = generated.text(), instant()
    transcript = Transcript(said=[(at, said), (None, said)])
    assert records_of(transcript) == [(declaration.QUEUED_MESSAGE_ID, declaration.moment_of(at), said)]


def test_must_drop_a_queued_message_holding_only_its_goal_line() -> None:
    assert records_of(Transcript(said=[(instant(), goal_line())])) == []


def test_must_drop_a_last_prompt_holding_only_its_goal_line() -> None:
    assert records_of(Transcript(said=[(None, goal_line())])) == []


def test_must_read_each_pinned_goal_at_its_earliest_record() -> None:
    condition, earlier = generated.text(), instant()
    transcript = Transcript(pinned=[(earlier + generated.number(), condition), (earlier, condition)])
    assert declaration.goals_of(generated.lowercase_token(), transcript.spoken()) == [
        (declaration.GOAL_MESSAGE_ID, declaration.moment_of(earlier), condition)
    ]


def test_must_take_a_timed_record_of_a_goal_first_seen_with_no_time() -> None:
    condition, at = generated.text(), instant()
    transcript = Transcript(pinned=[(None, condition), (at, condition)])
    assert declaration.goals_of(generated.lowercase_token(), transcript.spoken()) == [
        (declaration.GOAL_MESSAGE_ID, declaration.moment_of(at), condition)
    ]


def test_control_a_goal_with_no_timed_record_carries_no_time() -> None:
    condition = generated.text()
    transcript = Transcript(pinned=[(None, condition)])
    assert declaration.goals_of(generated.lowercase_token(), transcript.spoken()) == [
        (declaration.GOAL_MESSAGE_ID, None, condition)
    ]


def test_must_keep_each_distinct_goal() -> None:
    first, second, at = generated.text(), generated.text(), instant()
    transcript = Transcript(pinned=[(at, first), (at, second)])
    goals = declaration.goals_of(generated.lowercase_token(), transcript.spoken())
    assert [condition for _, _, condition in goals] == [first, second]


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

    def directive(self, text: str, approval: str, messages: list[str], questions: dict[str, str]) -> str | None:
        self.asked.append((text, approval, messages, questions))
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
            parked_question_texts=lambda transcript: self.questions,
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


def test_must_ask_the_cadence_hook_whether_the_message_directs_the_item() -> None:
    gate, text, approval, message = Gate(), generated.text(), generated.text(), generated.text()
    gate.questions = {generated.lowercase_token(): generated.text()}
    gate.problem = generated.text()
    found = declaration.directive_judge(generated.lowercase_token(), gate.cadence())(text, approval, message)
    assert (found, gate.asked) == (gate.problem, [(text, approval, [message], gate.questions)])


def test_control_a_message_that_directs_the_item_has_no_problem() -> None:
    gate = Gate()
    found = declaration.directive_judge(generated.lowercase_token(), gate.cadence())(
        generated.text(), generated.text(), generated.text()
    )
    assert found is None


def test_must_judge_with_no_parked_questions_when_there_is_no_transcript() -> None:
    gate = Gate()
    gate.questions = {generated.lowercase_token(): generated.text()}
    declaration.directive_judge(None, gate.cadence())(generated.text(), generated.text(), generated.text())
    assert picks.last(picks.first(gate.asked)) == {}


def test_must_ask_the_cadence_hook_whether_an_answer_declines() -> None:
    gate, answer, option = Gate(), generated.text(), generated.text()
    gate.declines = True
    assert (declaration.answer_declines(gate.cadence())(answer, [option]), gate.asked) == (True, [(answer, [option])])


def test_control_an_answer_the_cadence_hook_reads_as_approving_does_not_decline() -> None:
    gate = Gate()
    assert declaration.answer_declines(gate.cadence())(generated.text(), []) is False
