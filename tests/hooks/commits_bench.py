import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import commit_blocks, declaration, declaration_fields
from harness.hooks import parking_lot_commits as rule
from harness.shared import exit_codes, git_args, plain_words, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeGit

type Record = dict[str, Any]


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(than: datetime) -> datetime:
    return than + timedelta(seconds=generated.number())


def repo_file() -> str:
    return generated.file_name(session_home.JSON_SUFFIX)


def status_lead() -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START)


def blank_lead() -> str:
    return (generated.blank() + status_lead())[: git_args.STATUS_PATH_START]


def status_text(paths: list[str], lead: str | None = None) -> str:
    return "".join((lead or status_lead()) + path + rule.STATUS_SEPARATOR for path in paths)


def log_text(stamp: str | None) -> str:
    return "".join(line + text_lines.LINE_END for line in (stamp,) if line is not None)


def naming(name: str) -> str:
    return generated.text() + generated.blank() + name


class FakeGates:
    def __init__(self) -> None:
        self.trees: dict[str, list[str]] = {}
        self.records: dict[str, Record] = {}
        self.states: dict[str, str] = {}
        self.unreadable: set[str] = set()
        self.unjudged: set[str] = set()
        self.unlisted = False
        self.asked: list[str] = []

    def checkouts(self, repo: str, workspace: str) -> list[str]:
        if self.unlisted:
            raise OSError(repo)
        return list(self.trees.get(repo, []))

    def read_record(self, repo: str, checkout: str) -> Record | None:
        if checkout in self.unreadable:
            raise OSError(checkout)
        return self.records.get(checkout)

    def record_moment(self, record: Record) -> str | None:
        moment = record.get(rule.COMPLETEDAT)
        return moment if isinstance(moment, str) else None

    def state(self, repo: str, workspace: str, checkout: str) -> str | None:
        self.asked.append(checkout)
        if checkout in self.unreadable | self.unjudged:
            raise OSError(checkout)
        return self.states.get(checkout)

    def landed_state(self, repo: str, workspace: str, checkout: str) -> str:
        if checkout in self.unreadable:
            raise OSError(checkout)
        return self.states[checkout]


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.session = generated.session_id()
        self.repo = generated.repo_name()
        self.root = os.path.join(self.files.temp_dir(), generated.lowercase_token())
        self.workspace = os.path.join(self.root, generated.lowercase_token())
        self.main = os.path.join(self.workspace, self.repo)
        self.account_root = os.path.join(self.root, generated.lowercase_token())
        self.state_root = os.path.join(self.root, generated.lowercase_token())
        self.home = os.path.join(self.root, generated.lowercase_token())
        self.machine = generated.uppercase_token()
        self.gates = FakeGates()
        self.gates.trees[self.repo] = [self.main]
        self.status: dict[str, str] = {}
        self.failing: dict[str, str] = {}
        self.fetch_code = exit_codes.SUCCEEDED
        self.branch = generated.lowercase_token()
        self.behind = generated.number()
        self.committed: dict[str, str] = {}
        self.git = FakeGit(self.answer)
        self.view: object = None
        self.declared: Record | None = None
        self.written: dict[str, dict[str, float]] = {}
        self.landed: set[str] = set()
        self.landed_asked: list[tuple[str, dict[str, str], float | None]] = []
        self.now = float(generated.number())
        self.errors: list[BaseException] = []
        self.gate_states: dict[Any, str] = {}
        self.files.make_dirs(os.path.join(self.main, session_home.DOT_GIT))

    def commits(self) -> rule.Commits:
        return rule.Commits(
            files=self.files,
            git=self.git,
            gates=self.gates,
            view=lambda session: self.view,
            declared=lambda session: self.declared,
            write_times=lambda session: self.written,
            landed_over=self.landed_over,
            account_root=self.account_root,
            state_root=self.state_root,
            machine=self.machine,
            home=self.home,
            clock=lambda: self.now,
            record_error=self.errors.append,
            gate_states=self.gate_states,
        )

    def landed_over(self, checkout: str, digests: dict[str, str], since: float | None) -> dict[str, str]:
        self.landed_asked.append((checkout, digests, since))
        return {name: self.committed.get(name, generated.lowercase_token()) for name in self.landed}

    def answer(self, checkout: str | None, arguments: tuple[str, ...]) -> tuple[int, str, str]:
        key = str(checkout)
        if key in self.failing:
            return generated.number(), generated.lowercase_token(), self.failing[key]
        if arguments == rule.STATUS_ARGUMENTS:
            return exit_codes.SUCCEEDED, self.status.get(key, status_text([])), generated.lowercase_token()
        if arguments == rule.FETCH:
            return self.fetch_code, generated.lowercase_token(), self.branch
        if arguments and picks.first(arguments) == git_args.REV_PARSE:
            return exit_codes.SUCCEEDED, self.branch, generated.lowercase_token()
        if arguments and picks.first(arguments) == git_args.REV_LIST:
            return exit_codes.SUCCEEDED, str(self.behind), generated.lowercase_token()
        return exit_codes.SUCCEEDED, log_text(self.committed.get(picks.last(arguments))), generated.lowercase_token()

    def dirty(self, checkout: str, *paths: str) -> list[str]:
        self.files.make_dirs(checkout)
        self.status[checkout] = status_text(list(paths))
        return list(paths)

    def worktree(self, owner: str | None = None) -> str:
        checkout = os.path.join(self.root, owner or generated.lowercase_token(), generated.lowercase_token())
        self.files.make_dirs(checkout)
        self.gates.trees[self.repo].append(checkout)
        return checkout

    def own_worktree(self) -> str:
        return self.worktree(self.session)

    def record(
        self,
        checkout: str,
        state: str | None = rule.GREEN_CURRENT,
        session: str | None = None,
        verdict: str = rule.PASSED,
        **extra: Any,
    ) -> Record:
        record = {
            rule.SESSION: session or self.session,
            rule.VERDICT: verdict,
            rule.COMPLETEDAT: moment().isoformat(),
            **extra,
        }
        self.gates.records[checkout] = record
        if state is not None:
            self.gates.states[checkout] = state
        return record

    def state_path(self, suffix: str) -> str:
        return rule.state_file(self.session, suffix, self.state_root, commits=self.commits())

    def write_json(self, path: str, value: object) -> None:
        self.files.write_text(path, json.dumps(value))

    def worked(self, checkouts: dict[str, list[Any]]) -> None:
        self.write_json(self.state_path(rule.WORKED_JSON), {rule.CHECKOUTS: checkouts})

    def repos(self, repos: list[object], paths: dict[str, list[str]] | None = None) -> None:
        self.write_json(
            self.state_path(commit_blocks.REPOS_SUFFIX), {commit_blocks.REPOS: repos, commit_blocks.PATHS: paths or {}}
        )

    def wrote(self, *paths: str) -> None:
        self.repos([self.repo], {self.repo: list(paths)})

    def digests(self, written: dict[str, object]) -> None:
        self.write_json(self.state_path(commit_blocks.WRITTEN_SUFFIX), {self.repo: written})

    def items(self, *entries: Record) -> None:
        self.view = {declaration_fields.REPOS: {self.repo: list(entries)}}

    def approved(self, text: str, at: datetime, repo: str | None = None) -> Record:
        item = {
            declaration_fields.REPO: repo or self.repo,
            declaration_fields.TEXT: text,
            declaration_fields.APPROVAL: {declaration_fields.EVENT_AT: at.isoformat()},
        }
        self.declared = {declaration_fields.ITEMS: {generated.lowercase_token(): item}}
        return item

    def card_path(self, key: str | None = None) -> str:
        return rule.commit_path(self.session, self.repo, key, commits=self.commits())

    def card(self, key: str | None = None, **fields: Any) -> Record:
        entry = {rule.CARD_REPO: self.repo, **fields}
        self.write_json(self.card_path(key), entry)
        return entry

    def git_layout(self, checkout: str, moved: datetime, subject: str, at_origin: bool = True) -> tuple[str, str]:
        common = os.path.join(self.root, generated.lowercase_token())
        own = os.path.join(common, generated.lowercase_token())
        branch = declaration.PATH_SEPARATOR.join([generated.lowercase_token(), generated.lowercase_token()])
        origin = declaration.PATH_SEPARATOR.join([generated.lowercase_token(), generated.lowercase_token()])
        sha = generated.hex_token()
        self.files.make_dirs(checkout)
        self.files.write_text(os.path.join(checkout, session_home.DOT_GIT), git_args.GITDIR_PREFIX + own)
        self.files.write_text(os.path.join(own, git_args.COMMONDIR), os.path.relpath(common, own))
        self.files.write_text(os.path.join(own, git_args.HEAD), git_args.SYMREF_PREFIX + branch)
        self.files.write_text(os.path.join(common, branch), sha)
        self.files.write_text(os.path.join(common, git_args.ORIGIN_HEAD_REF), git_args.SYMREF_PREFIX + origin)
        self.files.write_text(os.path.join(common, origin), sha if at_origin else generated.hex_token())
        line = plain_words.SPACE.join(
            [
                generated.hex_token(),
                sha,
                generated.lowercase_token(),
                str(int(moved.timestamp())),
                generated.hex_token(),
            ]
        )
        reflog = os.path.join(own, rule.REFLOG_FOLDER, git_args.HEAD)
        self.files.write_text(reflog, line + rule.REFLOG_FIELD_SEPARATOR + subject)
        return own, common
