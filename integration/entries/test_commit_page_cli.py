from pathlib import Path

from harness.entries import commit_page_cli
from harness.shared import commit_page, env_names
from harness.testing import generated
from integration.entry_runs import entry_environment, module_run


def test_must_render_the_page_of_a_workspace_with_nothing_to_commit(tmp_path: Path) -> None:
    environment = {**entry_environment(str(tmp_path)), env_names.COMPUTERNAME: generated.uppercase_token()}
    done = module_run(commit_page_cli.__name__, [commit_page_cli.RENDER], environment)
    shown = (environment[env_names.COMPUTERNAME] in done.stdout, commit_page.EMPTY_PAGE in done.stdout)
    assert (done.returncode, shown, done.stderr.splitlines()) == (commit_page_cli.SUCCEEDED, (True, True), [])


def test_must_refuse_to_serve_with_no_port_named(tmp_path: Path) -> None:
    done = module_run(commit_page_cli.__name__, [commit_page_cli.SERVE], entry_environment(str(tmp_path)))
    assert (done.returncode, env_names.HARNESS_COMMIT_PAGE_PORT in done.stderr) == (commit_page_cli.MISUSED, True)
