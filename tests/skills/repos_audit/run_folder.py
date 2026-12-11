import os
import time
from typing import Any

from harness.shared import text_lines, verdict_ledger, workspace_names
from harness.skills.repos_audit import common, findings_ledger, inventory, remedies, repos_manifest
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import drive

COLON = ":"
OPEN_FIELD = "{"
CLOSE_FIELD = "}"
OWNER_SEPARATOR = ": "
AGENT_OWNER = OPEN_FIELD + remedies.AGENT_FIELD + CLOSE_FIELD
TARGET_ACTION = OPEN_FIELD + remedies.TARGET_FIELD + CLOSE_FIELD


def tsv_line(row: dict[str, Any]) -> str:
    *leading, _ = findings_ledger.FINDINGS_COLUMNS
    line = findings_ledger.COLUMN_SEPARATOR.join(row[column] for column in leading)
    detail = row[findings_ledger.DETAIL_COLUMN]
    return line + findings_ledger.COLUMN_SEPARATOR + detail if detail else line + findings_ledger.COLUMN_SEPARATOR


def operator_owner() -> str:
    return remedies.OPERATOR + OWNER_SEPARATOR + generated.text()


def entry(klass: str, owner: str = AGENT_OWNER, action: str | None = None) -> dict[str, str]:
    return {remedies.CLASS: klass, remedies.OWNER: owner, remedies.ACTION: action or generated.text()}


def work_list_config() -> dict[str, Any]:
    return {
        remedies.TITLES: {inventory.HISTORY_NOT_SCANNED: generated.text()},
        remedies.MISSING_DOC_HOW: {},
        remedies.ENTRIES: {
            remedies.TEST_LITERAL_ENTRY: entry(remedies.SECRET_CLASS),
            remedies.SECRET_ENTRY: entry(remedies.SECRET_CLASS, operator_owner()),
            remedies.GENERATED_ENTRY: entry(remedies.PRIVATE_CLASS),
            remedies.PRIVATE_ENTRY: entry(remedies.PRIVATE_CLASS),
            remedies.PRIVATE_DOC_ENTRY: entry(remedies.PRIVATE_DOC_CLASS, action=TARGET_ACTION),
            remedies.CROSS_APP_ENTRY: entry(remedies.CROSS_APP_CLASS),
            remedies.COUPLING_ENTRY: entry(remedies.ISOLATION_CLASS),
            common.MISSING_DOC: entry(common.MISSING_DOC),
            inventory.HISTORY_NOT_SCANNED: entry(remedies.HISTORY_CLASS),
            inventory.GITHUB_ALERT: entry(remedies.SECRET_CLASS),
            inventory.README_TOPIC: entry(remedies.README_CLASS),
            inventory.DEAD_LINK: entry(remedies.LINK_CLASS),
            remedies.UNKNOWN_ENTRY: entry(remedies.README_CLASS),
        },
    }


def doc_name() -> str:
    return generated.file_name(workspace_names.MARKDOWN_SUFFIX)


def proof() -> str:
    return doc_name() + COLON + str(generated.number())


class RunFolder:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.run = os.path.join(drive(), generated.lowercase_token())
        self.moment = time.gmtime(generated.number())
        self.ledger: verdict_ledger.Ledger = findings_ledger.ledger(self.files, lambda: self.moment)
        self.rows: list[dict[str, Any]] = []
        self.findings: dict[str, list[dict[str, str | None]]] = {}
        self.manifest: dict[str, Any] = {common.ROWS_KEY: self.rows}

    def repo(self, name: str | None = None, **fields: Any) -> str:
        repo = name or generated.repo_name()
        self.rows.append({common.NAME_KEY: repo, **fields})
        self.findings[repo] = []
        return repo

    def folder(self, repo: str) -> str:
        return common.repo_dir(self.run, repo, self.files)

    def finding(
        self,
        repo: str,
        kind: str,
        rel: str,
        line: int = inventory.NO_LINE_NUMBER,
        detail: str | None = None,
        severity: str = common.DEFINITIVE,
    ) -> str:
        finding = inventory.FINDING_PREFIX + generated.hex_token()
        self.findings[repo].append(
            {
                findings_ledger.ID_COLUMN: finding,
                findings_ledger.KIND_COLUMN: kind,
                findings_ledger.SEVERITY_COLUMN: severity,
                findings_ledger.FILE_COLUMN: rel,
                findings_ledger.LINE_COLUMN: str(line),
                findings_ledger.DETAIL_COLUMN: detail,
            }
        )
        self.save()
        return finding

    def receipt(self, repo: str, receipt: dict[str, Any]) -> None:
        common.save_json(os.path.join(self.folder(repo), findings_ledger.INVENTORY_JSON), receipt, self.files)

    def sync(self, repo: str, record: dict[str, Any]) -> None:
        common.save_json(os.path.join(self.folder(repo), common.SYNC_JSON), record, self.files)

    def verdict(self, repo: str, finding: str, verdict: str) -> str:
        evidence = proof()
        self.ledger.add(self.folder(repo), finding, verdict, evidence)
        return evidence

    def save(self) -> None:
        common.save_json(os.path.join(self.run, common.MANIFEST_JSON), self.manifest, self.files)
        for repo, rows in self.findings.items():
            if rows:
                lines = [findings_ledger.FINDINGS_HEADER] + [tsv_line(row) for row in rows]
                self.files.write_text(
                    os.path.join(self.folder(repo), findings_ledger.FINDINGS_TSV),
                    text_lines.LINE_END.join(lines) + text_lines.LINE_END,
                )

    def created(self) -> str:
        stamp = generated.text()
        self.manifest[repos_manifest.CREATED_KEY] = stamp
        return stamp
