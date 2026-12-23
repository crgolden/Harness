import os

import pytest

from harness.hooks import declared_verdicts
from harness.shared import claude_code_protocol, cli_paths, exit_codes
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.skills.session_audit.bench import Bench, folder, last_prompt, typed, uid, words
from tests.transcripts import transcript_fixtures


def test_must_refuse_a_run_naming_no_session() -> None:
    bench = Bench()
    assert bench.run(audit.PENDING_COMMAND, audit.CACHE_ROOT, bench.cache_root) == audit.Outcome(
        exit_codes.FAILED, [], audit.NO_SESSION
    )


def test_must_take_the_session_from_the_environment() -> None:
    bench = Bench()
    bench.environ[claude_code_protocol.SESSION_ENV] = bench.session
    session, cache = audit.resolve(bench.options(audit.PENDING_COMMAND), bench.audit)
    assert (session, cache.dir) == (bench.session, os.path.join(bench.cache_root, bench.session))


def test_must_refuse_a_cache_root_inside_a_worktree() -> None:
    bench = Bench()
    repo = bench.repo()
    inside = os.path.join(repo, generated.lowercase_token())
    outcome = bench.run(audit.PENDING_COMMAND, audit.SESSION, bench.session, audit.CACHE_ROOT, inside)
    assert outcome == audit.Outcome(exit_codes.FAILED, [], audit.CACHE_IN_WORKTREE.format(root=inside, worktree=repo))


def test_control_a_cache_root_outside_every_worktree_is_accepted() -> None:
    bench = Bench()
    bench.repo()
    pending: list[str] = []
    expected = audit.Outcome(exit_codes.SUCCEEDED, [audit.PENDING_HEAD.format(count=len(pending))])
    assert bench.session_options(audit.PENDING_COMMAND) == expected


def test_must_refuse_a_report_with_no_workspace() -> None:
    bench = Bench(workspace=False)
    assert bench.session_options(audit.REPORT_COMMAND) == audit.Outcome(exit_codes.FAILED, [], audit.NO_WORKSPACE)


def test_must_refuse_a_record_with_no_workspace() -> None:
    bench = Bench(workspace=False)
    outcome = bench.session_options(
        audit.RECORD_COMMAND, uid(), audit.STATUS_FLAG, declared_verdicts.NO_ACTION, audit.EVIDENCE_FLAG, words()
    )
    assert outcome == audit.Outcome(exit_codes.FAILED, [], audit.NO_WORKSPACE)


def test_must_parse_a_context_window_and_its_search() -> None:
    through, found = uid(), words()
    options = Bench().options(audit.CONTEXT_COMMAND, uid(), audit.THROUGH_FLAG, through, audit.FIND_FLAG, found)
    assert (options.through, options.find, options.max_chars) == (through, found, audit.DEFAULT_MAX_CHARS)


def test_control_a_record_with_no_evidence_ends_through_the_parser() -> None:
    with pytest.raises(SystemExit) as ended:
        Bench().options(audit.RECORD_COMMAND, uid(), audit.STATUS_FLAG, declared_verdicts.NO_ACTION)
    assert ended.value.code == cli_paths.USAGE_EXIT


def test_control_a_context_with_both_window_flags_ends_through_the_parser() -> None:
    with pytest.raises(SystemExit) as ended:
        Bench().options(
            audit.CONTEXT_COMMAND, uid(), audit.THROUGH_FLAG, uid(), audit.MESSAGES_FLAG, str(generated.number())
        )
    assert ended.value.code == cli_paths.USAGE_EXIT


def test_must_find_the_sessions_transcript_in_its_project_folder() -> None:
    bench = Bench()
    transcript = bench.write(bench.transcript(), typed(uid(), words()))
    assert resolved_root(bench) == transcript


def resolved_root(bench: Bench) -> handle.Session:
    _, cache = audit.resolve(bench.options(audit.SYNC_COMMAND, audit.SESSION, bench.session), bench.audit)
    return cache.root


def test_must_read_the_claude_folder_its_variable_names() -> None:
    bench = Bench()
    config = folder()
    bench.environ[claude_code_protocol.CONFIG_DIR_ENV] = config
    project = os.path.join(config, claude_code_protocol.PROJECTS_FOLDER, generated.lowercase_token())
    transcript = transcript_fixtures.placed(project, bench.session)
    bench.write(transcript, typed(uid(), words()))
    assert resolved_root(bench) == transcript


def test_control_a_sync_with_no_transcript_reads_it_missing() -> None:
    bench = Bench()
    outcome = bench.session_options(audit.SYNC_COMMAND)
    cataloged: list[str] = []
    missing = audit.SYNC_MISSING.format(session=bench.session, count=len(cataloged))
    assert (outcome.code, picks.last(outcome.lines)) == (cli_paths.USAGE_EXIT, missing)


def test_must_take_the_workspace_and_each_repository_in_it_as_evidence_bases() -> None:
    bench = Bench()
    repos = [bench.repo(), bench.repo()]
    bench.files.make_dirs(os.path.join(str(bench.workspace), generated.lowercase_token()))
    assert audit.audit_bases(bench.audit) == [bench.workspace, *sorted(repos)]


def test_must_pass_a_sweep_whose_every_transcript_reconciles() -> None:
    bench = Bench()
    text = words()
    messages = [typed(uid(), text)]
    transcripts = (bench.write(bench.transcript(), *messages, last_prompt(text)),)
    outcome = bench.run(audit.SWEEP_COMMAND, audit.PROJECT_DIR_FLAG, bench.project)
    swept = audit.SWEEP_LINE.format(matched=len(transcripts), count=len(transcripts), messages=len(messages))
    assert outcome == audit.Outcome(exit_codes.SUCCEEDED, [swept])


def test_must_fail_a_sweep_naming_the_transcript_that_does_not_reconcile() -> None:
    bench = Bench()
    text, mismatched = words(), uid()
    messages = [typed(uid(), text)]
    matched = (bench.write(bench.transcript(), *messages, last_prompt(text)),)
    transcripts = (*matched, bench.write(bench.transcript(mismatched), typed(uid(), generated.blank())))
    outcome = bench.run(audit.SWEEP_COMMAND, audit.PROJECT_DIR_FLAG, bench.project)
    named = audit.MISMATCH_HEAD.format(name=mismatched)
    assert (outcome.code, named in outcome.lines, picks.last(outcome.lines)) == (
        exit_codes.FAILED,
        True,
        audit.SWEEP_LINE.format(matched=len(matched), count=len(transcripts), messages=len(messages)),
    )


def test_must_fail_a_sweep_of_a_folder_that_does_not_exist_naming_it() -> None:
    bench, missing = Bench(), folder()
    outcome = bench.run(audit.SWEEP_COMMAND, audit.PROJECT_DIR_FLAG, missing)
    assert outcome == audit.Outcome(exit_codes.FAILED, [audit.MISSING_PROJECT_DIR.format(folder=missing)])


def test_must_fail_a_sweep_of_a_folder_holding_no_transcript() -> None:
    bench, empty = Bench(), folder()
    bench.files.make_dirs(empty)
    transcripts: tuple[handle.Session, ...] = ()
    outcome = bench.run(audit.SWEEP_COMMAND, audit.PROJECT_DIR_FLAG, empty)
    swept = audit.SWEEP_LINE.format(matched=len(transcripts), count=len(transcripts), messages=len(transcripts))
    assert outcome == audit.Outcome(exit_codes.FAILED, [swept])


def test_must_remove_the_sweeps_scratch_folder() -> None:
    bench = Bench()
    text = words()
    bench.write(bench.transcript(), typed(uid(), text), last_prompt(text))
    bench.run(audit.SWEEP_COMMAND, audit.PROJECT_DIR_FLAG, bench.project)
    assert (bench.made, bench.files.exists(bench.scratch_folder)) == ([bench.scratch_folder], False)


def test_must_sweep_the_folder_of_the_sessions_own_transcript() -> None:
    bench = Bench()
    text = words()
    transcripts = (
        bench.write(bench.transcript(), typed(uid(), text), last_prompt(text)),
        bench.write(bench.transcript(uid()), typed(uid(), text), last_prompt(text)),
    )
    outcome = bench.session_options(audit.SWEEP_COMMAND)
    swept = audit.SWEEP_LINE.format(matched=len(transcripts), count=len(transcripts), messages=len(transcripts))
    assert outcome == audit.Outcome(exit_codes.SUCCEEDED, [swept])


def test_control_a_sweep_with_no_transcript_and_no_folder_names_the_flag() -> None:
    bench = Bench()
    assert bench.session_options(audit.SWEEP_COMMAND) == audit.Outcome(cli_paths.USAGE_EXIT, [audit.NO_PROJECT_DIR])
