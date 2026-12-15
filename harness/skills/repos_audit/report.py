import argparse
import html
import os
from typing import Any

from harness.shared import exit_codes, run_manifest, text_lines, verdict_ledger
from harness.skills.repos_audit import common, findings_ledger, remedies, repos_manifest, sync_repos

SEGMENT_KINDS = 2
PROSE_SEGMENT = 0
FIRST_ITEM = 1

RUN_ARGUMENT = "run"
OUT_OPTION = "--out"
REPORTED = "REPORT: {path}"
NOT_SYNCED = "no sync recorded"
FAILURE = 1
NO_WORKSPACE = "(none)"
CODE_MARK = "`"
TONES = {
    findings_ledger.CONFIRMED: "bad",
    findings_ledger.FIXED: "good",
    findings_ledger.FALSE_POSITIVE: "muted",
    verdict_ledger.UNRESOLVED: "warn",
}
DEFAULT_TONE = "warn"
OPERATOR_TONE = "warn"
AGENT_TONE = "good"
COUNT_TONE = "muted"
OPEN_TONE = "bad"
REPOS_PILL = "{count} repo(s)"
OPEN_PILL = "{count} open item(s)"
AGENT_PILL = "{count} agent edit(s)"
OPERATOR_PILL = "{count} waiting on the operator"
NOTHING_OPEN = "<p>Nothing open.</p>"
NO_FINDINGS = '<p class="muted">No findings recorded.</p>'

STYLE = """
:root {
  --paper: #f6f7f4; --ink: #1d2320; --muted: #5d6762; --rule: #d5dad4; --panel: #ffffff;
  --accent: #2f6b55; --bad: #a3392b; --warn: #8a6100; --good: #2f6b55;
  --sans: "IBM Plex Sans", "Segoe UI", system-ui, sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, Consolas, monospace;
}
@media (prefers-color-scheme: dark) { :root:not([data-theme="light"]) {
  --paper: #141816; --ink: #e3e8e4; --muted: #9aa59f; --rule: #2c3430; --panel: #1b201d;
  --accent: #7cc4a5; --bad: #f08a7b; --warn: #e6b450; --good: #7cc4a5; color-scheme: dark } }
:root[data-theme="dark"] {
  --paper: #141816; --ink: #e3e8e4; --muted: #9aa59f; --rule: #2c3430; --panel: #1b201d;
  --accent: #7cc4a5; --bad: #f08a7b; --warn: #e6b450; --good: #7cc4a5; color-scheme: dark }
body { background: var(--paper); color: var(--ink); font: 15px/1.5 var(--sans); }
main { max-width: 72rem; margin: 0 auto; padding-inline: 16px; padding-block: 24px 48px; display: grid; gap: 28px; }
h1, h2, h3 { text-wrap: balance; margin: 0; }
h1 { font-size: 1.6rem; } h2 { font-size: 1.15rem; } h3 { font-size: 1rem; }
p { margin: 0; max-width: 70ch; }
.muted { color: var(--muted); }
section { display: grid; gap: 12px; min-width: 0; }
.item { display: grid; gap: 8px; border: 1px solid var(--rule); border-radius: 6px; background: var(--panel);
  padding: 12px 14px; min-width: 0; }
.item header { display: flex; flex-wrap: wrap; gap: 8px; align-items: baseline; }
.scroll { overflow-x: auto; }
table { border-collapse: collapse; width: 100%; font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--rule); vertical-align: top; }
th { font-size: .72rem; text-transform: uppercase; letter-spacing: .06em; color: var(--muted); font-weight: 600; }
td.mono, code { font-family: var(--mono); font-size: .82rem; overflow-wrap: anywhere; }
.pill { display: inline-block; padding: 1px 8px; border-radius: 999px; font-size: .75rem; font-weight: 600;
  border: 1px solid currentColor; white-space: nowrap; }
.bad { color: var(--bad); } .warn { color: var(--warn); } .good { color: var(--good); }
details { border-top: 1px solid var(--rule); padding-top: 10px; }
summary { cursor: pointer; font-weight: 600; }
summary:focus-visible, a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
.summary { display: flex; flex-wrap: wrap; gap: 8px 20px; }
"""
WORK_LIST = "Work list"
EVIDENCE = "Evidence by repo"
PAGE = """<title>Repos Audit Ledger</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;600&family=IBM+Plex+Sans:wght@400;600&display=swap">
<style>{style}</style>
<main>
<header style="display:grid;gap:8px"><h1>Repos Audit Ledger</h1>
<p>What is still broken across the audited repos, as work: each item is one fix, with who does it and every repo
and line it covers. Secret and private findings show where they are, never what matched.</p>
<div class="summary">{open_pill} {agent_pill} {operator_pill}</div></header>
<section><h2>{work_list}</h2>{items}</section>
<section><h2>{evidence_title}</h2><p class="muted">Every finding with its verdict and the command or file:line that
settled it. "Verified" in the run below means every finding has a verdict, not that anything is fixed.</p>
{evidence}</section>
<section><h2>Run</h2><p class="muted">Workspace <code>{workspace}</code>, created {created}.</p><div class="scroll">
<table><thead><tr><th>Repo</th><th>Mode</th><th>State</th><th>Sync</th></tr></thead><tbody>{fleet}</tbody></table>
</div></section>
</main>"""
ITEM = (
    '<article class="item" id="item-{number}"><header><h3>{number}. {title}</h3>{owner}{repos}</header><p>{action}</p>'
    '<div class="scroll"><table><thead><tr><th>Repo</th><th>Where</th><th>This repo\'s sources</th>'
    "<th>Verdict</th></tr></thead><tbody>{rows}</tbody></table></div></article>"
)
ITEM_ROW = '<tr><td>{repo}</td><td class="mono">{where}</td><td>{basis}</td><td>{verdict}</td></tr>'
EVIDENCE_ROW = (
    '<tr><td class="mono">{id}</td><td>{kind}</td><td class="mono">{where}</td>'
    "<td>{verdict}</td><td>{evidence}</td></tr>"
)
EVIDENCE_BLOCK = (
    '<details><summary>{repo} <span class="muted">{count} finding(s)</span></summary><div class="scroll">'
    "<table><thead><tr><th>Id</th><th>Kind</th><th>Where</th><th>Verdict</th><th>Evidence</th></tr>"
    "</thead><tbody>{rows}</tbody></table></div></details>"
)
FLEET_ROW = "<tr><td>{name}</td><td>{mode}</td><td>{state}</td><td>{sync}</td></tr>"
PILL = '<span class="pill {tone}">{text}</span>'
CODE = "<code>{text}</code>"


def esc(value: object) -> str:
    return html.escape(remedies.NONE_SHOWN if value is None else str(value), quote=True)


def pill(text: str, tone: str) -> str:
    return PILL.format(tone=tone, text=esc(text))


def inline_code(text: str | None) -> str:
    parts = esc(text).split(CODE_MARK)
    return "".join(
        part if index % SEGMENT_KINDS == PROSE_SEGMENT else CODE.format(text=part) for index, part in enumerate(parts)
    )


def is_operator(item: remedies.WorkItem) -> bool:
    return item.owner.startswith(remedies.OPERATOR)


def item_html(number: int, item: remedies.WorkItem) -> str:
    rows = "".join(
        ITEM_ROW.format(
            repo=esc(row.repo),
            where=esc(row.where),
            basis=inline_code(row.basis),
            verdict=pill(row.verdict, TONES.get(row.verdict, DEFAULT_TONE)),
        )
        for row in item.rows
    )
    return ITEM.format(
        number=number,
        title=esc(item.title),
        owner=pill(item.owner, OPERATOR_TONE if is_operator(item) else AGENT_TONE),
        repos=pill(REPOS_PILL.format(count=len(item.repos)), COUNT_TONE),
        action=inline_code(item.action),
        rows=rows,
    )


def evidence_row(row: dict[str, str], judged: verdict_ledger.Latest) -> str:
    finding = row[findings_ledger.ID_COLUMN]
    verdict, evidence, _ = judged.get(finding, (verdict_ledger.OPEN, None, None))
    return EVIDENCE_ROW.format(
        id=esc(finding),
        kind=esc(row[findings_ledger.KIND_COLUMN]),
        where=esc(remedies.lines_of(row)),
        verdict=esc(verdict),
        evidence=esc(evidence),
    )


def evidence_html(run: str, data: dict[str, Any], files: common.RepoFiles, ledger: verdict_ledger.Ledger) -> str:
    blocks = []
    for name in remedies.repo_names(data):
        folder = common.repo_dir(run, name, files)
        found = remedies.read_rows(folder, files)
        if not found:
            continue
        judged = ledger.latest(folder)
        lines = "".join(evidence_row(row, judged) for row in found)
        blocks.append(EVIDENCE_BLOCK.format(repo=esc(name), count=len(found), rows=lines))
    return "".join(blocks) or NO_FINDINGS


def sync_note(run: str, row: dict[str, Any], files: common.RepoFiles) -> str:
    path = os.path.join(common.repo_dir(run, row[common.NAME_KEY], files), common.SYNC_JSON)
    synced = common.load_json(path, files, {})
    synced = synced if isinstance(synced, dict) else {}
    found = synced.get(sync_repos.REASON) or synced.get(sync_repos.STATE) or row.get(repos_manifest.WHY_KEY)
    return str(found) if found else NOT_SYNCED


def render(run: str, config: dict[str, Any], files: common.RepoFiles, ledger: verdict_ledger.Ledger) -> str:
    data = remedies.manifest_of(run, files)
    open_items = [item for item in remedies.work_items(run, config, files, ledger) if item.open]
    operator = len([item for item in open_items if is_operator(item)])
    fleet = "".join(
        FLEET_ROW.format(
            name=esc(row[common.NAME_KEY]),
            mode=esc(row.get(common.MODE_KEY)),
            state=esc(row.get(run_manifest.STATE)),
            sync=esc(sync_note(run, row, files)),
        )
        for row in data.get(common.ROWS_KEY) or []
    )
    folder = data.get(common.WORKSPACE_KEY)
    workspace = os.path.basename(os.path.normpath(folder)) if folder else NO_WORKSPACE
    return PAGE.format(
        style=STYLE,
        open_pill=pill(OPEN_PILL.format(count=len(open_items)), OPEN_TONE),
        agent_pill=pill(AGENT_PILL.format(count=len(open_items) - operator), AGENT_TONE),
        operator_pill=pill(OPERATOR_PILL.format(count=operator), OPERATOR_TONE),
        work_list=WORK_LIST,
        items="".join(item_html(number, item) for number, item in enumerate(open_items, start=FIRST_ITEM))
        or NOTHING_OPEN,
        evidence_title=EVIDENCE,
        evidence=evidence_html(run, data, files, ledger),
        workspace=esc(workspace),
        created=esc(data.get(repos_manifest.CREATED_KEY)),
        fleet=fleet,
    )


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(RUN_ARGUMENT)
    command.add_argument(OUT_OPTION, required=True)
    return command


def run(
    options: argparse.Namespace,
    config_text: str,
    config_source: str,
    files: common.RepoFiles,
    ledger: verdict_ledger.Ledger,
) -> tuple[int, list[str]]:
    try:
        config = remedies.load_config(config_text, config_source)
    except ValueError as error:
        return FAILURE, [str(error)]
    files.write_bytes(options.out, render(options.run, config, files, ledger).encode(text_lines.UTF8))
    return exit_codes.SUCCEEDED, [REPORTED.format(path=options.out)]
