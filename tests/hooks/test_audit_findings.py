import json
import os
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import audit_findings as findings
from harness.hooks import declaration_fields, parking_lot_fields
from harness.shared import plain_words, session_home
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import folder, line, word

NOW = datetime.fromtimestamp(generated.number() * generated.number(), UTC)
HOST = generated.uppercase_token()
DETAIL = generated.text()


def key_of(*parts: str) -> str:
    return findings.KEY_SEPARATOR.join(parts)


KEY = key_of(findings.VERSION_AUDIT, HOST, generated.lowercase_token())


def owed_with_detail(key: str) -> str:
    return findings.OWED_ROW.format(key=key) + findings.OWED_DETAIL.format(detail=DETAIL)


OWED = owed_with_detail(KEY)


def drive_folder() -> str:
    return folder(word())


def write(
    files: FakeFiles, root: str, skill: str, keys: Iterable[str], at: datetime = NOW, prefix: str | None = None
) -> None:
    rows = [{findings.KEY: key, findings.DETAIL: DETAIL} for key in keys]
    record = {generated.lowercase_token(): skill, findings.AT: at.isoformat(), findings.ROWS: rows}
    path = os.path.join(findings.findings_directory(root), skill + session_home.JSON_SUFFIX)
    text = json.dumps(record)
    files.write_text(path, prefix + text if prefix else text)


def both(files: FakeFiles, version_keys: Iterable[str] = (KEY,), fleet_keys: Iterable[str] = ()) -> str:
    root = drive_folder()
    write(files, root, findings.VERSION_AUDIT, version_keys)
    write(files, root, findings.FLEET_AUDIT, fleet_keys)
    write(files, root, findings.REPO_AUDIT, [])
    return root


def item(text: str) -> dict[str, Any]:
    return {findings.REPOS: {generated.repo_name(): [{declaration_fields.ITEM: text, declaration_fields.DONE: True}]}}


def deferred(reason: str) -> dict[str, Any]:
    return {findings.REPOS: {}, findings.DEFERRED: [{findings.KEY: KEY, findings.REASON: reason}]}


def numbered(number: int) -> str:
    return parking_lot_fields.QUESTION_LETTER + str(number)


def question() -> str:
    return numbered(generated.number())


def uncovered(data: object, **options: Any) -> list[str]:
    files = FakeFiles()
    return findings.uncovered_rows(data, both(files), NOW, files=files, **options)


def test_must_owe_a_fresh_row_no_declaration_names() -> None:
    assert uncovered(item(generated.text())) == [OWED]


def test_control_a_row_an_item_names_is_covered() -> None:
    assert uncovered(item(line(word(), KEY))) == []


def test_control_a_row_a_dropped_entry_names_is_covered() -> None:
    dropped = {generated.repo_name(): [{declaration_fields.ITEM: KEY, declaration_fields.APPROVAL: generated.text()}]}
    assert uncovered({findings.REPOS: {}, findings.DROPPED: dropped}) == []


def test_control_a_row_deferred_to_a_parked_question_is_covered() -> None:
    assert uncovered(deferred(line(generated.text(), question()))) == []


def test_control_a_deferral_whose_holder_is_live_is_covered() -> None:
    held = question()
    assert uncovered(deferred(line(generated.text(), held)), holder_live=lambda holder: holder == held) == []


def test_must_owe_a_deferral_whose_holder_is_not_live() -> None:
    reason = findings.HANDOFF_PREFIX + generated.lowercase_token()
    assert uncovered(deferred(reason), holder_live=lambda holder: False) == [OWED]


def test_must_owe_a_row_deferred_with_no_holder() -> None:
    assert uncovered(deferred(generated.lowercase_token())) == [OWED]


def test_a_host_the_fleet_audit_could_not_reach_owes_none_of_its_rows() -> None:
    files = FakeFiles()
    reach = key_of(findings.FLEET_AUDIT, HOST, findings.REACH_CHECK)
    root = both(files, fleet_keys=[reach])
    assert findings.uncovered_rows(item(generated.text()), root, NOW, files=files) == []


def test_must_still_owe_another_hosts_rows_beside_an_unreachable_one() -> None:
    files = FakeFiles()
    reach = key_of(findings.FLEET_AUDIT, HOST + generated.uppercase_token(), findings.REACH_CHECK)
    root = both(files, fleet_keys=[reach])
    assert findings.uncovered_rows(item(generated.text()), root, NOW, files=files) == [OWED]


def test_must_owe_a_row_with_no_detail_by_its_key_alone() -> None:
    assert findings.owed({findings.KEY: KEY}) == findings.OWED_ROW.format(key=KEY)


def test_must_read_no_host_from_a_key_of_too_few_parts() -> None:
    assert findings.row_host({findings.KEY: generated.lowercase_token()}) is None


def test_must_read_no_host_from_a_row_with_no_key() -> None:
    assert findings.row_host({}) is None


def test_deferral_holders_names_each_hand_off_and_question_lowercased() -> None:
    row, first, second = generated.uppercase_token(), generated.number(), generated.number()
    spoken = line(findings.HANDOFF_PREFIX + row, word(), numbered(first).upper(), numbered(second))
    expected = [findings.HANDOFF_PREFIX + row.lower(), numbered(first), numbered(second)]
    assert findings.deferral_holders(spoken) == expected


def test_must_owe_an_audit_with_no_run_on_record() -> None:
    files, root = FakeFiles(), drive_folder()
    write(files, root, findings.FLEET_AUDIT, [])
    write(files, root, findings.REPO_AUDIT, [])
    expected = [findings.NO_RUN_FINDING.format(skill=findings.VERSION_AUDIT)]
    assert findings.uncovered_rows(item(generated.text()), root, NOW, files=files) == expected


def test_must_owe_an_audit_older_than_a_day() -> None:
    files, root = FakeFiles(), drive_folder()
    old = NOW - findings.MAX_AGE - timedelta(seconds=generated.number())
    write(files, root, findings.FLEET_AUDIT, [])
    write(files, root, findings.REPO_AUDIT, [])
    write(files, root, findings.VERSION_AUDIT, [], at=old)
    expected = [findings.STALE_RUN.format(skill=findings.VERSION_AUDIT, at=old.isoformat())]
    assert findings.uncovered_rows(item(generated.text()), root, NOW, files=files) == expected


def test_must_read_a_record_that_opens_with_a_byte_order_mark() -> None:
    files, root = FakeFiles(), drive_folder()
    write(files, root, findings.VERSION_AUDIT, [KEY], prefix=plain_words.BYTE_ORDER_MARK)
    assert findings.rows(findings.read_findings(findings.VERSION_AUDIT, root, files)) == [
        {findings.KEY: KEY, findings.DETAIL: DETAIL}
    ]


def test_control_two_fresh_runs_with_nothing_open_owe_nothing() -> None:
    files = FakeFiles()
    root = both(files, version_keys=())
    assert findings.uncovered_rows(item(generated.text()), root, NOW, files=files) == []


def test_must_owe_an_operator_message_the_session_audit_holds_open() -> None:
    files, session = FakeFiles(), generated.session_id()
    root = both(files, version_keys=())
    message = key_of(generated.lowercase_token(), session, generated.lowercase_token())
    write(files, root, findings.session_audit_file(session), [message])
    expected = [owed_with_detail(message)]
    assert findings.uncovered_rows(item(generated.text()), root, NOW, session, files=files) == expected


def test_control_another_sessions_open_messages_owe_this_session_nothing() -> None:
    files, session = FakeFiles(), generated.session_id()
    root = both(files, version_keys=())
    message = key_of(generated.lowercase_token(), session, generated.lowercase_token())
    write(files, root, findings.session_audit_file(session), [message])
    assert findings.uncovered_rows(item(generated.text()), root, NOW, generated.session_id(), files=files) == []
