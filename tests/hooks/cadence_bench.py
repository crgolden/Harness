import json
import os
import time
from collections.abc import Collection, Iterable, Mapping, Sequence
from datetime import datetime
from typing import Any, NamedTuple

from harness.hooks import command_history, declaration_fields, operator_words
from harness.hooks import gate_cadence_check as check
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    exit_codes,
    git_args,
    plain_words,
    pytest_args,
    session_home,
    skill_commands,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, FakeGit, FakeRun, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word

SINGLE_QUOTE = "'"
DOT = "."
OPEN_CALL = "("
CLOSE_CALL = ")"
OPEN_LIST = "["
CLOSE_LIST = "]"
COMMA = ", "
ASSIGN = " = "
VARIABLE = "$"


def single_quoted(text: str) -> str:
    return SINGLE_QUOTE + text + SINGLE_QUOTE


def source(*lines: str) -> str:
    return text_lines.LINE_END.join(lines)


def printed(*lines: str) -> str:
    return "".join(text + text_lines.LINE_END for text in lines)


def python_harness() -> str:
    return pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX


def powershell_harness() -> str:
    return check.HARNESS_PS_PREFIX + generated.repo_name() + workspace_names.POWERSHELL_SUFFIX


def python_script() -> str:
    return generated.file_name(workspace_names.PYTHON_SUFFIX)


def powershell_script() -> str:
    return generated.file_name(workspace_names.POWERSHELL_SUFFIX)


def gate_path() -> str:
    return folder(word(), generated.repo_name(), workspace_names.GATE_PS1)


def call(function: str, *arguments: str) -> str:
    return function + OPEN_CALL + COMMA.join(arguments) + CLOSE_CALL


def listed(*items: str) -> str:
    return OPEN_LIST + COMMA.join(items) + CLOSE_LIST


def launch(*arguments: str) -> str:
    return call(check.SUBPROCESS + DOT + word(), listed(*arguments))


def import_line(module: str) -> str:
    return line(check.IMPORT, module)


def python_command(path: str, *arguments: str) -> str:
    return line(check.PYTHON, quoted(path), *arguments)


def powershell_command(path: str, *arguments: str) -> str:
    return line(check.PWSH, check.FILE_OPTION, quoted(path), *arguments)


class WorkspaceGate(NamedTuple):
    command: str
    checkout: str


class BrokenDeclaration(Exception): ...


def empty_scan() -> dict[str, Any]:
    return command_history.empty_scan()


def any_launch(command: object) -> str:
    return check.SCRIPT


def launched(call: str, command: str, at: str | None = None) -> dict[str, Any]:
    return {command_history.GATE_ID: call, command_history.GATE_COMMAND: command, command_history.LAUNCHED_AT: at}


class CountingFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.resolutions: list[str] = []

    def real_path(self, path: str) -> str:
        self.resolutions.append(path)
        return super().real_path(path)


class LinkedFiles(FakeFiles):
    def __init__(self, link: str, target: str) -> None:
        super().__init__()
        self.link = os.path.normcase(link)
        self.target = target

    def real_path(self, path: str) -> str:
        resolved = os.path.normcase(super().real_path(path))
        if resolved.startswith(self.link + os.sep):
            return os.path.join(self.target, os.path.relpath(resolved, self.link))
        return resolved


class Bench:
    def __init__(
        self,
        files: FakeFiles | None = None,
        reviewed: Sequence[str] = (),
        committed: dict[str, str] | None = None,
        workspace: str | None = None,
    ) -> None:
        self.files = files if files is not None else FakeFiles()
        self.reviewed_paths = set(reviewed)
        self.committed = dict(committed or {})
        self.workspace = workspace if workspace is not None else folder(word())
        self.checkout = folder(word(), generated.repo_name())
        self.slot = folder(word())
        self.records = folder(word())
        self.errors: list[BaseException] = []
        self.asked: list[tuple[str, str]] = []
        self.replies: dict[str, tuple[int, str]] = {}
        self.worktrees: dict[str, list[str]] = {}
        self.scans: dict[handle.Session, dict[str, Any]] = {}
        self.edits: dict[handle.Session, list[tuple[str, str | None]]] = {}
        self.kept_judged: list[
            tuple[handle.Session, command_history.Judges, command_history.HistoryAsk, list[session.EditJudging]]
        ] = []
        self.keep_error: Exception | None = None
        self.launch_asks: list[set[str]] = []
        self.scripted: dict[str, dict[str, dict[str, float]]] = {}
        self.not_gates: set[str] = set()
        self.declared = folder(word())
        self.docs: dict[str, dict[str, Any]] = {}
        self.logs: dict[str, list[dict[str, Any]]] = {}
        self.views: dict[str, dict[str, Any]] = {}
        self.editing: dict[str, dict[str, list[str]]] = {}
        self.said: list[str] = []
        self.spoken_asks: list[tuple[handle.Session, str, float | None, bool]] = []
        self.written: list[float] = []
        self.wrote_asks: list[tuple[handle.Session, float]] = []
        self.sessions: dict[handle.Session, str] = {}
        self.lines: dict[handle.Session, list[dict[str, Any]]] = {}
        self.problems: list[str] = []
        self.problem_error: Exception | None = None
        self.problem_asks: list[tuple[str, str, str, str]] = []
        self.leftovers: set[str] = set()
        self.pushed: set[str] = set()
        self.gate_records: dict[tuple[str, str], object] = {}
        self.unreadable_records: set[str] = set()
        self.unreadable_greens: set[str] = set()
        self.state_root = folder(word())
        self.environ: dict[str, str] = {}
        self.greens: dict[str, dict[str, Any]] = {}
        self.committed_at: dict[tuple[str, str], tuple[str, str]] = {}
        self.green_asks: list[tuple[str, str, str]] = []
        self.reader = folder(word(), python_script())
        self.git = FakeGit(self.reply)
        self.adapters = fake_adapters(self.files)
        self.cadence = check.Cadence(
            files=self.files,
            git=self.run_git,
            reviewed=self.judge,
            committed_text=self.head_text,
            record=self.errors.append,
            workspace=self.workspace,
            checkout=self.checkout,
            slot_root=self.slot_root,
            record_file=self.record_file,
            checkouts=self.listed_checkouts,
            history_scan=self.history_scan,
            keep_judged=self.keep_judged,
            edits_named=self.edits_named,
            edits_since=self.edits_since,
            open_scan=self.open_scan,
            task_scan=self.task_scan,
            known_launches=self.known_launches,
            declarations=check.DeclarationReads(
                path=self.declaration_path,
                load=self.docs.get,
                events=self.events,
                view=self.views.get,
                in_flight=self.in_flight,
                error=BrokenDeclaration,
            ),
            spoken=check.OperatorReads(texts=self.operator_texts, wrote=self.operator_wrote),
            edited=self.edited,
            edited_named=self.edited_named,
            edited_paths=self.edited_paths,
            edited_at=self.edited_at,
            edits_past=self.edits_past,
            judged=self.judged,
            judged_since=self.judged_since,
            recent=self.recent,
            running=self.running,
            parked_writes=self.parked_writes,
            command_writes=self.command_writes,
            commit_problems=self.commit_problems,
            records=check.RecordReads(
                leftover=self.is_leftover,
                pushed=self.is_pushed,
                read=self.gate_record,
                green=self.green,
                cli=self.reader_cli,
                committed=self.committed_moment,
            ),
            state_root=self.state_root,
            environ=self.environ,
            readings=check.DecisionReadings(),
            scripts={},
            real_paths={},
            history_judge=self.judge_history,
        )

    def judge_history(self, command: object) -> bool:
        return command not in self.not_gates

    def is_leftover(self, path: str) -> bool:
        return path in self.leftovers

    def is_pushed(self, checkout: str) -> bool:
        return checkout in self.pushed

    def gate_record(self, repo: str, checkout: str) -> object:
        if checkout in self.unreadable_records:
            raise OSError(checkout)
        return self.gate_records.get((repo, checkout))

    def green(self, repo: str, workspace: str, checkout: str) -> dict[str, Any] | None:
        self.green_asks.append((repo, workspace, checkout))
        if checkout in self.unreadable_greens:
            raise ValueError(checkout)
        return self.greens.get(checkout)

    def committed_moment(self, checkout: str, name: str) -> tuple[str, str] | None:
        return self.committed_at.get((checkout, name))

    def reader_cli(self) -> str:
        return self.reader

    def flushed(self, transcript: handle.Session) -> handle.Session:
        for held, records in self.lines.items():
            transcript_fixtures.write_bytes(self.files, held, compact_lines(*records))
        return transcript

    def covered(self, transcript: handle.Session, alone: bool = False) -> list[handle.Session]:
        return [transcript] if alone else session.with_subagents(transcript, files=self.files)

    def edited(self, transcript: handle.Session, names: Collection[str]) -> dict[str, session.EditedFile]:
        return check.live_edited(self.flushed(transcript), names, adapters=self.adapters)

    def edited_named(
        self, transcript: handle.Session, names: Collection[str], files: Collection[str]
    ) -> dict[str, session.EditedFile]:
        return check.live_edited_named(self.flushed(transcript), names, files, adapters=self.adapters)

    def edited_paths(self, transcript: handle.Session, names: Collection[str]) -> list[str]:
        return check.live_edited_paths(self.flushed(transcript), names, adapters=self.adapters)

    def edited_at(
        self, transcript: handle.Session, names: Collection[str], targets: Collection[str]
    ) -> dict[str, session.EditedFile]:
        return check.live_edited_at(self.flushed(transcript), names, targets, adapters=self.adapters)

    def edits_past(
        self, transcript: handle.Session, names: Collection[str], marks: Mapping[str, session.EditMark]
    ) -> session.EditsPast:
        return check.live_edits_past(self.flushed(transcript), names, marks, adapters=self.adapters)

    def judged(self, transcript: handle.Session, judging: session.EditJudging) -> dict[str, session.EditedFile]:
        return check.live_judged(self.flushed(transcript), judging, adapters=self.adapters)

    def judged_since(
        self, transcript: handle.Session, since: datetime, judging: session.EditJudging
    ) -> dict[str, session.EditedFile]:
        return check.live_judged_since(self.flushed(transcript), since, judging, adapters=self.adapters)

    def recent(self, transcript: handle.Session) -> list[session.CalledWith]:
        return check.live_recent(self.flushed(transcript), adapters=self.adapters)

    def running(self, transcript: handle.Session) -> dict[str, str]:
        return check.live_running(self.flushed(transcript), adapters=self.adapters)

    def parked_writes(self, transcript: handle.Session, prefixes: Collection[str]) -> list[session.DocCall]:
        return check.live_parked_writes(self.flushed(transcript), prefixes, adapters=self.adapters)

    def command_writes(self, session_id: str) -> dict[str, dict[str, float]]:
        return self.scripted.get(session_id, {})

    def commit_problems(self, workspace: str, session: str, repo: str, checkout: str) -> list[str]:
        self.problem_asks.append((workspace, session, repo, checkout))
        if self.problem_error is not None:
            raise self.problem_error
        return list(self.problems)

    def wrote(self, transcript: handle.Session, target: str, at: str) -> str:
        return self.called(transcript, claude_code_protocol.EDIT, {claude_code_protocol.FILE_PATH: target}, at)

    def called(self, transcript: handle.Session, tool: str, tool_input: dict[str, Any], at: str | None = None) -> str:
        call = generated.hex_token()
        block = {
            claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
            claude_code_protocol.BLOCK_ID: call,
            claude_code_protocol.TOOL_NAME_FIELD: tool,
            claude_code_protocol.TOOL_INPUT_FIELD: tool_input,
        }
        self.recorded(transcript, claude_code_protocol.ASSISTANT, block, at or word())
        return call

    def shell(self, transcript: handle.Session, command: str) -> str:
        call = self.called(transcript, claude_code_protocol.POWERSHELL, {claude_code_protocol.COMMAND: command})
        answered = {
            claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
            claude_code_protocol.TOOL_USE_ID: call,
            claude_code_protocol.CONTENT: word(),
        }
        self.recorded(transcript, claude_code_protocol.USER, answered, word())
        return call

    def spoke(self, transcript: handle.Session, text: str) -> None:
        block = {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: text}
        self.recorded(transcript, claude_code_protocol.USER, block, word())

    def queued(self, transcript: handle.Session) -> None:
        self.lines.setdefault(transcript, []).append({claude_code_protocol.TYPE: claude_code_protocol.QUEUE_OPERATION})

    def open_item(self, transcript: handle.Session, text: str, done: bool = False) -> None:
        path = self.declaration_path(self.sessions[transcript])
        view = self.views.setdefault(path, {declaration_fields.REPOS: {}, declaration_fields.DROPPED: {}})
        entry = {declaration_fields.ITEM: text, declaration_fields.DONE: done}
        view[declaration_fields.REPOS].setdefault(generated.repo_name(), []).append(entry)

    def standing_item(self, transcript: handle.Session, text: str, peer: str, **fields: object) -> None:
        path = self.declaration_path(self.sessions[transcript])
        view = self.views.setdefault(path, {declaration_fields.REPOS: {}, declaration_fields.DROPPED: {}})
        entry = {declaration_fields.ITEM: text, declaration_fields.PEER: peer, declaration_fields.DONE: False}
        view.setdefault(declaration_fields.STANDING, []).append({**entry, **fields})

    def refused(self, transcript: handle.Session, call: str, at: str) -> None:
        block = {
            claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
            claude_code_protocol.TOOL_USE_ID: call,
            claude_code_protocol.IS_ERROR: True,
        }
        self.recorded(transcript, claude_code_protocol.USER, block, at)

    def recorded(self, transcript: handle.Session, role: str, block: dict[str, Any], at: str) -> None:
        record = {
            claude_code_protocol.TYPE: role,
            claude_code_protocol.TIMESTAMP: at,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
        }
        self.lines.setdefault(transcript, []).append(record)

    def worktree_gate(self, main: str) -> tuple[str, str]:
        worktree = folder(word(), word())
        pointer = (
            git_args.GITDIR_PREFIX
            + plain_words.SPACE
            + os.path.join(main, session_home.DOT_GIT, session_home.WORKTREES, word())
        )
        self.files.write_text(os.path.join(worktree, session_home.DOT_GIT), pointer)
        return powershell_command(os.path.join(worktree, workspace_names.GATE_PS1)), worktree

    def workspace_gate(self, repo: str) -> WorkspaceGate:
        checkout = os.path.join(self.workspace, repo)
        return WorkspaceGate(powershell_command(os.path.join(checkout, workspace_names.GATE_PS1)), checkout)

    def declaration_path(self, session: str) -> str:
        return os.path.join(self.declared, session + session_home.JSON_SUFFIX)

    def events(self, path: str) -> list[dict[str, Any]]:
        return list(self.logs.get(path, []))

    def in_flight(self, session: str) -> dict[str, list[str]]:
        return dict(self.editing.get(session, {}))

    def operator_texts(
        self, transcript: handle.Session, says: session.Says, key: str, since: float | None, goals: bool
    ) -> list[str] | session.Unavailable:
        self.spoken_asks.append((transcript, key, since, goals))
        if not transcript_fixtures.present(self.files, transcript):
            return session.Unavailable.MISSING
        return [text for text in self.said if says(text, key)]

    def operator_wrote(self, transcript: handle.Session, at: float) -> bool:
        self.wrote_asks.append((transcript, at))
        return any(moment > at for moment in self.written)

    def history_scan(
        self, transcript: handle.Session, judges: command_history.Judges, _ask: command_history.HistoryAsk
    ) -> dict[str, Any] | session.Unavailable:
        merged = self.merged(self.covered(transcript), judges)
        if isinstance(merged, session.Unavailable):
            return merged
        kept = {call: found for call, found in merged[command_history.GATES].items() if found[command_history.HISTORY]}
        return {**merged, command_history.GATES: kept}

    def keep_judged(
        self,
        transcript: handle.Session,
        judges: command_history.Judges,
        ask: command_history.HistoryAsk,
        edits: Iterable[session.EditJudging],
    ) -> None:
        self.kept_judged.append((transcript, judges, ask, list(edits)))
        if self.keep_error is not None:
            raise self.keep_error

    def planted_edits(self, transcript: handle.Session) -> list[check.Edit] | session.Unavailable:
        if transcript not in self.scans and not transcript_fixtures.present(self.files, transcript):
            return session.Unavailable.MISSING
        return [
            (stamp, target)
            for held in self.covered(transcript)
            for at, target in self.edits.get(held, [])
            if (stamp := operator_words.parse_timestamp(at)) is not None
        ]

    def edits_named(self, transcript: handle.Session, path: str) -> list[check.Edit] | session.Unavailable:
        planted = self.planted_edits(transcript)
        if isinstance(planted, session.Unavailable):
            return planted
        name = os.path.normcase(os.path.basename(path))
        return [edit for edit in planted if edit[1] is not None and os.path.normcase(os.path.basename(edit[1])) == name]

    def edits_since(self, transcript: handle.Session, since: float) -> list[check.Edit] | session.Unavailable:
        planted = self.planted_edits(transcript)
        return planted if isinstance(planted, session.Unavailable) else [edit for edit in planted if edit[0] > since]

    def scan(self, transcript: handle.Session, judges: command_history.Judges) -> dict[str, Any] | session.Unavailable:
        if transcript not in self.scans and not transcript_fixtures.present(self.files, transcript):
            return session.Unavailable.MISSING
        facts = self.scans.setdefault(transcript, empty_scan())
        gates = {
            call: {**launch, command_history.HISTORY: bool(judges.history(launch[command_history.GATE_COMMAND]))}
            for call, launch in facts[command_history.GATES].items()
            if judges.gate(launch[command_history.GATE_COMMAND])
        }
        scanned: dict[str, Any] = json.loads(json.dumps({**facts, command_history.GATES: gates}))
        return scanned

    def merged(
        self, held: list[handle.Session], judges: command_history.Judges
    ) -> dict[str, Any] | session.Unavailable:
        merged = empty_scan()
        for transcript in held:
            scan = self.scan(transcript, judges)
            if isinstance(scan, session.Unavailable):
                return scan
            merged[command_history.GATES].update(scan[command_history.GATES])
            merged[command_history.RESULTS].update(scan[command_history.RESULTS])
            merged[command_history.FINISHED].extend(scan[command_history.FINISHED])
            merged[command_history.STOPPED].extend(scan[command_history.STOPPED])
        return merged

    def open_scan(
        self, transcript: handle.Session, judges: command_history.Judges, alone: bool
    ) -> dict[str, Any] | session.Unavailable:
        merged = self.merged(self.covered(transcript, alone), judges)
        if isinstance(merged, session.Unavailable):
            return merged
        results = merged[command_history.RESULTS]
        marked = {call: dict(launch) for call, launch in merged[command_history.GATES].items()}
        check.mark_gate_states(
            marked, results, set(merged[command_history.FINISHED]), set(merged[command_history.STOPPED])
        )
        kept = {
            call: merged[command_history.GATES][call]
            for call, held in marked.items()
            if held[check.STATE] != check.FINISHED
        }
        return {
            **empty_scan(),
            command_history.GATES: kept,
            command_history.RESULTS: {call: results[call] for call in kept if call in results},
        }

    def task_scan(
        self, transcript: handle.Session, task: str, judges: command_history.Judges
    ) -> dict[str, Any] | session.Unavailable:
        merged = self.merged(self.covered(transcript), judges)
        if isinstance(merged, session.Unavailable):
            return merged
        results = merged[command_history.RESULTS]
        launches = [call for call, (picked, _) in results.items() if picked == task]
        return {
            command_history.GATES: {
                call: judged for call, judged in merged[command_history.GATES].items() if call in launches
            },
            command_history.RESULTS: {call: results[call] for call in launches},
            command_history.FINISHED: [found for found in merged[command_history.FINISHED] if found == task],
            command_history.STOPPED: [found for found in merged[command_history.STOPPED] if found == task],
        }

    def known_launches(self, transcript: handle.Session, ids: set[str]) -> set[str]:
        self.launch_asks.append(ids)
        return {
            call
            for held in self.covered(transcript)
            for call in self.scans.get(held, empty_scan())[command_history.GATES]
            if call in ids
        }

    def transcript(self) -> handle.Session:
        session = generated.session_id()
        transcript = transcript_fixtures.placed(transcript_fixtures.project_folder(), session)
        transcript_fixtures.write_bytes(self.files, transcript, b"")
        self.scans[transcript] = empty_scan()
        self.sessions[transcript] = session
        return transcript

    def subagent(self, transcript: handle.Session) -> handle.Session:
        helper = transcript_fixtures.subagent(transcript, word())
        transcript_fixtures.write_bytes(self.files, helper, compact_lines())
        self.scans[helper] = empty_scan()
        return helper

    def declare(self, session: str, repo: str, text: str, at: str) -> str:
        return self.added(session, {declaration_fields.REPO: repo, declaration_fields.TEXT: text}, at)

    def declare_standing(self, session: str, text: str, peer: str, at: str) -> str:
        return self.added(session, {declaration_fields.TEXT: text, declaration_fields.PEER: peer}, at)

    def added(self, session: str, entry: dict[str, Any], at: str) -> str:
        path = self.declaration_path(session)
        doc = self.docs.setdefault(path, {declaration_fields.ITEMS: {}, declaration_fields.DROPPED: {}})
        item = generated.hex_token()
        doc[declaration_fields.ITEMS][item] = entry
        self.logged(path, item, declaration_fields.ADD, at)
        return item

    def drop(self, session: str, item: str, at: str) -> None:
        path = self.declaration_path(session)
        doc = self.docs[path]
        doc[declaration_fields.DROPPED][item] = doc[declaration_fields.ITEMS].pop(item)
        self.logged(path, item, declaration_fields.DROP, at)

    def logged(self, path: str, item: str, command: str, at: str) -> None:
        event = {
            declaration_fields.ID: item,
            declaration_fields.EVENT_COMMAND: command,
            declaration_fields.EVENT_AT: at,
        }
        self.logs.setdefault(path, []).append(event)

    def gate_command(self) -> str:
        path = gate_path()
        self.files.write_bytes(path, generated.text().encode())
        return powershell_command(path)

    def launch(self, transcript: handle.Session, command: str) -> str:
        call = generated.hex_token()
        self.scans[transcript][command_history.GATES][call] = launched(call, command)
        return call

    def background(self, transcript: handle.Session, call: str, output: str | None = None) -> str:
        task = generated.hex_token()
        self.scans[transcript][command_history.RESULTS][call] = [task, output or folder(word(), word())]
        return task

    def running_task(self, transcript: handle.Session, output: str, written_at: float | None = None) -> str:
        self.files.write_text(output, generated.text())
        self.files.stamps[os.path.normpath(output)] = time.time() if written_at is None else written_at
        task = generated.hex_token()
        block = {
            claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
            claude_code_protocol.TOOL_USE_ID: generated.hex_token(),
            claude_code_protocol.CONTENT: claude_code_protocol.OUTPUT_WRITTEN + output,
        }
        record = {
            claude_code_protocol.TYPE: claude_code_protocol.USER,
            claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
            claude_code_protocol.TOOL_USE_RESULT: {claude_code_protocol.BACKGROUND_TASK_ID: task},
        }
        self.lines.setdefault(transcript, []).append(record)
        return task

    def finish(self, transcript: handle.Session, task: str) -> None:
        self.scans[transcript][command_history.FINISHED].append(task)

    def stop(self, transcript: handle.Session, task: str) -> None:
        self.scans[transcript][command_history.STOPPED].append(task)

    def edit(self, transcript: handle.Session, at: str, target: str | None) -> None:
        self.edits.setdefault(transcript, []).append((at, target))

    def listed_checkouts(self, repo: str, workspace: str) -> list[str]:
        return list(self.worktrees.get(repo, []))

    def slot_root(self) -> str:
        return self.slot

    def record_file(self, checkout: str) -> str:
        return os.path.join(self.records, os.path.basename(checkout))

    def record(self, checkout: str, record: object) -> None:
        self.files.write_text(self.record_file(checkout), json.dumps(record))

    def hold_slot(self) -> str:
        lock = os.path.join(self.slot, claude_temp.GATE_SLOT_LOCK)
        self.files.write_bytes(lock, generated.text().encode())
        self.files.held.add(os.path.normpath(lock))
        return lock

    def reply(self, checkout: str | None, arguments: tuple[str, ...]) -> tuple[int, str]:
        subcommand = check.git_subcommand(list(arguments))
        return (
            self.replies.get(subcommand, (exit_codes.SUCCEEDED, printed()))
            if subcommand is not None
            else (exit_codes.SUCCEEDED, printed())
        )

    def run_git(self, checkout: str, arguments: list[str]) -> FakeRun:
        return self.git.git(checkout, *arguments)

    def git_calls(self) -> int:
        return len(self.git.calls)

    def repo(self, root: str) -> str:
        self.files.make_dirs(os.path.join(root, session_home.DOT_GIT))
        return root

    def judge(self, path: str, workspace: str) -> bool:
        self.asked.append((path, workspace))
        return path in self.reviewed_paths

    def head_text(self, path: str, workspace: str) -> str | None:
        return self.committed.get(path)

    def script(self, name: str, *lines: str) -> str:
        path = folder(word(), name)
        self.files.write_text(path, source(*lines))
        return path

    def workspace_script(self, name: str, *lines: str) -> tuple[str, str]:
        relative = os.path.join(word(), name)
        path = os.path.join(self.workspace, relative)
        self.files.write_text(path, source(*lines))
        self.environ[session_home.WORKSPACE_VARIABLE] = self.workspace
        return relative, path

    def opened(self, command: str) -> dict[str, Any]:
        transcript = self.transcript()
        self.background(transcript, self.launch(transcript, command))
        return picks.first(session.known(check.open_gates(transcript, any_launch, cadence=self.cadence)))

    def data_script(self, name: str, *lines: str) -> str:
        relative, path = self.workspace_script(name, *lines)
        self.environ[env_names.HARNESS_GATE_STEP_DATA] = relative
        return path

    def skill_bootstrap(self, action: str, relative: str) -> str:
        skill = word()
        bootstrap = folder(
            word(), workspace_names.SKILLS_FOLDER, skill, workspace_names.SCRIPTS_FOLDER, skill_commands.BOOTSTRAP
        )
        self.files.write_text(bootstrap, source(line(word(), quoted(word()))))
        commands = generated.file_name(session_home.JSON_SUFFIX)
        mapping = {skill: {action: [check.PWSH, check.FILE_OPTION, relative]}}
        self.files.write_text(os.path.join(self.workspace, commands), json.dumps(mapping))
        self.environ[session_home.WORKSPACE_VARIABLE] = self.workspace
        self.environ[env_names.HARNESS_SKILL_COMMANDS] = commands
        return bootstrap
