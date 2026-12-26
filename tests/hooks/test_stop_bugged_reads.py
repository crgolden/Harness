import dataclasses
import hashlib
from datetime import UTC, datetime
from typing import Any

from harness.hooks import declaration_fields, stop_bugged, work_product_closure
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import stop_tokens
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, bound, fake_adapters
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


class OperatorTime:
    def __init__(self, files: FakeFiles) -> None:
        self.files = files
        self.asked: list[handle.Session] = []
        self.unreadable = False

    def __call__(self, transcript: handle.Session) -> datetime | None:
        self.asked.append(transcript)
        if self.unreadable:
            raise OSError(transcript)
        return check.live_operator_time(transcript, adapters=fake_adapters(self.files))


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.files = FakeFiles()
        self.transcript = transcript_fixtures.placed(self.files.temp, self.session)
        self.state = folder(word())
        self.cadence: Any = FakeCadence()
        self.work_left = Recorder(False)
        self.records = OperatorTime(self.files)
        self.declaration: Any = Recorder(None)
        self.edits = Recorder([])
        self.root = Recorder(folder(word()))
        self.errors: list[BaseException] = []

    @property
    def bugged(self) -> check.Bugged:
        return check.Bugged(
            cadence_module=lambda: self.cadence,
            own_work_left=self.work_left,
            operator_time=self.records,
            reviewer=stop_bugged.process_reviewer(fake_adapters(self.files)),
            read_declaration=self.declaration,
            dirty_session_edits=self.edits,
            files=self.files,
            workspace_root=self.root,
            record=self.errors.append,
        )

    def write(self, *records: dict[str, Any]) -> None:
        transcript_fixtures.write_bytes(self.files, self.transcript, compact_lines(*records))

    def operator_time(self) -> float | None:
        return check.last_operator_time(self.transcript, bugged=self.bugged)

    def uncovered(self, workspace: str | None = None) -> str | None:
        return check.uncovered_edit_problem(self.transcript, workspace, bugged=self.bugged)

    def digest(self) -> str:
        return check.declaration_digest(self.transcript, bugged=self.bugged)

    def problem(self, text: str) -> str | None:
        return check.bugged_problem(text, self.transcript, self.state, self.session, bugged=self.bugged)

    def uncovered_edit(self) -> tuple[str, str]:
        repo, relative = generated.repo_name(), word()
        self.declaration.answer = {declaration_fields.REPOS: {}}
        self.edits.answer = [(repo, folder(word(), repo), relative)]
        return repo, relative


def stamp(seconds: int) -> str:
    return datetime.fromtimestamp(seconds, tz=UTC).isoformat()


def operator_record(seconds: int | None, kind: str | None = protocol.HUMAN) -> dict[str, Any]:
    record: dict[str, Any] = {
        protocol.TYPE: protocol.USER,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: word()},
    }
    if seconds is not None:
        record[protocol.TIMESTAMP] = stamp(seconds)
    if kind is not None:
        record[protocol.ORIGIN] = {protocol.ORIGIN_KIND: kind}
    return record


def bugged_line() -> str:
    return line(stop_tokens.BUGGED + stop_tokens.TOKEN_COLON, word(), word())


def uncovered_reason(repo: str, relative: str, path: str) -> str:
    files = repo + work_product_closure.SLASH + relative
    return work_product_closure.UNCOVERED_REASON.format(count=len([files]), files=files, path=path)


def test_must_build_the_live_bundle_over_the_operator_time_question() -> None:
    adapters = fake_adapters()
    assert bound(check.process_bugged(adapters).operator_time) == (check.live_operator_time, dict(adapters=adapters))


def test_must_read_no_operator_time_with_no_transcript() -> None:
    bench = Bench()
    assert (check.last_operator_time(handle.EMPTY, bugged=bench.bugged), bench.records.asked) == (None, [])


def test_must_ask_the_sessions_transcript_for_the_operator_time() -> None:
    bench = Bench()
    bench.write(operator_record(generated.number()))
    bench.operator_time()
    assert bench.records.asked == [bench.transcript]


def test_must_read_no_operator_time_from_an_unreadable_transcript() -> None:
    bench = Bench()
    bench.write(operator_record(generated.number()))
    bench.records.unreadable = True
    assert bench.operator_time() is None


def test_must_take_the_newest_operator_record_time() -> None:
    bench, older = Bench(), generated.number()
    newer = older + generated.number()
    bench.write(operator_record(older), operator_record(newer))
    assert bench.operator_time() == newer


def test_must_take_the_time_of_the_operators_newest_record_by_its_place() -> None:
    bench, older = Bench(), generated.number()
    newer = older + generated.number()
    bench.write(operator_record(newer), operator_record(older))
    assert bench.operator_time() == older


def test_must_skip_a_record_from_another_origin() -> None:
    bench, older = Bench(), generated.number()
    newer = older + generated.number()
    bench.write(operator_record(older), operator_record(newer, word()))
    assert bench.operator_time() == older


def test_must_read_the_origin_on_the_attachment() -> None:
    bench, seconds = Bench(), generated.number()
    queued = {
        protocol.TYPE: protocol.QUEUED_COMMAND,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.PROMPT: word(),
    }
    bench.write({protocol.TYPE: protocol.ATTACHMENT, protocol.TIMESTAMP: stamp(seconds), protocol.ATTACHMENT: queued})
    assert bench.operator_time() == seconds


def test_control_a_record_with_no_origin_has_no_time() -> None:
    bench = Bench()
    bench.write(operator_record(generated.number(), None))
    assert bench.operator_time() is None


def test_must_skip_an_operator_record_with_no_time() -> None:
    bench, seconds = Bench(), generated.number()
    bench.write(operator_record(seconds), operator_record(None))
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
    assert bench.edits.args == (bench.cadence, bench.transcript, workspace, {}, {})


def test_must_judge_the_workspace_root_when_none_is_named() -> None:
    bench = Bench()
    bench.declaration.answer = {declaration_fields.REPOS: {}}
    bench.uncovered()
    assert bench.edits.args == (bench.cadence, bench.transcript, bench.root.answer, {}, {})


def test_must_record_a_declaration_read_that_raised_and_find_no_uncovered_edit() -> None:
    bench, raising = Bench(), Raising()
    bugged = dataclasses.replace(bench.bugged, read_declaration=raising)
    found = check.uncovered_edit_problem(bench.transcript, None, bugged=bugged)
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
    asked = (bench.work_left.asked, bool(bench.records.asked), bench.declaration.asked)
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
    verdicts = stop_bugged.verdict_path(bench.state, session.safe_id(bench.transcript, bench.session))
    assert bench.problem(bugged_line()) == stop_bugged.NO_VERDICT.format(path=verdicts)
