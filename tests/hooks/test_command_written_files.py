import os
from typing import Any

from harness.hooks import stop_check as check
from harness.hooks import work_product_closure
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, bound, fake_adapters
from tests.hooks.stop_bench import Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


class Cadence:
    def __init__(self, checkout: str) -> None:
        self.targets: dict[str, str | None] = {}
        self.checkouts = [(os.path.normcase(checkout), generated.repo_name())]
        self.workspaces: list[str] = []

    def command_changed_checkout(self, command: str) -> str | None:
        return self.targets.get(command)

    def workspace_checkouts(self, workspace: str) -> list[tuple[str, str]]:
        self.workspaces.append(workspace)
        return self.checkouts


class Bench:
    def __init__(self) -> None:
        self.workspace = folder(word())
        self.checkout = os.path.join(self.workspace, generated.repo_name())
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(word()), self.session)
        self.cadence: Any = Cadence(self.checkout)
        self.cache: dict[Any, Any] = {}
        self.caches = Recorder(self.cache)
        self.changed: Any = Recorder([])
        self.files = FakeFiles()
        self.errors: list[BaseException] = []

    @property
    def writes(self) -> check.CommandWrites:
        return check.CommandWrites(
            cadence_module=lambda: self.cadence,
            decision_cache=self.caches,
            changed_files=self.changed,
            folder=self.files,
            record=self.errors.append,
        )

    def command_into(self, target: str | None) -> str:
        command = word()
        self.cadence.targets[command] = target
        return command

    def written(self, *commands: str) -> set[str]:
        return check.command_written_files(list(commands), self.transcript, self.workspace, writes=self.writes)

    def targeted(self) -> Any:
        return picks.first(self.changed.args).session_command_checkouts(self.transcript, word())


def test_must_build_the_live_bundle_from_the_module_readers() -> None:
    adapters = fake_adapters()
    reads = check.process_command_writes(adapters)
    loader = reads.cadence_module
    assert (*bound(loader), reads.decision_cache, reads.folder) == (
        check.cadence_module,
        dict(adapters=adapters),
        check.decision_cache,
        adapters.files,
    )


def test_control_no_cadence_hook_finds_no_written_file() -> None:
    bench = Bench()
    command = bench.command_into(bench.checkout)
    bench.cadence = None
    assert (bench.written(command), bench.changed.asked) == (set(), False)


def test_control_a_command_that_writes_nothing_asks_the_closure_nothing() -> None:
    bench = Bench()
    found = bench.written(bench.command_into(None))
    assert (found, bench.changed.asked, bench.cadence.workspaces) == (set(), False, [])


def test_must_target_the_checkout_a_command_writes_inside() -> None:
    bench = Bench()
    bench.written(bench.command_into(os.path.join(bench.checkout, word())))
    assert bench.targeted() == {os.path.normcase(bench.checkout)}


def test_must_target_the_checkout_a_command_names_itself() -> None:
    bench = Bench()
    bench.written(bench.command_into(bench.checkout))
    assert bench.targeted() == {os.path.normcase(bench.checkout)}


def test_control_a_sibling_whose_name_extends_the_checkout_is_no_target() -> None:
    bench = Bench()
    bench.written(bench.command_into(bench.checkout + word()))
    assert bench.targeted() == set()


def test_control_a_folder_outside_every_checkout_is_no_target() -> None:
    bench = Bench()
    bench.written(bench.command_into(folder(word())))
    assert bench.targeted() == set()


def test_must_read_a_relative_target_from_the_working_folder() -> None:
    bench = Bench()
    bench.files.working = bench.workspace
    bench.written(bench.command_into(os.path.basename(bench.checkout)))
    assert bench.targeted() == {os.path.normcase(bench.checkout)}


def test_must_match_a_target_whatever_its_case() -> None:
    bench = Bench()
    bench.written(bench.command_into(bench.checkout.upper()))
    assert bench.targeted() == {os.path.normcase(bench.checkout)}


def test_must_list_the_workspace_s_checkouts() -> None:
    bench = Bench()
    bench.written(bench.command_into(bench.checkout))
    assert bench.cadence.workspaces == [bench.workspace]


def test_must_hand_the_closure_the_session_s_reads() -> None:
    bench = Bench()
    bench.written(bench.command_into(bench.checkout))
    _, *handed = bench.changed.args
    assert tuple(handed) == (
        bench.transcript,
        bench.workspace,
        bench.cache,
        bench.session,
        bench.cadence.checkouts,
        set(),
    )


def test_must_hand_the_closure_the_decision_s_git_cache() -> None:
    bench = Bench()
    bench.written(bench.command_into(bench.checkout))
    assert bench.caches.args == (check.GIT_STATE,)


def test_must_name_each_file_the_closure_attributes_by_its_full_path() -> None:
    bench = Bench()
    inner, name = word(), word()
    bench.changed.answer = [(generated.repo_name(), bench.checkout, inner + work_product_closure.SLASH + name)]
    found = bench.written(bench.command_into(bench.checkout))
    assert found == {os.path.join(bench.checkout, inner, name)}


def test_must_record_a_closure_read_that_raised_and_find_no_written_file() -> None:
    bench = Bench()
    raising = Raising()
    bench.changed = raising
    found = bench.written(bench.command_into(bench.checkout))
    assert (found, str(picks.first(bench.errors))) == (set(), raising.message)


def test_must_record_a_cadence_load_that_raised_and_find_no_written_file() -> None:
    bench, loader = Bench(), Raising()
    writes = check.CommandWrites(
        cadence_module=loader,
        decision_cache=bench.caches,
        changed_files=bench.changed,
        folder=bench.files,
        record=bench.errors.append,
    )
    found = check.command_written_files([word()], bench.transcript, bench.workspace, writes=writes)
    assert (found, str(picks.first(bench.errors))) == (set(), loader.message)
