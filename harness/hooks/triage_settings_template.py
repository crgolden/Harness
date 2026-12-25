from collections.abc import Mapping
from typing import Any

from harness.shared import claude_code_protocol, env_names, exit_codes, python_args

ONE_HOOK = 1

HOOKS = "hooks"
ARGS = "args"
DEFAULT_MODE = "defaultMode"
ALLOW_RULES = "allow"
DENY_RULES = "deny"
BLOCK_READS_OUTSIDE = "blockReadsOutsideWorkingDirectories"
EVERY_TOOL = "*"
TOOL_HOOK_ARGS = [python_args.ISOLATED_OPTION, "{{TOOL_HOOK}}", "{{HOOK_CONFIG}}"]
STOP_HOOK_ARGS = [python_args.ISOLATED_OPTION, "{{STOP_HOOK}}", "{{HOOK_CONFIG}}"]
PARSE_BUDGET_VARIABLE = "CLAUDE_CODE_PWSH_PARSE_TIMEOUT_MS"
PARSE_BUDGET_MS = "30000"
TRIAGE_ROOT_PLACEHOLDER = "{{TRIAGE_ROOT}}"
ENABLED_PLUGINS = "enabledPlugins"
TRIAGE_PLUGINS = {"{{TRIAGE_PLUGIN}}": True, "{{LOCAL_TRIAGE_PLUGIN}}": True}

PERMISSIONS_PROBLEM = "the template's permissions are not dontAsk, no allow rule and reads blocked outside: {}"
BASH_PROBLEM = "the template does not deny " + claude_code_protocol.BASH
PRE_TOOL_PROBLEM = "the template's PreToolUse is not one isolated hook for every tool with its config and a timeout"
STOP_PROBLEM = "the template's Stop is not one isolated triage stop check with its config and a timeout"
PARSE_BUDGET_PROBLEM = "the template's " + PARSE_BUDGET_VARIABLE + " is not " + PARSE_BUDGET_MS
TRIAGE_ROOT_PROBLEM = "the template's " + env_names.HARNESS_TRIAGE_ROOT + " is not " + TRIAGE_ROOT_PLACEHOLDER
PLUGINS_PROBLEM = "the template enables plugins other than exactly the two triage plugins: {}"
VERDICT = "TRIAGE SETTINGS TEMPLATE: {}"


def commands(settings: Mapping[str, Any], event: str) -> tuple[list[Any], list[Any]]:
    entries = list(settings.get(HOOKS, {}).get(event, []))
    return entries, [hook for entry in entries for hook in entry.get(HOOKS, [])]


def isolated(hooks: list[Any], args: list[str]) -> bool:
    return (
        len(hooks) == ONE_HOOK
        and next(iter(hooks)).get(ARGS) == args
        and isinstance(next(iter(hooks)).get(claude_code_protocol.HOOK_TIMEOUT), int)
    )


def template_problems(settings: Mapping[str, Any]) -> list[str]:
    permissions = settings.get(claude_code_protocol.PERMISSIONS, {})
    fence = (
        permissions.get(DEFAULT_MODE),
        permissions.get(ALLOW_RULES),
        permissions.get(BLOCK_READS_OUTSIDE),
    )
    problems = [] if fence == (claude_code_protocol.DONT_ASK, [], True) else [PERMISSIONS_PROBLEM.format(fence)]
    if claude_code_protocol.BASH not in permissions.get(DENY_RULES, []):
        problems.append(BASH_PROBLEM)
    entries, pre_tool = commands(settings, claude_code_protocol.PRE_TOOL_USE)
    matchers = [entry.get(claude_code_protocol.MATCHER) for entry in entries]
    if matchers != [EVERY_TOOL] or not isolated(pre_tool, TOOL_HOOK_ARGS):
        problems.append(PRE_TOOL_PROBLEM)
    _, stop_hooks = commands(settings, claude_code_protocol.STOP_EVENT)
    if not isolated(stop_hooks, STOP_HOOK_ARGS):
        problems.append(STOP_PROBLEM)
    environment = settings.get(claude_code_protocol.ENV, {})
    if environment.get(PARSE_BUDGET_VARIABLE) != PARSE_BUDGET_MS:
        problems.append(PARSE_BUDGET_PROBLEM)
    if environment.get(env_names.HARNESS_TRIAGE_ROOT) != TRIAGE_ROOT_PLACEHOLDER:
        problems.append(TRIAGE_ROOT_PROBLEM)
    if settings.get(ENABLED_PLUGINS) != TRIAGE_PLUGINS:
        problems.append(PLUGINS_PROBLEM.format(settings.get(ENABLED_PLUGINS)))
    return problems


def report(problems: list[str]) -> str:
    return (
        "".join(problem + "\n" for problem in problems)
        + VERDICT.format(exit_codes.FAILED_VERDICT if problems else exit_codes.PASSED_VERDICT)
        + "\n"
    )
