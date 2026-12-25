import os

from harness.hooks import parking_lot_commits
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, git_args, plain_words, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import fake_adapters
from tests.words import word


def path() -> str:
    return generated.file_name(os.extsep + word())


def test_must_advise_the_status_options_the_parking_lot_check_lists_paths_by() -> None:
    options = plain_words.SPACE.join((git_args.NO_RENAMES, parking_lot_commits.UNTRACKED_ALL))
    assert options in check.refused(check.UNPARKED_COMMIT_REASON, problems=generated.text())


def owed_repos(count: int) -> dict[str, list[str]]:
    owed: dict[str, list[str]] = {}
    while len(owed) < count:
        owed[generated.repo_name()] = [path()]
    return owed


def state(reason: str) -> str:
    _, _, body = reason.partition(text_lines.LINE_END)
    return body


def owed_line(repo: str, tag: str, *paths: str) -> str:
    return check.OWED_LINE.format(repo=repo, tag=tag, paths=check.COMMIT_PATHS_JOIN.join(paths))


def message(*lines: str) -> str:
    return text_lines.LINE_END.join(lines)


def test_must_name_an_ambiguous_path_with_each_qualified_spelling() -> None:
    name, first, second = path(), generated.repo_name(), generated.repo_name()
    spellings = check.AMBIGUOUS_OR.join(
        (check.QUALIFIED_PATH.format(repo=first, path=name), check.QUALIFIED_PATH.format(repo=second, path=name))
    )
    expected = check.said(
        check.AMBIGUOUS_LINE, path=name, repos=check.COMMIT_PATHS_JOIN.join((first, second)), spellings=spellings
    )
    assert expected in check.commit_state_reason({}, {}, [], {name: [first, second]})


def test_must_tell_a_stale_repo_which_paths_not_to_list() -> None:
    repo, first, second = generated.repo_name(), path(), path()
    reason = check.commit_state_reason({}, {repo: [first, second]}, [])
    assert check.said(check.STALE_LINE, repo=repo, paths=check.COMMIT_PATHS_JOIN.join((first, second))) in reason


def test_must_tag_an_owed_repo_no_block_names() -> None:
    repo, name = generated.repo_name(), path()
    reason = check.commit_state_reason({repo: [name]}, {}, [repo])
    assert owed_line(repo, check.said(check.OWED_UNNAMED_TAG), name) in reason


def test_control_an_owed_repo_a_block_names_is_only_owed() -> None:
    repo, name = generated.repo_name(), path()
    reason = check.commit_state_reason({repo: [name]}, {}, [])
    assert owed_line(repo, check.OWED_TAG, name) in reason
    assert check.said(check.OWED_UNNAMED_TAG) not in reason


def test_must_open_with_the_stale_head_when_a_block_is_stale() -> None:
    reason = check.commit_state_reason({generated.repo_name(): [path()]}, {generated.repo_name(): [path()]}, [])
    assert reason.startswith(check.refused(check.COMMIT_STALE_HEAD))


def test_must_open_with_the_missing_head_when_nothing_is_stale() -> None:
    repo = generated.repo_name()
    assert check.commit_state_reason({repo: [path()]}, {}, [repo]).startswith(check.refused(check.COMMIT_MISSING_HEAD))


def test_must_show_nothing_for_no_state() -> None:
    assert state(check.commit_state_reason({}, {}, [])) == check.said(check.COMMIT_STATE_BODY, state=check.NOTHING)


def test_must_count_the_lines_past_those_shown() -> None:
    past = generated.count()
    owed = owed_repos(check.COMMIT_STATE_SHOWN + past)
    assert check.said(check.MORE_LINES, count=past) in check.commit_state_reason(owed, {}, [])


def test_control_no_count_while_every_line_is_shown() -> None:
    owed = owed_repos(check.COMMIT_STATE_SHOWN)
    assert check.said(check.MORE_LINES, count=generated.count()) not in check.commit_state_reason(owed, {}, [])


def test_must_take_a_parked_messages_first_line_under_its_cards_repo() -> None:
    repo, subject = generated.repo_name(), generated.text()
    entry = {
        parking_lot_commits.CARD_REPO: repo,
        claude_code_protocol.MESSAGE: message(subject, generated.blank(), generated.text()),
    }
    assert check.parked_subjects(handle.named(word()), [(word(), entry)], commits=fake_adapters()) == {repo: [subject]}


def test_must_take_the_repo_from_a_worktree_key() -> None:
    repo, subject = generated.repo_name(), generated.text()
    key = repo + parking_lot_commits.KEY_SEPARATOR + word()
    parked = [(key, {claude_code_protocol.MESSAGE: subject})]
    assert check.parked_subjects(handle.named(word()), parked, commits=fake_adapters()) == {repo: [subject]}


def test_must_skip_blank_lines_before_the_subject() -> None:
    repo, subject = generated.repo_name(), generated.text()
    entry = {claude_code_protocol.MESSAGE: message(generated.blank(), subject)}
    assert check.parked_subjects(handle.named(word()), [(repo, entry)], commits=fake_adapters()) == {repo: [subject]}


def test_must_list_each_parked_subject_of_one_repo() -> None:
    repo, first, second = generated.repo_name(), generated.text(), generated.text()
    held = [(repo, {claude_code_protocol.MESSAGE: first}), (repo, {claude_code_protocol.MESSAGE: second})]
    assert check.parked_subjects(handle.named(word()), held, commits=fake_adapters()) == {repo: [first, second]}


def test_control_an_entry_with_no_message_gives_no_subject() -> None:
    assert check.parked_subjects(handle.named(word()), [(generated.repo_name(), {})], commits=fake_adapters()) == {}
