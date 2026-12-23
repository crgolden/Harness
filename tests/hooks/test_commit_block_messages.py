import os
from typing import Any

import pytest

from harness.hooks import commit_blocks as blocks
from harness.shared import git_args, plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, word


def file() -> str:
    return generated.file_name(os.extsep + word())


def nested() -> str:
    return blocks.SLASH.join((word(), file()))


def dotfile() -> str:
    return os.extsep + word()


def qualified(repo: str, path: str) -> str:
    return blocks.SLASH.join((repo, path))


def message(subject: str, *lines: str) -> str:
    return text_lines.LINE_END.join(
        (generated.text(), plain_words.FENCE, subject, generated.blank(), *lines, plain_words.FENCE)
    )


def labeled(*paths: str, files_label: str = picks.first(blocks.FILES_LABELS)) -> str:
    label = files_label + blocks.LABEL_MARK
    return line(label, (blocks.LIST_COMMA + plain_words.SPACE).join(paths))


def listing(*paths: str) -> str:
    return message(generated.text(), labeled(*paths))


def joined(*messages: str) -> str:
    return text_lines.LINE_END.join(messages)


def in_order(*paths: str) -> list[str]:
    return sorted(paths)


def missing_of(text: str, session: Any, dirty: Any, **options: Any) -> list[str]:
    _, _, missing, _ = blocks.judge_commit_blocks(text, session, dirty, **options)
    return missing


def porcelain_line(path: str) -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START - len(plain_words.SPACE)) + plain_words.SPACE + path


def test_must_owe_a_dirty_written_file_no_block_names() -> None:
    repo, path = generated.repo_name(), file()
    owed, stale, missing, ambiguous = blocks.judge_commit_blocks(generated.text(), {repo: {path}}, {repo: [path]})
    assert (owed, stale, missing, ambiguous) == ({repo: [path]}, {}, [repo], {})


def test_control_a_block_listing_the_dirty_file_covers_its_repo() -> None:
    repo, path = generated.repo_name(), file()
    assert missing_of(listing(path), {repo: {path}}, {repo: [path]}) == []


def test_control_a_block_carrying_the_parked_subject_covers_its_repo_with_no_list() -> None:
    repo, path, subject = generated.repo_name(), file(), generated.text()
    assert missing_of(message(subject), {repo: {path}}, {repo: [path]}, parked={repo: [subject]}) == []


def test_must_miss_a_repo_whose_block_carries_another_repos_parked_subject() -> None:
    repo, path, subject = generated.repo_name(), file(), generated.text()
    parked = {generated.repo_name(): [subject]}
    assert missing_of(message(subject), {repo: {path}}, {repo: [path]}, parked=parked) == [repo]


def test_must_miss_a_repo_whose_block_lists_nothing_with_nothing_parked() -> None:
    repo, path = generated.repo_name(), file()
    assert missing_of(message(generated.text()), {repo: {path}}, {repo: [path]}) == [repo]


def test_control_a_path_written_with_its_repo_first_names_the_file() -> None:
    repo, path = generated.repo_name(), file()
    assert missing_of(listing(qualified(repo, path)), {repo: {path}}, {repo: [path]}) == []


def test_control_a_clean_repo_owes_nothing() -> None:
    repo = generated.repo_name()
    owed, _, missing, _ = blocks.judge_commit_blocks(generated.text(), {repo: {file()}}, {repo: []})
    assert (owed, missing) == ({}, [])


def test_control_a_repo_git_did_not_answer_for_is_never_judged() -> None:
    repo, path = generated.repo_name(), file()
    owed, stale, missing, _ = blocks.judge_commit_blocks(listing(path), {repo: {path}}, {})
    assert (owed, stale, missing) == ({}, {}, [])


def test_control_another_writers_dirty_file_is_not_owed() -> None:
    repo = generated.repo_name()
    assert picks.first(blocks.judge_commit_blocks(generated.text(), {repo: {file()}}, {repo: [file()]})) == {}


def test_must_owe_the_whole_tree_of_a_repo_remembered_without_paths() -> None:
    repo, first, second = generated.repo_name(), file(), file()
    owed, _, missing, _ = blocks.judge_commit_blocks(generated.text(), {repo: None}, {repo: [first, second]})
    assert (owed, missing) == ({repo: in_order(first, second)}, [repo])


def test_control_a_block_naming_any_dirty_file_covers_a_repo_remembered_without_paths() -> None:
    repo, first, second = generated.repo_name(), file(), file()
    assert missing_of(listing(first), {repo: None}, {repo: [first, second]}) == []


def test_must_miss_the_repo_no_block_covers_beside_one_a_block_does() -> None:
    repo, other, path, other_path = generated.repo_name(), generated.repo_name(), file(), nested()
    session: dict[str, set[str] | None] = {repo: {path}, other: {other_path}}
    dirty = {repo: [path], other: [other_path]}
    assert missing_of(listing(path), session, dirty) == [other]


def test_control_a_block_for_each_dirty_repo_misses_none() -> None:
    repo, other, path, other_path = generated.repo_name(), generated.repo_name(), file(), nested()
    session: dict[str, set[str] | None] = {repo: {path}, other: {other_path}}
    dirty = {repo: [path], other: [other_path]}
    assert missing_of(joined(listing(path), listing(other_path)), session, dirty) == []


def test_control_a_landed_file_is_not_owed() -> None:
    repo, path = generated.repo_name(), file()
    assert (
        picks.first(blocks.judge_commit_blocks(generated.text(), {repo: {path}}, {repo: [path]}, {repo: {path}})) == {}
    )


def test_must_still_owe_the_neighbour_of_a_landed_file() -> None:
    repo, landed, open_file = generated.repo_name(), file(), file()
    session: dict[str, set[str] | None] = {repo: {landed, open_file}}
    owed = picks.first(
        blocks.judge_commit_blocks(generated.text(), session, {repo: [landed, open_file]}, {repo: {landed}})
    )
    assert owed == {repo: [open_file]}


def test_must_call_stale_a_block_listing_a_written_file_clean_now() -> None:
    repo, committed, open_file = generated.repo_name(), nested(), nested()
    session: dict[str, set[str] | None] = {repo: {committed, open_file}}
    assert picks.second(blocks.judge_commit_blocks(listing(committed), session, {repo: [open_file]})) == {
        repo: [committed]
    }


def test_control_a_block_naming_only_the_still_dirty_file_is_not_stale() -> None:
    repo, committed, open_file = generated.repo_name(), nested(), nested()
    session: dict[str, set[str] | None] = {repo: {committed, open_file}}
    _, stale, missing, _ = blocks.judge_commit_blocks(listing(open_file), session, {repo: [open_file]})
    assert (stale, missing) == ({}, [])


def test_must_miss_and_not_call_stale_a_dropped_block_for_the_still_dirty_file() -> None:
    repo, committed, open_file = generated.repo_name(), nested(), nested()
    session: dict[str, set[str] | None] = {repo: {committed, open_file}}
    _, stale, missing, _ = blocks.judge_commit_blocks(generated.text(), session, {repo: [open_file]})
    assert (stale, missing) == ({}, [repo])


def test_must_call_stale_a_block_for_a_repo_clean_now() -> None:
    repo, path = generated.repo_name(), file()
    assert picks.second(blocks.judge_commit_blocks(listing(path), {repo: {path}}, {repo: []})) == {repo: [path]}


def test_must_cover_neither_repo_with_a_bare_name_both_hold() -> None:
    repo, other, path = generated.repo_name(), generated.repo_name(), file()
    session: dict[str, set[str] | None] = {repo: {path}, other: {path}}
    _, _, missing, ambiguous = blocks.judge_commit_blocks(listing(path), session, {repo: [path], other: []})
    assert (missing, ambiguous) == ([repo], {path: in_order(repo, other)})


def test_must_miss_the_same_name_in_a_repo_another_repos_block_names() -> None:
    repo, other, path = generated.repo_name(), generated.repo_name(), file()
    session: dict[str, set[str] | None] = {repo: {path}, other: {path}}
    text = listing(qualified(repo, path))
    assert missing_of(text, session, {repo: [path], other: [path]}) == [other]


def test_control_a_block_with_no_list_line_names_nothing() -> None:
    assert blocks.block_file_lines(message(generated.text(), generated.text())) == []


def test_control_a_path_inside_a_sentence_is_no_list() -> None:
    assert blocks.block_file_lines(message(generated.text(), line(word(), nested(), word()))) == []


def test_control_a_word_and_colon_in_prose_is_no_list() -> None:
    text = message(generated.text(), line(word(), word()) + blocks.LABEL_MARK + word())
    assert blocks.block_file_lines(text) == []


def test_must_read_a_list_after_its_label_on_one_line() -> None:
    path = nested()
    assert blocks.block_file_lines(listing(path)) == [path]


@pytest.mark.parametrize("files_label", blocks.FILES_LABELS)
def test_must_read_a_label_in_capitals(files_label: str) -> None:
    path = file()
    label = files_label.upper() + blocks.LABEL_MARK
    assert blocks.block_file_lines(message(generated.text(), line(label, path))) == [path]


@pytest.mark.parametrize("bullet", blocks.BULLETS)
def test_must_read_a_bulleted_path(bullet: str) -> None:
    path = nested()
    bulleted = line(bullet, path)
    assert blocks.block_file_lines(message(generated.text(), bulleted)) == [path]


def test_must_read_a_bare_path_line() -> None:
    path = nested()
    assert blocks.block_file_lines(message(generated.text(), generated.blank() + path)) == [path]


def test_must_read_a_code_marked_path_without_its_marks() -> None:
    path = nested()
    marked = blocks.CODE_MARK + path + blocks.CODE_MARK
    assert blocks.block_file_lines(message(generated.text(), marked)) == [path]


def test_must_read_every_path_of_a_comma_list() -> None:
    first, second = nested(), file()
    assert blocks.block_file_lines(listing(first, second)) == [first, second]


def test_must_keep_a_dotfile_beside_a_path() -> None:
    first, second = dotfile(), nested()
    assert blocks.block_file_lines(listing(first, second)) == [first, second]


def test_must_read_the_lists_of_every_block() -> None:
    first, second = nested(), nested()
    assert blocks.block_file_lines(joined(listing(first), listing(second))) == [first, second]


def test_control_a_list_line_outside_every_fence_names_nothing() -> None:
    assert blocks.block_file_lines(joined(message(generated.text()), labeled(nested()))) == []


def test_must_read_a_backslash_status_path_with_forward_slashes() -> None:
    folder, name = word(), file()
    status = porcelain_line(folder + blocks.BACKSLASH + name)
    assert blocks.porcelain_paths(status) == [qualified(folder, name)]


def test_must_read_an_untracked_folder_without_its_trailing_slash() -> None:
    folder = word()
    assert blocks.porcelain_paths(porcelain_line(folder + blocks.SLASH)) == [folder]


def test_must_read_one_path_per_status_line() -> None:
    first, second = nested(), file()
    output = text_lines.LINE_END.join((porcelain_line(first), porcelain_line(second)))
    assert blocks.porcelain_paths(output) == [first, second]


def test_must_match_a_spelling_with_its_repo_first() -> None:
    path = nested()
    assert blocks.same_file(path, qualified(generated.repo_name(), path))


def test_must_match_a_bare_name_to_its_path() -> None:
    folder, name = word(), file()
    assert blocks.same_file(name, qualified(folder, name))


def test_must_match_a_backslash_spelling() -> None:
    folder, name = word(), file()
    assert blocks.same_file(folder + blocks.BACKSLASH + name, qualified(folder, name))


def test_must_match_a_spelling_in_capitals() -> None:
    path = nested()
    assert blocks.same_file(path.upper(), path)


def test_must_match_a_spelling_opening_with_the_current_folder() -> None:
    path = nested()
    assert blocks.same_file(blocks.PATH_EDGES + path, path)


def test_control_another_name_in_the_same_folder_is_another_file() -> None:
    folder = word()
    assert not blocks.same_file(qualified(folder, file()), qualified(folder, file()))


def test_control_the_same_name_in_another_folder_is_another_file() -> None:
    name = file()
    assert not blocks.same_file(qualified(word(), name), qualified(word(), name))
