import functools
import json
import os
import re
import stat
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Any, NamedTuple, Protocol

from harness.hooks import hook_timings, start_lines
from harness.shared import (
    claude_code_protocol,
    deferred_pattern,
    env_names,
    exit_codes,
    gates_checkout,
    git_args,
    messages,
    plain_words,
    stop_tokens,
    text_lines,
)
from harness.shared.adapter_set import Adapters
from harness.transcripts import handle

DEFAULT_BRANCH_GROUP = 1
NO_REVISIONS = 0

STALE_TAIL = messages.Message(
    "session_start.STALE_TAIL",
    "Hooks, skills and settings in this session may be older than origin's; a file this checkout lacks is a stale "
    "checkout, never proof that what it names does not exist.",
)
SETTING_LINE = messages.Message("session_start.SETTING_LINE", "{variable}={value}")
MACHINE_TYPE_UNSET = messages.Message(
    "session_start.MACHINE_TYPE_UNSET",
    "WARNING: {variable} is not set for this account, so the machine type is unknown here; the machine's "
    "configuration step sets it.",
)
BOARD_LINE = messages.Message(
    "session_start.BOARD_LINE",
    "Coordination board: {url} ({variable}). Register this session on it before any goal (the coordination skill); "
    "every cross-session and cross-machine row goes there.",
)
BOARD_UNSET = messages.Message(
    "session_start.BOARD_UNSET",
    "WARNING: {variable} is not set in this session's settings, so the coordination board's URL is unknown here; it "
    "is not evidence that no board exists. Ask the operator for the URL.",
)
RULES_CARD_LINE = messages.Message(
    "session_start.RULES_CARD_LINE",
    "Stop-hook rules, in force for every turn of this session. This card is enough to work from: no check owes a "
    "read of a document. Open {rules} only when a refusal or an unusual stop needs the detail.\n"
    "- Every turn ends on an earned stop. With none, keep working with a tool call: a status report or an announced "
    "next step earns nothing.\n"
    "- A stop token counts only in capitals and opening its own line, and the goal's words go with it verbatim "
    "(`REFUSING:` owes none).\n"
    "- A closing question or `NEEDED:` asks for what only the operator can give. Park it on the parking-lot page "
    "first, name its id (such as q6) and the declared item it blocks, and ask it once per operator message.\n"
    "- `WAITING:` names a run you started that is still going. `QUEUED:` names the peer session, the gate slot or "
    "the landing you wait on once your own items are done.\n"
    "- `REFUSING:` declines the request, quoting at least four words of the operator's newest message in double "
    "quotes.\n"
    "- `DONE:` is for the whole ask finished, with a `VERIFIED:` line naming the command you ran and what it "
    "printed.\n"
    "- `BUGGED:` is for a defect in the hook that refuses every honest token, and stands only once "
    "harness/entries/review_bugged_stop.py agrees. `IDLE:` is the master session's alone.\n"
    "- When the operator asks something, answer it before any other call, in a reply with no tool call and no stop "
    "token.\n"
    "- An ask to commit or push carries the drafted message in the reply, with no attribution trailer, and the same "
    "message is parked on the page.\n"
    "- A refusal names the step it owes: take that step before the next stop.\n"
    "- Name every session by its session id, never by its name.\n"
    "- On a parking-lot page, write only your own page, never an answer to a question, pin each write with "
    "ifVersion and measure each time. {skill} holds the rest: open it when a write is refused or unclear.",
)
SKILL_LINKED = messages.Message("session_start.SKILL_LINKED", "Linked the new skill {name}: {link} -> {target}")
SKILL_REPOINTED = messages.Message(
    "session_start.SKILL_REPOINTED",
    "Repointed the link to the skill {name}: {path} -> {wanted}, was -> {target}",
)
SKILL_RETIRED = messages.Message(
    "session_start.SKILL_RETIRED",
    "Removed the link to the retired skill {name}: {path} -> {target}, a skill the source does not hold",
)
SKILL_COPIES = messages.Message(
    "session_start.SKILL_COPIES",
    "Skills {names} under {destination} are real directories, not links, so they were left untouched: "
    "fleet-audit's skill-link fix turns a copy into a link once nothing in it is lost.",
)
SKILL_LINK_FAILED = messages.Message("session_start.SKILL_LINK_FAILED", "Skill link {path} was not changed: {error}")
SKILLS_UNCHECKED = messages.Message("session_start.SKILLS_UNCHECKED", "Skill links were not checked: {error}")
LEGACY_SKILLS = messages.Message(
    "session_start.LEGACY_SKILLS",
    "~/.claude/skills still holds {names}, left untouched: removing any of them deletes the same skill from the "
    "other machines' checkouts through OneDrive, so the operator removes them (SKILLS-AS-LINKS.md).",
)
TEMP_UNSET = messages.Message(
    "session_start.TEMP_UNSET",
    "CLAUDE_CODE_TMPDIR is not set: Claude Code keeps this session's scratchpad and task output in {scratch_root}, "
    "the account's own temp folder on this machine, and every scratch file goes there. The hooks and gates keep "
    "their working state (declarations, session records, parking-lot state, audits, handoffs, gate records) in "
    "{account_root}, the same folder for every logon of this account. Nothing machine-specific is written outside it.",
)
TEMP_NOT_SECURED = messages.Message(
    "session_start.TEMP_NOT_SECURED",
    "WARNING: the Claude temp root {tmpdir} was not secured ({error}); other accounts on this machine may read this "
    "session's scratch and task output.",
)
TEMP_NOT_SECURED_MESSAGE = messages.Message(
    "session_start.TEMP_NOT_SECURED_MESSAGE",
    "The Claude temp root {tmpdir} was not secured: {error}",
)
TEMP_SECURED = messages.Message(
    "session_start.TEMP_SECURED",
    "Claude temp root {tmpdir} is secured to this account, Administrators and SYSTEM.",
)
TEMP_CREATED = messages.Message(
    "session_start.TEMP_CREATED",
    "Created the Claude temp root {tmpdir} and cut its inherited ACL: only this account, Administrators and SYSTEM "
    "can read it.",
)
TEMP_RESECURED = messages.Message(
    "session_start.TEMP_RESECURED",
    "Re-secured the Claude temp root {tmpdir} and cut its inherited ACL: only this account, Administrators and "
    "SYSTEM can read it.",
)
RENDERER_REMOVED = messages.Message(
    "session_start.RENDERER_REMOVED",
    "Removed the User variable {variable}: it belongs only on Windows Server 2019.",
)
QUICK_EDIT_RESTORE = messages.Message(
    "session_start.QUICK_EDIT_RESTORE",
    "Started the console quick-edit restore {variable} names (drag-select and right-click paste).",
)
QUICK_EDIT_UNREADABLE = messages.Message(
    "session_start.QUICK_EDIT_UNREADABLE",
    "{variable} is set but is no JSON list of words, so the console quick-edit restore did not run.",
)
RENDERER_SET = messages.Message(
    "session_start.RENDERER_SET",
    "{variable}={value} (classic renderer, native scrollback)",
)
RENDERER_UNSET = messages.Message(
    "session_start.RENDERER_UNSET",
    "{variable} is not set in this session: the operator must restart Claude Code from a new window to get scrollback.",
)
RENDERER_UNSET_MESSAGE = messages.Message(
    "session_start.RENDERER_UNSET_MESSAGE",
    "This session started in fullscreen mode, so scrollback is unreachable on Windows Server 2019. {variable}={value} "
    "is now set for this user; type /exit and start Claude Code from a NEW PowerShell window.",
)
NO_ORIGIN_DEFAULT = messages.Message("session_start.NO_ORIGIN_DEFAULT", "origin has no default branch to follow")
LS_REMOTE_FAILED = messages.Message("session_start.LS_REMOTE_FAILED", "git ls-remote origin exited {code}: {output}")
BEHIND_DIFFERS = messages.Message(
    "session_start.BEHIND_DIFFERS",
    "{behind} commit(s) behind {target}, not advanced: {refused} differs from {target}, so it may be someone's work",
)
BEHIND_ADD_FAILED = messages.Message(
    "session_start.BEHIND_ADD_FAILED",
    "{behind} commit(s) behind {target}, not advanced: git add of the files already matching {target} failed",
)
BEHIND_RESET_FAILED = messages.Message(
    "session_start.BEHIND_RESET_FAILED",
    "{behind} commit(s) behind {target}, not advanced: git reset --keep {target} exited {code}, so no file changed",
)
LOCAL_REFS_FAILED = messages.Message("session_start.LOCAL_REFS_FAILED", "git for-each-ref exited {code}: {output}")
FETCH_FAILED_DETAIL = messages.Message(
    "session_start.FETCH_FAILED_DETAIL",
    "git fetch origin {branch} exited {code}: {output}",
)
UNCOMMITTED_NOTE = messages.Message("session_start.UNCOMMITTED_NOTE", ", with {count} uncommitted file(s): {files}")
DETACHED_HEAD = messages.Message("session_start.DETACHED_HEAD", "a detached HEAD")
OTHER_BRANCH_DETAIL = messages.Message("session_start.OTHER_BRANCH_DETAIL", "on {branch}, not {default}")
AHEAD_DETAIL = messages.Message("session_start.AHEAD_DETAIL", "{ahead} commit(s) not on {target}")
DIVERGED_DETAIL = messages.Message(
    "session_start.DIVERGED_DETAIL",
    "{behind} commit(s) behind {target} and {ahead} local commit(s) not on it, so it cannot fast-forward",
)
BEHIND_GATE_HELD = messages.Message(
    "session_start.BEHIND_GATE_HELD",
    "{behind} commit(s) behind {target}, not advanced while a gate holds the slot ({holder})",
)
SYNC_CURRENT = messages.Message(
    "session_start.SYNC_CURRENT",
    "The checkout at {checkout} is current with origin/{branch} ({head}).",
)
SYNC_ADVANCED = messages.Message(
    "session_start.SYNC_ADVANCED",
    "Fast-forwarded the checkout at {checkout} from {head} to {target} (origin/{branch}) before linking the skills.",
)
SYNC_STATE = messages.Message(
    "session_start.SYNC_STATE",
    "The checkout at {checkout} was not brought to origin ({state})",
)
SYNC_STATE_DETAIL = messages.Message(
    "session_start.SYNC_STATE_DETAIL",
    "The checkout at {checkout} was not brought to origin ({state}: {detail})",
)
SYNC_BLOCKED = messages.Message("session_start.SYNC_BLOCKED", "{note}. {stale}")
SYNC_BLOCKED_MESSAGE = messages.Message("session_start.SYNC_BLOCKED_MESSAGE", "{note}.")
SYNC_UNCHECKED = messages.Message(
    "session_start.SYNC_UNCHECKED",
    "WARNING: the checkout at {checkout} was not checked against origin ({error}). {stale}",
)
SYNC_UNCHECKED_MESSAGE = messages.Message(
    "session_start.SYNC_UNCHECKED_MESSAGE",
    "The checkout at {checkout} was not checked against origin: {error}",
)
ANSWERS_UNRESTORED = messages.Message(
    "session_start.ANSWERS_UNRESTORED",
    "WARNING: the operator's parking-lot answers were not restored after the compaction ({error}). Read the page's "
    "answered questions before asking anything.",
)
OPEN_WORK_UNRESTORED = messages.Message(
    "session_start.OPEN_WORK_UNRESTORED",
    "WARNING: this session's open work was not read back ({error}). List it with declaration_cli.py open before "
    "calling anything finished.",
)
RECORD_SYNC_UNREAD = messages.Message(
    "session_start.RECORD_SYNC_UNREAD",
    "WARNING: the session record sync's status could not be read on this machine ({error}).",
)
ANSWERS_CUT = messages.Message(
    "session_start.ANSWERS_CUT",
    "This was cut here to fit, so the last line shown may be incomplete. declaration_cli.py open lists every open "
    "item, and the operator's part of the session record, or the page's questions with status answered, holds every "
    "answer: read them before asking anything or relying on a cut line.",
)
CONTEXT_CUT = messages.Message(
    "session_start.CONTEXT_CUT",
    "The session-start lines were cut here to fit; the operator was told each one that needs them.",
)
OUTSIDE_WORKSPACE = messages.Message(
    "session_start.OUTSIDE_WORKSPACE",
    "This session started outside the workspace ({cwd}), so the session context (the Stop-hook rules card, the "
    "coordination board) was not loaded.",
)
IN_CHECKOUT_MESSAGE = messages.Message(
    "session_start.IN_CHECKOUT_MESSAGE",
    "This session started in the hook checkout ({cwd}). Start Claude Code in the workspace instead: a session there "
    "keeps a separate project folder, transcripts and memory link that the rest of the fleet does not read.",
)
IN_CHECKOUT_WARNING = messages.Message(
    "session_start.IN_CHECKOUT_WARNING",
    "WARNING: this session's working directory is the hook checkout, not the workspace; the operator was told to "
    "start sessions in the workspace.",
)
NAME_JOIN = ", "
SHOWN_UNCOMMITTED = 10
RENDERER_ON = "1"
SERVER_INSTALLATION = "Server"
SERVER_2019_BUILD = "17763"
SKILL_FILE = "SKILL.md"
LEGACY_KEPT = "synced"
COMPACT = "compact"
RESUME = "resume"
CARRYING_ON = (COMPACT, RESUME)
UNKNOWN_SOURCE = "unknown"
SDDL_ACE = deferred_pattern.deferred(r"\(([^)]*)\)")
SDDL_PROTECTED = "P"
SYMREF_PREFIX = "ref: refs/heads/"
ORIGIN_DEFAULT = deferred_pattern.deferred(re.escape(SYMREF_PREFIX) + r"(\S+)\s+HEAD")

CURRENT = "current"
ADVANCED = "advanced"
AHEAD = "ahead"
BEHIND = "behind"
BLOCKED = "blocked"
OTHER_BRANCH = "other-branch"
UNREADABLE = "unreadable"
FETCH_FAILED = "fetch-failed"
EMPTY_ORIGIN = "empty-origin"

IN_CHECKOUT = "checkout"
IN_WORKSPACE = "workspace"
OUTSIDE = "outside"

SECURED = "secured"
CREATED = "created"
RESECURED = "re-secured"


class Report(NamedTuple):
    context: tuple[messages.Text, ...] = ()
    told: tuple[messages.Text, ...] = ()


NO_REPORT = Report()


def joined(reports: Iterable[Report]) -> Report:
    context: list[messages.Text] = []
    told: list[messages.Text] = []
    for report in reports:
        context.extend(report.context)
        told.extend(report.told)
    return Report(tuple(context), tuple(told))


def action_line(body: messages.Text) -> messages.Text:
    return messages.joined(plain_words.SPACE, [messages.text(start_lines.OPERATOR_ACTION), body])


def machine_report(machine_type: str | None) -> Report:
    if machine_type:
        return Report((messages.text(SETTING_LINE, variable=env_names.AGENT_MACHINE_TYPE, value=machine_type),))
    return Report((messages.text(MACHINE_TYPE_UNSET, variable=env_names.AGENT_MACHINE_TYPE),))


def board_report(url: str | None) -> Report:
    if url:
        return Report((messages.text(BOARD_LINE, url=url, variable=env_names.HARNESS_BOARD_URL),))
    return Report((messages.text(BOARD_UNSET, variable=env_names.HARNESS_BOARD_URL),))


def rules_card_report(rules: str, skill: str) -> Report:
    return Report((messages.text(RULES_CARD_LINE, rules=rules, skill=skill),))


class SkillSource(NamedTuple):
    name: str
    path: str
    has_skill: bool


class SkillEntry(NamedTuple):
    name: str
    path: str
    target: str | None = None
    target_has_skill: bool = False


class SkillAction(NamedTuple):
    kind: str
    path: str
    target: str
    note: messages.Text


LINK = "link"
REPOINT = "repoint"
REMOVE = "remove"
PATH_ENDS = "\\/"
DACL_MARK = "D:"
ACE_OPEN = "("
ACE_TEMPLATE = "(A;OICI;FA;;;{sid})"
ADMINISTRATORS = "BA"
LOCAL_SYSTEM = "SY"
SHARED_MODE_BITS = stat.S_IRWXG | stat.S_IRWXO


def same_path(left: str, right: str) -> bool:
    return os.path.normcase(left.rstrip(PATH_ENDS)) == os.path.normcase(right.rstrip(PATH_ENDS))


def plan_skill_links(
    sources: Sequence[SkillSource], entries: Sequence[SkillEntry], source_root: str, destination: str
) -> tuple[list[SkillAction], Report]:
    by_name = {os.path.normcase(entry.name): entry for entry in entries}
    actions: list[SkillAction] = []
    context: list[messages.Text] = []
    copies: list[str] = []
    for source in sources:
        if not source.has_skill:
            continue
        entry = by_name.get(os.path.normcase(source.name))
        wanted = source.path.rstrip(PATH_ENDS)
        if entry is None:
            link = os.path.join(destination, source.name)
            note = messages.text(SKILL_LINKED, name=source.name, link=link, target=wanted)
            actions.append(SkillAction(LINK, link, wanted, note))
        elif entry.target is None:
            copies.append(source.name)
        elif not same_path(entry.target, wanted):
            note = messages.text(SKILL_REPOINTED, name=source.name, path=entry.path, target=entry.target, wanted=wanted)
            actions.append(SkillAction(REPOINT, entry.path, wanted, note))
    for entry in entries:
        if entry.target is None or entry.target_has_skill:
            continue
        if not same_path(os.path.dirname(entry.target.rstrip(PATH_ENDS)), source_root):
            continue
        note = messages.text(SKILL_RETIRED, name=entry.name, path=entry.path, target=entry.target)
        actions.append(SkillAction(REMOVE, entry.path, entry.target, note))
    if copies:
        context.append(messages.text(SKILL_COPIES, names=NAME_JOIN.join(copies), destination=destination))
    return actions, Report(tuple(context))


def skill_link_report(planned: Report, results: Sequence[tuple[SkillAction, str | None]]) -> Report:
    done = [
        action.note if error is None else messages.text(SKILL_LINK_FAILED, path=action.path, error=error)
        for action, error in results
    ]
    return Report(planned.context + tuple(done))


def skills_unchecked_report(error: str) -> Report:
    return Report((messages.text(SKILLS_UNCHECKED, error=error),))


def legacy_skill_report(names: Sequence[str] | None) -> Report:
    left = [name for name in names or () if name != LEGACY_KEPT]
    if not left:
        return Report()
    return Report((messages.text(LEGACY_SKILLS, names=NAME_JOIN.join(left)),))


def wanted_dacl(user_sid: str) -> str:
    aces = (ACE_TEMPLATE.format(sid=sid) for sid in (user_sid, ADMINISTRATORS, LOCAL_SYSTEM))
    return DACL_MARK + SDDL_PROTECTED + "".join(aces)


def dacl_parts(sddl: str) -> tuple[str | None, frozenset[str]]:
    if DACL_MARK not in sddl:
        return None, frozenset()
    body = plain_words.after(sddl, DACL_MARK)
    return plain_words.before(body, ACE_OPEN), frozenset(SDDL_ACE.findall(body))


def dacl_secured(current: str, wanted: str) -> bool:
    flags, entries = dacl_parts(current)
    _, wanted_entries = dacl_parts(wanted)
    return flags is not None and SDDL_PROTECTED in flags and entries == wanted_entries


def private_mode_secured(mode: int) -> bool:
    return not stat.S_IMODE(mode) & SHARED_MODE_BITS


def temp_root_report(
    tmpdir: str | None, outcome: str | None, error: str | None, scratch_root: str, account_root: str
) -> Report:
    if not tmpdir:
        return Report((messages.text(TEMP_UNSET, scratch_root=scratch_root, account_root=account_root),))
    if error is not None:
        return Report(
            (messages.text(TEMP_NOT_SECURED, tmpdir=tmpdir, error=error),),
            (messages.text(TEMP_NOT_SECURED_MESSAGE, tmpdir=tmpdir, error=error),),
        )
    if outcome == SECURED:
        return Report((messages.text(TEMP_SECURED, tmpdir=tmpdir),))
    made = TEMP_CREATED if outcome == CREATED else TEMP_RESECURED
    return Report((messages.text(made, tmpdir=tmpdir),))


class RendererFacts(NamedTuple):
    installation_type: str
    build: str
    user_value: str | None
    session_value: str | None


class RendererPlan(NamedTuple):
    report: Report
    writes_user: bool
    user_value: str | None
    restore_quick_edit: bool


def quick_edit_command(value: str | None) -> list[str] | None:
    if value is None:
        return None
    try:
        words = json.loads(value)
    except ValueError:
        return None
    if not isinstance(words, list) or not words or not all(isinstance(word, str) and word.strip() for word in words):
        return None
    return words


def quick_edit_line(value: str | None, command: list[str] | None) -> messages.Text | None:
    variable = env_names.HARNESS_QUICK_EDIT_COMMAND
    if command is not None:
        return messages.text(QUICK_EDIT_RESTORE, variable=variable)
    if value is not None:
        return messages.text(QUICK_EDIT_UNREADABLE, variable=variable)
    return None


def renderer_plan(facts: RendererFacts, quick_edit: messages.Text | None) -> RendererPlan:
    variable = env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN
    if facts.installation_type != SERVER_INSTALLATION or facts.build != SERVER_2019_BUILD:
        if facts.user_value:
            return RendererPlan(Report((messages.text(RENDERER_REMOVED, variable=variable),)), True, None, False)
        return RendererPlan(Report(), False, None, False)
    restores = quick_edit is not None and messages.holds(quick_edit, QUICK_EDIT_RESTORE)
    tail = () if quick_edit is None else (quick_edit,)
    writes_user = facts.user_value != RENDERER_ON
    if facts.session_value == RENDERER_ON:
        report = Report((messages.text(RENDERER_SET, variable=variable, value=RENDERER_ON), *tail))
        return RendererPlan(report, writes_user, RENDERER_ON, restores)
    return RendererPlan(
        Report(
            (action_line(messages.text(RENDERER_UNSET, variable=variable)), *tail),
            (messages.text(RENDERER_UNSET_MESSAGE, variable=variable, value=RENDERER_ON),),
        ),
        writes_user,
        RENDERER_ON,
        restores,
    )


class SyncResult:
    def __init__(
        self,
        state: str = CURRENT,
        default: str | None = None,
        head: str | None = None,
        target: str | None = None,
        detail: messages.Text | None = None,
    ) -> None:
        self.state = state
        self.branch: str | None = None
        self.default = default
        self.head, self.target = head, target
        self.detail = detail


class GitRun(NamedTuple):
    code: int
    output: str


class SyncGit(Protocol):
    def run(self, *arguments: str) -> GitRun: ...

    def remote(self, *arguments: str) -> GitRun: ...

    def listed(self, *arguments: str) -> GitRun: ...

    def ask_origin(self) -> None: ...

    def origin_answer(self) -> GitRun: ...

    def file_blob(self, path: str) -> str: ...

    def file_exists(self, path: str) -> bool: ...

    def empty_skill_folders(self) -> list[str]: ...

    def remove_folder(self, path: str) -> None: ...


PATH_QUOTE = '"'
HEAD = "HEAD"
QUOTE_PATH_OFF = ("-c", "core.quotePath=false")
STATUS = (*QUOTE_PATH_OFF, "status", "--porcelain", "--untracked-files=no")
ORIGIN_REFS = "refs/remotes/origin/"
CHECKED_OUT = "*"
LOCAL_REFS = (
    "for-each-ref",
    "--format=%(objectname) %(refname) %(HEAD)",
    git_args.HEADS_PREFIX,
    ORIGIN_REFS,
)
LS_REMOTE_HEAD = ("ls-remote", "--symref", "origin", HEAD)
FETCH = ("fetch", "--quiet", "origin")
SHORT_NAME_LENGTH = 7
ORIGIN_COMMIT = deferred_pattern.deferred(r"^([0-9a-f]+)\s+" + HEAD + "$", re.MULTILINE)
ORIGIN_COMMIT_GROUP = 1
REVISION_COUNT = ("rev-list", "--count")
BEHIND_RANGE = "HEAD..{target}"
AHEAD_RANGE = "{target}..HEAD"
VERIFY_QUIETLY = ("rev-parse", "--verify", "--quiet")
BLOB_SPEC = "{target}:{path}"
ADDED_FILES = (*QUOTE_PATH_OFF, "diff", "--name-only", "--no-renames", "--diff-filter=A", HEAD)
ADD = ("add", "--")
REFRESH_INDEX = ("update-index", "-q", "--refresh")
RESET_KEEP = ("reset", "--quiet", "--keep")
UNSTAGE = ("reset", "--quiet", "--")
ORIGIN_BRANCH = "origin/{branch}"


def dirty_paths(git: SyncGit) -> list[str]:
    named = (
        line[git_args.STATUS_PATH_START :].strip().strip(PATH_QUOTE) for line in git.run(*STATUS).output.splitlines()
    )
    return [path for path in named if path]


def origin_default(remote: GitRun) -> tuple[str | None, str | None, messages.Text | None]:
    found = ORIGIN_DEFAULT.search(remote.output)
    if remote.code == exit_codes.SUCCEEDED and found:
        return found.group(DEFAULT_BRANCH_GROUP), None, None
    if remote.code == exit_codes.SUCCEEDED:
        return None, EMPTY_ORIGIN, messages.text(NO_ORIGIN_DEFAULT)
    return None, FETCH_FAILED, messages.text(LS_REMOTE_FAILED, code=remote.code, output=remote.output)


def origin_commit(remote: GitRun) -> str | None:
    found = ORIGIN_COMMIT.search(remote.output)
    return found.group(ORIGIN_COMMIT_GROUP) if found else None


class LocalRefs(NamedTuple):
    branch: str | None
    head: str | None
    commits: Mapping[str, str]

    def tracked(self, default: str) -> str | None:
        return self.commits.get(ORIGIN_REFS + default)


def local_refs(listing: str) -> LocalRefs:
    fields = (line.split() for line in listing.splitlines())
    rows = [row for row in fields if row[1:]]
    commits = {name: commit for commit, name, *_ in rows}
    current = next((name for _, name, *marks in rows if CHECKED_OUT in marks), None)
    if current is None:
        return LocalRefs(None, None, commits)
    return LocalRefs(current.removeprefix(git_args.HEADS_PREFIX), commits[current], commits)


def short_name(commit: str | None) -> str | None:
    return commit[:SHORT_NAME_LENGTH] if commit is not None else None


def count(git: SyncGit, revisions: str) -> int:
    text = git.run(*REVISION_COUNT, revisions).output.strip()
    return int(text) if text.isdigit() else NO_REVISIONS


def blob_at(git: SyncGit, target: str, path: str) -> str | None:
    return git.run(*VERIFY_QUIETLY, BLOB_SPEC.format(target=target, path=path)).output.strip() or None


def matching_paths(git: SyncGit, target: str) -> tuple[str | None, list[str]]:
    added = (path.strip() for path in git.run(*ADDED_FILES, target).output.splitlines())
    paths = dirty_paths(git) + [path for path in added if path and git.file_exists(path)]
    for path in paths:
        work = git.file_blob(path) if git.file_exists(path) else None
        if work != blob_at(git, target, path):
            return path, []
    return None, paths


def advance(git: SyncGit, result: SyncResult, target: str, behind: int) -> None:
    refused, paths = matching_paths(git, target)
    if refused is not None:
        result.detail = messages.text(BEHIND_DIFFERS, behind=behind, target=target, refused=refused)
        return
    if paths and git.run(*ADD, *paths).code != exit_codes.SUCCEEDED:
        result.detail = messages.text(BEHIND_ADD_FAILED, behind=behind, target=target)
        return
    git.run(*REFRESH_INDEX)
    reset = git.run(*RESET_KEEP, target)
    if reset.code != exit_codes.SUCCEEDED:
        if paths:
            git.run(*UNSTAGE, *paths)
        result.detail = messages.text(BEHIND_RESET_FAILED, behind=behind, target=target, code=reset.code)
        return
    for folder in git.empty_skill_folders():
        git.remove_folder(folder)
    result.state = ADVANCED


def uncommitted_note(modified: Sequence[str]) -> messages.Text | None:
    if not modified:
        return None
    return messages.text(UNCOMMITTED_NOTE, count=len(modified), files=NAME_JOIN.join(modified[:SHOWN_UNCOMMITTED]))


def sync(git: SyncGit, gate_holder: str | None) -> SyncResult:
    result = SyncResult()
    listed = git.listed(*LOCAL_REFS)
    if listed.code != exit_codes.SUCCEEDED:
        result.state = UNREADABLE
        result.detail = messages.text(LOCAL_REFS_FAILED, code=listed.code, output=listed.output)
        return result
    refs = local_refs(listed.output)
    result.branch = refs.branch
    remote = git.origin_answer()
    default, state, detail = origin_default(remote)
    if default is None:
        result.state, result.detail = state or UNREADABLE, detail
        return result
    result.default = default
    target = ORIGIN_BRANCH.format(branch=default)
    if refs.tracked(default) is None or refs.tracked(default) != origin_commit(remote):
        fetched = git.remote(*FETCH, default)
        if fetched.code != exit_codes.SUCCEEDED:
            result.state = FETCH_FAILED
            result.detail = messages.text(FETCH_FAILED_DETAIL, branch=default, code=fetched.code, output=fetched.output)
            return result
        refs = local_refs(git.listed(*LOCAL_REFS).output)
    head, tracked = refs.head, refs.tracked(default)
    result.head, result.target = short_name(head), short_name(tracked)
    if result.branch != default:
        modified = dirty_paths(git)
        note = uncommitted_note(modified)
        result.state = BLOCKED if modified else OTHER_BRANCH
        branch = result.branch if result.branch is not None else messages.text(DETACHED_HEAD)
        result.detail = messages.concatenated(messages.text(OTHER_BRANCH_DETAIL, branch=branch, default=default), note)
        return result
    if head is not None and head == tracked:
        return result
    return position(git, result, target, gate_holder)


def position(git: SyncGit, result: SyncResult, target: str, gate_holder: str | None) -> SyncResult:
    behind = count(git, BEHIND_RANGE.format(target=target))
    ahead = count(git, AHEAD_RANGE.format(target=target))
    if not behind:
        if ahead:
            result.state, result.detail = AHEAD, messages.text(AHEAD_DETAIL, ahead=ahead, target=target)
        return result
    result.state = BEHIND
    if ahead:
        result.detail = messages.text(DIVERGED_DETAIL, behind=behind, target=target, ahead=ahead)
    elif gate_holder:
        result.detail = messages.text(BEHIND_GATE_HELD, behind=behind, target=target, holder=gate_holder)
    else:
        advance(git, result, target, behind)
    if result.state == BEHIND and result.detail is not None:
        result.detail = messages.concatenated(result.detail, uncommitted_note(dirty_paths(git)))
    return result


def sync_report(result: SyncResult, checkout: str) -> Report:
    if result.state == CURRENT:
        return Report((messages.text(SYNC_CURRENT, checkout=checkout, branch=result.default, head=result.head),))
    if result.state == ADVANCED:
        advanced = messages.text(
            SYNC_ADVANCED, checkout=checkout, head=result.head, target=result.target, branch=result.default
        )
        return Report((advanced,))
    if result.detail is None:
        note = messages.text(SYNC_STATE, checkout=checkout, state=result.state)
    else:
        note = messages.text(SYNC_STATE_DETAIL, checkout=checkout, state=result.state, detail=result.detail)
    return Report(
        (action_line(messages.text(SYNC_BLOCKED, note=note, stale=messages.text(STALE_TAIL))),),
        (messages.text(SYNC_BLOCKED_MESSAGE, note=note),),
    )


def sync_failure_report(checkout: str, error: str) -> Report:
    return Report(
        (messages.text(SYNC_UNCHECKED, checkout=checkout, error=error, stale=messages.text(STALE_TAIL)),),
        (messages.text(SYNC_UNCHECKED_MESSAGE, checkout=checkout, error=error),),
    )


def directory_verdict(cwd: str | None, checkout: str, workspace: str) -> str:
    if not cwd:
        return IN_WORKSPACE
    where = os.path.normcase(os.path.normpath(cwd)).rstrip(os.sep)
    if where == os.path.normcase(os.path.normpath(checkout)).rstrip(os.sep):
        return IN_CHECKOUT
    root = os.path.normcase(os.path.normpath(workspace)).rstrip(os.sep)
    return IN_WORKSPACE if where == root or where.startswith(root + os.sep) else OUTSIDE


def answered_report(source: str, digest: str | None, error: str | None) -> Report:
    if source != COMPACT:
        return Report()
    if error is not None:
        return Report((messages.text(ANSWERS_UNRESTORED, error=error),))
    if not digest:
        return Report()
    return Report((digest if isinstance(digest, messages.Text) else messages.Text(digest),))


def open_work_report(digest: str | None, error: str | None) -> Report:
    if error is not None:
        return Report((messages.text(OPEN_WORK_UNRESTORED, error=error),))
    if not digest:
        return Report()
    return Report((digest if isinstance(digest, messages.Text) else messages.Text(digest),))


class StartFacts(NamedTuple):
    reports: Sequence[Report]
    cwd: str | None
    verdict: str
    answered: Report = NO_REPORT


def rendered_lines(texts: Sequence[messages.Text], catalog: Mapping[str, object]) -> str:
    return text_lines.LINE_END.join(messages.render(text, catalog) for text in texts)


CONTEXT_MARGIN = 500
CONTEXT_ROOM = claude_code_protocol.ADDITIONAL_CONTEXT_LIMIT - CONTEXT_MARGIN
ANSWERS_ROOM = 2_000
LINES_ROOM = CONTEXT_ROOM - ANSWERS_ROOM


def fitted(text: str, room: int, note: str) -> str:
    if len(text) <= room:
        return text
    tail = text_lines.LINE_END + note
    return text[: room - len(tail)] + tail


def context_text(context: Sequence[messages.Text], answered: Report, catalog: Mapping[str, object]) -> str:
    lines = fitted(rendered_lines(context, catalog), LINES_ROOM, messages.render(messages.text(CONTEXT_CUT), catalog))
    if not answered.context:
        return lines
    shown = lines + text_lines.LINE_END
    note = messages.render(messages.text(ANSWERS_CUT), catalog)
    return shown + fitted(rendered_lines(answered.context, catalog), CONTEXT_ROOM - len(shown), note)


def output(facts: StartFacts, catalog: Mapping[str, object]) -> dict[str, Any]:
    whole = joined(facts.reports)
    told = list(whole.told)
    answered = facts.answered
    if facts.verdict == OUTSIDE:
        answered = Report()
        context = [messages.text(OUTSIDE_WORKSPACE, cwd=facts.cwd)]
    else:
        context = list(whole.context)
        if facts.verdict == IN_CHECKOUT:
            told.append(messages.text(IN_CHECKOUT_MESSAGE, cwd=facts.cwd))
            context.append(messages.text(IN_CHECKOUT_WARNING))
    result: dict[str, Any] = {
        claude_code_protocol.HOOK_SPECIFIC_OUTPUT: {
            claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.SESSION_START,
            claude_code_protocol.ADDITIONAL_CONTEXT: context_text(context, answered, catalog),
        }
    }
    if told:
        result[claude_code_protocol.SYSTEM_MESSAGE] = rendered_lines(told, catalog)
    return result


RULES_CARD_LABEL = "harness/hooks/" + stop_tokens.STOP_HOOK_RULES_TXT
ARTIFACT_SKILL_LABEL = "skills/artifact-usage/SKILL.md"
SKILL_DESTINATION = (".claude", "skills")
ERROR_JOIN = ": "
SPAN_MACHINE_TYPE = "machine_type"
SPAN_ORIGIN_ASKED = "origin_asked"
SPAN_CHECKOUT_SYNC = "checkout_sync"
SPAN_BOARD = "board"
SPAN_RULES_CARD = "rules_card"
SPAN_SKILL_LINKS = "skill_links"
SPAN_LEGACY_SKILLS = "legacy_skills"
SPAN_TEMP_ROOT = "temp_root"
SPAN_RENDERER = "renderer"
SPAN_ANSWERED_DIGEST = "answered_digest"
SPAN_OPEN_WORK = "open_work"
SPAN_RECORD_SYNC = "record_sync"
SPAN_MESSAGES = "messages"
SPAN_GATE_LIBRARY = "gate_library"
GATE_LIBRARY_UNSET = messages.Message(
    "session_start.GATE_LIBRARY_UNSET",
    "WARNING: {variable} is not set in this session, so every gate.ps1 stops at its first line; the account's "
    "configuration step sets it, and a session started before that step does not see it.",
)
GATE_LIBRARY_MISSING = messages.Message(
    "session_start.GATE_LIBRARY_MISSING",
    "{variable} names {value}, which resolves from the workspace to {path}, and no file is there, so every gate.ps1 "
    "stops at its first line. Point {variable} at the gate library script and start Claude Code from a new window.",
)
MESSAGE_PROBLEM_JOIN = "; "
MESSAGES_BROKEN = messages.Message(
    "session_start.MESSAGES_BROKEN",
    "the message override {path} has {count} problem(s), and each renders its default text instead: {problems}. "
    "Correct the file; python -m harness.entries.messages_cli check names every problem.",
)
MESSAGES_UNREAD = messages.Message(
    "session_start.MESSAGES_UNREAD",
    "the message override {path} could not be checked ({error}), so every message renders its default text.",
)


class Spans(Protocol):
    def span(self, name: str) -> AbstractContextManager[object]: ...


class Start(NamedTuple):
    environ: Mapping[str, str]
    checkout: str
    workspace: str
    skill_source: str
    legacy_skills: str
    scratch_root: str
    account_root: str
    git: Callable[[str], SyncGit]
    sync: Callable[[SyncGit, str | None], SyncResult]
    gate_holder: Callable[[], str | None]
    skill_sources: Callable[[str], list[SkillSource]]
    skill_entries: Callable[[str], list[SkillEntry]]
    apply_skill_action: Callable[[SkillAction], str | None]
    legacy_skill_names: Callable[[str], list[str] | None]
    protect_temp_root: Callable[[str], str]
    windows_version: Callable[[], tuple[str, str] | None]
    user_variable: Callable[[str], str | None]
    set_user_variable: Callable[[str, str | None], None]
    start_quick_edit: Callable[[list[str], str], None]
    answered_digest: Callable[[handle.Session], str | None]
    open_work_digest: Callable[[str], str | None]
    record_sync_warning: Callable[[], messages.Text | None]
    message_problems: Callable[[str], list[str]]
    library_file: Callable[[str], bool]
    catalog: Callable[[], Mapping[str, object]]


type Step = Callable[[Start], Report]
type NamedSteps = tuple[tuple[str, Step], ...]


def setting(environ: Mapping[str, str], name: str) -> str | None:
    value = environ.get(name)
    return value.strip() or None if value is not None else None


def error_text(error: BaseException) -> str:
    return type(error).__name__ + ERROR_JOIN + str(error)


def skill_destination(workspace: str) -> str:
    return os.path.join(workspace, *SKILL_DESTINATION)


def machine_step(start: Start) -> Report:
    return machine_report(setting(start.environ, env_names.AGENT_MACHINE_TYPE))


def checkout_step(git: SyncGit, start: Start) -> Report:
    try:
        return sync_report(start.sync(git, start.gate_holder()), start.checkout)
    except Exception as error:
        return sync_failure_report(start.checkout, error_text(error))


def origin_asked(start: Start) -> Step:
    try:
        git = start.git(start.checkout)
        git.ask_origin()
    except Exception as error:
        failed = sync_failure_report(start.checkout, error_text(error))
        return lambda _: failed
    return functools.partial(checkout_step, git)


def board_step(start: Start) -> Report:
    return board_report(setting(start.environ, env_names.HARNESS_BOARD_URL))


def rules_card_step(start: Start) -> Report:
    rules, skill = (
        os.path.normpath(os.path.join(start.checkout, label)) for label in (RULES_CARD_LABEL, ARTIFACT_SKILL_LABEL)
    )
    return rules_card_report(rules, skill)


def skill_links_step(start: Start) -> Report:
    destination = skill_destination(start.workspace)
    try:
        actions, planned = plan_skill_links(
            start.skill_sources(start.skill_source), start.skill_entries(destination), start.skill_source, destination
        )
        return skill_link_report(planned, [(action, start.apply_skill_action(action)) for action in actions])
    except OSError as error:
        return skills_unchecked_report(str(error))


def legacy_skills_step(start: Start) -> Report:
    return legacy_skill_report(start.legacy_skill_names(start.legacy_skills))


def temp_root_step(start: Start) -> Report:
    tmpdir = setting(start.environ, env_names.CLAUDE_CODE_TMPDIR)
    if tmpdir is None:
        return temp_root_report(tmpdir, None, None, start.scratch_root, start.account_root)
    try:
        return temp_root_report(tmpdir, start.protect_temp_root(tmpdir), None, start.scratch_root, start.account_root)
    except OSError as error:
        return temp_root_report(tmpdir, None, str(error), start.scratch_root, start.account_root)


def renderer_step(start: Start) -> Report:
    variable = env_names.CLAUDE_CODE_DISABLE_ALTERNATE_SCREEN
    version = start.windows_version()
    if version is None:
        return Report()
    installation, build = version
    facts = RendererFacts(installation, build, start.user_variable(variable), setting(start.environ, variable))
    configured = setting(start.environ, env_names.HARNESS_QUICK_EDIT_COMMAND)
    command = quick_edit_command(configured)
    plan = renderer_plan(facts, quick_edit_line(configured, command))
    if plan.writes_user:
        start.set_user_variable(variable, plan.user_value)
    if plan.restore_quick_edit and command is not None:
        start.start_quick_edit(command, start.workspace)
    return plan.report


def messages_report(path: str, problems: Sequence[str] | None, error: str | None) -> Report:
    if error is not None:
        line = action_line(messages.text(MESSAGES_UNREAD, path=path, error=error))
        return Report((line,), (line,))
    if not problems:
        return Report()
    joined_problems = MESSAGE_PROBLEM_JOIN.join(problems)
    line = action_line(messages.text(MESSAGES_BROKEN, path=path, count=len(problems), problems=joined_problems))
    return Report((line,), (line,))


def messages_step(start: Start) -> Report:
    path = messages.override_path(start.environ, lambda: start.workspace)
    if path is None:
        return Report()
    try:
        return messages_report(path, start.message_problems(path), None)
    except Exception as error:
        return messages_report(path, None, error_text(error))


def library_path(value: str, workspace: str) -> str:
    return os.path.join(workspace, value)


def gate_library_report(value: str | None, path: str | None, present: bool) -> Report:
    variable = gates_checkout.GATE_LIBRARY
    if value is None:
        return Report((messages.text(GATE_LIBRARY_UNSET, variable=variable),))
    if present:
        return Report((messages.text(SETTING_LINE, variable=variable, value=value),))
    line = action_line(messages.text(GATE_LIBRARY_MISSING, variable=variable, value=value, path=path))
    return Report((line,), (line,))


def gate_library_step(start: Start) -> Report:
    value = setting(start.environ, gates_checkout.GATE_LIBRARY)
    if value is None:
        return gate_library_report(None, None, False)
    path = library_path(value, start.workspace)
    return gate_library_report(value, path, start.library_file(path))


def record_sync_step(start: Start) -> Report:
    try:
        line = start.record_sync_warning()
    except Exception as error:
        line = messages.text(RECORD_SYNC_UNREAD, error=error_text(error))
    return Report() if line is None else Report((line,), (line,))


WHILE_ORIGIN_ANSWERS: NamedSteps = (
    (SPAN_MACHINE_TYPE, machine_step),
    (SPAN_BOARD, board_step),
    (SPAN_RULES_CARD, rules_card_step),
    (SPAN_TEMP_ROOT, temp_root_step),
    (SPAN_RENDERER, renderer_step),
    (SPAN_GATE_LIBRARY, gate_library_step),
    (SPAN_RECORD_SYNC, record_sync_step),
)
ONCE_SYNCED: NamedSteps = (
    (SPAN_MESSAGES, messages_step),
    (SPAN_LEGACY_SKILLS, legacy_skills_step),
    (SPAN_SKILL_LINKS, skill_links_step),
)


def source_of(payload: Mapping[str, Any]) -> str:
    return str(payload.get(claude_code_protocol.SOURCE) or UNKNOWN_SOURCE)


def answered_step(payload: Mapping[str, Any], start: Start, clock: Spans) -> Report:
    source = source_of(payload)
    transcript = handle.of(payload)
    if source != COMPACT or not transcript:
        return Report()
    with clock.span(SPAN_ANSWERED_DIGEST):
        try:
            return answered_report(source, start.answered_digest(transcript), None)
        except Exception as error:
            return answered_report(source, None, error_text(error))


def open_work_step(payload: Mapping[str, Any], start: Start, clock: Spans) -> Report:
    session_id = payload.get(claude_code_protocol.SESSION_ID)
    if source_of(payload) not in CARRYING_ON or not session_id:
        return Report()
    with clock.span(SPAN_OPEN_WORK):
        try:
            return open_work_report(start.open_work_digest(str(session_id)), None)
        except Exception as error:
            return open_work_report(None, error_text(error))


def reports_of(steps: NamedSteps, start: Start, clock: Spans) -> list[Report]:
    reports: list[Report] = []
    for name, step in steps:
        with clock.span(name):
            reports.append(step(start))
    return reports


def gather(payload: Mapping[str, Any], clock: Spans, start: Start) -> dict[str, Any]:
    with clock.span(SPAN_ORIGIN_ASKED):
        synced = origin_asked(start)
    reports = reports_of(WHILE_ORIGIN_ANSWERS, start, clock)
    answered = joined((open_work_step(payload, start, clock), answered_step(payload, start, clock)))
    reports += reports_of(((SPAN_CHECKOUT_SYNC, synced), *ONCE_SYNCED), start, clock)
    named = payload.get(claude_code_protocol.CWD)
    cwd = str(named) if named else None
    verdict = directory_verdict(cwd, start.checkout, start.workspace)
    return output(StartFacts(reports, cwd, verdict, answered), start.catalog())


def payload_of(text: str) -> dict[str, Any]:
    try:
        payload = json.loads(text)
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def respond(text: str, clock: Spans, start: Start) -> tuple[str, str]:
    payload = payload_of(text)
    return json.dumps(gather(payload, clock, start)), source_of(payload)


TIMING_HOOK = "session-start"


def timing_fields(text: str, source: str) -> list[tuple[str, object]]:
    session = payload_of(text).get(claude_code_protocol.SESSION_ID)
    return [
        *hook_timings.run_fields(claude_code_protocol.SESSION_START, session),
        (claude_code_protocol.SOURCE, source),
    ]


def run(text: str, clock: hook_timings.Clock, start: Start, adapters: Adapters, show: Callable[[str], object]) -> None:
    answer, source = respond(text, clock, start)
    hook_timings.finish(TIMING_HOOK, clock, timing_fields(text, source), answer, adapters=adapters, show=show)
