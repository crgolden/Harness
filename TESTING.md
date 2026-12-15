# Testing

Two tiers, each defined by what it tests, with no overlap between them. There is no end-to-end tier.

## Unit tier: `tests/`

All of the logic, and nothing else.

- A unit test calls one logic module's public function and hands it every collaborator: generated data
  (`harness/testing/generated.py`) and in-memory fakes of the ports (`tests/fakes.py`, the `Protocol`s in
  `harness/ports.py`). It touches no disk, process, clock or randomness except through what it hands in.
- A value the code under test owns (a key, a message, a command word) is borrowed from its constant, never
  retyped; every other value is generated. A test holds no logic and no literal data.
- A generated value is only ever opaque data: a value that can change the code path is never drawn at random.
  A test whose subject is a member of a list the code holds (a word it matches, a suffix, a state) runs once per
  member, through `pytest.mark.parametrize` over that list, so every member has its own verdict on every run; a
  test that only needs some member takes the list's first. An empty parameter list fails collection.
- Each test is one row of its function's truth table, named for the rule it holds (`test_must_...`,
  `test_control_...`). A second row for the same truth-table row is deleted.
- No test patches the module under test: a collaborator is a parameter.
- Two import-linter contracts in `pyproject.toml` hold the shape: logic reaches no adapter and no entry, and a unit
  test reaches no adapter and no entry.

A fake is held to the real adapter by a contract suite in `tests/contracts/`, run against the fake here
(`tests/test_fakes.py`) and against the adapter in the integration tier.

## Integration tier: `integration/`

Only what a fake cannot prove:

1. **An adapter against its real dependency** (`harness/adapters/*_io.py`): real-format parsing, error translation,
   encoding, long paths. An adapter is one-line passthroughs, so there is little to test; a composition of steps is
   logic with unit rows.
2. **One wiring row per entry point**: a real payload in, the decision and exit code out. It never re-asserts the
   decision matrix.

Nothing outside the clone is assumed. A row reads checked-in data from `integration/data/` (each folder named by a
`.json` manifest beside it, read through `integration/checked_in.py`), or writes under a folder pytest makes inside
the clone's `.state/` (`--basetemp=.state`, gitignored), with `GIT_CEILING_DIRECTORIES` set to it so git never climbs
into the clone. A child process gets a generated workspace and none of the Harness settings
(`integration/entry_runs.py`). A dependency the environment lacks fails its row by name; no test skips.

## Running

```
python -m pytest tests -q
python -m pytest integration -q --basetemp=.state
```

One test: `python -m pytest "tests/<path>.py::<test name>" -q`.

## What the gate adds

The gate (`gate.steps.psd1`) runs both tiers with coverage, each writing its own report (`coverage-reports/unit.xml`,
`coverage-reports/integration.xml`). A launcher's failure paths are unit rows over its own functions, since it loads
with the standard library alone, so no integration row repeats them. The gate also runs a Cosmic Ray mutation run over the modules `harness/shared/mutation_run.py`
names, which fails on a surviving mutant. It runs in a copy of every file the clone's git lists, never with the
clone on the path, and refuses a target whose suite passes with the copy's module made unimportable. A mutant of a
module-level constant's literal is skipped, since the row that borrows the constant moves with it. The source checks (`Hook source lint`, `Stop hook card lint`,
`Hook-status data lint` and the rest) are fast steps of their own, each judging code and configuration, never a
markdown file, and carrying a planted control that must fail first.
