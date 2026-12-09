---
name: sdlc-audit
description: Audit the operator's software delivery process against the live fleet and fix what drifted, through the implementation the skill commands map names. Use when the operator says audit the SDLC, is the process map still true, how does a change get to production, which hooks are registered, are the scheduled tasks registered on every machine, is the master or triage agent alive, do the deployment credentials match the docs, or to onboard a new session or machine.
---

# SDLC audit

This skill is an interface. The work is done by a command the operator configures, so the skill holds nothing about
any particular fleet: `HARNESS_SKILL_COMMANDS` (a settings.json `env` value, relative to the workspace) names a JSON
file mapping each skill's actions to command lines (`../skill-commands.schema.json`, sample
`../skill-commands.sample.json`).

## Run it

```
python "<this skill's base directory>\scripts\run.py" audit [arguments]
```

The `audit` action compares the process map with each machine, the scheduled work and the deployment side. The arguments follow the configured command line, which runs in the workspace; its
output and exit code are the command's own. With no command configured for this skill and action, the run prints one
line naming what to configure and exits 2: report that to the operator, never improvise an implementation.

## Reading the result

Report what the command printed, each failure with its evidence. A fix the output names is made where the command's
own documentation says; this skill adds no rule of its own about the fleet.
