import json
import os

from harness.hooks import read_scope_check as check
from harness.hooks import user_settings
from harness.shared import claude_code_protocol, claude_temp, env_names, messages, session_home, workspace_names
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.words import drive

FORWARD = "/"
BACK = "\\"
UNC = BACK + BACK
LOG = generated.extension()
ALL_BELOW = "/**"
ANY_LOG = "**/*" + LOG
READ_RULE = claude_code_protocol.READ + "({})"


def token() -> str:
    return generated.lowercase_token()


class Place:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        root = drive()
        self.home = os.path.join(root, token())
        self.local = os.path.join(self.home, token(), token())
        self.profile_temp = os.path.join(self.local, claude_temp.TEMP_FOLDER)
        self.temp = os.path.join(self.profile_temp, str(generated.number()))
        self.scratch = os.path.join(self.temp, claude_temp.CLAUDE)
        self.config = os.path.join(root, token())
        self.workspace = os.path.join(root, token())
        self.files.temp = self.temp
        self.files.working = self.workspace
        self.environ = {
            env_names.LOCALAPPDATA: self.local,
            env_names.USERPROFILE: self.home,
            env_names.TEMP: self.temp,
            env_names.TMP: self.temp,
            claude_code_protocol.CONFIG_DIR_ENV: self.config,
        }

    def scope(self) -> check.Scope:
        return check.Scope(self.environ, self.home, self.files)

    def judge(self, tool: object, tool_input: object, cwd: str | None = None) -> tuple[str, messages.Text | None]:
        return check.evaluate(tool, tool_input, cwd, scope=self.scope())

    def adapters(self) -> Adapters:
        return fake_adapters(self.files, environ=self.environ)

    def read(self, path: str) -> tuple[str, messages.Text | None]:
        return self.judge(claude_code_protocol.READ, {claude_code_protocol.FILE_PATH: path})

    def foreign(self) -> str:
        return os.path.join(self.temp, token(), token() + LOG)

    def own_session(self) -> str:
        return os.path.join(self.scratch, token(), generated.session_id(), claude_code_protocol.SCRATCHPAD_FOLDER)

    def rule_for(self, folder: str, below: str = ALL_BELOW) -> str:
        return user_settings.HOME_ANCHOR + os.path.relpath(folder, self.home).replace(BACK, FORWARD) + below

    def allow(self, *rules: str) -> None:
        settings = {user_settings.PERMISSIONS: {user_settings.ALLOW: [READ_RULE.format(rule) for rule in rules]}}
        self.files.write_text(os.path.join(self.config, workspace_names.SETTINGS_JSON), json.dumps(settings))

    def denied(self, path: str) -> tuple[str, str]:
        return check.DENY, check.REASON.format(path=path, root=self.scratch)


def test_must_build_the_live_scope_over_the_handed_adapters() -> None:
    place = Place()
    adapters = place.adapters()
    scope = check.process_scope(adapters)
    assert (scope.environ, scope.home, scope.files) == (place.environ, place.home, place.files)


def test_must_allow_a_home_rule_through_a_scope_built_from_handed_adapters() -> None:
    place = Place()
    path = place.foreign()
    place.allow(place.rule_for(os.path.dirname(path)))
    found = check.evaluate(claude_code_protocol.READ, {claude_code_protocol.FILE_PATH: path}, scope=place.adapters())
    assert found == (check.DEFER, None)


class UnreachableHost(FakeFiles):
    def real_path(self, path: str) -> str:
        raise OSError(path)


class Unspellable(FakeFiles):
    def real_path(self, path: str) -> str:
        raise ValueError(path)


def test_must_block_a_read_of_another_programs_file_in_the_temp_folder() -> None:
    place = Place()
    path = place.foreign()
    assert place.read(path) == place.denied(path)


def test_must_block_the_8_3_spelling_of_another_programs_file() -> None:
    place = Place()
    short = os.path.join(os.path.dirname(place.home), generated.uppercase_token())
    place.files.folders.add(short)
    place.files.long_names[short] = place.temp
    assert picks.first(place.read(os.path.join(short, token(), token() + LOG))) == check.DENY


def test_must_block_another_programs_file_spelled_with_forward_slashes() -> None:
    place = Place()
    assert picks.first(place.read(place.foreign().replace(BACK, FORWARD))) == check.DENY


def test_must_block_a_grep_of_another_programs_folder() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(
                claude_code_protocol.GREP,
                {claude_code_protocol.PATTERN: token(), check.PATH: os.path.dirname(place.foreign())},
            )
        )
        == check.DENY
    )


def test_must_block_a_glob_under_the_temp_folder() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: ANY_LOG, check.PATH: place.temp})
        )
        == check.DENY
    )


def test_must_block_a_grep_of_the_temp_folder_itself() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(claude_code_protocol.GREP, {claude_code_protocol.PATTERN: token(), check.PATH: place.temp})
        )
        == check.DENY
    )


def test_must_block_an_absolute_glob_pattern_into_the_temp_folder() -> None:
    place = Place()
    pattern = os.path.join(place.temp, token()).replace(BACK, FORWARD) + FORWARD + ANY_LOG
    assert picks.first(place.judge(claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: pattern})) == check.DENY


def test_must_block_a_glob_climbing_out_of_the_workspace_into_the_temp_folder() -> None:
    place = Place()
    climb = os.path.relpath(place.temp, place.workspace).replace(BACK, FORWARD) + FORWARD + ANY_LOG
    assert (
        picks.first(
            place.judge(claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: climb, check.PATH: place.workspace})
        )
        == check.DENY
    )


def test_must_block_the_profiles_own_temp_above_the_session_temp() -> None:
    place = Place()
    assert picks.first(place.read(os.path.join(place.profile_temp, token() + LOG))) == check.DENY


def test_must_block_a_folder_that_only_starts_like_claude() -> None:
    place = Place()
    assert (
        picks.first(
            place.read(os.path.join(place.temp, claude_temp.CLAUDE + token(), token() + session_home.JSON_SUFFIX))
        )
        == check.DENY
    )


def test_must_block_a_climb_out_of_the_scratch_root() -> None:
    place = Place()
    assert picks.first(place.read(os.path.join(place.scratch, os.pardir, token(), token() + LOG))) == check.DENY


def test_must_block_a_claude_folder_no_allow_rule_reaches() -> None:
    place = Place()
    path = os.path.join(place.profile_temp, token(), claude_temp.CLAUDE, token() + session_home.JSON_SUFFIX)
    assert picks.first(place.read(path)) == check.DENY


def test_control_a_session_reads_its_own_scratchpad() -> None:
    place = Place()
    assert (
        picks.first(place.read(os.path.join(place.own_session(), generated.file_name(workspace_names.PYTHON_SUFFIX))))
        == check.DEFER
    )


def test_control_its_own_scratchpad_through_forward_slashes_is_read() -> None:
    place = Place()
    path = os.path.join(place.own_session(), generated.file_name(workspace_names.PYTHON_SUFFIX)).replace(BACK, FORWARD)
    assert picks.first(place.read(path)) == check.DEFER


def test_control_a_grep_of_the_whole_scratch_root_is_read() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(claude_code_protocol.GREP, {claude_code_protocol.PATTERN: token(), check.PATH: place.scratch})
        )
        == check.DEFER
    )


def test_control_a_glob_over_every_sessions_folders_is_read() -> None:
    place = Place()
    folder = os.path.join(place.scratch, token())
    assert (
        picks.first(place.judge(claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: ANY_LOG, check.PATH: folder}))
        == check.DEFER
    )


def test_control_a_relative_glob_in_the_workspace_is_read() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: ANY_LOG, check.PATH: place.workspace})
        )
        == check.DEFER
    )


def test_control_a_grep_of_the_workspace_is_read() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(claude_code_protocol.GREP, {claude_code_protocol.PATTERN: token(), check.PATH: place.workspace})
        )
        == check.DEFER
    )


def test_control_a_sibling_named_like_the_temp_folder_is_read() -> None:
    place = Place()
    assert (
        picks.first(place.read(os.path.join(place.local, claude_temp.TEMP_FOLDER + token(), token() + LOG)))
        == check.DEFER
    )


def test_control_a_temp_file_a_read_rule_in_the_user_settings_reaches_is_read() -> None:
    place = Place()
    folder = os.path.join(place.profile_temp, claude_temp.CLAUDE)
    place.allow(place.rule_for(folder))
    assert picks.first(place.read(os.path.join(folder, token(), token() + session_home.JSON_SUFFIX))) == check.DEFER


def test_must_block_a_temp_file_a_read_rule_for_another_folder_does_not_reach() -> None:
    place = Place()
    place.allow(place.rule_for(os.path.join(place.profile_temp, token())))
    path = os.path.join(place.profile_temp, token(), token() + session_home.JSON_SUFFIX)
    assert place.read(path) == place.denied(path)


def test_must_block_a_numbered_session_claude_folder_when_no_rule_is_given() -> None:
    place = Place()
    path = os.path.join(
        place.profile_temp, str(generated.number()), claude_temp.CLAUDE, token() + session_home.JSON_SUFFIX
    )
    assert check.path_refusal(path, place.scope(), ()) == check.REASON.format(path=path, root=place.scratch)


def test_control_a_rule_reaching_every_numbered_session_claude_folder_reads_one() -> None:
    place = Place()
    rule = place.rule_for(place.profile_temp, FORWARD + "*" + FORWARD + claude_temp.CLAUDE + ALL_BELOW)
    path = os.path.join(
        place.profile_temp, str(generated.number()), claude_temp.CLAUDE, token() + session_home.JSON_SUFFIX
    )
    assert check.path_refusal(path, place.scope(), (rule,)) is None


def test_control_a_unc_host_link_resolution_cannot_reach_is_judged_as_given() -> None:
    place = Place(UnreachableHost())
    assert (
        picks.first(place.read(UNC + BACK.join((token(), token(), token() + session_home.JSON_SUFFIX)))) == check.DEFER
    )


def test_control_a_path_no_spelling_can_be_made_of_defers() -> None:
    place = Place(Unspellable())
    assert picks.first(place.read(place.foreign())) == check.DEFER


def test_control_a_tool_that_reads_no_file_defers() -> None:
    place = Place()
    assert picks.first(
        place.judge(claude_code_protocol.POWERSHELL, {claude_code_protocol.FILE_PATH: place.foreign()})
    ) == (check.DEFER)


def test_control_a_tool_input_that_is_not_an_object_defers() -> None:
    place = Place()
    assert picks.first(place.judge(claude_code_protocol.READ, [place.foreign()])) == check.DEFER


def test_control_a_read_with_no_input_defers() -> None:
    assert picks.first(Place().judge(claude_code_protocol.READ, None)) == check.DEFER


def test_must_block_a_glob_with_no_path_reaching_into_the_temp_folder_from_its_cwd() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(
                claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: token() + FORWARD + ANY_LOG}, place.temp
            )
        )
        == check.DENY
    )


def test_must_block_a_glob_with_no_path_and_no_cwd_run_in_the_temp_folder() -> None:
    place = Place()
    place.files.working = place.temp
    assert (
        picks.first(place.judge(claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: token() + FORWARD + ANY_LOG}))
        == check.DENY
    )


def test_control_a_glob_with_no_path_inside_the_scratch_root_defers() -> None:
    place = Place()
    assert (
        picks.first(
            place.judge(
                claude_code_protocol.GLOB,
                {claude_code_protocol.PATTERN: token() + FORWARD + ANY_LOG},
                place.own_session(),
            )
        )
        == check.DEFER
    )


def test_control_a_glob_with_no_path_and_no_cwd_in_the_workspace_defers() -> None:
    assert picks.first(Place().judge(claude_code_protocol.GLOB, {claude_code_protocol.PATTERN: ANY_LOG})) == check.DEFER


def test_must_read_a_pattern_with_no_wildcard_as_its_own_base() -> None:
    folder, name = token(), token()
    assert check.glob_base(name, folder) == os.path.join(folder, name)


def test_control_an_unset_environment_temp_still_judges_the_process_temp_folder() -> None:
    place = Place()
    place.environ = {}
    assert check.under_temp(place.foreign(), place.scope()) is True
