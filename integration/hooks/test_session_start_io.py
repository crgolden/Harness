import contextlib
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

from harness import launch_session_start
from harness.adapters import file_io, session_start_io
from harness.hooks import session_start
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, git_args, messages
from harness.testing import generated
from integration.entry_runs import entry_environment, entry_run

BRANCH = generated.lowercase_token()
IDENTITY = (
    git_args.CONFIG_OPTION,
    git_args.SETTING_JOIN.join((git_args.USER_NAME, generated.lowercase_token())),
    git_args.CONFIG_OPTION,
    git_args.SETTING_JOIN.join((git_args.USER_EMAIL, generated.email())),
    git_args.CONFIG_OPTION,
    git_args.NO_FSMONITOR,
)
INITIAL_BRANCH = git_args.SETTING_JOIN.join((git_args.INITIAL_BRANCH, BRANCH))
BRANCH_REF = git_args.HEADS_PREFIX + BRANCH


@pytest.fixture
def directory(tmp_path: Path) -> str:
    return str(tmp_path)


def named(directory: str) -> str:
    return os.path.join(directory, generated.lowercase_token())


def git(where: str, *arguments: str) -> str:
    command = [git_args.GIT, *IDENTITY, git_args.CHECKOUT_OPTION, where, *arguments]
    return subprocess.run(command, capture_output=True, text=True, check=True).stdout.strip()


def commit(where: str) -> None:
    file_io.write_text(os.path.join(where, generated.file_name(generated.extension())), generated.text())
    git(where, git_args.ADD, git_args.ALL)
    git(where, git_args.COMMIT, git_args.QUIET, git_args.MESSAGE_OPTION, generated.text())


def push(where: str) -> None:
    git(where, git_args.PUSH, git_args.QUIET, git_args.ORIGIN, BRANCH)


def cloned(origin: str, where: str) -> None:
    command = [git_args.GIT, *IDENTITY, git_args.CLONE, git_args.QUIET, origin, where]
    subprocess.run(command, check=True, capture_output=True)


def head(where: str) -> str:
    return git(where, git_args.REV_PARSE, git_args.HEAD)


def clones(directory: str) -> tuple[str, str]:
    origin = named(directory)
    command = [git_args.GIT, git_args.INIT, git_args.QUIET, git_args.BARE, INITIAL_BRANCH, origin]
    subprocess.run(command, check=True)
    pusher = named(directory)
    cloned(origin, pusher)
    git(pusher, git_args.SYMBOLIC_REF, git_args.HEAD, BRANCH_REF)
    commit(pusher)
    push(pusher)
    checkout = named(directory)
    cloned(origin, checkout)
    git(checkout, git_args.CONFIG, git_args.FSMONITOR, git_args.OFF)
    return checkout, pusher


def test_must_cut_a_temp_root_from_its_inheritance_and_read_it_back_secured(directory: str) -> None:
    root = named(directory)
    os.makedirs(root)
    assert session_start_io.protect_temp_root(root) == session_start.RESECURED
    assert session_start_io.protect_temp_root(root) == session_start.SECURED


def test_control_a_missing_temp_root_is_created_secured(directory: str) -> None:
    root = named(directory)
    assert session_start_io.protect_temp_root(root) == session_start.CREATED
    assert os.path.isdir(root)


@pytest.fixture
def link(directory: str) -> Iterator[str]:
    destination = named(directory)
    os.makedirs(destination)
    path = named(destination)
    yield path
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)


def test_must_make_a_junction_read_it_back_and_remove_it_keeping_its_target(directory: str, link: str) -> None:
    target = named(named(directory))
    os.makedirs(target)
    file_io.write_text(os.path.join(target, session_start.SKILL_FILE), generated.text())
    made = session_start.SkillAction(session_start.LINK, link, target, messages.Text(generated.text()))
    removed = session_start.SkillAction(session_start.REMOVE, link, target, messages.Text(generated.text()))
    assert session_start_io.apply_skill_action(made) is None
    (entry,) = session_start_io.skill_entries(os.path.dirname(link))
    assert entry.target is not None
    assert (os.path.normcase(entry.target), entry.target_has_skill) == (os.path.normcase(target), True)
    assert session_start_io.apply_skill_action(removed) is None
    assert not os.path.lexists(link)
    assert os.path.isfile(os.path.join(target, session_start.SKILL_FILE))


def skill_folder(directory: str) -> str:
    folder = named(named(directory))
    os.makedirs(folder)
    file_io.write_text(os.path.join(folder, session_start.SKILL_FILE), generated.text())
    return folder


def test_must_repoint_a_junction_to_the_new_target_keeping_both_targets(directory: str, link: str) -> None:
    old_target, new_target = skill_folder(directory), skill_folder(directory)
    made = session_start.SkillAction(session_start.LINK, link, old_target, messages.Text(generated.text()))
    moved = session_start.SkillAction(session_start.REPOINT, link, new_target, messages.Text(generated.text()))
    assert (session_start_io.apply_skill_action(made), session_start_io.apply_skill_action(moved)) == (None, None)
    (entry,) = session_start_io.skill_entries(os.path.dirname(link))
    assert entry.target is not None
    kept = [os.path.isfile(os.path.join(target, session_start.SKILL_FILE)) for target in (old_target, new_target)]
    assert (os.path.normcase(entry.target), kept) == (os.path.normcase(new_target), [True, True])


def test_must_advance_a_checkout_one_commit_behind_its_origin(directory: str) -> None:
    checkout, pusher = clones(directory)
    commit(pusher)
    push(pusher)
    result = session_start.sync(session_start_io.CheckoutGit(checkout), None)
    assert result.state == session_start.ADVANCED
    assert head(checkout) == head(pusher)


def test_control_a_current_checkout_is_left_where_it_is(directory: str) -> None:
    checkout, _ = clones(directory)
    before = head(checkout)
    asked = session_start_io.CheckoutGit(checkout)
    asked.ask_origin()
    assert session_start.sync(asked, None).state == session_start.CURRENT
    assert head(checkout) == before


def test_must_read_the_commit_origin_holds_and_the_one_checked_out_from_git_s_own_answers(directory: str) -> None:
    checkout, pusher = clones(directory)
    held = head(checkout)
    commit(pusher)
    push(pusher)
    asked = session_start_io.CheckoutGit(checkout)
    refs = session_start.local_refs(asked.listed(*session_start.LOCAL_REFS).output)
    read = (session_start.origin_commit(asked.origin_answer()), refs.branch, refs.head, refs.tracked(BRANCH))
    assert read == (head(pusher), BRANCH, held, held)


def warned(done: subprocess.CompletedProcess[bytes]) -> tuple[int, bool, bool]:
    output = json.loads(done.stdout)
    context = output[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    return done.returncode, launch_session_start.RULES_CARD_LABEL in context, protocol.SYSTEM_MESSAGE in output


def test_must_warn_when_the_launcher_has_no_hook_beside_it(tmp_path: Path) -> None:
    launcher = str(tmp_path / os.path.basename(launch_session_start.__file__))
    shutil.copy(launch_session_start.__file__, launcher)
    done = subprocess.run([sys.executable, launcher], input=json.dumps({}).encode(), capture_output=True)
    assert warned(done) == (exit_codes.SUCCEEDED, True, True)


def test_must_warn_when_harness_root_names_no_launcher(tmp_path: Path) -> None:
    environment = entry_environment(str(tmp_path), generated.lowercase_token())
    done = entry_run(launch_session_start.SESSION_START_LAUNCHER, {}, environment)
    assert warned(done) == (exit_codes.SUCCEEDED, True, True)
