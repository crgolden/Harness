import os

from harness.shared import claude_code_protocol, claude_temp, env_names, os_names
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters
from tests.words import drive


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def own_temp(local: str) -> str:
    return os.path.join(local, claude_temp.TEMP_FOLDER)


def test_must_keep_the_state_in_the_accounts_own_temp_claude_folder() -> None:
    local = drive_folder()
    environ = {env_names.LOCALAPPDATA: local, env_names.TEMP: own_temp(local)}
    assert claude_temp.account_root_in(environ, FakeFiles()) == os.path.join(own_temp(local), claude_temp.CLAUDE)


def test_must_keep_one_state_folder_for_a_remote_desktop_logons_numbered_temp() -> None:
    local = drive_folder()
    numbered = os.path.join(own_temp(local), str(generated.number()))
    environ = {env_names.LOCALAPPDATA: local, env_names.TEMP: numbered}
    assert claude_temp.account_root_in(environ, FakeFiles()) == os.path.join(own_temp(local), claude_temp.CLAUDE)


def test_control_a_temp_folder_redirected_elsewhere_keeps_its_own_scratch_root() -> None:
    redirected = drive_folder()
    environ = {env_names.LOCALAPPDATA: drive_folder(), env_names.TEMP: redirected}
    assert claude_temp.account_root_in(environ, FakeFiles()) == os.path.join(redirected, claude_temp.CLAUDE)


def test_control_with_no_local_app_data_the_state_is_the_scratch_root() -> None:
    temp = drive_folder()
    assert claude_temp.account_root_in({env_names.TEMP: temp}, FakeFiles()) == os.path.join(temp, claude_temp.CLAUDE)


def test_must_put_the_scratch_root_under_claude_code_tmpdir_ahead_of_temp() -> None:
    scratch_base = drive_folder()
    environ = {env_names.CLAUDE_CODE_TMPDIR: scratch_base, env_names.TEMP: drive_folder()}
    assert claude_temp.scratch_root_in(environ, FakeFiles()) == os.path.join(scratch_base, claude_temp.CLAUDE)


def test_control_with_neither_variable_the_scratch_root_is_the_platform_temp_folder() -> None:
    files = FakeFiles()
    assert claude_temp.scratch_root_in({}, files) == os.path.join(files.temp_dir(), claude_temp.CLAUDE)


def test_must_keep_each_session_state_folder_under_the_account_root() -> None:
    account = drive_folder()
    assert (
        claude_temp.stop_hook_state_under(account),
        claude_temp.index_stores_under(account),
        claude_temp.quarantine_under(account),
        claude_temp.audits_under(account),
    ) == (
        os.path.join(account, claude_temp.CLAUDE_STOP_HOOK),
        os.path.join(account, claude_temp.INDEX_STORES),
        os.path.join(account, claude_temp.QUARANTINE_FOLDER),
        os.path.join(account, claude_temp.AUDITS),
    )


def test_must_read_gates_state_root_from_the_variable_gates_names() -> None:
    root = drive_folder()
    environ = {claude_temp.GATE_STATE_ROOT: root, env_names.LOCALAPPDATA: drive_folder()}
    assert claude_temp.gate_slot_root_in(environ, FakeFiles()) == root


def test_must_expand_a_variable_inside_the_named_gates_state_root() -> None:
    local, folder = drive_folder(), generated.lowercase_token()
    named = os.path.join("%" + env_names.LOCALAPPDATA + "%", folder)
    environ = {claude_temp.GATE_STATE_ROOT: named, env_names.LOCALAPPDATA: local}
    assert claude_temp.gate_slot_root_in(environ, FakeFiles()) == os.path.join(local, folder)


def test_must_keep_gates_state_root_inside_the_accounts_claude_folder_with_no_variable() -> None:
    local = drive_folder()
    environ = {env_names.LOCALAPPDATA: local, env_names.CLAUDE_CODE_TMPDIR: drive_folder()}
    assert claude_temp.gate_slot_root_in(environ, FakeFiles()) == os.path.join(
        own_temp(local), claude_temp.CLAUDE, claude_temp.GATE_STATE_FOLDER
    )


def test_must_keep_gates_state_root_inside_the_platform_temps_claude_folder_with_no_local_app_data() -> None:
    files = FakeFiles()
    assert claude_temp.gate_slot_root_in({}, files) == os.path.join(
        files.temp_dir(), claude_temp.CLAUDE, claude_temp.GATE_STATE_FOLDER
    )


def test_must_keep_the_gate_records_in_gates_own_state_root() -> None:
    gates = drive_folder()
    assert claude_temp.gate_records_under_root(gates) == os.path.join(gates, claude_temp.RECORDS)


def test_must_take_the_home_folder_from_the_profile_ahead_of_home() -> None:
    profile, home = drive_folder(), drive_folder()
    assert claude_temp.home_in({env_names.USERPROFILE: profile, env_names.HOME: home}) == profile


def test_must_take_the_home_folder_from_home_with_no_profile() -> None:
    home = drive_folder()
    assert claude_temp.home_in({env_names.HOME: home}) == home


def test_control_with_neither_no_home_folder_is_named() -> None:
    assert claude_temp.home_named({}) is None


def test_control_with_neither_the_home_folder_is_the_unexpanded_mark() -> None:
    assert claude_temp.home_in({}) == claude_temp.HOME_MARK


def test_must_take_the_config_folder_from_claude_config_dir_ahead_of_the_home() -> None:
    config, profile = drive_folder(), drive_folder()
    environ = {claude_code_protocol.CONFIG_DIR_ENV: config, env_names.USERPROFILE: profile}
    assert claude_temp.config_folder(environ, drive_folder()) == config


def test_control_with_no_claude_config_dir_the_config_folder_is_under_the_given_home() -> None:
    home = drive_folder()
    assert claude_temp.config_folder({env_names.USERPROFILE: drive_folder()}, home) == os.path.join(
        home, claude_temp.CLAUDE_FOLDER
    )


def test_control_with_no_home_given_the_config_folder_is_under_the_environments_home() -> None:
    profile = drive_folder()
    assert claude_temp.config_folder({env_names.USERPROFILE: profile}) == os.path.join(
        profile, claude_temp.CLAUDE_FOLDER
    )


def test_must_expand_a_leading_home_mark_to_the_profile() -> None:
    profile, rest = drive_folder(), generated.lowercase_token()
    path = os.path.join(claude_temp.HOME_MARK, rest)
    assert claude_temp.expand_in(path, {env_names.USERPROFILE: profile}) == os.path.join(profile, rest)


def test_control_a_home_mark_inside_a_name_is_no_home() -> None:
    path = claude_temp.HOME_MARK + generated.lowercase_token()
    assert claude_temp.expand_in(path, {env_names.USERPROFILE: drive_folder()}) == path


def test_must_expand_each_variable_spelling_from_the_handed_environment() -> None:
    name, value = generated.uppercase_token(), drive_folder()
    spellings = ("%" + name + "%", "${" + name + "}", "$" + name)
    assert [claude_temp.expand_in(spelling, {name: value}) for spelling in spellings] == [value] * len(spellings)


def test_control_a_variable_the_environment_lacks_stays_as_written() -> None:
    spelled = "%" + generated.uppercase_token() + "%"
    assert claude_temp.expand_in(spelled, {}) == spelled


def test_must_read_the_temp_root_from_the_handed_environment() -> None:
    temp = drive_folder()
    assert claude_temp.temp_root_of(fake_adapters(environ={env_names.TEMP: temp})) == temp


def test_must_read_the_account_root_from_the_handed_environment() -> None:
    local = drive_folder()
    adapters = fake_adapters(environ={env_names.LOCALAPPDATA: local, env_names.TEMP: own_temp(local)})
    assert claude_temp.account_root_of(adapters) == os.path.join(own_temp(local), claude_temp.CLAUDE)


def test_must_read_the_scratch_root_from_the_handed_environment() -> None:
    scratch_base = drive_folder()
    adapters = fake_adapters(environ={env_names.CLAUDE_CODE_TMPDIR: scratch_base})
    assert claude_temp.scratch_root_of(adapters) == os.path.join(scratch_base, claude_temp.CLAUDE)


def test_must_keep_each_session_state_folder_under_the_handed_account_root() -> None:
    adapters = fake_adapters()
    account = claude_temp.account_root_of(adapters)
    assert (
        claude_temp.stop_hook_state_root_of(adapters),
        claude_temp.index_stores_root_of(adapters),
        claude_temp.quarantine_root_of(adapters),
        claude_temp.audits_root_of(adapters),
    ) == (
        claude_temp.stop_hook_state_under(account),
        claude_temp.index_stores_under(account),
        claude_temp.quarantine_under(account),
        claude_temp.audits_under(account),
    )


def test_must_keep_the_gate_records_under_the_handed_gates_state_root() -> None:
    root, checkout = drive_folder(), drive_folder()
    adapters = fake_adapters(environ={claude_temp.GATE_STATE_ROOT: root})
    records = os.path.join(root, claude_temp.RECORDS)
    assert (
        claude_temp.gate_slot_root_of(adapters),
        claude_temp.gate_records_root_of(adapters),
        claude_temp.gate_records_dir_of(checkout, adapters),
    ) == (root, records, os.path.join(records, claude_temp.key_of(checkout.lower())))


def test_must_list_the_records_of_every_checkout_inside_a_folder() -> None:
    records, folder, files = drive_folder(), drive_folder(), FakeFiles()
    inside = os.path.join(
        records, claude_temp.checkout_key_with(os.path.join(folder, generated.lowercase_token()), files)
    )
    outside = os.path.join(records, claude_temp.checkout_key_with(drive_folder(), files))
    files.make_dirs(inside)
    files.make_dirs(outside)
    assert claude_temp.records_of_checkouts_inside(folder, records, files) == [inside]


def test_control_no_records_folder_lists_nothing() -> None:
    assert claude_temp.records_of_checkouts_inside(drive_folder(), drive_folder(), FakeFiles()) == []


def test_must_key_a_checkout_by_its_lowercased_path_with_every_other_character_a_dash() -> None:
    head, tail = generated.uppercase_token(), generated.uppercase_token()
    assert claude_temp.key_of(head + os.sep + tail + os.sep) == head.lower() + "-" + tail.lower()


def test_must_keep_the_missing_tail_of_a_path_not_yet_written() -> None:
    head, short, long, files = drive_folder(), generated.uppercase_token(), generated.lowercase_token(), FakeFiles()
    existing = os.path.join(head, short)
    files.make_dirs(existing)
    files.long_names[existing] = os.path.join(head, long)
    tail = os.path.join(generated.lowercase_token(), generated.lowercase_token())
    found = claude_temp.long_path_with(os.path.join(existing, tail), files, os_names.WINDOWS)
    assert found == os.path.join(head, long, tail)


def test_control_a_path_no_folder_holds_is_returned_unchanged() -> None:
    path = os.path.join(drive_folder(), generated.lowercase_token())
    assert claude_temp.long_path_with(path, FakeFiles(), os_names.WINDOWS) == path


def test_control_another_platform_keeps_the_path_as_spelled() -> None:
    files, short = FakeFiles(), drive_folder()
    files.make_dirs(short)
    files.long_names[short] = drive_folder()
    assert claude_temp.long_path_with(short, files, generated.lowercase_token()) == short


def test_must_spell_a_drive_path_with_the_extended_length_prefix() -> None:
    path = drive_folder()
    assert claude_temp.extended_length_path(path) == claude_temp.EXTENDED_PREFIX + path


def test_must_spell_a_share_path_with_the_extended_unc_prefix() -> None:
    share = os.path.join(generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token())
    path = claude_temp.UNC_PREFIX + share
    assert claude_temp.extended_length_path(path) == claude_temp.EXTENDED_UNC_PREFIX + share


def test_control_an_extended_path_is_returned_unchanged() -> None:
    path = claude_temp.EXTENDED_PREFIX + drive_folder()
    assert claude_temp.extended_length_path(path) == path


def long_path() -> str:
    return os.path.join(drive(), generated.lowercase_token(claude_temp.LONG_PATH_THRESHOLD))


def test_must_spell_a_path_past_the_threshold_in_its_long_form() -> None:
    path = long_path()
    assert claude_temp.long_path_form(path, os_names.WINDOWS) == claude_temp.extended_length_path(path)


def test_control_a_path_short_of_the_threshold_keeps_its_spelling() -> None:
    path = drive_folder()
    assert claude_temp.long_path_form(path, os_names.WINDOWS) == path


def test_control_a_long_path_off_windows_keeps_its_spelling() -> None:
    path = long_path()
    assert claude_temp.long_path_form(path, generated.lowercase_token()) == path
