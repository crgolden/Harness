import functools
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import session_quarantine as quarantine
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, session_home
from harness.testing import generated
from tests import picks
from tests.fakes import CRLF, FakeFiles, RefusingFolders

type Record = dict[str, Any]


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.transcript: list[Record] = []
        self.errors: list[BaseException] = []
        self.asked: list[tuple[str | None, tuple[tuple[bytes, ...], ...]]] = []
        self.moment = datetime.fromtimestamp(generated.number(), UTC)
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.transcript_path = os.path.join(self.files.temp, generated.file_name(session_home.JSON_SUFFIX))
        self.session = generated.session_id()

    def fold(self, path: str | None, _kind: str, needles: Any, initial: Callable[[], Record], step: Any) -> Record:
        self.asked.append((path, tuple(needles)))
        return functools.reduce(step, self.transcript, initial())

    def place(self) -> quarantine.Quarantine:
        return quarantine.Quarantine(self.root, self.files, self.fold, self.errors.append, lambda: self.moment)

    def release(self, at: object) -> None:
        released = at.isoformat() if isinstance(at, datetime) else at
        path = quarantine.release_path(self.session, self.root)
        self.files.write_text(path, json.dumps({quarantine.RELEASED_AT: released}))

    def quarantined(self) -> str | None:
        return quarantine.quarantined(self.session, self.transcript_path, self.place())


def later(moment: datetime) -> datetime:
    return moment + timedelta(seconds=generated.number())


def halt_record(at: datetime, message: str) -> Record:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.TIMESTAMP: at.isoformat(),
        protocol.ATTACHMENT: {protocol.TYPE: quarantine.HALT_ATTACHMENT, protocol.MESSAGE: message},
    }


def eject_record(at: datetime, why: str) -> Record:
    return halt_record(at, quarantine.STOP_REASON.format(why=why, release=generated.lowercase_token()))


def test_must_halt_a_session_whose_transcript_holds_an_eject_and_no_record() -> None:
    bench, why = Bench(), generated.lowercase_token()
    bench.transcript.append(eject_record(bench.moment, why))
    assert bench.quarantined() == why


def test_must_ask_the_transcript_for_the_eject_needles() -> None:
    bench = Bench()
    bench.quarantined()
    assert bench.asked == [(bench.transcript_path, quarantine.EJECT_NEEDLES)]


def test_control_a_record_that_only_quotes_the_reason_halts_nothing() -> None:
    bench = Bench()
    quoted = quarantine.HALT_ATTACHMENT + generated.blank() + quarantine.STOP_REASON
    bench.transcript.append(
        {protocol.TYPE: protocol.USER, protocol.TIMESTAMP: bench.moment.isoformat(), protocol.MESSAGE: quoted}
    )
    assert bench.quarantined() is None


def test_control_a_halt_attachment_of_another_reason_halts_nothing() -> None:
    bench = Bench()
    bench.transcript.append(halt_record(bench.moment, generated.text()))
    assert bench.quarantined() is None


def test_must_name_an_eject_whose_reason_cannot_be_read_unknown() -> None:
    bench = Bench()
    bench.transcript.append(halt_record(bench.moment, quarantine.EJECT_PREFIX + generated.text()))
    assert bench.quarantined() == quarantine.UNKNOWN_WHY


def test_control_a_release_newer_than_the_eject_lifts_it() -> None:
    bench = Bench()
    bench.transcript.append(eject_record(bench.moment, generated.lowercase_token()))
    bench.release(later(bench.moment))
    assert bench.quarantined() is None


def test_must_halt_again_on_an_eject_after_the_release() -> None:
    bench, why = Bench(), generated.lowercase_token()
    released = later(bench.moment)
    bench.transcript.extend(
        [eject_record(bench.moment, generated.lowercase_token()), eject_record(later(released), why)]
    )
    bench.release(released)
    assert bench.quarantined() == why


def test_control_a_release_naming_no_time_releases_nothing() -> None:
    bench, why = Bench(), generated.lowercase_token()
    quarantine.quarantine(bench.session, why, None, bench.place())
    bench.release(generated.text())
    assert bench.quarantined() == why


def test_must_halt_on_a_written_record_with_no_release() -> None:
    bench, why = Bench(), generated.lowercase_token()
    quarantine.quarantine(bench.session, why, None, bench.place())
    assert bench.quarantined() == why


def test_control_a_record_older_than_the_release_is_lifted() -> None:
    bench = Bench()
    quarantine.quarantine(bench.session, generated.lowercase_token(), None, bench.place())
    bench.release(later(bench.moment))
    assert bench.quarantined() is None


def test_control_a_standing_record_never_reads_the_transcript() -> None:
    bench = Bench()
    quarantine.quarantine(bench.session, generated.lowercase_token(), None, bench.place())
    bench.quarantined()
    assert bench.asked == []


def test_control_no_record_and_no_transcript_eject_is_no_quarantine() -> None:
    assert Bench().quarantined() is None


def test_must_write_the_record_with_the_session_reason_moment_and_evidence() -> None:
    bench, why, evidence = Bench(), generated.lowercase_token(), generated.text()
    quarantine.quarantine(bench.session, why, evidence, bench.place())
    written = json.loads(bench.files.read_text(quarantine.record_path(bench.session, bench.root)))
    assert written == {
        quarantine.SESSION_ID: bench.session,
        quarantine.WHY: why,
        quarantine.AT: bench.moment.isoformat(),
        quarantine.EVIDENCE: evidence,
    }


def test_must_write_no_evidence_when_none_is_given() -> None:
    bench = Bench()
    quarantine.quarantine(bench.session, generated.lowercase_token(), None, bench.place())
    written = json.loads(bench.files.read_text(quarantine.record_path(bench.session, bench.root)))
    assert written[quarantine.EVIDENCE] is None


def test_must_fold_line_breaks_in_the_evidence_into_one_space() -> None:
    bench, first, second = Bench(), generated.lowercase_token(), generated.lowercase_token()
    quarantine.quarantine(bench.session, generated.lowercase_token(), first + CRLF + second, bench.place())
    written = json.loads(bench.files.read_text(quarantine.record_path(bench.session, bench.root)))
    assert written[quarantine.EVIDENCE] == first + quarantine.EVIDENCE_SPACE + second


def test_must_cut_the_evidence_at_its_limit() -> None:
    bench, kept = Bench(), generated.lowercase_token(quarantine.EVIDENCE_LIMIT)
    quarantine.quarantine(bench.session, generated.lowercase_token(), kept + generated.lowercase_token(), bench.place())
    written = json.loads(bench.files.read_text(quarantine.record_path(bench.session, bench.root)))
    assert written[quarantine.EVIDENCE] == kept


def test_must_return_the_stop_reason_naming_the_release() -> None:
    bench, why = Bench(), generated.lowercase_token()
    reason = quarantine.quarantine(bench.session, why, None, bench.place())
    assert reason == quarantine.STOP_REASON.format(why=why, release=quarantine.release_path(bench.session, bench.root))


def test_must_still_eject_and_record_the_error_when_the_record_cannot_be_written() -> None:
    bench, why = Bench(RefusingFolders()), generated.lowercase_token()
    reason = quarantine.quarantine(bench.session, why, None, bench.place())
    assert (reason, [type(error) for error in bench.errors]) == (
        quarantine.STOP_REASON.format(why=why, release=quarantine.release_path(bench.session, bench.root)),
        [NotADirectoryError],
    )


def test_must_read_an_unparsable_record_as_unreadable_and_record_the_error() -> None:
    bench = Bench()
    bench.files.write_text(quarantine.record_path(bench.session, bench.root), generated.text())
    assert (bench.quarantined(), bench.errors) == (quarantine.UNREADABLE_RECORD, [picks.first(bench.errors)])


def test_must_read_a_record_holding_no_object_as_unreadable() -> None:
    bench = Bench()
    bench.files.write_text(quarantine.record_path(bench.session, bench.root), json.dumps([generated.text()]))
    assert (bench.quarantined(), bench.errors) == (quarantine.UNREADABLE_RECORD, [])


def test_must_read_a_record_with_a_byte_order_mark() -> None:
    bench, why = Bench(), generated.lowercase_token()
    text = plain_words.BYTE_ORDER_MARK + json.dumps({quarantine.WHY: why})
    bench.files.write_text(quarantine.record_path(bench.session, bench.root), text)
    assert bench.quarantined() == why


def test_must_name_a_record_with_no_reason_unknown() -> None:
    bench = Bench()
    bench.files.write_text(quarantine.record_path(bench.session, bench.root), json.dumps({}))
    assert bench.quarantined() == quarantine.UNKNOWN_WHY


def test_must_keep_an_eject_with_no_readable_time_whatever_the_release() -> None:
    why = generated.lowercase_token()
    assert quarantine.newest_eject([(None, why)], datetime.fromtimestamp(generated.number(), UTC)) == why


def test_must_read_a_time_with_no_offset_as_utc() -> None:
    moment = datetime.fromtimestamp(generated.number(), UTC)
    assert quarantine.instant(moment.replace(tzinfo=None).isoformat()) == moment


def test_control_a_value_that_is_no_text_is_no_time() -> None:
    assert quarantine.instant(generated.number()) is None


def test_control_text_that_is_no_time_is_no_time() -> None:
    assert quarantine.instant(generated.text()) is None


def test_must_halt_with_continue_false_and_the_reason_naming_the_release() -> None:
    bench, why = Bench(), generated.lowercase_token()
    quarantine.quarantine(bench.session, why, None, bench.place())
    assert quarantine.halt_envelope(bench.session, bench.transcript_path, bench.place()) == {
        quarantine.CONTINUE: False,
        protocol.STOP_REASON: quarantine.STOP_REASON.format(
            why=why, release=quarantine.release_path(bench.session, bench.root)
        ),
    }


def test_control_a_session_not_quarantined_gets_no_halt() -> None:
    bench = Bench()
    assert quarantine.halt_envelope(bench.session, bench.transcript_path, bench.place()) is None
