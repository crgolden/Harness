import os
from collections.abc import Callable

import pytest

from harness import started_version
from harness.shared import harness_root
from harness.testing import generated
from tests.words import folder, line, word


def moved(commit: str) -> bytes:
    return line(generated.commit_sha(), commit, generated.text()).encode() + started_version.LINE_END


def no_folder() -> list[str]:
    return []


def one_folder() -> list[str]:
    return [word()]


def nested_folders() -> list[str]:
    return [word(), word()]


def test_must_name_the_commit_the_checkout_was_on_when_the_hook_started() -> None:
    commit = generated.commit_sha()
    before = moved(generated.commit_sha()) + moved(commit)
    after = before + moved(generated.commit_sha()) + moved(generated.commit_sha())
    assert started_version.commit_in(after, len(before)) == commit


def test_control_a_log_rewritten_shorter_names_no_commit() -> None:
    log = moved(generated.commit_sha())
    assert started_version.commit_in(log, len(log) + generated.count()) is None


def test_control_a_log_rewritten_so_the_old_end_falls_inside_a_line_names_no_commit() -> None:
    log = moved(generated.commit_sha())
    assert started_version.commit_in(log, len(log) - generated.count()) is None


def test_control_an_empty_log_names_no_commit() -> None:
    log = moved(generated.commit_sha())
    assert started_version.commit_in(log[len(log) :], len(())) is None


def test_control_a_line_that_names_no_new_commit_names_none() -> None:
    log = word().encode() + started_version.LINE_END
    assert started_version.commit_in(log, len(log)) is None


def test_must_count_from_the_moment_a_pull_already_writing_took_the_index() -> None:
    now = float(generated.number())
    locked = now - generated.count()
    assert started_version.began(now, locked) == locked


def test_control_a_checkout_nothing_writes_counts_from_now() -> None:
    now = float(generated.number())
    assert started_version.began(now, None) == now


def test_must_read_the_file_by_its_path_in_the_commit() -> None:
    root, commit, inner, name = folder(word()), generated.commit_sha(), word(), word()
    path = os.path.join(root, inner, name)
    named = started_version.GIT_SEPARATOR.join((inner, name))
    expected = started_version.REQUEST.format(commit=commit, path=named)
    assert started_version.request(root, commit, path).decode() == expected


def answered(*fields: str) -> bytes:
    return line(*fields).encode() + started_version.LINE_END


def test_must_read_the_size_of_the_file_git_answers_with() -> None:
    size = generated.number()
    header = answered(generated.commit_sha(), started_version.BLOB.decode(), str(size))
    assert started_version.blob_size(header) == size


def test_control_an_answer_that_is_no_file_has_no_size() -> None:
    header = answered(generated.commit_sha(), word(), str(generated.number()))
    assert started_version.blob_size(header) is None


def test_control_a_file_the_commit_does_not_hold_has_no_size() -> None:
    assert started_version.blob_size(answered(word(), word())) is None


def test_must_name_the_module_an_entry_file_is() -> None:
    root, package, module = folder(word()), word(), word()
    path = os.path.join(root, package, module + started_version.SOURCE_SUFFIX)
    assert started_version.module_name(root, path) == started_version.MODULE_JOIN.join((package, module))


@pytest.mark.parametrize("inside", [no_folder, one_folder, nested_folders])
def test_must_hold_every_folder_of_the_package(inside: Callable[[], list[str]]) -> None:
    root = folder(word())
    assert started_version.holds(root, os.path.join(root, started_version.PACKAGE, *inside()))


def test_control_the_folder_of_the_checkout_itself_is_not_held() -> None:
    root = folder(word())
    assert not started_version.holds(root, root)


def test_control_a_folder_whose_name_only_starts_like_the_package_is_not_held() -> None:
    root = folder(word())
    assert not started_version.holds(root, os.path.join(root, started_version.PACKAGE + word()))


def test_must_look_for_a_removed_module_in_its_package_s_folder() -> None:
    held, package, module = folder(word()), word(), word()
    name = started_version.MODULE_JOIN.join((started_version.PACKAGE, package, module))
    assert started_version.missing_source(name, [held]) == os.path.join(held, module + started_version.SOURCE_SUFFIX)


def test_must_look_for_a_removed_module_directly_in_the_package() -> None:
    held, module = folder(word()), word()
    name = started_version.MODULE_JOIN.join((started_version.PACKAGE, module))
    assert started_version.missing_source(name, [held]) == os.path.join(held, module + started_version.SOURCE_SUFFIX)


def test_control_a_missing_module_of_another_package_is_looked_for_nowhere() -> None:
    name = started_version.MODULE_JOIN.join((started_version.PACKAGE + word(), word()))
    assert started_version.missing_source(name, [folder(word())]) is None


def test_must_name_the_package_this_checkout_holds() -> None:
    assert os.path.basename(harness_root.PACKAGE) == started_version.PACKAGE
