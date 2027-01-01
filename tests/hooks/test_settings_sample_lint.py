import json
from typing import Any

from harness.hooks import settings_sample_lint
from harness.shared import claude_code_protocol, env_names, plain_words
from harness.testing import generated
from tests import picks
from tests.words import folder, word

type Held = dict[str, tuple[str, str | None]]


def launchers() -> Held:
    return {
        generated.uppercase_token(): (generated.text(), None),
        generated.uppercase_token(): (generated.text(), claude_code_protocol.HANDLER_ASYNC),
    }


def sample(held: Held, env: object) -> dict[str, Any]:
    return {**settings_sample_lint.launcher_settings(held), settings_sample_lint.ENV: env}


def rooted() -> dict[str, str]:
    return {env_names.HARNESS_ROOT: word()}


def shifted(held: Held) -> Held:
    return {event: (launcher + generated.letter(), background) for event, (launcher, background) in held.items()}


def foreground(held: Held) -> Held:
    return {event: (launcher, None) for event, (launcher, _) in held.items()}


def lacked_entry(held: Held) -> str:
    return picks.first(settings_sample_lint.lacked_entries(settings_sample_lint.launcher_settings(held), set()))


def test_control_a_sample_holding_every_launcher_and_the_root_is_no_problem() -> None:
    held = launchers()
    assert settings_sample_lint.problems(folder(word()), sample(held, rooted()), held) == []


def test_must_name_a_launcher_one_character_off_the_sample() -> None:
    held, path = launchers(), folder(word())
    found = settings_sample_lint.problems(path, sample(shifted(held), rooted()), held)
    assert len(found) == len(held)


def test_must_name_a_background_launcher_the_sample_runs_in_the_foreground() -> None:
    event, launcher, path = generated.uppercase_token(), generated.text(), folder(word())
    held: Held = {event: (launcher, claude_code_protocol.HANDLER_ASYNC)}
    found = settings_sample_lint.problems(path, sample(foreground(held), rooted()), held)
    assert found == [settings_sample_lint.LACKS_LAUNCHER.format(path=path, entry=lacked_entry(held))]


def test_control_a_background_launcher_the_sample_runs_in_the_background_is_no_problem() -> None:
    held: Held = {generated.uppercase_token(): (generated.text(), claude_code_protocol.HANDLER_ASYNC)}
    assert settings_sample_lint.problems(folder(word()), sample(held, rooted()), held) == []


def test_must_name_a_waking_launcher_the_sample_runs_without_waking() -> None:
    event, launcher, path = generated.uppercase_token(), generated.text(), folder(word())
    held: Held = {event: (launcher, claude_code_protocol.HANDLER_ASYNC_REWAKE)}
    asleep: Held = {event: (launcher, claude_code_protocol.HANDLER_ASYNC)}
    found = settings_sample_lint.problems(path, sample(asleep, rooted()), held)
    assert found == [settings_sample_lint.LACKS_LAUNCHER.format(path=path, entry=lacked_entry(held))]


def test_must_name_the_entry_the_sample_lacks() -> None:
    path = folder(word())
    held: Held = {generated.uppercase_token(): (generated.text(), None)}
    found = settings_sample_lint.problems(path, sample({}, rooted()), held)
    assert found == [settings_sample_lint.LACKS_LAUNCHER.format(path=path, entry=lacked_entry(held))]


def test_control_a_sample_holding_no_hooks_block_lacks_every_launcher() -> None:
    held, path = launchers(), folder(word())
    found = settings_sample_lint.problems(path, {settings_sample_lint.ENV: rooted()}, held)
    assert len(found) == len(held)


def test_control_a_hook_group_that_is_no_mapping_holds_no_handler() -> None:
    hooks = {generated.uppercase_token(): [word()]}
    assert settings_sample_lint.handlers(hooks) == set()


def test_must_name_a_sample_setting_no_root() -> None:
    held, path = launchers(), folder(word())
    found = settings_sample_lint.problems(path, sample(held, {word(): word()}), held)
    assert found == [settings_sample_lint.NO_ROOT.format(path=path, name=env_names.HARNESS_ROOT)]


def test_must_name_a_sample_whose_root_is_blank() -> None:
    held, path = launchers(), folder(word())
    found = settings_sample_lint.problems(path, sample(held, {env_names.HARNESS_ROOT: generated.blank()}), held)
    assert found == [settings_sample_lint.NO_ROOT.format(path=path, name=env_names.HARNESS_ROOT)]


def test_must_name_a_sample_whose_env_is_no_mapping() -> None:
    held, path = launchers(), folder(word())
    found = settings_sample_lint.problems(path, sample(held, [env_names.HARNESS_ROOT]), held)
    assert found == [settings_sample_lint.NO_ROOT.format(path=path, name=env_names.HARNESS_ROOT)]


def test_must_name_an_unreadable_sample() -> None:
    path = folder(word())
    assert settings_sample_lint.problems(path, None, launchers()) == [settings_sample_lint.UNREADABLE.format(path=path)]


def test_must_parse_a_sample_opening_with_a_byte_order_mark() -> None:
    held = {claude_code_protocol.HOOKS: {}, settings_sample_lint.ENV: rooted()}
    assert settings_sample_lint.parsed(plain_words.BYTE_ORDER_MARK + json.dumps(held)) == held


def test_control_a_sample_that_is_no_json_parses_as_none() -> None:
    assert settings_sample_lint.parsed(word()) is None


def test_control_a_sample_that_is_a_json_list_parses_as_none() -> None:
    assert settings_sample_lint.parsed(json.dumps([word()])) is None


def test_control_a_sample_that_could_not_be_read_parses_as_none() -> None:
    assert settings_sample_lint.parsed(None) is None
