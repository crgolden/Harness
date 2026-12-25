import os

from harness.hooks import stop_check as check
from harness.hooks import work_product_closure
from harness.shared import gate_status, session_home
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import Recorder
from tests.words import folder, word


class RefusingProbes(FakeFiles):
    def is_dir(self, path: str) -> bool:
        raise PermissionError(path)


def test_must_ask_no_fix_of_a_red_record_mid_merge() -> None:
    state = Recorder((gate_status.RED, {}))
    trees = check.RedTrees(
        merge_in_progress=Recorder(True),
        gate_state=state,
        checkouts=Recorder([]),
        recorded_path=Recorder(None),
        holds_gated_tree=Recorder(True),
    )
    assert (check.failed_on_this_tree(word(), word(), word(), word(), adapters=trees), state.asked) == (False, False)


def merging(files: FakeFiles) -> str:
    checkout = folder(word())
    git_folder = os.path.join(checkout, session_home.DOT_GIT)
    files.make_dirs(git_folder)
    files.write_text(os.path.join(git_folder, work_product_closure.MERGE_HEAD), word())
    return checkout


def test_must_answer_the_closure_modules_merge_read() -> None:
    files = FakeFiles()
    assert check.merge_pending(merging(files), adapters=fake_adapters(files)) is True


def test_control_a_checkout_with_no_merge_head_is_no_merge() -> None:
    assert check.merge_pending(folder(word()), adapters=fake_adapters()) is False


def test_must_read_a_merge_read_that_raised_as_no_merge() -> None:
    errors: list[BaseException] = []
    pending = check.merge_pending(folder(word()), adapters=fake_adapters(RefusingProbes(), errors=errors))
    assert (pending, [type(error) for error in errors]) == (False, [PermissionError])
