from typing import Any

from harness.hooks import triage_settings_template as template_lint
from harness.shared import claude_code_protocol, env_names
from harness.testing import generated
from tests import picks
from tests.fakes import narrowed


def fenced_settings() -> dict[str, Any]:
    timeout = generated.number()
    return {
        claude_code_protocol.PERMISSIONS: {
            template_lint.DEFAULT_MODE: claude_code_protocol.DONT_ASK,
            template_lint.ALLOW_RULES: [],
            template_lint.BLOCK_READS_OUTSIDE: True,
            template_lint.DENY_RULES: [claude_code_protocol.BASH],
        },
        template_lint.HOOKS: {
            claude_code_protocol.PRE_TOOL_USE: [
                {
                    claude_code_protocol.MATCHER: template_lint.EVERY_TOOL,
                    template_lint.HOOKS: [
                        {template_lint.ARGS: template_lint.TOOL_HOOK_ARGS, claude_code_protocol.HOOK_TIMEOUT: timeout}
                    ],
                }
            ],
            claude_code_protocol.STOP_EVENT: [
                {
                    template_lint.HOOKS: [
                        {template_lint.ARGS: template_lint.STOP_HOOK_ARGS, claude_code_protocol.HOOK_TIMEOUT: timeout}
                    ]
                }
            ],
        },
        claude_code_protocol.ENV: {
            template_lint.PARSE_BUDGET_VARIABLE: template_lint.PARSE_BUDGET_MS,
            env_names.HARNESS_TRIAGE_ROOT: template_lint.TRIAGE_ROOT_PLACEHOLDER,
        },
        template_lint.ENABLED_PLUGINS: dict(template_lint.TRIAGE_PLUGINS),
    }


def permissions(settings: dict[str, Any]) -> dict[str, Any]:
    return narrowed(settings[claude_code_protocol.PERMISSIONS], dict)


def pre_tool_entry(settings: dict[str, Any]) -> dict[str, Any]:
    return narrowed(picks.first(settings[template_lint.HOOKS][claude_code_protocol.PRE_TOOL_USE]), dict)


def stop_hook(settings: dict[str, Any]) -> dict[str, Any]:
    return narrowed(
        picks.first(picks.first(settings[template_lint.HOOKS][claude_code_protocol.STOP_EVENT])[template_lint.HOOKS]),
        dict,
    )


def first_triage_plugin() -> str:
    return next(iter(template_lint.TRIAGE_PLUGINS))


def test_control_settings_holding_every_fence_rule_pass_the_template_lint() -> None:
    assert template_lint.template_problems(fenced_settings()) == []


def test_must_fail_settings_holding_an_allow_rule() -> None:
    settings, rule = fenced_settings(), generated.lowercase_token()
    permissions(settings)[template_lint.ALLOW_RULES].append(rule)
    fence = (claude_code_protocol.DONT_ASK, [rule], True)
    assert template_lint.template_problems(settings) == [template_lint.PERMISSIONS_PROBLEM.format(fence)]


def test_must_fail_settings_that_do_not_deny_bash() -> None:
    settings = fenced_settings()
    permissions(settings)[template_lint.DENY_RULES].clear()
    assert template_lint.template_problems(settings) == [template_lint.BASH_PROBLEM]


def test_must_fail_a_pre_tool_hook_for_one_tool_only() -> None:
    settings = fenced_settings()
    pre_tool_entry(settings)[claude_code_protocol.MATCHER] = claude_code_protocol.BASH
    assert template_lint.template_problems(settings) == [template_lint.PRE_TOOL_PROBLEM]


def test_must_fail_a_stop_hook_with_no_timeout() -> None:
    settings = fenced_settings()
    stop_hook(settings).pop(claude_code_protocol.HOOK_TIMEOUT)
    assert template_lint.template_problems(settings) == [template_lint.STOP_PROBLEM]


def test_must_fail_settings_with_no_parse_budget() -> None:
    settings = fenced_settings()
    settings[claude_code_protocol.ENV].pop(template_lint.PARSE_BUDGET_VARIABLE)
    assert template_lint.template_problems(settings) == [template_lint.PARSE_BUDGET_PROBLEM]


def test_must_fail_settings_with_no_triage_root() -> None:
    settings = fenced_settings()
    settings[claude_code_protocol.ENV].pop(env_names.HARNESS_TRIAGE_ROOT)
    assert template_lint.template_problems(settings) == [template_lint.TRIAGE_ROOT_PROBLEM]


def test_must_fail_settings_enabling_a_third_plugin() -> None:
    settings = fenced_settings()
    settings[template_lint.ENABLED_PLUGINS][generated.lowercase_token()] = True
    expected = template_lint.PLUGINS_PROBLEM.format(settings[template_lint.ENABLED_PLUGINS])
    assert template_lint.template_problems(settings) == [expected]


def test_must_fail_settings_disabling_a_listed_plugin() -> None:
    settings = fenced_settings()
    settings[template_lint.ENABLED_PLUGINS][first_triage_plugin()] = False
    expected = template_lint.PLUGINS_PROBLEM.format(settings[template_lint.ENABLED_PLUGINS])
    assert template_lint.template_problems(settings) == [expected]
