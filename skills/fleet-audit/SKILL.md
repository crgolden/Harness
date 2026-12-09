---
name: fleet-audit
description: Audit the fleet the operator runs (its machines and its repositories) and fix what fails, through the implementation the skill commands map names. Use when the operator says audit the fleet, are the machines the same, is every checkout current, pull every repo on every machine, handle the dependabot PRs, why does a dependency PR have no checks, a package restore returns 401, are all CI runs passing, failure emails, or after adding a skill or setting up a machine.
---

# Fleet audit

This skill is an interface. The work is done by a command the operator configures, so the skill holds nothing about
any particular fleet: `HARNESS_SKILL_COMMANDS` (a settings.json `env` value, relative to the workspace) names a JSON
file mapping each skill's actions to command lines (`../skill-commands.schema.json`, sample
`../skill-commands.sample.json`).

## Run it

```
python "<this skill's base directory>\scripts\run.py" audit [arguments]
```

The `audit` action checks every machine and repository the operator's fleet holds and prints one PASS, FAIL or WARN line per check and host. The arguments follow the configured command line, which runs in the workspace; its
output and exit code are the command's own. With no command configured for this skill and action, the run prints one
line naming what to configure and exits 2: report that to the operator, never improvise an implementation.

## Reading the result

Report what the command printed, each failure with its evidence. A fix the output names is made where the command's
own documentation says; this skill adds no rule of its own about the fleet.
