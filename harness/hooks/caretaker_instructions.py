import os

from harness.shared import env_names, git_args, run_output, session_home, text_lines
from harness.shared.adapter_set import Adapters

SHOW = "show"
BESIDE = ":./"
HEADING_MARK = "#"
SECTION_LEAD = "Section: "


def path_of(adapters: Adapters) -> str | None:
    named = adapters.environ.get(env_names.HARNESS_CARETAKER_INSTRUCTIONS)
    workspace = session_home.workspace_root(adapters.environ)
    return os.path.join(workspace, named) if named and workspace else None


def sections(adapters: Adapters) -> list[str]:
    path = path_of(adapters)
    if path is None:
        return []
    folder, name = os.path.split(path)
    committed = git_args.ORIGIN_HEAD + BESIDE + name
    shown = run_output.succeeded_output(adapters.run([git_args.GIT, git_args.CHECKOUT_OPTION, folder, SHOW, committed]))
    if shown is None:
        return []
    lines = shown.split(text_lines.LINE_END)
    return [line.strip(HEADING_MARK).strip() for line in lines if line.startswith(HEADING_MARK)]


def with_section(section: str, body: str) -> str:
    return SECTION_LEAD + section + text_lines.LINE_END + body


def section_and_note(body: str, adapters: Adapters) -> tuple[str | None, str]:
    first, _, note = body.partition(text_lines.LINE_END)
    if not first.startswith(SECTION_LEAD):
        return None, body
    section = first.removeprefix(SECTION_LEAD).strip()
    return (section, note) if section in sections(adapters) else (None, body)
