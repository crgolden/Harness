# Triage profile

An optional pair of hooks for an unattended Claude Code agent that investigates an alert and may draft a fix:
`harness/entries/triage_hook.py` (PreToolUse) and `harness/entries/triage_stop_hook.py` (Stop). They replace the
regular hooks in that agent's account; a session that never names them is unaffected. The fence is
`harness/hooks/triage_check.py`, the report check `harness/hooks/triage_stop_check.py`.

## The account's settings

The agent's `settings.json` is filled from a template that `triage_settings_template_cli.py` checks
(`harness/hooks/triage_settings_template.py`). It must hold:

- `permissions`: `defaultMode` `dontAsk`, an empty `allow`, `blockReadsOutsideWorkingDirectories` true, and
  `Bash` denied, so the fence is the only allow path.
- `PreToolUse`: one entry matching `*`, one hook, args `["-I", "{{TOOL_HOOK}}", "{{HOOK_CONFIG}}"]`, with a timeout.
- `Stop`: one hook, args `["-I", "{{STOP_HOOK}}", "{{HOOK_CONFIG}}"]`, with a timeout.
- `env`: `CLAUDE_CODE_PWSH_PARSE_TIMEOUT_MS` `30000` and `HARNESS_TRIAGE_ROOT` `{{TRIAGE_ROOT}}`.
- `enabledPlugins`: exactly `{{TRIAGE_PLUGIN}}` and `{{LOCAL_TRIAGE_PLUGIN}}`.

The filler replaces `{{TOOL_HOOK}}` and `{{STOP_HOOK}}` with the two entry paths, `{{HOOK_CONFIG}}` with the hook config
file and `{{TRIAGE_ROOT}}` with the account's profile folder. Both hooks refuse a config or transcript path that
resolves outside `HARNESS_TRIAGE_ROOT`, and refuse everything when it is unset.

## The hook config

A JSON object, read on every call. Paths are compared in their written and resolved forms, so a junction or
symlink cannot widen a root.

| Key | Required | Meaning |
|---|---|---|
| `worktrees_root` | yes | The folder holding one worktree per repo the agent may read; edits are allowed only inside the repos `editable_repos` names |
| `cwd` | no | The agent's working folder; defaults to `worktrees_root` |
| `read_roots` | no | Further folders Read, Grep, Glob and the read cmdlets may reach |
| `denied_roots` | no | Folders no read may reach even inside a read root (a credential store) |
| `editable_repos` | no | Repo folder names under `worktrees_root` the agent may edit; the report must name one it changed, or say why it drafted nothing |
| `git_repos` | no | Repo folder names `git -C` may read, with the read-only subcommands only |
| `allowed_scripts` | no | Script paths the agent may run with `&` |
| `allowed_skills` | no | Exact `plugin:skill` names the Skill tool may load |
| `allowed_clis` | no | Which of the read CLIs the fence knows (`gcx`, `gh`, `az`) may run; their read-only command shapes are the fence's own rules |
| `web_fetch_hosts` | no | Hosts WebFetch may reach, with their subdomains; a host resolving to any address that is not global unicast (private, loopback, link-local, multicast) is refused |
| `tool_results_root` | no | The projects folder whose spilled tool results the agent may read back |

A key it does not know is ignored; a missing optional list allows nothing.
