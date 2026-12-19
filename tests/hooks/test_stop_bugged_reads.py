import dataclasses
import functools
import hashlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from harness.hooks import declaration_fields, operator_words, stop_bugged, stop_tokens, work_product_closure
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, bound, fake_adapters
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.words import folder, line, word


class RecordsFold:
    def __init__(self) -> None:
        self.answer: list[dict[str, Any]] = []
        self.args: tuple[Any, ...] = ()
        self.asked = False
        self.unreadable = False

    def __call__(
        self, path: str | None, _kind: str, query: Any, needles: Any, initial: Callable[[], Any], step: Any
    ) -> Any:
        self.args, self.asked = (path, query, needles), True
        if self.unreadable:
            raise OSError(path)
        return functools.reduce(step, self.answer, initial())


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.transcript = folder(word(), self.session + protocol.TRANSCRIPT_SUFFIX)
        self.state = folder(word())
        self.cadence: Any = FakeCadence()
        self.work_left = Recorder(False)
        self.records = RecordsFold()
        self.declaration: Any = Recorder(None)
        self.edits = Recorder([])
        self.files = FakeFiles()
        self.root = Recorder(folder(word()))
        self.errors: list[BaseException] = []

    @property
    def bugged(self) -> gate.Bugged:
        return gate.Bugged(
            cadence_module=lambda: self.cadence,
            own_work_left=self.work_left,
            fold=self.records,
            read_declaration=self.declaration,
            dirty_session_edits=self.edits,
            files=self.files,
            workspace_root=self.root,
            record=self.errors.append,
        )

    def operator_time(self) -> float | None:
        return gate.last_operator_time(self.transcript, bugged=self.bugged)

    def uncovered(self, workspace: str | None = None) -> str | None:
        return gate.uncovered_edit_problem(self.transcript, workspace, bugged=self.bugged)

    def digest(self) -> str:
        return gate.declaration_digest(self.transcript, bugged=self.bugged)

    def problem(self, text: str) -> str | None:
        return gate.bugged_problem(text, self.transcript, self.state, self.session, bugged=self.bugged)

    def uncovered_edit(self) -> tuple[str, str]:
        repo, relative = generated.repo_name(), word()
        self.declaration.answer = {declaration_fields.REPOS: {}}
        self.edits.answer = [(repo, folder(word(), repo), relative)]
        return repo, relative


def stamp(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, tz=UTC).isoformat()


def operator_record(seconds: int, kind: str = protocol.HUMAN) -> dict[str, Any]:
    return {protocol.TIMESTAMP: stamp(seconds), protocol.ORIGIN: {protocol.ORIGIN_KIND: kind}}


def bugged_line() -> str:
    return line(stop_tokens.BUGGED + stop_tokens.TOKEN_COLON, word(), word())


def uncovered_reason(repo: str, relative: str, path: str) -> str:
    files = repo + work_product_closure.SLASH + relative
    return work_product_closure.UNCOVERED_REASON.format(count=len([files]), files=files, path=path)


def test_must_build_the_live_bundle_from_the_record_fold() -> None:
    adapters = fake_adapters()
    fold = gate.process_bugged(adapters).fold
    assert bound(fold) == (gate.folded_records, dict(folds=adapters))


def test_must_read_no_operator_time_with_no_transcript() -> None:
    bench = Bench()
    assert (gate.last_operator_time(None, bugged=bench.bugged), bench.records.asked) == (None, False)


def test_must_ask_the_transcript_for_the_operator_records() -> None:
    bench = Bench()
    bench.operator_time()
    assert bench.records.args == (bench.transcript, gate.OPERATOR_TIME_LINES, operator_words.OPERATOR_NEEDLES)


def test_must_read_no_operator_time_from_an_unreadable_transcript() -> None:
    bench = Bench()
    bench.records.answer = [operator_record(generated.number())]
    bench.records.unreadable = True
    assert bench.operator_time() is None


def test_must_take_the_newest_operator_record_time() -> None:
    bench, older = Bench(), generated.number()
    newer = older + generated.number()
    bench.records.answer = [operator_record(older), operator_record(newer)]
    assert bench.operator_time() == newer


def test_must_keep_the_newest_time_past_an_older_record_after_it() -> None:
    bench, older = Bench(), generated.number()
    newer = older + generated.number()
    bench.records.answer = [operator_record(newer), operator_record(older)]
    assert bench.operator_time() == newer


def test_must_skip_a_record_from_another_origin() -> None:
    bench, older = Bench(), generated.number()
    newer = older + generated.number()
    bench.records.answer = [operator_record(older), operator_record(newer, word())]
    assert bench.operator_time() == older


def test_must_read_the_origin_on_the_attachment() -> None:
    bench, seconds = Bench(), generated.number()
    origin = {protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}}
    bench.records.answer = [{protocol.TIMESTAMP: stamp(seconds), protocol.ATTACHMENT: origin}]
    assert bench.operator_time() == seconds


def test_control_a_record_with_no_origin_has_no_time() -> None:
    bench = Bench()
    bench.records.answer = [{protocol.TIMESTAMP: stamp(generated.number())}]
    assert bench.operator_time() is None


def test_must_skip_an_operator_record_with_no_time() -> None:
    bench, seconds = Bench(), generated.number()
    bench.records.answer = [operator_record(seconds), {protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}}]
    assert bench.operator_time() == seconds


def test_control_no_cadence_hook_finds_no_uncovered_edit() -> None:
    bench = Bench()
    bench.cadence = None
    assert (bench.uncovered(), bench.declaration.asked) == (None, False)


def test_control_no_declaration_reads_no_edits() -> None:
    bench = Bench()
    assert (bench.uncovered(), bench.edits.asked) == (None, False)


def test_must_read_the_declaration_at_the_cadence_hook_path() -> None:
    bench = Bench()
    bench.uncovered()
    assert bench.declaration.args == (bench.cadence.declaration,)


def test_must_name_an_edit_no_item_covers() -> None:
    bench = Bench()
    repo, relative = bench.uncovered_edit()
    assert bench.uncovered() == uncovered_reason(repo, relative, bench.cadence.declaration)


def test_must_hand_the_edit_read_the_cadence_transcript_workspace_and_cache() -> None:
    bench, workspace = Bench(), folder(word())
    bench.declaration.answer = {declaration_fields.REPOS: {}}
    bench.uncovered(workspace)
    assert bench.edits.args == (bench.cadence, bench.transcript, workspace, {})


def test_must_judge_the_workspace_root_when_none_is_named() -> None:
    bench = Bench()
    bench.declaration.answer = {declaration_fields.REPOS: {}}
    bench.uncovered()
    assert bench.edits.args == (bench.cadence, bench.transcript, bench.root.answer, {})


def test_must_record_a_declaration_read_that_raised_and_find_no_uncovered_edit() -> None:
    bench, raising = Bench(), Raising()
    bugged = dataclasses.replace(bench.bugged, read_declaration=raising)
    found = gate.uncovered_edit_problem(bench.transcript, None, bugged=bugged)
    assert (found, str(picks.first(bench.errors))) == (None, raising.message)


def test_must_digest_the_declaration_bytes() -> None:
    bench, text = Bench(), generated.text()
    bench.files.write_text(bench.cadence.declaration, text)
    assert bench.digest() == hashlib.sha256(text.encode()).hexdigest()


def test_control_no_cadence_hook_has_no_declaration_digest() -> None:
    bench = Bench()
    bench.cadence = None
    assert bench.digest() == stop_bugged.NO_DECLARATION_DIGEST


def test_must_record_a_missing_declaration_and_have_no_digest() -> None:
    bench = Bench()
    digest = bench.digest()
    assert (digest, str(picks.first(bench.errors))) == (stop_bugged.NO_DECLARATION_DIGEST, bench.cadence.declaration)


def test_must_read_no_session_state_for_a_stop_with_no_bugged_line() -> None:
    bench = Bench()
    reason = bench.problem(line(word(), word()))
    asked = (bench.work_left.asked, bench.records.asked, bench.declaration.asked)
    assert (reason, asked) == (stop_bugged.NO_LINE, (False, False, False))


def test_must_refuse_a_bugged_line_while_own_work_is_left() -> None:
    bench = Bench()
    bench.work_left.answer = True
    assert (bench.problem(bugged_line()), bench.work_left.args) == (stop_bugged.OPEN_WORK, (bench.transcript,))


def test_must_refuse_a_bugged_line_beside_an_edit_no_item_covers() -> None:
    bench = Bench()
    repo, relative = bench.uncovered_edit()
    assert bench.problem(bugged_line()) == uncovered_reason(repo, relative, bench.cadence.declaration)


def test_must_read_the_review_verdicts_through_the_bundle_files() -> None:
    bench = Bench()
    verdicts = stop_bugged.verdict_path(bench.state, gate.safe_session_id(bench.session, bench.transcript))
    assert bench.problem(bugged_line()) == stop_bugged.NO_VERDICT.format(path=verdicts)
