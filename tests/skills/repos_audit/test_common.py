import os
import time

import pytest

from harness.shared import allowed_paths, exit_codes
from harness.skills.repos_audit import common
from harness.testing import generated
from tests import picks
from tests.fakes import Answer, FakeFiles, FakeGit, FakeProcesses, exactly
from tests.words import drive


def audit(answer: Answer) -> tuple[common.Audit, FakeGit]:
    git = FakeGit(lambda checkout, arguments: answer)
    moment = time.gmtime(generated.number())
    runs = FakeProcesses(lambda arguments: answer)
    return common.Audit(FakeFiles(), git, runs, lambda: moment, drive()), git


def test_must_run_git_in_the_checkout_it_is_given_with_paths_unquoted() -> None:
    found, git = audit((exit_codes.SUCCEEDED, generated.text(), generated.blank()))
    checkout, argument = os.path.join(drive(), generated.lowercase_token()), generated.lowercase_token()
    common.git(found, checkout, argument)
    assert git.calls == [(checkout, (*common.QUOTE_PATH, argument))]


def test_must_return_gits_code_and_output() -> None:
    out, error = generated.text(), generated.text()
    found, _ = audit((exit_codes.FAILED, out, error))
    assert common.git(found, drive(), generated.lowercase_token()) == (exit_codes.FAILED, out, error)


def test_must_raise_naming_the_command_and_its_error_when_a_checked_git_fails() -> None:
    error, argument, checkout = generated.text(), generated.lowercase_token(), drive()
    found, _ = audit((exit_codes.FAILED, generated.blank(), error))
    with pytest.raises(RuntimeError) as refused:
        common.git(found, checkout, argument, check=True)
    assert str(refused.value) == common.GIT_FAILED.format(command=argument, path=checkout, error=error)


def test_must_read_a_git_that_never_started_as_its_own_code() -> None:
    found, _ = audit((None, generated.blank(), generated.text()))
    assert picks.first(common.git(found, drive(), generated.lowercase_token())) == common.GIT_NEVER_STARTED


def test_must_place_a_repo_in_its_folder_under_the_runs_repos_folder() -> None:
    run, name = os.path.join(drive(), generated.lowercase_token()), generated.repo_name()
    assert common.repo_dir(run, name, FakeFiles()) == os.path.join(run, common.REPOS, name)


def test_must_refuse_a_repo_name_that_leads_outside_the_runs_repos_folder() -> None:
    run = os.path.join(drive(), generated.lowercase_token())
    name = os.path.join(os.pardir, os.pardir, generated.lowercase_token())
    with pytest.raises(
        ValueError, match=exactly(allowed_paths.OUTSIDE.format(path=os.path.join(run, common.REPOS, name)))
    ):
        common.repo_dir(run, name, FakeFiles())
