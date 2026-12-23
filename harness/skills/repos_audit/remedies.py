import collections
import csv
import json
import os
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from typing import Any

from harness.shared import plain_words, verdict_ledger, workspace_names
from harness.skills.repos_audit import common, findings_ledger, inventory

MORE_GROUP = 1
ANY_TARGET = r"[\w./#-]+"
GUIDE_STEM = r"[\w.-]+"
MAJORITY = 2
UNNUMBERED = 0
ONE_ROW = 1

CONFIG_FILE = "remedies.json"
TITLES = "titles"
MISSING_DOC_HOW = "missingDocHow"
ENTRIES = "entries"
SECTIONS = (TITLES, MISSING_DOC_HOW, ENTRIES)
CLASS = "class"
OWNER = "owner"
ACTION = "action"
NOT_AN_OBJECT = "{source} is not a JSON object"
NO_SECTION = "{source} has no {section} object"
BAD_ENTRY = "{source} entry {name} needs a class from PRIORITY, an owner and an action"
NOT_JSON = "{source} is not JSON: {error}"

SECRET_CLASS = "secret"
PRIVATE_CLASS = "private"
SCANNING_CLASS = "scanning"
HISTORY_CLASS = "history"
PRIVATE_DOC_CLASS = "private-doc"
CROSS_APP_CLASS = "cross-app"
ISOLATION_CLASS = "isolation"
LINK_CLASS = "link"
NESTED_CLASS = "nested"
README_CLASS = "readme"
COVERAGE_CLASS = "coverage"
PRIORITY = [
    SECRET_CLASS,
    PRIVATE_CLASS,
    SCANNING_CLASS,
    HISTORY_CLASS,
    PRIVATE_DOC_CLASS,
    CROSS_APP_CLASS,
    ISOLATION_CLASS,
    common.MISSING_DOC,
    LINK_CLASS,
    NESTED_CLASS,
    README_CLASS,
    COVERAGE_CLASS,
]

AGENT = "agent edit"
AGENT_FIELD = "agent"
OPERATOR = "operator"

TEST_LITERAL_ENTRY = "test-literal"
SECRET_ENTRY = "secret"
GENERATED_ENTRY = "generated-or-key-file"
PRIVATE_ENTRY = "private"
PRIVATE_DOC_ENTRY = "private-doc"
CROSS_APP_ENTRY = "cross-app"
COUPLING_ENTRY = "workspace-coupling"
UNKNOWN_ENTRY = "unknown"
PRIVATE_DOC_KEY = "private-doc:"
MISSING_KEY = "missing:"
CONSISTENCY_KEY = "consistency:"
KEY_SEPARATOR = ":"
WORD_JOINER = "-"

PRIVATE_DOC_TITLE = "Public docs cite the private doc {doc}"
MISSING_TITLE = "{doc} is missing"
SECRET_TITLE = "Secret in the tree: {kind}"
PRIVATE_TITLE = "Private value in a public repo: {kind}"
CONSISTENCY_TITLE = "{doc} sections differ from the shape most repos share"
CONSISTENCY_ACTION = (
    "Give each listed {doc} the sections most repos' {doc} already share ({shared}), with this repo's own content "
    "under each; a section that does not apply says so in one line."
)
LACKS = "lacks: {names}"

PASSWORD_LITERAL = inventory.SECRET_PREFIX + inventory.PASSWORD_LITERAL
GENERATED_SUFFIXES = (".lcov", ".trx")
GENERATED = re.compile(
    r"(?:^|/)(?:[^/]*(?:"
    + "|".join(re.escape(suffix) for suffix in GENERATED_SUFFIXES)
    + r")|coverage[^/]*\.(?:xml|json)|TestResults/.*)$",
    re.IGNORECASE,
)
GENERIC_TARGETS = r"~/\.claude[\w./-]*|[\w.-]+/\.claude[\w./-]*|\.mcp\.json"
PARENT_STEPS = r"(?:\.\./)*"
LEADING_PARENTS = re.compile(r"^(?:\.\./)+")
ANCHOR = re.compile(r"#.*$")
MORE_LINES = re.compile(
    re.escape(inventory.MORE_LINES)
    .replace(re.escape("{count}"), r"\d+")
    .replace(re.escape("{numbers}"), r"([\d" + re.escape(inventory.NUMBER_SEPARATOR) + r"]+)")
)
PRIVATE_DOC_KINDS = (inventory.PRIVATE_DOC_REF, inventory.OUTSIDE_LINK)
CROSS_APP_KINDS = (inventory.CROSS_APP_LINK, inventory.CROSS_APP_HOST, inventory.CROSS_APP_NAME)
CONSUMER_KINDS = (inventory.CONSUMER_PATH, inventory.CONSUMER_NAME)

DETAIL_FIELD = "detail"
TARGET_FIELD = "target"
DOC_FIELD = "doc"
HOW_FIELD = "how"
SOURCES_NOTE_FIELD = "sources_note"
CONFIGURATION_FIELD = "configuration"
TECHNOLOGIES_FIELD = "technologies"
PREREQUISITES_FIELD = "prerequisites"
RUN_LOCALLY_FIELD = "run_locally"
TESTS_FIELD = "tests"
GATE_FIELD = "gate"
DEFAULT_HOW = "its subject"
SOURCES_NOTE = " Each row names this repo's sources."
SLOT = "{{{field}}}"
NONE_FOUND = "none found"
LISTED = "`{name}`"
LIST_SEPARATOR = ", "
ACTION_DETAIL_LIMIT = 120
TARGET_LIMIT = 60
BASIS_LIMIT = 140
CITED_LIMIT = 90
GENERATORS_SHOWN = 3

PARTS_BASIS = "parts: {parts}"
TESTS_BASIS = "tests: {tests}; CI: {ci}"
UI_BASIS = "UI files: {ui}"
GENERATORS_BASIS = "use: {generators}"
NO_GENERATOR = "no test-data generator found in this repo's tests: add one"
SETTINGS_BASIS = "settings: {settings}; cited: {cited}"
NO_SETTINGS_BASIS = (
    "no service settings in this repo: if it uses the other app as a published package, name the package and its "
    "registry; otherwise describe it without a link. Cited: {cited}"
)

CONSISTENT_DOCS = (*inventory.REQUIRED_DOCS, inventory.UI_DOC)
MIN_SHARING = 3
PLACELESS = (inventory.REPO_ROOT, inventory.HISTORY_PLACE)
EVERY_REPO = "every repo listed"
REPO_SEPARATOR = ", "
PLACE = "{file}:{numbers}"
CLOSED = (findings_ledger.FIXED, findings_ledger.FALSE_POSITIVE)
VERDICT_RANK = {
    findings_ledger.CONFIRMED: 0,
    verdict_ledger.OPEN: 1,
    verdict_ledger.UNRESOLVED: 2,
    findings_ledger.FIXED: 3,
    findings_ledger.FALSE_POSITIVE: 4,
}
OPEN_RANK = VERDICT_RANK[verdict_ledger.OPEN]
NONE_SHOWN = "none"


@dataclass(frozen=True)
class WorkRow:
    repo: str
    where: str
    basis: str | None
    verdict: str
    evidence: str | None
    severity: str | None


@dataclass
class WorkItem:
    priority: int
    key: str
    title: str
    owner: str
    action: str
    rows: list[WorkRow] = field(default_factory=list)
    repos: list[str] = field(default_factory=list)
    open: bool = True


def load_config(text: str, source: str) -> dict[str, Any]:
    try:
        config = json.loads(text.removeprefix(plain_words.BYTE_ORDER_MARK))
    except ValueError as error:
        raise ValueError(NOT_JSON.format(source=source, error=error)) from error
    if not isinstance(config, dict):
        raise ValueError(NOT_AN_OBJECT.format(source=source))
    for section in SECTIONS:
        if not isinstance(config.get(section), dict):
            raise ValueError(NO_SECTION.format(source=source, section=section))
    for name, entry in config[ENTRIES].items():
        if entry.get(CLASS) not in PRIORITY or not entry.get(OWNER) or not entry.get(ACTION):
            raise ValueError(BAD_ENTRY.format(source=source, name=name))
    return config


def spoken(kind: str) -> str:
    return kind.replace(WORD_JOINER, plain_words.SPACE)


def title(key: str, config: dict[str, Any]) -> str:
    configured = config[TITLES].get(key)
    if isinstance(configured, str):
        return configured
    head, separator, tail = key.partition(KEY_SEPARATOR)
    rest = tail if separator else head
    if key.startswith(PRIVATE_DOC_KEY):
        return PRIVATE_DOC_TITLE.format(doc=rest)
    if key.startswith(MISSING_KEY):
        return MISSING_TITLE.format(doc=rest)
    if key.startswith(inventory.SECRET_PREFIX):
        return SECRET_TITLE.format(kind=spoken(rest))
    if key.startswith(inventory.PRIVATE_PREFIX):
        return PRIVATE_TITLE.format(kind=spoken(rest))
    return key


def read_rows(folder: str, files: common.RepoFiles) -> list[dict[str, str]]:
    try:
        text = files.read_text(os.path.join(folder, findings_ledger.FINDINGS_TSV))
    except OSError:
        return []
    return list(
        csv.DictReader(
            text.splitlines(keepends=True), delimiter=findings_ledger.COLUMN_SEPARATOR, quoting=csv.QUOTE_NONE
        )
    )


def listed(names: Collection[str] | None) -> str:
    return LIST_SEPARATOR.join(LISTED.format(name=name) for name in names) if names else NONE_FOUND


def lines_of(row: dict[str, str]) -> str:
    first = row.get(findings_ledger.LINE_COLUMN) or inventory.NO_LINE
    detail = row.get(findings_ledger.DETAIL_COLUMN)
    more = MORE_LINES.search(detail) if detail else None
    numbers = [first] + (more.group(MORE_GROUP).split(inventory.NUMBER_SEPARATOR) if more else [])
    place = row[findings_ledger.FILE_COLUMN]
    if first == inventory.NO_LINE:
        return place
    return PLACE.format(file=place, numbers=inventory.NUMBER_SEPARATOR.join(numbers))


def owner_of(entry: dict[str, Any]) -> str:
    return str(entry[OWNER]).format(**{AGENT_FIELD: AGENT})


def key_and_action(row: dict[str, str], receipt: dict[str, Any], config: dict[str, Any]) -> tuple[str, str, str, str]:
    kind, rel = row[findings_ledger.KIND_COLUMN], row[findings_ledger.FILE_COLUMN]
    detail = row.get(findings_ledger.DETAIL_COLUMN) or None
    name, key = entry_name(kind, rel, detail, config, inventory.private_docs_in(receipt))
    entry = config[ENTRIES][name]
    return entry[CLASS], key, owner_of(entry), action_text(entry, action_fields(row, receipt, config))


def entry_name(
    kind: str, rel: str, detail: str | None, config: dict[str, Any], private: inventory.PrivateDocs | None = None
) -> tuple[str, str]:
    exposure = exposure_entry(kind, rel)
    if exposure is not None:
        return exposure
    if kind in PRIVATE_DOC_KINDS:
        return private_doc_entry(detail, private)
    if kind in CROSS_APP_KINDS:
        return CROSS_APP_ENTRY, CROSS_APP_ENTRY
    if kind in CONSUMER_KINDS:
        return COUPLING_ENTRY, COUPLING_ENTRY
    if kind == common.MISSING_DOC:
        return common.MISSING_DOC, MISSING_KEY + rel
    if kind in config[ENTRIES]:
        return kind, kind
    return UNKNOWN_ENTRY, kind


def exposure_entry(kind: str, rel: str) -> tuple[str, str] | None:
    if kind == PASSWORD_LITERAL and inventory.TEST_PATH.search(rel):
        return TEST_LITERAL_ENTRY, TEST_LITERAL_ENTRY
    if kind.startswith(inventory.SECRET_PREFIX) and kind != inventory.GITHUB_ALERT:
        return SECRET_ENTRY, kind
    if kind == inventory.SENSITIVE_FILE or (kind.startswith(inventory.PRIVATE_PREFIX) and GENERATED.search(rel)):
        return GENERATED_ENTRY, GENERATED_ENTRY
    if kind.startswith(inventory.PRIVATE_PREFIX):
        return PRIVATE_ENTRY, kind
    return None


def private_doc_entry(detail: str | None, private: inventory.PrivateDocs | None) -> tuple[str, str]:
    target = doc_target(detail, private)
    if not target:
        return PRIVATE_DOC_ENTRY, PRIVATE_DOC_ENTRY
    return PRIVATE_DOC_ENTRY, PRIVATE_DOC_KEY + ANCHOR.sub("", LEADING_PARENTS.sub("", target))


def target_pattern(private: inventory.PrivateDocs | None) -> re.Pattern[str]:
    named = [re.escape(private.folder + common.SLASH) + ANY_TARGET] if private else []
    if private and private.guides:
        named.append(re.escape(private.guides + common.SLASH) + GUIDE_STEM + re.escape(workspace_names.MARKDOWN_SUFFIX))
    return re.compile(PARENT_STEPS + "(?:" + "|".join([*named, GENERIC_TARGETS]) + ")")


def doc_target(detail: str | None, private: inventory.PrivateDocs | None = None) -> str | None:
    if not detail:
        return None
    target = target_pattern(private).search(detail)
    return target.group() if target else detail[:TARGET_LIMIT]


def sources_of(receipt: dict[str, Any]) -> dict[str, list[str]]:
    return receipt.get(inventory.SOURCES_KEY) or {}


def action_fields(row: dict[str, str], receipt: dict[str, Any], config: dict[str, Any]) -> dict[str, str]:
    detail, rel = row.get(findings_ledger.DETAIL_COLUMN) or None, row[findings_ledger.FILE_COLUMN]
    found = sources_of(receipt)
    how = config[MISSING_DOC_HOW].get(rel)
    target = doc_target(detail, inventory.private_docs_in(receipt))
    return {
        DETAIL_FIELD: detail[:ACTION_DETAIL_LIMIT] if detail else NONE_SHOWN,
        TARGET_FIELD: ANCHOR.sub("", target) if target else NONE_SHOWN,
        DOC_FIELD: rel,
        HOW_FIELD: how or DEFAULT_HOW,
        CONFIGURATION_FIELD: listed(found.get(inventory.CONFIGURATION_ROLE)),
        TECHNOLOGIES_FIELD: listed(found.get(inventory.TECHNOLOGIES_ROLE)),
        PREREQUISITES_FIELD: listed(found.get(inventory.PREREQUISITES_ROLE)),
        RUN_LOCALLY_FIELD: listed(found.get(inventory.RUN_LOCALLY)),
        TESTS_FIELD: listed(found.get(inventory.TESTS_ROLE)),
        GATE_FIELD: listed(found.get(inventory.GATE_ROLE)),
        **({SOURCES_NOTE_FIELD: SOURCES_NOTE} if how else {}),
    }


def action_text(entry: dict[str, Any], fields: dict[str, str]) -> str:
    template = str(entry[ACTION])
    if SOURCES_NOTE_FIELD not in fields:
        template = template.replace(SLOT.format(field=SOURCES_NOTE_FIELD), "")
    return template.format(**fields)


def missing_doc_basis(rel: str, receipt: dict[str, Any]) -> str | None:
    if rel == inventory.ARCHITECTURE_DOC:
        return PARTS_BASIS.format(parts=listed(receipt.get(inventory.PARTS_KEY)))
    if rel == inventory.TESTING_DOC:
        found = sources_of(receipt)
        return TESTS_BASIS.format(
            tests=listed(found.get(inventory.TESTS_ROLE)), ci=listed(found.get(inventory.CI_ROLE))
        )
    if rel == inventory.UI_DOC:
        return UI_BASIS.format(ui=listed(receipt.get(inventory.UI_KEY)))
    return None


def basis_for(row: dict[str, str], receipt: dict[str, Any]) -> str | None:
    kind, rel = row[findings_ledger.KIND_COLUMN], row[findings_ledger.FILE_COLUMN]
    detail = row.get(findings_ledger.DETAIL_COLUMN) or None
    found = sources_of(receipt)
    named = missing_doc_basis(rel, receipt) if kind == common.MISSING_DOC else None
    if named is not None:
        return named
    if kind == inventory.README_TOPIC:
        return detail
    if kind == PASSWORD_LITERAL:
        made = receipt.get(inventory.GENERATORS_KEY) or []
        return GENERATORS_BASIS.format(generators=listed(made[:GENERATORS_SHOWN])) if made else NO_GENERATOR
    if kind in CROSS_APP_KINDS:
        return cross_app_basis(found.get(inventory.CONFIGURATION_ROLE), detail[:CITED_LIMIT] if detail else NONE_SHOWN)
    hidden = kind.startswith((inventory.SECRET_PREFIX, inventory.PRIVATE_PREFIX))
    return None if hidden or not detail else detail[:BASIS_LIMIT]


def cross_app_basis(settings: Collection[str] | None, cited: str) -> str:
    if settings:
        return SETTINGS_BASIS.format(settings=listed(settings), cited=cited)
    return NO_SETTINGS_BASIS.format(cited=cited)


def receipt_of(folder: str, files: common.RepoFiles) -> dict[str, Any]:
    found = common.load_json(os.path.join(folder, findings_ledger.INVENTORY_JSON), files, {})
    return found if isinstance(found, dict) else {}


def manifest_of(run: str, files: common.RepoFiles) -> dict[str, Any]:
    found = common.load_json(os.path.join(run, common.MANIFEST_JSON), files)
    return found if isinstance(found, dict) else {common.ROWS_KEY: []}


def repo_names(data: dict[str, Any]) -> list[str]:
    return [row[common.NAME_KEY] for row in data.get(common.ROWS_KEY) or []]


def consistency_items(run: str, data: dict[str, Any], files: common.RepoFiles) -> list[WorkItem]:
    out: list[WorkItem] = []
    for doc, by_repo in sorted(doc_sections(run, data, files).items()):
        counts = collections.Counter(name for names in by_repo.values() for name in names)
        shared = sorted(
            name for name, count in counts.items() if count >= MIN_SHARING and count * MAJORITY > len(by_repo)
        )
        rows = [
            WorkRow(
                repo,
                doc,
                LACKS.format(names=LIST_SEPARATOR.join(missing)),
                verdict_ledger.OPEN,
                None,
                common.ADVISORY,
            )
            for repo, names in sorted(by_repo.items())
            for missing in [[name for name in shared if name not in names]]
            if missing
        ]
        if rows:
            out.append(
                WorkItem(
                    PRIORITY.index(README_CLASS),
                    CONSISTENCY_KEY + doc,
                    CONSISTENCY_TITLE.format(doc=doc),
                    AGENT,
                    CONSISTENCY_ACTION.format(doc=doc, shared=LIST_SEPARATOR.join(shared)),
                    rows,
                )
            )
    return out


def doc_sections(run: str, data: dict[str, Any], files: common.RepoFiles) -> dict[str, dict[str, set[str]]]:
    sections: dict[str, dict[str, set[str]]] = {}
    for name in repo_names(data):
        receipt = receipt_of(common.repo_dir(run, name, files), files)
        for doc, names in (receipt.get(inventory.SECTIONS_KEY) or {}).items():
            if doc in CONSISTENT_DOCS:
                sections.setdefault(doc, {})[name] = set(names)
    return sections


def number_order(number: str) -> int:
    return int(number) if number.isdigit() else UNNUMBERED


def merged_rows(rows: Iterable[WorkRow]) -> list[WorkRow]:
    by_place: dict[tuple[str, str], tuple[WorkRow, list[str]]] = {}
    for row in rows:
        file, _, numbers = row.where.partition(KEY_SEPARATOR)
        kept, kept_numbers = by_place.get((row.repo, file), (row, []))
        kept_numbers += [
            number for number in numbers.split(inventory.NUMBER_SEPARATOR) if number and number not in kept_numbers
        ]
        if VERDICT_RANK.get(row.verdict, OPEN_RANK) < VERDICT_RANK.get(kept.verdict, OPEN_RANK):
            kept = replace(kept, verdict=row.verdict, evidence=row.evidence)
        if not kept.basis:
            kept = replace(kept, basis=row.basis)
        by_place[(row.repo, file)] = (kept, kept_numbers)
    out = [
        replace(
            row,
            where=PLACE.format(file=file, numbers=inventory.NUMBER_SEPARATOR.join(sorted(numbers, key=number_order)))
            if numbers
            else file,
        )
        for (_, file), (row, numbers) in by_place.items()
    ]
    placeless = [row for row in out if row.where in PLACELESS]
    if len(placeless) > ONE_ROW and len({(row.basis, row.verdict) for row in placeless}) == ONE_ROW:
        joined = replace(
            next(iter(placeless)), repo=REPO_SEPARATOR.join(sorted(row.repo for row in placeless)), where=EVERY_REPO
        )
        out = [row for row in out if row not in placeless] + [joined]
    return out


def work_items(
    run: str, config: dict[str, Any], files: common.RepoFiles, ledger: verdict_ledger.Ledger
) -> list[WorkItem]:
    data = manifest_of(run, files)
    items: dict[str, WorkItem] = {}
    for name in repo_names(data):
        folder = common.repo_dir(run, name, files)
        receipt = receipt_of(folder, files)
        judged = ledger.latest(folder)
        for row in read_rows(folder, files):
            klass, key, owner, action = key_and_action(row, receipt, config)
            item = items.setdefault(key, WorkItem(PRIORITY.index(klass), key, title(key, config), owner, action))
            verdict, evidence, _ = judged.get(row[findings_ledger.ID_COLUMN], (verdict_ledger.OPEN, None, None))
            item.rows.append(
                WorkRow(
                    name,
                    lines_of(row),
                    basis_for(row, receipt),
                    verdict,
                    evidence,
                    row.get(findings_ledger.SEVERITY_COLUMN) or None,
                )
            )
    for item in consistency_items(run, data, files):
        items[item.key] = item
    for item in items.values():
        item.repos = sorted({row.repo for row in item.rows})
        item.rows = merged_rows(item.rows)
        item.open = any(row.verdict not in CLOSED for row in item.rows)
    return sorted(items.values(), key=lambda item: (item.priority, -len(item.repos), item.key))
