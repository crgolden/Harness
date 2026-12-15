import argparse
import json
import os
from collections import defaultdict
from typing import Any, Protocol

from harness.ports import FolderChecks, ListedTextFiles, PathChecks
from harness.shared import argparse_words, exit_codes, plain_words, session_home, text_lines

MEMBERS_PART = 1
READERS_HELP = "directory of <app>.json reader models"
MAP_METAVAR = "APP=FILE"
MAP_HELP = "map an app name to a readers file stem (repeatable)"
APP_PREFIX_HELP = "a prefix the app names carry and the readers file stems do not"
FILE_METAVAR = "FILE"
REFERENCE_FILE_HELP = 'a JSON file whose {"KeyVault": "<secret>"} values are live secret references (repeatable)'
OUT_HELP = "write the report here instead of stdout"

type Rows = list[dict[str, Any]]

PLATFORM_PREFIXES = (
    "WEBSITE_",
    "WEBSITES_",
    "SCM_",
    "FUNCTIONS_",
    "AzureWebJobs",
    "AzureFunctionsWebHost__",
    "DIAGNOSTICS_",
    "Serilog__",
    "OTEL_",
    "APPLICATIONINSIGHTS_",
    "DOTNET_",
    "ASPNETCORE_",
    "ENABLE_ORYX_BUILD",
    "PYTHONPATH",
    "NODE_ENV",
)
BENIGN_HINTS = (
    "host",
    "port",
    "node",
    "endpoint",
    "address",
    "url",
    "uri",
    "authority",
    "ssl",
    "namespace",
    "model",
    "database",
    "name",
    "environment",
    "serilog",
    "tls",
    "version",
    "region",
)

SETTINGS_FILE = "appsettings-classified.json"
SECRETS_FILE = "kv-hashes.json"
GITHUB_VARS_FILE = "gh-vars.json"
GITHUB_SECRETS_FILE = "gh-secrets.json"
LOCAL_FILE = "local-hashes.json"

APP = "app"
NAME = "name"
KIND = "kind"
HASH = "hash"
LENGTH = "len"
KV_SECRET = "kvSecret"
KV_REF = "kvRef"
LITERAL = "literal"
EXPIRES = "expires"
REPO = "repo"
FILE = "file"
KEY = "key"
KEY_VAULT = "KeyVault"
MECHANISMS = "mechanisms"
WORKFLOW_SECRET = "workflow-secret"
WORKFLOW_VAR = "workflow-var"
SECRET_ITEM = "secret"
VAR_ITEM = "var"
SECRET_STORE = "secret-store"
GITHUB_SOURCE = "gh:{repo}"

SECTION_SEPARATOR = "__"
KEY_SEPARATOR = ":"
OWNER_SEPARATOR = "/"
MAP_SEPARATOR = "="
LIST_SEPARATOR = ", "
REFERENCE_SEPARATOR = "; "
DUPLICATE_SOURCES = 2

SENSITIVE = "SENSITIVE"
EXPECTED = "expected"
REVIEW = "review"

TITLE = "# Config cross-reference"
INCOMPLETE_MODEL = "> **Incomplete model.** No reader file for: {apps}"
UNKNOWN_NOT_DEAD = "> Their settings are reported as UNKNOWN, never as dead."
CULL_HEADING = "## App settings not consumed by code or platform (cull candidates)"
APP_HEADING = "### {app}"
CULL_ROW = "- `{name}` ({kind})"
KV_REF_KIND = "KV ref -> {secret}"
LITERAL_KIND = "literal (len {length})"
SECRETS_HEADING = "## Secret store entries vs live references"
SECRETS_TABLE = ("| Secret | Referenced by | Expires |", "|---|---|---|")
SECRET_ROW = "| {name} | {shown} | {expires} |"
SETTING_REFERENCE = "{app}:{name}"
FILE_REFERENCE = "{label}:{where}"
POINTER_STEP = "/{step}"
ORPHAN = "**ORPHAN - no live reference**"
NO_EXPIRY = "(none set)"
DANGLING = "**References to NON-EXISTENT secrets:** {secrets}"
NO_EXPIRY_COUNT = "{count} of {total} secrets have no expiry set (no rotation forcing function)."
DUPLICATES_HEADING = "## Duplicate value groups (same SHA-256 in 2+ sources)"
DUPLICATE_ROW = "- [{tag}] ({count}x) {members}"
MEMBER = "{source}/{name}"
GITHUB_HEADING = "## GitHub secrets and variables no workflow reads (cull candidates)"
NO_REPO_MODEL = "> No reader file for {repo}: its {count} item(s) are UNKNOWN, never dead."
GITHUB_ROW = "- **{repo}** {kind} `{name}`"
ALL_READ = "None: every GitHub secret and variable is read by a workflow in its repo."
COVERAGE_HEADING = "## Coverage"
COVERAGE_SETTINGS = "- app settings rows: {rows} ({unknown} in apps with no reader model)"
COVERAGE_SECRETS = "- secret store entries: {count}"
COVERAGE_GITHUB = "- github vars: {variables}, github secrets: {secrets}"
COVERAGE_LOCAL = "- local file entries: {count}"
COVERAGE_INCOMPLETE = "**Coverage incomplete** - build reader models for the missing apps before culling."
NO_SETTINGS = "no appsettings-classified.json in {folder}"
WRITTEN = "written {path}"
NO_SETTINGS_EXIT = 2

DUMP_DIR = "dump_dir"
READERS = "--readers"
MAP = "--map"
APP_PREFIX = "--app-prefix"
REFERENCE_FILE = "--reference-file"
OUT = "--out"


class ConfigFiles(ListedTextFiles, PathChecks, FolderChecks, Protocol):
    def write_bytes(self, path: str, data: bytes) -> None: ...


def load(path: str, default: Any, files: ConfigFiles) -> Any:
    if not files.exists(path):
        return default
    return json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))


def is_platform(name: str) -> bool:
    return name.startswith(PLATFORM_PREFIXES)


def consumed_keys(readers_doc: dict[str, Any] | None) -> set[str]:
    keys = set(readers_doc or {})
    return keys | {key.replace(KEY_SEPARATOR, SECTION_SEPARATOR) for key in keys}


def consumes(setting_name: str, keys: set[str]) -> bool:
    if setting_name in keys:
        return True
    if SECTION_SEPARATOR in setting_name and plain_words.before(setting_name, SECTION_SEPARATOR) in keys:
        return True
    head, separator, index = setting_name.rpartition(SECTION_SEPARATOR)
    return bool(separator) and index.isdigit() and head in keys


def reader_keys(
    readers_dir: str, app: str, overrides: dict[str, str], prefix: str | None, files: ConfigFiles
) -> set[str] | None:
    stem = overrides.get(app, app)
    candidates = (stem, stem.removeprefix(prefix) if prefix else stem, app)
    for candidate in candidates:
        path = os.path.join(readers_dir, candidate + session_home.JSON_SUFFIX)
        if files.exists(path):
            return consumed_keys(load(path, {}, files))
    return None


def model_warning(missing_models: list[str]) -> list[str]:
    if not missing_models:
        return []
    return text_lines.paragraphs([INCOMPLETE_MODEL.format(apps=LIST_SEPARATOR.join(missing_models)), UNKNOWN_NOT_DEAD])


def setting_kind(setting: dict[str, Any]) -> str:
    if setting[KIND] == KV_REF:
        return KV_REF_KIND.format(secret=setting[KV_SECRET])
    return LITERAL_KIND.format(length=setting.get(LENGTH))


NONE_UNKNOWN = 0
FIRST_INDEX = 0


def cull_section(apps: list[str], settings: Rows, readers: dict[str, set[str]]) -> tuple[list[str], int]:
    blocks, unknown = [[CULL_HEADING]], NONE_UNKNOWN
    for app in apps:
        rows = [setting for setting in settings if setting[APP] == app]
        if app not in readers:
            unknown += len(rows)
            continue
        extras = [row for row in rows if not is_platform(row[NAME]) and not consumes(row[NAME], readers[app])]
        if extras:
            blocks.append(
                [
                    APP_HEADING.format(app=app),
                    *(CULL_ROW.format(name=row[NAME], kind=setting_kind(row)) for row in extras),
                ]
            )
    return text_lines.paragraphs(*blocks), unknown


def json_pointer(steps: tuple[str | int, ...]) -> str:
    return "".join(POINTER_STEP.format(step=step) for step in steps)


def file_references(paths: list[str], files: ConfigFiles) -> dict[str, list[str]]:
    found: dict[str, list[str]] = defaultdict(list)

    def walk(node: Any, steps: tuple[str | int, ...], label: str) -> None:
        if isinstance(node, dict):
            if isinstance(node.get(KEY_VAULT), str):
                found[node[KEY_VAULT]].append(FILE_REFERENCE.format(label=label, where=json_pointer(steps)))
            for key, value in node.items():
                walk(value, (*steps, key), label)
        elif isinstance(node, list):
            for index, value in enumerate(node, FIRST_INDEX):
                walk(value, (*steps, index), label)

    for path in paths:
        walk(load(path, {}, files), (), os.path.basename(path))
    return found


def secret_store_section(settings: Rows, secrets: Rows, extra: dict[str, list[str]] | None = None) -> list[str]:
    if not secrets:
        return []
    referenced: dict[str, list[str]] = defaultdict(list)
    for setting in settings:
        if setting[KIND] == KV_REF and setting.get(KV_SECRET):
            referenced[setting[KV_SECRET]].append(SETTING_REFERENCE.format(app=setting[APP], name=setting[NAME]))
    for secret, places in (extra or {}).items():
        referenced[secret].extend(places)
    table = list(SECRETS_TABLE)
    for entry in sorted(secrets, key=lambda item: item[NAME]):
        references = referenced.get(entry[NAME], [])
        shown = REFERENCE_SEPARATOR.join(references) if references else ORPHAN
        table.append(SECRET_ROW.format(name=entry[NAME], shown=shown, expires=entry.get(EXPIRES) or NO_EXPIRY))
    dangling = sorted(set(referenced) - {entry[NAME] for entry in secrets})
    no_expiry = [entry[NAME] for entry in secrets if not entry.get(EXPIRES)]
    return text_lines.paragraphs(
        [SECRETS_HEADING],
        table,
        [DANGLING.format(secrets=LIST_SEPARATOR.join(dangling))] if dangling else [],
        [NO_EXPIRY_COUNT.format(count=len(no_expiry), total=len(secrets))] if no_expiry else [],
    )


def duplicate_tag(value_hash: str, members: list[tuple[str, str]], secret_hashes: set[str]) -> str:
    if value_hash in secret_hashes:
        return SENSITIVE
    names = {name for _, name in members}
    benign = all(any(hint in name.lower() for hint in BENIGN_HINTS) for name in names)
    return EXPECTED if benign else REVIEW


def duplicate_section(settings: Rows, secrets: Rows, github_vars: Rows, local: Rows) -> list[str]:
    groups: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for entry in secrets:
        groups[entry[HASH]].append((SECRET_STORE, entry[NAME]))
    for setting in settings:
        if setting[KIND] == LITERAL and setting.get(HASH):
            groups[setting[HASH]].append((setting[APP], setting[NAME]))
    for variable in github_vars:
        groups[variable[HASH]].append((GITHUB_SOURCE.format(repo=variable[REPO]), variable[NAME]))
    for entry in local:
        groups[entry[HASH]].append((entry[FILE], entry[KEY]))
    secret_hashes = {entry[HASH] for entry in secrets}
    rows: list[str] = []
    for value_hash, members in sorted(groups.items(), key=lambda group: len(group[MEMBERS_PART]), reverse=True):
        if len(members) >= DUPLICATE_SOURCES and len({source for source, _ in members}) >= DUPLICATE_SOURCES:
            shown = LIST_SEPARATOR.join(MEMBER.format(source=source, name=name) for source, name in sorted(members))
            tag = duplicate_tag(value_hash, members, secret_hashes)
            rows.append(DUPLICATE_ROW.format(tag=tag, count=len(members), members=shown))
    return text_lines.paragraphs([DUPLICATES_HEADING], rows)


def repo_models(readers_dir: str, repos: set[str], files: ConfigFiles) -> dict[str, dict[str, Any] | None]:
    names = {name.lower(): name for name in files.list_dir(readers_dir)} if files.is_dir(readers_dir) else {}
    models: dict[str, dict[str, Any] | None] = {}
    for repo in repos:
        found = names.get(plain_words.after_last(repo, OWNER_SEPARATOR).lower() + session_home.JSON_SUFFIX)
        models[repo] = load(os.path.join(readers_dir, found), {}, files) if found else None
    return models


def workflow_reads(model: dict[str, Any], name: str, mechanism: str) -> bool:
    entry = model.get(name)
    return isinstance(entry, dict) and mechanism in (entry.get(MECHANISMS) or [])


def github_section(github_secrets: Rows, github_vars: Rows, models: dict[str, dict[str, Any] | None]) -> list[str]:
    if not (github_secrets or github_vars):
        return []
    body: list[str] = []
    unread: list[str] = []
    for repo in sorted({item[REPO] for item in [*github_secrets, *github_vars]}):
        model = models.get(repo)
        items = [(SECRET_ITEM, item[NAME], WORKFLOW_SECRET) for item in github_secrets if item[REPO] == repo]
        items += [(VAR_ITEM, item[NAME], WORKFLOW_VAR) for item in github_vars if item[REPO] == repo]
        if model is None:
            body.append(NO_REPO_MODEL.format(repo=repo, count=len(items)))
            continue
        unread += [
            GITHUB_ROW.format(repo=repo, kind=kind, name=name)
            for kind, name, how in items
            if not workflow_reads(model, name, how)
        ]
    return text_lines.paragraphs([GITHUB_HEADING], [*body, *(unread or [ALL_READ])])


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DUMP_DIR)
    found.add_argument(READERS, required=True, help=READERS_HELP)
    found.add_argument(
        MAP,
        action=argparse_words.APPEND,
        default=[],
        metavar=MAP_METAVAR,
        help=MAP_HELP,
    )
    found.add_argument(APP_PREFIX, help=APP_PREFIX_HELP)
    found.add_argument(
        REFERENCE_FILE,
        action=argparse_words.APPEND,
        default=[],
        metavar=FILE_METAVAR,
        help=REFERENCE_FILE_HELP,
    )
    found.add_argument(OUT, help=OUT_HELP)
    return found


def report(options: argparse.Namespace, settings: Rows, files: ConfigFiles) -> list[str]:
    secrets = load(os.path.join(options.dump_dir, SECRETS_FILE), [], files)
    github_vars = load(os.path.join(options.dump_dir, GITHUB_VARS_FILE), [], files)
    github_secrets = load(os.path.join(options.dump_dir, GITHUB_SECRETS_FILE), [], files)
    local = load(os.path.join(options.dump_dir, LOCAL_FILE), [], files)
    pairs = [pair.partition(MAP_SEPARATOR) for pair in options.map if MAP_SEPARATOR in pair]
    overrides = {app: stem for app, _, stem in pairs}
    apps = sorted({setting[APP] for setting in settings})
    readers = {
        app: keys
        for app in apps
        if (keys := reader_keys(options.readers, app, overrides, options.app_prefix, files)) is not None
    }
    cull, unknown = cull_section(apps, settings, readers)
    repos = {item[REPO] for item in [*github_secrets, *github_vars]}
    coverage = [
        COVERAGE_SETTINGS.format(rows=len(settings), unknown=unknown),
        COVERAGE_SECRETS.format(count=len(secrets)),
        COVERAGE_GITHUB.format(variables=len(github_vars), secrets=len(github_secrets)),
        COVERAGE_LOCAL.format(count=len(local)),
    ]
    return [
        TITLE,
        *model_warning([app for app in apps if app not in readers]),
        *cull,
        *secret_store_section(settings, secrets, file_references(options.reference_file, files)),
        *duplicate_section(settings, secrets, github_vars, local),
        *github_section(github_secrets, github_vars, repo_models(options.readers, repos, files)),
        *text_lines.paragraphs([COVERAGE_HEADING], coverage, [COVERAGE_INCOMPLETE] if unknown else []),
    ]


def run(options: argparse.Namespace, files: ConfigFiles) -> tuple[int, list[str]]:
    settings = load(os.path.join(options.dump_dir, SETTINGS_FILE), [], files)
    if not settings:
        return NO_SETTINGS_EXIT, [NO_SETTINGS.format(folder=options.dump_dir)]
    paragraphs = report(options, settings, files)
    if options.out:
        files.write_bytes(options.out, text_lines.printed(paragraphs).encode())
        return exit_codes.SUCCEEDED, [WRITTEN.format(path=options.out)]
    return exit_codes.SUCCEEDED, paragraphs
