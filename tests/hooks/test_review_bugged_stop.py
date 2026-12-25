import argparse
import hashlib
import json
import os
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime

import pytest

from harness.hooks import review_bugged_stop as bugged
from harness.hooks import stop_bugged
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, exit_codes, plain_words, session_home, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeRun, narrowed

DRIVE = generated.upper_letter() + ":" + os.sep
PROFILE = os.path.join(DRIVE, generated.lowercase_token())
LOCAL_FOLDER = os.path.join(PROFILE, *protocol.LOCAL_PROGRAM_FOLDER)
WINDOWS_NAME, POSIX_NAME = protocol.LOCAL_PROGRAM_NAMES
LOCAL_CLAUDE = os.path.join(LOCAL_FOLDER, WINDOWS_NAME)
SCRATCH = os.path.join(DRIVE, generated.lowercase_token())
STATE = os.path.join(DRIVE, generated.lowercase_token())
RULES = os.path.join(DRIVE, generated.lowercase_token(), stop_tokens.STOP_HOOK_RULES_TXT)
DECLARATIONS = os.path.join(DRIVE, generated.lowercase_token())
WORKSPACE = os.path.join(DRIVE, generated.lowercase_token())
LOG = os.path.join(STATE, stop_bugged.DECISIONS_LOG)
MOMENT = datetime.fromtimestamp(generated.number(), UTC)


class Launch:
    def __init__(self, files: FakeFiles, run: FakeRun) -> None:
        self.files = files
        self.run = run
        self.arguments: list[str] = []
        self.input_text: str | None = None
        self.cwd: str | None = None
        self.env: dict[str, str] = {}
        self.settings: str | None = None

    def __call__(self, arguments: Sequence[str], *, input_text: str, cwd: str, env: Mapping[str, str]) -> FakeRun:
        self.arguments, self.input_text, self.cwd, self.env = list(arguments), input_text, cwd, dict(env)
        self.settings = self.files.read_text(picks.last(self.arguments))
        return self.run

    def stdin(self) -> str:
        return narrowed(self.input_text, str)


class Raising:
    def __call__(self, arguments: Sequence[str], *, input_text: str, cwd: str, env: Mapping[str, str]) -> FakeRun:
        raise RuntimeError(generated.text())


class Asked:
    def __init__(self, value: str | None) -> None:
        self.value = value
        self.names: list[str] = []

    def __call__(self, name: str) -> str | None:
        self.names.append(name)
        return self.value


class AskedPath:
    def __init__(self, value: str) -> None:
        self.value = value
        self.names: list[str] = []

    def __call__(self, name: str) -> str:
        self.names.append(name)
        return self.value


def answer(result: str, reviewer: str | None = None, *, is_error: bool = False) -> str:
    return json.dumps({bugged.RESULT: result, protocol.SESSION_ID: reviewer, protocol.IS_ERROR: is_error})


def place(
    files: FakeFiles,
    launch: bugged.ReviewerLaunch | None,
    *,
    environ: dict[str, str] | None = None,
    stored: Asked | None = None,
    on_path: Asked | None = None,
    declarations: AskedPath | None = None,
) -> bugged.Review:
    return bugged.Review(
        files=files,
        launch=launch or Raising(),
        environ={env_names.USERPROFILE: PROFILE} if environ is None else environ,
        user_variable=stored or Asked(None),
        program_on_path=on_path or Asked(None),
        declaration_path=declarations
        or AskedPath(os.path.join(DECLARATIONS, generated.file_name(session_home.JSON_SUFFIX))),
        scratch=SCRATCH,
        state_root=STATE,
        rules_path=RULES,
        now=lambda: MOMENT,
    )


PROGRAM_TEXT = generated.text()


def installed(texts: dict[str, str] | None = None) -> FakeFiles:
    files = FakeFiles(texts)
    files.write_text(LOCAL_CLAUDE, PROGRAM_TEXT)
    return files


def reviewed(result: str, files: FakeFiles | None = None) -> tuple[Launch, dict[str, object], str, FakeFiles]:
    files = files or installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(result, generated.session_id())))
    record, path = bugged.review(generated.text(), generated.session_id(), WORKSPACE, place(files, launch))
    return launch, record, path, files


def refusal(session: str) -> str:
    return generated.lowercase_token() + bugged.TAB + session + bugged.TAB + generated.lowercase_token()


def failure(run: FakeRun) -> str:
    files = installed()
    given = generated.text()
    given_2 = place(files, Launch(files, run))
    with pytest.raises(RuntimeError) as caught:
        bugged.run_reviewer(given, WORKSPACE, given_2)
    return str(caught.value)


def test_must_hand_the_claim_to_the_reviewer_on_its_standard_input() -> None:
    files = installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    claim = generated.text()
    bugged.review(claim, generated.session_id(), WORKSPACE, place(files, launch))
    assert claim in launch.stdin()


def test_must_never_put_the_claim_on_the_command_line() -> None:
    files = installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    claim = generated.text()
    bugged.review(claim, generated.session_id(), WORKSPACE, place(files, launch))
    assert claim not in plain_words.SPACE.join(launch.arguments)


def test_must_fence_the_claim_in_the_prompt() -> None:
    files = installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    claim = generated.text()
    bugged.review(claim, generated.session_id(), WORKSPACE, place(files, launch))
    assert (
        stop_bugged.BUGGED_CLAIM_OPEN
        + text_lines.LINE_END
        + claim
        + text_lines.LINE_END
        + stop_bugged.BUGGED_CLAIM_CLOSE
        in launch.stdin()
    )


def test_must_hand_the_rules_card_to_the_reviewer() -> None:
    rules = generated.text()
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE, installed({RULES: rules}))
    assert rules in launch.stdin()


def test_must_tell_the_reviewer_a_claim_resting_on_a_tool_hook_refusal_is_a_disagreement() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert bugged.TOOL_HOOK_REFUSAL in launch.stdin()


def test_must_say_the_rules_file_is_missing_when_it_cannot_be_read() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert bugged.NO_RULES in launch.stdin()


def test_must_launch_the_accounts_claude_with_the_reviewer_options_and_its_settings_file() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    settings = picks.last(launch.arguments)
    assert launch.arguments == [LOCAL_CLAUDE, *bugged.REVIEWER_OPTIONS, settings]


def test_must_write_the_settings_file_in_the_scratch_folder() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert os.path.dirname(picks.last(launch.arguments)) == SCRATCH


def test_must_deny_the_reviewer_every_tool() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert json.loads(narrowed(launch.settings, str))[protocol.PERMISSIONS][protocol.DENY] == list(bugged.NO_TOOLS)


def test_must_deny_the_reviewer_the_artifacts_server() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert (
        protocol.ARTIFACTS_SERVER_RULE
        in json.loads(narrowed(launch.settings, str))[protocol.PERMISSIONS][protocol.DENY]
    )


def test_must_allow_the_reviewer_nothing() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert json.loads(narrowed(launch.settings, str))[protocol.PERMISSIONS][protocol.ALLOW] == []


def test_must_remove_the_settings_file_after_the_run() -> None:
    launch, _, _, files = reviewed(stop_bugged.BUGGED_AGREE)
    assert not files.exists(picks.last(launch.arguments))


def test_must_remove_the_settings_file_when_the_launch_raises() -> None:
    files = installed()
    given = generated.text()
    given_2 = place(files, Raising())
    with pytest.raises(RuntimeError):
        bugged.run_reviewer(given, WORKSPACE, given_2)
    assert files.texts == {LOCAL_CLAUDE: PROGRAM_TEXT}


def test_must_run_the_reviewer_in_the_workspace() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert launch.cwd == WORKSPACE


def test_must_record_an_agree_first_line_as_agree() -> None:
    _, record, _, _ = reviewed(stop_bugged.BUGGED_AGREE + text_lines.LINE_END + generated.text())
    assert record[stop_bugged.VERDICT] == stop_bugged.BUGGED_AGREE


def test_control_a_disagree_first_line_is_recorded_as_disagree() -> None:
    _, record, _, _ = reviewed(stop_bugged.BUGGED_DISAGREE + text_lines.LINE_END + generated.text())
    assert record[stop_bugged.VERDICT] == stop_bugged.BUGGED_DISAGREE


def test_must_read_an_agree_first_line_in_any_case() -> None:
    _, record, _, _ = reviewed(stop_bugged.BUGGED_AGREE.lower())
    assert record[stop_bugged.VERDICT] == stop_bugged.BUGGED_AGREE


def test_control_an_agree_after_the_first_line_is_a_disagreement() -> None:
    _, record, _, _ = reviewed(generated.text() + text_lines.LINE_END + stop_bugged.BUGGED_AGREE)
    assert record[stop_bugged.VERDICT] == stop_bugged.BUGGED_DISAGREE


def test_must_append_the_verdict_where_the_stop_hook_reads_it() -> None:
    files = installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    session = generated.session_id()
    record, path = bugged.review(generated.text(), session, WORKSPACE, place(files, launch))
    assert (path, json.loads(files.read_text(path))) == (
        stop_bugged.verdict_path(STATE, session),
        {stop_bugged.VERDICTS: [record]},
    )


def test_must_record_the_claims_digest() -> None:
    files = installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    claim = generated.text()
    record, _ = bugged.review(claim, generated.session_id(), WORKSPACE, place(files, launch))
    assert record[stop_bugged.CLAIMSHA256] == stop_bugged.claim_digest([claim])


def test_must_collapse_the_claims_whitespace_in_the_record() -> None:
    files = installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    first, second = generated.lowercase_token(), generated.lowercase_token()
    claim = first + text_lines.LINE_END + generated.blank() + second + generated.blank()
    record, _ = bugged.review(claim, generated.session_id(), WORKSPACE, place(files, launch))
    assert record[bugged.CLAIM_FIELD] == first + plain_words.SPACE + second


def test_must_record_the_reviewer_the_moment_and_the_claimant() -> None:
    files = installed()
    reviewer, session = generated.session_id(), generated.session_id()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, reviewer)))
    record, _ = bugged.review(generated.text(), session, WORKSPACE, place(files, launch))
    assert (record[stop_bugged.REVIEWERSESSIONID], record[stop_bugged.REVIEWEDAT], record[bugged.CLAIMANT]) == (
        reviewer,
        MOMENT.isoformat(),
        session,
    )


def test_must_keep_the_reasons_to_their_limit() -> None:
    _, record, _, _ = reviewed(stop_bugged.BUGGED_AGREE + generated.lowercase_token(bugged.RESULT_KEPT))
    assert len(narrowed(record[stop_bugged.REASONS], str)) == bugged.RESULT_KEPT


def test_must_record_the_declarations_digest_and_quote_its_text() -> None:
    declaration, text = os.path.join(DECLARATIONS, generated.file_name(session_home.JSON_SUFFIX)), generated.text()
    files = installed({declaration: text})
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    review = place(files, launch, declarations=AskedPath(declaration))
    record, _ = bugged.review(generated.text(), generated.session_id(), WORKSPACE, review)
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert (record[stop_bugged.DECLARATIONSHA256], text in launch.stdin()) == (digest, True)


def test_must_say_no_declaration_file_when_none_is_readable() -> None:
    launch, record, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert (record[stop_bugged.DECLARATIONSHA256], bugged.NO_DECLARATION in launch.stdin()) == (
        stop_bugged.NO_DECLARATION_DIGEST,
        True,
    )


def test_must_ask_for_this_sessions_declaration() -> None:
    files, session = installed(), generated.session_id()
    declarations = AskedPath(os.path.join(DECLARATIONS, generated.lowercase_token()))
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    bugged.review(generated.text(), session, WORKSPACE, place(files, launch, declarations=declarations))
    assert declarations.names == [session]


def test_must_quote_only_this_sessions_newest_refusals() -> None:
    session = generated.session_id()
    older, newer = refusal(session), refusal(session)
    files = installed({LOG: text_lines.LINE_END.join([older, *[newer] * bugged.REFUSALS_SHOWN])})
    assert bugged.recent_refusals(session, place(files, None)) == [newer] * bugged.REFUSALS_SHOWN


def test_control_another_sessions_refusal_is_not_quoted() -> None:
    files = installed({LOG: refusal(generated.session_id())})
    assert bugged.recent_refusals(generated.session_id(), place(files, None)) == []


def test_control_a_line_short_of_the_fields_is_not_quoted() -> None:
    session = generated.session_id()
    files = installed({LOG: generated.lowercase_token() + bugged.TAB + session})
    assert bugged.recent_refusals(session, place(files, None)) == []


def test_control_no_decisions_log_quotes_no_refusal() -> None:
    assert bugged.recent_refusals(generated.session_id(), place(installed(), None)) == []


def test_must_quote_the_refusals_in_the_prompt_and_the_record() -> None:
    session = generated.session_id()
    line = refusal(session)
    files = installed({LOG: line})
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    record, _ = bugged.review(generated.text(), session, WORKSPACE, place(files, launch))
    assert (line in launch.stdin(), record[stop_bugged.REFUSALS]) == (True, [line])


def test_control_no_refusal_says_none_was_recorded() -> None:
    launch, _, _, _ = reviewed(stop_bugged.BUGGED_AGREE)
    assert bugged.NO_DECISIONS in launch.stdin()


def test_must_run_the_accounts_own_claude_install_first() -> None:
    on_path = Asked(generated.lowercase_token())
    assert bugged.claude_executable(place(installed(), None, on_path=on_path)) == LOCAL_CLAUDE


def test_must_run_the_accounts_own_claude_install_named_without_an_extension() -> None:
    files = FakeFiles()
    local = os.path.join(LOCAL_FOLDER, POSIX_NAME)
    files.write_text(local, PROGRAM_TEXT)
    assert bugged.claude_executable(place(files, None, on_path=Asked(generated.lowercase_token()))) == local


def test_must_fall_back_to_the_claude_on_path() -> None:
    found = generated.lowercase_token()
    assert bugged.claude_executable(place(FakeFiles(), None, on_path=Asked(found))) == found


def test_must_ask_path_for_claude_by_name() -> None:
    on_path = Asked(generated.lowercase_token())
    bugged.claude_executable(place(FakeFiles(), None, on_path=on_path))
    assert on_path.names == [protocol.PROGRAM]


def test_control_no_claude_anywhere_refuses_naming_both_places() -> None:
    given = place(FakeFiles(), None)
    with pytest.raises(RuntimeError) as caught:
        bugged.claude_executable(given)
    assert str(caught.value) == bugged.NO_CLAUDE


def test_must_add_the_accounts_stored_token_to_an_environment_with_none() -> None:
    stored = generated.hex_token()
    environment = bugged.reviewer_environment(place(FakeFiles(), None, environ={}, stored=Asked(stored)))
    assert environment == {env_names.CLAUDE_CODE_OAUTH_TOKEN: stored}


def test_must_ask_the_store_for_the_token_variable() -> None:
    stored = Asked(generated.hex_token())
    bugged.reviewer_environment(place(FakeFiles(), None, environ={}, stored=stored))
    assert stored.names == [env_names.CLAUDE_CODE_OAUTH_TOKEN]


def test_control_an_inherited_token_is_kept() -> None:
    inherited = {env_names.CLAUDE_CODE_OAUTH_TOKEN: generated.hex_token()}
    environment = bugged.reviewer_environment(
        place(FakeFiles(), None, environ=inherited, stored=Asked(generated.hex_token()))
    )
    assert environment == inherited


def test_control_no_stored_token_adds_none() -> None:
    assert bugged.reviewer_environment(place(FakeFiles(), None, environ={})) == {}


def test_must_hand_the_reviewer_its_environment() -> None:
    stored = generated.hex_token()
    files = installed()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, generated.session_id())))
    review = place(files, launch, environ={env_names.USERPROFILE: PROFILE}, stored=Asked(stored))
    bugged.review(generated.text(), generated.session_id(), WORKSPACE, review)
    assert launch.env == {env_names.USERPROFILE: PROFILE, env_names.CLAUDE_CODE_OAUTH_TOKEN: stored}


def test_must_refuse_a_reviewer_that_exited_nonzero_printing_nothing() -> None:
    code, stderr = generated.number(), generated.text()
    assert failure(FakeRun(code, generated.blank(), stderr)) == bugged.EXITED.format(code=code, stderr=stderr)


def test_must_cut_the_reviewers_error_output_to_its_width() -> None:
    code, kept = generated.number(), generated.lowercase_token(bugged.ERROR_WIDTH)
    message = failure(FakeRun(code, generated.blank(), kept + generated.lowercase_token()))
    assert message == bugged.EXITED.format(code=code, stderr=kept)


def test_control_a_nonzero_exit_that_printed_an_answer_is_read() -> None:
    files, reviewer, result = installed(), generated.session_id(), generated.text()
    launch = Launch(files, FakeRun(generated.number(), answer(result, reviewer)))
    assert bugged.run_reviewer(generated.text(), WORKSPACE, place(files, launch)) == (result, reviewer)


def test_must_refuse_a_reviewer_that_printed_no_json() -> None:
    stdout = generated.text()
    assert failure(FakeRun(exit_codes.SUCCEEDED, stdout)) == bugged.NO_JSON.format(stdout=stdout)


def test_must_refuse_an_answer_marked_an_error() -> None:
    subtype, result = generated.lowercase_token(), generated.text()
    stdout = json.dumps({protocol.IS_ERROR: True, protocol.SUBTYPE: subtype, bugged.RESULT: result})
    assert failure(FakeRun(exit_codes.SUCCEEDED, stdout)) == bugged.DID_NOT_RUN.format(subtype=subtype, result=result)


def test_must_name_the_default_subtype_and_no_result_for_a_bare_error() -> None:
    stdout = json.dumps({protocol.IS_ERROR: True})
    message = failure(FakeRun(exit_codes.SUCCEEDED, stdout))
    assert message == bugged.DID_NOT_RUN.format(subtype=bugged.DEFAULT_SUBTYPE, result=bugged.NO_RESULT)


def test_must_refuse_an_answer_naming_no_session() -> None:
    assert failure(FakeRun(exit_codes.SUCCEEDED, answer(generated.text()))) == bugged.NO_SESSION


def test_must_give_the_answers_result_and_session() -> None:
    files, reviewer, result = installed(), generated.session_id(), generated.text()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(result, reviewer)))
    assert bugged.run_reviewer(generated.text(), WORKSPACE, place(files, launch)) == (result, reviewer)


def test_must_record_no_verdict_when_the_review_did_not_run() -> None:
    files, session = installed(), generated.session_id()
    launch = Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(generated.text(), is_error=True)))
    given = generated.text()
    given_2 = place(files, launch)
    with pytest.raises(RuntimeError):
        bugged.review(given, session, WORKSPACE, given_2)
    assert not files.exists(stop_bugged.verdict_path(STATE, session))


def test_must_keep_every_earlier_verdict() -> None:
    files, path = FakeFiles(), os.path.join(STATE, generated.file_name(session_home.JSON_SUFFIX))
    earlier, later = {bugged.CLAIM_FIELD: generated.text()}, {bugged.CLAIM_FIELD: generated.text()}
    bugged.append_verdict(path, earlier, files)
    bugged.append_verdict(path, later, files)
    assert json.loads(files.read_text(path)) == {stop_bugged.VERDICTS: [earlier, later]}


def test_control_a_verdict_file_that_is_not_json_starts_over() -> None:
    path = os.path.join(STATE, generated.file_name(session_home.JSON_SUFFIX))
    files, record = FakeFiles({path: generated.text()}), {bugged.CLAIM_FIELD: generated.text()}
    bugged.append_verdict(path, record, files)
    assert json.loads(files.read_text(path)) == {stop_bugged.VERDICTS: [record]}


def test_control_a_verdict_file_holding_no_list_starts_over() -> None:
    path = os.path.join(STATE, generated.file_name(session_home.JSON_SUFFIX))
    files = FakeFiles({path: json.dumps({stop_bugged.VERDICTS: generated.text()})})
    record = {bugged.CLAIM_FIELD: generated.text()}
    bugged.append_verdict(path, record, files)
    assert json.loads(files.read_text(path)) == {stop_bugged.VERDICTS: [record]}


def test_must_make_the_verdict_folder() -> None:
    files, folder = FakeFiles(), os.path.join(STATE, generated.lowercase_token())
    bugged.append_verdict(os.path.join(folder, generated.file_name(session_home.JSON_SUFFIX)), {}, files)
    assert files.is_dir(folder)


def test_must_read_an_unreadable_declaration_as_none() -> None:
    missing = os.path.join(DECLARATIONS, generated.lowercase_token())
    snapshot = bugged.declaration_snapshot(
        generated.session_id(), place(FakeFiles(), None, declarations=AskedPath(missing))
    )
    assert snapshot == (missing, None, stop_bugged.NO_DECLARATION_DIGEST)


def test_control_a_declaration_is_read_with_its_digest() -> None:
    path, text = os.path.join(DECLARATIONS, generated.lowercase_token()), generated.text()
    review = place(FakeFiles({path: text}), None, declarations=AskedPath(path))
    digest = hashlib.sha256(text.encode()).hexdigest()
    assert bugged.declaration_snapshot(generated.session_id(), review) == (path, text, digest)


def options(
    *arguments: str, environ: dict[str, str] | None = None
) -> tuple[argparse.ArgumentParser, argparse.Namespace]:
    command = bugged.parser(environ or {})
    return command, command.parse_args(list(arguments))


def test_must_refuse_a_session_id_that_is_no_uuid() -> None:
    command, parsed = options(bugged.CLAIM, generated.text(), bugged.SESSION_ID, generated.lowercase_token())
    with pytest.raises(SystemExit):
        bugged.checked_session(command, parsed)


def test_must_give_the_session_id_in_its_canonical_spelling() -> None:
    session = generated.session_id()
    command, parsed = options(bugged.CLAIM, generated.text(), bugged.SESSION_ID, session.upper())
    assert bugged.checked_session(command, parsed) == session


def test_must_refuse_a_claim_given_both_ways() -> None:
    command, parsed = options(
        bugged.CLAIM,
        generated.text(),
        bugged.CLAIM_FILE,
        generated.lowercase_token(),
        bugged.SESSION_ID,
        generated.session_id(),
    )
    with pytest.raises(SystemExit):
        bugged.checked_session(command, parsed)


def test_must_refuse_a_claim_given_neither_way() -> None:
    command, parsed = options(bugged.SESSION_ID, generated.session_id())
    with pytest.raises(SystemExit):
        bugged.checked_session(command, parsed)


def test_must_refuse_a_review_with_no_session_id() -> None:
    command, parsed = options(bugged.CLAIM, generated.text())
    with pytest.raises(SystemExit):
        bugged.checked_session(command, parsed)


def test_must_take_the_session_id_from_the_environment() -> None:
    session = generated.session_id()
    command, parsed = options(bugged.CLAIM, generated.text(), environ={protocol.SESSION_ENV: session})
    assert bugged.checked_session(command, parsed) == session


def test_must_refuse_a_claim_file_holding_only_whitespace() -> None:
    path = os.path.join(DRIVE, generated.lowercase_token())
    command, parsed = options(bugged.CLAIM_FILE, path, bugged.SESSION_ID, generated.session_id())
    given = FakeFiles({path: generated.blank()})
    with pytest.raises(SystemExit):
        bugged.claim_of(command, parsed, path, given)


def test_must_read_the_claim_from_its_file() -> None:
    path, claim = os.path.join(DRIVE, generated.lowercase_token()), generated.text()
    command, parsed = options(bugged.CLAIM_FILE, path, bugged.SESSION_ID, generated.session_id())
    assert bugged.claim_of(command, parsed, path, FakeFiles({path: claim})) == claim


def test_must_take_the_inline_claim() -> None:
    claim = generated.text()
    command, parsed = options(bugged.CLAIM, claim, bugged.SESSION_ID, generated.session_id())
    assert bugged.claim_of(command, parsed, None, FakeFiles()) == claim


def test_must_exit_1_naming_a_review_that_could_not_run() -> None:
    files, stdout = installed(), generated.text()
    review = place(files, Launch(files, FakeRun(exit_codes.SUCCEEDED, stdout)))
    failed = bugged.FAILED.format(error=bugged.NO_JSON.format(stdout=stdout))
    assert bugged.run(generated.text(), generated.session_id(), WORKSPACE, review) == (bugged.FAILED_EXIT, [failed])


def test_must_exit_0_on_an_agreeing_verdict() -> None:
    files, session, reviewer = installed(), generated.session_id(), generated.session_id()
    review = place(files, Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_AGREE, reviewer))))
    path = stop_bugged.verdict_path(STATE, session)
    line = bugged.REVIEWED.format(verdict=stop_bugged.BUGGED_AGREE, reviewer=reviewer, path=path)
    expected = (bugged.AGREED_EXIT, [line, stop_bugged.BUGGED_AGREE])
    assert bugged.run(generated.text(), session, WORKSPACE, review) == expected


def test_must_exit_2_on_a_disagreeing_verdict() -> None:
    files, session, reviewer = installed(), generated.session_id(), generated.session_id()
    review = place(files, Launch(files, FakeRun(exit_codes.SUCCEEDED, answer(stop_bugged.BUGGED_DISAGREE, reviewer))))
    path = stop_bugged.verdict_path(STATE, session)
    line = bugged.REVIEWED.format(verdict=stop_bugged.BUGGED_DISAGREE, reviewer=reviewer, path=path)
    expected = (bugged.DISAGREED_EXIT, [line, stop_bugged.BUGGED_DISAGREE])
    assert bugged.run(generated.text(), session, WORKSPACE, review) == expected
