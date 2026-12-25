import functools
from datetime import UTC, datetime
from typing import Any

from harness.hooks import audit_findings, parked_questions, parking_lot_fields, session_obligations
from harness.hooks import stop_check as check
from harness.shared import claude_temp
from harness.testing import generated
from tests import picks
from tests.fakes import bound, fake_adapters, original
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def doc_id(short: str) -> str:
    return short + parking_lot_fields.ID_JOIN + word()


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(word()), self.session)
        self.cadence: Any = FakeCadence()
        self.rows = Recorder({})
        self.board = word()
        self.statuses: dict[str, Any] = {}
        self.pages = Recorder((False, self.statuses))
        self.parked = Recorder([])
        self.withdrawn = Recorder(set())
        self.view: Any = Recorder(None)
        self.uncovered: Any = Recorder([])
        self.audits_root = folder(word())
        self.errors: list[BaseException] = []

    @property
    def audits(self) -> check.IdleAudits:
        return check.IdleAudits(
            cadence_module=lambda: self.cadence,
            handoff_rows_read=self.rows,
            board_url=lambda: self.board,
            page_reads_this_turn=self.pages,
            parked_questions=self.parked,
            session_withdrawn_ids=self.withdrawn,
            read_view=self.view,
            uncovered_rows=self.uncovered,
            audits_root=self.audits_root,
            record=self.errors.append,
        )

    def owed(self, root: str | None = None, now: datetime | None = None, page: str | None = None) -> list[str]:
        return check.idle_audit_problems(self.transcript, root, now, page, audits=self.audits)

    def live(self, holder: str) -> bool:
        self.owed()
        return bool(picks.last(self.uncovered.args)(holder))


def test_must_build_the_live_bundle_from_the_module_readers() -> None:
    adapters = fake_adapters()
    reads = check.process_idle_audits(adapters)
    loader = reads.cadence_module
    withdrawn = reads.session_withdrawn_ids
    rows = reads.handoff_rows_read
    built = (
        bound(rows),
        original(reads.parked_questions),
        original(reads.page_reads_this_turn),
        original(withdrawn),
        bound(loader),
    )
    assert built == (
        (check.handoff_rows_read, dict(results=adapters)),
        (parked_questions.parked_questions, dict(parked=adapters)),
        (parked_questions.page_reads_this_turn, dict(parked=adapters)),
        (session_obligations.session_withdrawn_ids, dict(obligations=adapters)),
        (check.cadence_module, dict(adapters=adapters)),
    )


def test_must_hand_the_live_findings_reader_the_handed_files() -> None:
    adapters = fake_adapters()
    uncovered = check.process_idle_audits(adapters).uncovered_rows
    assert isinstance(uncovered, functools.partial)
    assert bound(uncovered) == (audit_findings.uncovered_rows, dict(files=adapters.files))


def test_must_owe_the_audits_when_the_cadence_hook_did_not_load() -> None:
    bench = Bench()
    bench.cadence = None
    assert (bench.owed(), bench.uncovered.asked) == ([check.said(check.AUDITS_UNLOADED)], False)


def test_must_owe_the_audits_naming_a_read_that_raised() -> None:
    bench, raising = Bench(), Raising()
    bench.uncovered = raising
    found = bench.owed()
    assert (found, str(picks.first(bench.errors))) == (
        [check.said(check.AUDITS_UNREAD, error=raising.message)],
        raising.message,
    )


def test_must_read_the_declaration_view_at_the_cadence_hook_path() -> None:
    bench = Bench()
    bench.owed()
    assert bench.view.args == (bench.cadence.declaration,)


def test_must_return_the_rows_the_findings_leave_uncovered() -> None:
    bench = Bench()
    bench.uncovered.answer = [word()]
    assert bench.owed() == bench.uncovered.answer


def test_must_judge_the_findings_against_the_view_root_moment_and_session() -> None:
    bench = Bench()
    bench.view.answer = {word(): word()}
    root, now = folder(word()), datetime.fromtimestamp(generated.number(), UTC)
    bench.owed(root, now)
    *handed, _ = bench.uncovered.args
    assert tuple(handed) == (bench.view.answer, root, now, bench.session)


def test_must_judge_the_findings_under_the_bundle_s_audits_root_when_none_is_named() -> None:
    bench = Bench()
    bench.owed()
    assert picks.second(bench.uncovered.args) == bench.audits_root


def test_must_build_the_audits_root_from_the_handed_adapters() -> None:
    adapters = fake_adapters()
    assert check.process_idle_audits(adapters).audits_root == claude_temp.audits_root_of(adapters)


def test_must_judge_an_absent_declaration_as_empty() -> None:
    bench = Bench()
    bench.owed()
    assert picks.first(bench.uncovered.args) == {}


def test_must_ask_the_page_reads_for_the_named_page() -> None:
    bench, page = Bench(), word()
    bench.owed(page=page)
    assert (bench.pages.args, bench.parked.args, bench.withdrawn.args) == (
        (bench.transcript, page),
        (bench.transcript, page),
        (bench.transcript, page),
    )


def test_must_read_the_hand_offs_from_the_board() -> None:
    bench = Bench()
    bench.owed()
    assert bench.rows.args == (bench.transcript, bench.board)


def test_must_hold_a_deferral_on_a_question_a_read_shows_open() -> None:
    bench, short = Bench(), short_id()
    bench.statuses[doc_id(short)] = parking_lot_fields.OPEN
    assert bench.live(short) is True


def test_must_hold_a_deferral_on_an_open_hand_off() -> None:
    bench, row = Bench(), word()
    bench.rows.answer = {row: {parking_lot_fields.STATUS: parking_lot_fields.OPEN}}
    assert bench.live(audit_findings.HANDOFF_PREFIX + row) is True


def test_must_hold_a_deferral_on_a_parked_question_no_read_shows() -> None:
    bench, short = Bench(), short_id()
    bench.parked.answer = [(word(), doc_id(short))]
    assert bench.live(short) is True


def test_control_a_parked_question_a_read_shows_answered_holds_nothing() -> None:
    bench, short = Bench(), short_id()
    parked = doc_id(short)
    bench.parked.answer = [(word(), parked)]
    bench.statuses[parked] = parking_lot_fields.ANSWERED
    assert bench.live(short) is False


def test_control_a_parked_question_a_read_shows_withdrawn_holds_nothing() -> None:
    bench, short = Bench(), short_id()
    parked = doc_id(short)
    bench.parked.answer = [(word(), parked)]
    bench.statuses[parked] = parking_lot_fields.WITHDRAWN
    assert bench.live(short) is False


def test_control_a_parked_question_this_session_withdrew_holds_nothing() -> None:
    bench, short = Bench(), short_id()
    parked = doc_id(short)
    bench.parked.answer = [(word(), parked)]
    bench.withdrawn.answer = {parked.upper()}
    assert bench.live(short) is False


def test_must_read_a_settled_status_recorded_under_the_lowercased_id() -> None:
    bench, short = Bench(), short_id()
    parked = doc_id(short).upper()
    bench.parked.answer = [(word(), parked)]
    bench.statuses[parked.lower()] = parking_lot_fields.ANSWERED
    assert bench.live(short) is False
