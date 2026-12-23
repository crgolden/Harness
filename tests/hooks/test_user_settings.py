import json
import os

from harness.hooks import user_settings
from harness.shared import claude_code_protocol, claude_temp, env_names, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive, word

DRIVE_ROOT = drive()
DRIVE_LETTER = picks.first(DRIVE_ROOT.split(user_settings.DRIVE_MARK))
HOME = os.path.join(DRIVE_ROOT, word())
FOLDER = word()
OTHER = word()
ANY_SEGMENT = "*"
HERE_ANCHOR = "./"


def rule(tool: str, body: str) -> str:
    return tool + user_settings.RULE_OPEN + body + user_settings.RULE_CLOSE


def allowing(*rules: object) -> dict[str, object]:
    return {user_settings.PERMISSIONS: {user_settings.ALLOW: list(rules)}}


def a_file() -> str:
    return generated.file_name(picks.second(os.path.splitext(workspace_names.SETTINGS_JSON)))


def pattern(anchor: str, *segments: str) -> str:
    return anchor + user_settings.RULE_SEPARATOR.join(segments)


def under_folder() -> str:
    return pattern(user_settings.HOME_ANCHOR, FOLDER, user_settings.ANY_DEPTH)


def starred() -> str:
    return pattern(user_settings.HOME_ANCHOR, ANY_SEGMENT, FOLDER, user_settings.ANY_DEPTH)


def reaches(body: str, *parts: str) -> bool:
    return user_settings.rule_reaches(body, os.path.join(*parts), HOME)


def test_the_user_settings_follow_claude_config_dir() -> None:
    folder = os.path.join(HOME, word())
    found = user_settings.user_settings_path({claude_code_protocol.CONFIG_DIR_ENV: folder})
    assert found == os.path.join(folder, workspace_names.SETTINGS_JSON)


def test_control_with_no_claude_config_dir_the_settings_are_in_the_home_claude_folder() -> None:
    home_settings = os.path.join(HOME, claude_temp.CLAUDE_FOLDER, workspace_names.SETTINGS_JSON)
    assert user_settings.user_settings_path({env_names.USERPROFILE: HOME}) == home_settings


def project_files(project: str) -> list[str]:
    folder = os.path.join(project, claude_temp.CLAUDE_FOLDER)
    return [os.path.join(folder, name) for name in user_settings.PROJECT_SETTINGS_FILES]


def test_must_read_the_project_settings_and_its_local_file_after_the_users() -> None:
    project, environ = os.path.join(HOME, word()), {env_names.USERPROFILE: HOME}
    found = user_settings.settings_paths({**environ, env_names.CLAUDE_PROJECT_DIR: project})
    assert found == (user_settings.user_settings_path(environ), *project_files(project))


def test_control_with_no_project_folder_only_the_user_settings_are_read() -> None:
    environ = {env_names.USERPROFILE: HOME}
    assert user_settings.settings_paths(environ) == (user_settings.user_settings_path(environ),)


def test_control_a_blank_project_folder_names_no_project_file() -> None:
    environ = {env_names.USERPROFILE: HOME, env_names.CLAUDE_PROJECT_DIR: generated.blank()}
    assert user_settings.settings_paths(environ) == (user_settings.user_settings_path(environ),)


def settings_file() -> str:
    return os.path.join(HOME, a_file())


def any_rule() -> str:
    return rule(generated.uppercase_token(), word())


def test_must_merge_every_files_allow_rules_in_order() -> None:
    first, second, third = settings_file(), settings_file(), settings_file()
    first_rule, second_rule, third_rule = any_rule(), any_rule(), any_rule()
    files = FakeFiles(
        {
            first: json.dumps(allowing(first_rule)),
            second: json.dumps(allowing(second_rule)),
            third: json.dumps(allowing(third_rule)),
        }
    )
    merged = user_settings.merged_allow((first, second, third), files)
    assert merged == allowing(first_rule, second_rule, third_rule)


def test_control_a_missing_or_unparsed_file_adds_no_rule() -> None:
    kept, missing, broken = settings_file(), settings_file(), settings_file()
    found = any_rule()
    files = FakeFiles({kept: json.dumps(allowing(found)), broken: generated.text()})
    assert user_settings.merged_allow((missing, kept, broken), files) == allowing(found)


def test_a_settings_file_that_parses_is_its_object() -> None:
    path, settings = os.path.join(HOME, a_file()), allowing(rule(generated.uppercase_token(), generated.text()))
    assert user_settings.read_settings(path, FakeFiles({path: json.dumps(settings)})) == settings


def test_must_skip_a_settings_file_that_does_not_parse() -> None:
    path = os.path.join(HOME, a_file())
    assert user_settings.read_settings(path, FakeFiles({path: generated.text()})) == {}


def test_must_skip_a_settings_file_that_is_missing() -> None:
    assert user_settings.read_settings(os.path.join(HOME, a_file()), FakeFiles()) == {}


def test_the_allow_rules_of_a_tool_are_its_rule_bodies() -> None:
    tool, other, first, second = generated.uppercase_token(), generated.uppercase_token(), word(), word()
    settings = allowing(rule(tool, first), rule(other, generated.text()), rule(tool, second), generated.number())
    assert user_settings.allow_rules(settings, tool) == (first, second)


def test_must_skip_settings_with_no_permissions() -> None:
    assert user_settings.allow_rules({}, generated.uppercase_token()) == ()


def test_must_skip_settings_that_are_no_object() -> None:
    assert user_settings.allow_rules([], generated.uppercase_token()) == ()


def test_must_skip_permissions_that_are_no_object() -> None:
    assert user_settings.allow_rules({user_settings.PERMISSIONS: []}, generated.uppercase_token()) == ()


def test_must_skip_an_allow_that_is_no_list() -> None:
    settings = {user_settings.PERMISSIONS: {user_settings.ALLOW: generated.text()}}
    assert user_settings.allow_rules(settings, generated.uppercase_token()) == ()


def test_must_reach_a_file_inside_the_folder() -> None:
    assert reaches(under_folder(), HOME, FOLDER, OTHER, a_file())


def test_must_reach_the_folder_itself() -> None:
    assert reaches(under_folder(), HOME, FOLDER)


def test_must_reach_one_segment_for_a_star() -> None:
    assert reaches(starred(), HOME, OTHER, FOLDER, a_file())


def test_control_two_segments_for_a_star_reach_nothing() -> None:
    assert not reaches(starred(), HOME, OTHER, OTHER, FOLDER, a_file())


def test_control_a_sibling_that_starts_like_the_folder_is_not_reached() -> None:
    assert not reaches(under_folder(), HOME, FOLDER + word(), a_file())


def test_control_the_folder_deeper_down_is_not_reached() -> None:
    assert not reaches(under_folder(), HOME, OTHER, FOLDER, a_file())


def test_control_an_anchor_no_hook_needs_reaches_nothing() -> None:
    assert not reaches(pattern(HERE_ANCHOR, FOLDER, user_settings.ANY_DEPTH), HOME, FOLDER, a_file())


def test_must_reach_a_drive_named_by_its_letter() -> None:
    body = pattern(user_settings.ROOT_ANCHOR, DRIVE_LETTER, FOLDER, user_settings.ANY_DEPTH)
    assert reaches(body, DRIVE_ROOT, FOLDER, a_file())


def test_must_reach_a_folder_on_any_drive_at_any_depth() -> None:
    body = pattern(user_settings.ROOT_ANCHOR, user_settings.ANY_DEPTH, FOLDER, user_settings.ANY_DEPTH)
    assert reaches(body, HOME, OTHER, FOLDER, a_file())
