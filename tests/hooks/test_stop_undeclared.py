from harness.hooks import stop_check as check
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import Raising, Recorder
from tests.words import folder, word


def undeclared(goal: str | None, files: FakeFiles, declaration: str, record: Recorder | None = None) -> bool:
    reads = check.Undeclared(
        active_goal=Recorder(goal), declaration_path=Recorder(declaration), record=record or Recorder()
    )
    return check.undeclared_under_goal(handle.named(word()), word(), word(), files, undeclared=reads)


def test_must_owe_a_declaration_while_a_goal_is_pinned_and_none_exists() -> None:
    assert undeclared(word(), FakeFiles(), folder(word())) is True


def test_control_a_declaration_under_a_goal_owes_nothing_here() -> None:
    files, declaration = FakeFiles(), folder(word())
    files.write_text(declaration, word())
    assert undeclared(word(), files, declaration) is False


def test_control_no_goal_pinned_owes_no_declaration() -> None:
    assert undeclared(None, FakeFiles(), folder(word())) is False


def test_must_ask_the_goal_and_the_declaration_by_the_safe_session_id() -> None:
    goal, path, root, session_id = Recorder(word()), Recorder(folder(word())), word(), word()
    transcript = handle.named(word())
    reads = check.Undeclared(active_goal=goal, declaration_path=path, record=Recorder())
    check.undeclared_under_goal(transcript, root, session_id, FakeFiles(), undeclared=reads)
    safe_id = session.safe_id(transcript, session_id)
    assert (goal.args, path.args) == ((transcript, root, safe_id), (safe_id,))


def test_must_record_a_read_that_raised_and_owe_nothing() -> None:
    raising, record = Raising(), Recorder()
    reads = check.Undeclared(active_goal=raising, declaration_path=Recorder(), record=record)
    owed = check.undeclared_under_goal(handle.named(word()), word(), word(), FakeFiles(), undeclared=reads)
    assert (owed, str(picks.first(record.args))) == (False, raising.message)


def test_must_build_the_live_reads_from_the_adapters() -> None:
    adapters = fake_adapters()
    assert check.process_undeclared(adapters).record == adapters.record
