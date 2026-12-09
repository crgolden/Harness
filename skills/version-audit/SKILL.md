---
name: version-audit
description: Report which hosted services and host binaries are behind their latest release and upgrade one, through the implementation the skill commands map names. Use when the operator asks to run the version audit, what is out of date, or to upgrade a service the audit reports behind.
---

# Version audit

This skill is an interface. The work is done by a command the operator configures, so the skill holds nothing about
any particular fleet: `HARNESS_SKILL_COMMANDS` (a settings.json `env` value, relative to the workspace) names a JSON
file mapping each skill's actions to command lines (`../skill-commands.schema.json`, sample
`../skill-commands.sample.json`).

## Run it

```
python "<this skill's base directory>\scripts\run.py" audit [arguments]
```

The `audit` action reports each service's running and latest versions and, when asked, upgrades one with a rollback snapshot. The arguments follow the configured command line, which runs in the workspace; its
output and exit code are the command's own. With no command configured for this skill and action, the run prints one
line naming what to configure and exits 2: report that to the operator, never improvise an implementation.

## Reading the result

Report what the command printed, each failure with its evidence. A fix the output names is made where the command's
own documentation says; this skill adds no rule of its own about the fleet.
