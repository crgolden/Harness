import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Protocol

from harness.ports import ErrorRecorder, GitCalls, LatchFiles
from harness.shared import (
    atomic_write,
    claude_code_protocol,
    deferred_pattern,
    exit_codes,
    git_args,
    json_fields,
    judge_names,
    messages,
    run_output,
    text_lines,
    tool_work,
)
from harness.shared.adapter_set import Adapters
from harness.shared.safe_names import safe_name
from harness.transcripts import handle

BRANCHES_JSON = ".branches.json"

CHERRY = "cherry"
REFLOG = "reflog"
MADE = "made"

IN_REPO = "-C"
WORKTREE_ADD = ["worktree", "add"]
CHECKOUT = "checkout"
SWITCH = "switch"
RE_GIT_IN_REPO = deferred_pattern.deferred(
    rf"""\b{git_args.GIT}(?:\.exe)?\s+{IN_REPO}\s+(?:"([^"]+)"|'([^']+)'|(\S+))\s+([^\r\n;&|]*)""", re.IGNORECASE
)
RE_ARGUMENT = deferred_pattern.deferred(r""""([^"]*)"|'([^']*)'|(\S+)""")
VALUE_FLAGS = (git_args.REASON, git_args.ORPHAN)
WORKTREE_REMOVE = 'git -C "{repo}" worktree remove "{worktree}"'
BRANCH_DELETE = 'git -C "{repo}" branch -d {branch}'
OWED = "- {branch} in {repo}: {commands}"
THEN = "; then "
REPO_GROUPS = 3
ARGUMENTS_GROUP = 4
COMMAND_WORD = 0
FLAG_WORD = 1
NEW_BRANCH_WORD = 2
FIRST_WORD = 0
NEXT_WORD = 1
FLAG_AND_VALUE = 2
VERIFY_OPTION = "--verify"
QUIET_OPTION = "--quiet"
HASH_FORMAT = "--format=%H"
MERGED_BRANCH_REASON = messages.Message(
    "merged_branches.MERGED_BRANCH_REASON",
    "a branch this session made is merged into origin/main and still present (the session that made the "
    "branch removes its worktree and deletes the branch once the change is on main):\n"
    "{problems}\nRun each command as its own call, in the order given, then stop. When branch -d answers that the "
    "branch is not fully merged, its change landed on origin/main as a squash or rebase (git cherry shows every "
    "commit there), so delete it with branch -D instead.",
)

type Branch = tuple[str, str, str | None]
type Landing = Callable[[str], str]
type BranchesRead = Callable[[handle.Session], dict[str, Any] | None]


def arguments(text: str) -> list[str]:
    return [next(group for group in match.groups() if group is not None) for match in RE_ARGUMENT.finditer(text)]


def branch_made(command: str | None) -> Branch | None:
    match = RE_GIT_IN_REPO.search(command) if command else None
    if not match:
        return None
    repo = next(group for group in match.groups()[:REPO_GROUPS] if group is not None)
    words = arguments(match.group(ARGUMENTS_GROUP))
    if words[: len(WORKTREE_ADD)] == WORKTREE_ADD:
        branch, worktree = worktree_add_target(words[len(WORKTREE_ADD) :])
        return (repo, branch, worktree) if branch and worktree else None
    if switches_to_new_branch(words):
        return repo, words[NEW_BRANCH_WORD], None
    return None


def worktree_add_target(rest: list[str]) -> tuple[str | None, str | None]:
    branch, worktree, index = None, None, FIRST_WORD
    while index < len(rest):
        word, has_value = rest[index], index + NEXT_WORD < len(rest)
        if word in git_args.CHECKOUT_BRANCH_FLAGS and has_value:
            branch, index = rest[index + NEXT_WORD], index + FLAG_AND_VALUE
            continue
        if word in VALUE_FLAGS and has_value:
            index += FLAG_AND_VALUE
            continue
        if not word.startswith("-"):
            worktree = worktree or word
        index += NEXT_WORD
    return branch, worktree


def switches_to_new_branch(words: list[str]) -> bool:
    if len(words) <= NEW_BRANCH_WORD:
        return False
    return (words[COMMAND_WORD] == CHECKOUT and words[FLAG_WORD] in git_args.CHECKOUT_BRANCH_FLAGS) or (
        words[COMMAND_WORD] == SWITCH and words[FLAG_WORD] in git_args.SWITCH_BRANCH_FLAGS
    )


def latch_path(state_root: str, session_id: str | None) -> str:
    return os.path.join(state_root, safe_name(session_id) + BRANCHES_JSON)


def latched_branches(state: dict[str, Any] | None) -> list[Branch]:
    return [tuple(made) for made in (state or {}).get(MADE, [])]


class CalledWith(Protocol):
    @property
    def input(self) -> Mapping[str, Any]: ...


def made_target(call: CalledWith) -> list[str | None] | None:
    found = branch_made(json_fields.text(call.input, claude_code_protocol.COMMAND))
    return None if found is None else [json.dumps(list(found), separators=json_fields.COMPACT_SEPARATORS)]


def process_branches(adapters: Adapters) -> BranchesRead:
    from harness.transcripts import session

    judging = session.EditJudging(
        (), tuple(sorted(tool_work.SHELL_TOOLS)), made_target, judge_names.judge_name(made_target)
    )

    def made(transcript: handle.Session) -> dict[str, Any] | None:
        found = session.otherwise(session.judged_targets(transcript, judging, transcripts=adapters, alone=True), None)
        if found is None:
            return None
        ordered = sorted(found.values(), key=lambda judged: judged.position)
        return {MADE: new_branches((tuple(json.loads(judged.path)) for judged in ordered), [])}

    return made


def branches_made(
    transcript: handle.Session,
    state_root: str,
    session_id: str | None,
    files: LatchFiles,
    *,
    record: ErrorRecorder,
    made: BranchesRead,
) -> list[Branch]:
    path = latch_path(state_root, session_id)
    state = read_latch(path, files)
    found = made(transcript) if transcript else None
    if found is None:
        return latched_branches(state)
    if found != state:
        write_latch(path, found, files, record)
    return latched_branches(found)


def read_latch(path: str, files: LatchFiles) -> dict[str, Any] | None:
    try:
        state = json.loads(files.read_text(path))
    except OSError, ValueError:
        return None
    valid = isinstance(state, dict) and isinstance(state.get(MADE), list)
    return state if valid else None


def new_branches(found: Iterable[Branch], made: list[list[str | None]]) -> list[list[str | None]]:
    added = []
    for branch in (list(entry) for entry in found):
        if branch not in made and branch not in added:
            added.append(branch)
    return added


def write_latch(path: str, state: dict[str, Any], files: LatchFiles, record: ErrorRecorder) -> None:
    try:
        atomic_write.write(
            path, json.dumps(state, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8), files
        )
    except OSError as unwritten:
        record(unwritten)


def git(runner: GitCalls, repo: str, arguments_list: list[str]) -> tuple[int | None, str | None]:
    done = runner.git(repo, *arguments_list)
    return done.returncode, run_output.stripped_output(done)


def merged_and_present(
    repo: str, branch: str, worktree: str | None, files: LatchFiles, runner: GitCalls, landing: Landing
) -> str | None:
    span = committed_span(repo, branch, runner)
    if span is None:
        return None
    tip, made_at = span
    present = worktree if worktree and files.is_dir(worktree) else None
    if present is not None and not clean_worktree(present, runner):
        return None
    if not on_origin_main(repo, tip, made_at, runner):
        return None
    commands = [landing(repo)]
    if present is not None:
        commands.append(WORKTREE_REMOVE.format(repo=repo, worktree=present))
    commands.append(BRANCH_DELETE.format(repo=repo, branch=branch))
    return OWED.format(branch=branch, repo=repo, commands=THEN.join(commands))


def committed_span(repo: str, branch: str, runner: GitCalls) -> tuple[str, str] | None:
    code, tip = git(runner, repo, [git_args.REV_PARSE, VERIFY_OPTION, QUIET_OPTION, git_args.HEADS_PREFIX + branch])
    if code != exit_codes.SUCCEEDED or not tip:
        return None
    code, history = git(runner, repo, [REFLOG, HASH_FORMAT, git_args.HEADS_PREFIX + branch])
    made_at = history.splitlines().pop() if code == exit_codes.SUCCEEDED and history else None
    if not made_at or made_at == tip:
        return None
    return tip, made_at


def clean_worktree(worktree: str, runner: GitCalls) -> bool:
    code, dirty = git(runner, worktree, [git_args.STATUS, git_args.PORCELAIN])
    return code == exit_codes.SUCCEEDED and not dirty


def on_origin_main(repo: str, tip: str, made_at: str, runner: GitCalls) -> bool:
    code, _ = git(runner, repo, [git_args.MERGE_BASE, "--is-ancestor", tip, git_args.ORIGIN_MAIN])
    if code == exit_codes.SUCCEEDED:
        return True
    code, cherry = git(runner, repo, [CHERRY, git_args.ORIGIN_MAIN, tip, made_at])
    return code == exit_codes.SUCCEEDED and bool(cherry and all(line.startswith("-") for line in cherry.splitlines()))


def own_session_worktree(branch: str, worktree: str | None, session_id: str | None) -> bool:
    if not session_id or not worktree or branch != session_id:
        return False
    folder = os.path.basename(os.path.dirname(os.path.normpath(worktree)))
    return os.path.normcase(folder) == os.path.normcase(session_id)


def same_folder(one: str, other: str) -> bool:
    return os.path.normcase(os.path.normpath(one)) == os.path.normcase(os.path.normpath(other))


def reset_in_its_worktree(made: Branch, branches: Iterable[Branch]) -> bool:
    repo, branch, worktree = made
    return worktree is None and any(
        held is not None and name == branch and same_folder(held, repo) for _, name, held in branches
    )


def problems(
    transcript: handle.Session,
    state_root: str,
    session_id: str | None,
    files: LatchFiles,
    runner: GitCalls,
    landing: Landing,
    finishing: bool = True,
    *,
    record: ErrorRecorder,
    made: BranchesRead,
) -> list[str]:
    found = []
    branches = branches_made(transcript, state_root, session_id, files, record=record, made=made)
    for repo, branch, worktree in branches:
        if reset_in_its_worktree((repo, branch, worktree), branches):
            continue
        if not finishing and own_session_worktree(branch, worktree, session_id):
            continue
        owed = merged_and_present(repo, branch, worktree, files, runner, landing)
        if owed and owed not in found:
            found.append(owed)
    return found
