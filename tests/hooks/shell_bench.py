import json
import os
from collections.abc import Sequence

from harness.hooks import shell_command_rules as rules
from harness.shared import claude_code_protocol, claude_temp, exit_codes, safe_names, text_lines
from harness.testing import generated
from tests.fakes import FakeFiles, FakeGit
from tests.words import folder, word

SINGLE_QUOTE = "'"
EQUALS = "="


def single_quoted(text: str) -> str:
    return SINGLE_QUOTE + text + SINGLE_QUOTE


def option() -> str:
    return rules.END_OF_OPTIONS + generated.lowercase_token()


def prefix_of(command: str) -> str:
    return command + " "


def ascending_moments(count: int) -> list[str]:
    return sorted(generated.lowercase_token() for _ in range(count))


def shown_ids(ids: Sequence[str], shown: int) -> str:
    return rules.ID_JOIN.join(message_id[: safe_names.SHORT_ID_LENGTH] for message_id in ids[:shown])


def unread_git(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int, str]:
    return exit_codes.FAILED, generated.blank()


class UnreadableFiles(FakeFiles):
    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        raise PermissionError(path)


class Bench:
    def __init__(
        self,
        files: FakeFiles | None = None,
        git: FakeGit | None = None,
        reviewed: Sequence[str] = (),
        prefixes: Sequence[str] = (),
        audits: str | None = None,
        allowed: Sequence[str] = (),
    ) -> None:
        self.files = files if files is not None else FakeFiles()
        self.git = git if git is not None else FakeGit(unread_git)
        self.reviewed_paths = set(reviewed)
        self.prefixes = tuple(prefixes)
        self.allowed = tuple(allowed)
        self.audits = audits if audits is not None else folder(word())
        self.asked: list[str] = []
        self.errors: list[BaseException] = []
        self.prefix_reads: list[Sequence[str]] = []
        self.audit_reads: list[str] = []
        self.data_paths: set[str] = set()
        self.maps: dict[str, str] = {}
        self.mapped_asks: list[tuple[str, tuple[str, ...]]] = []

    def holds_data(self, path: str) -> bool:
        return path in self.data_paths

    def mapped(self, path: str, arguments: Sequence[str]) -> str | None:
        self.mapped_asks.append((path, tuple(arguments)))
        return self.maps.get(path)

    def judge(self, path: str) -> bool:
        self.asked.append(path)
        return path in self.reviewed_paths

    def read_prefixes(self) -> Sequence[str]:
        self.prefix_reads.append(self.prefixes)
        return self.prefixes

    def read_audits(self) -> str:
        self.audit_reads.append(self.audits)
        return self.audits

    def shell(self) -> rules.Shell:
        return rules.Shell(
            files=self.files,
            git=self.git,
            reviewed=self.judge,
            prefixes=self.read_prefixes,
            allowed=lambda: self.allowed,
            audits=self.read_audits,
            record=self.errors.append,
            data_script=self.holds_data,
            mapped=self.mapped,
        )

    def decide(
        self, cmd: str | None, session: str | None = None, profile: str | None = None, *, mode: str | None = None
    ) -> tuple[str, str | None, int]:
        return rules.evaluate(cmd, session, profile, shell=self.shell(), mode=mode)

    def script(self, name: str, body: Sequence[str]) -> str:
        path = folder(word(), name)
        self.files.write_text(path, text_lines.LINE_END.join(body) + text_lines.LINE_END)
        return path

    def audit(self, session: str, messages: Sequence[tuple[str, str]], verdicts: Sequence[tuple[str, str]]) -> None:
        cache = os.path.join(self.audits, session)
        self.files.write_text(
            os.path.join(cache, claude_temp.MESSAGES_JSONL),
            text_lines.LINE_END.join(
                json.dumps({claude_code_protocol.BLOCK_ID: message, rules.ROW_TS: moment})
                for message, moment in messages
            ),
        )
        self.files.write_text(
            os.path.join(cache, claude_temp.AUDIT_VERDICTS),
            text_lines.LINE_END.join(
                json.dumps({claude_code_protocol.BLOCK_ID: message, rules.ROW_EVIDENCE: cited})
                for message, cited in verdicts
            ),
        )
