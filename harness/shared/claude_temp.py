import os
import re
from collections.abc import Mapping

from harness.ports import FixtureRemoval, PathProbes, RecordListing, TreeRemoval
from harness.shared import claude_code_protocol, deferred_pattern, env_names, os_names, sha256_digest
from harness.shared.adapter_set import Adapters

NOT_KEY_CHARACTER = r"[^a-z0-9]"
KEY_FILL = "-"
PATH_ENDS = "\\/"
PERCENT_GROUP = "percent"
BRACED_GROUP = "braced"
BARE_GROUP = "bare"

AUDITS = "audits"
SCRATCH = "scratch"
CLAUDE_STOP_HOOK = "claude-stop-hook"
INDEX_STORES = "transcript-store"
STORE_SUFFIX = ".sqlite"
GATE_CADENCE_CACHE = "gate-cadence-cache"
CACHE_KEY_DIGITS = sha256_digest.HEX_DIGITS
RE_CACHE_KEY = deferred_pattern.deferred(lambda: re.compile(rf"[0-9a-f]{{{CACHE_KEY_DIGITS}}}"))
SHELL_UNTOUCHED_FOLDERS = (CLAUDE_STOP_HOOK, INDEX_STORES)
GATE_STATE_FOLDER = "gate-state"
GATE_TREES = "gate-trees"
GATE_SLOT_RECORD = "gate-slot.json"
GATE_SLOT_LOCK = "gate-slot.lock"
GATE_SLOT_ACQUIRED_AT = "acquiredAt"
GATE_SLOT_OWNER = "owner"
GATE_QUEUE_RECORD = "gate-queue.json"
GATE_QUEUE_SESSION = "sessionId"
GATE_QUEUE_REPO = "repo"
GATE_QUEUE_JOINED_AT = "joinedAt"
AUDIT_VERDICTS = "verdicts.jsonl"
MESSAGES_JSONL = "messages.jsonl"
DECISIONS_LOG = "decisions.log"
WORK_PRODUCTS = "work-products"
EVENTS_SUFFIX = ".events.jsonl"
STANDING_SUFFIX = ".standing.json"
PARKING_LOT = "parking-lot"
SESSION_AUDIT = "session-audit"
CLAUDE = "claude"
RECORDS = "records"
TEMP_FOLDER = "Temp"
QUARANTINE_FOLDER = "claude-hooks.quarantine"
GATE_STATE_ROOT = "GATE_STATE_ROOT"
FIXTURE_LEFT = "fixture teardown left {path}"

CLAUDE_FOLDER = ".claude"
EXTENDED_PREFIX = "\\\\?\\"
EXTENDED_UNC_PREFIX = "\\\\?\\UNC\\"
UNC_PREFIX = "\\\\"
LONG_PATH_THRESHOLD = 240


def long_path_with(path: str, files: PathProbes, platform: str = os.name) -> str:
    if platform != os_names.WINDOWS:
        return path
    head = path
    missing: list[str] = []
    while not files.exists(head):
        parent, name = os.path.split(head)
        if not name or parent == head:
            return path
        missing.append(name)
        head = parent
    expanded = files.long_name(head)
    return os.path.join(expanded, *reversed(missing)) if missing else expanded


def temp_root_in(environ: Mapping[str, str], files: PathProbes, platform: str = os.name) -> str:
    named = environ.get(env_names.CLAUDE_CODE_TMPDIR) or environ.get(env_names.TEMP) or files.temp_dir()
    return long_path_with(named, files, platform)


def scratch_root_in(environ: Mapping[str, str], files: PathProbes, platform: str = os.name) -> str:
    return os.path.join(temp_root_in(environ, files, platform), CLAUDE)


def account_temp_in(path: str, environ: Mapping[str, str], files: PathProbes, platform: str = os.name) -> bool:
    local = environ.get(env_names.LOCALAPPDATA)
    if not local or not path:
        return False
    base = os.path.normcase(long_path_with(os.path.join(local, TEMP_FOLDER), files, platform)).rstrip("\\/")
    full = os.path.normcase(long_path_with(os.path.abspath(path), files, platform)).rstrip("\\/")
    return full == base or (os.path.dirname(full) == base and os.path.basename(full).isdigit())


def account_root_in(environ: Mapping[str, str], files: PathProbes, platform: str = os.name) -> str:
    local = environ.get(env_names.LOCALAPPDATA)
    if not local or not account_temp_in(temp_root_in(environ, files, platform), environ, files, platform):
        return scratch_root_in(environ, files, platform)
    return os.path.join(long_path_with(os.path.join(local, TEMP_FOLDER), files, platform), CLAUDE)


def gate_slot_root_in(environ: Mapping[str, str], files: PathProbes, platform: str = os.name) -> str:
    named = environ.get(GATE_STATE_ROOT)
    if named:
        return long_path_with(os.path.abspath(named), files, platform)
    local = environ.get(env_names.LOCALAPPDATA)
    base = os.path.join(local, TEMP_FOLDER) if local else files.temp_dir()
    return os.path.join(long_path_with(base, files, platform), GATE_STATE_FOLDER)


def stop_hook_state_under(account: str) -> str:
    return os.path.join(account, CLAUDE_STOP_HOOK)


def index_stores_under(account: str) -> str:
    return os.path.join(account, INDEX_STORES)


def quarantine_under(account: str) -> str:
    return os.path.join(account, QUARANTINE_FOLDER)


def audits_under(account: str) -> str:
    return os.path.join(account, AUDITS)


def gate_trees_under(account: str) -> str:
    return os.path.join(account, GATE_TREES)


def gate_records_under_root(gates: str) -> str:
    return os.path.join(gates, RECORDS)


def key_of(full: str) -> str:
    return re.sub(NOT_KEY_CHARACTER, KEY_FILL, full.rstrip(PATH_ENDS).lower())


def checkout_key_with(checkout: str, files: PathProbes, platform: str = os.name) -> str:
    return key_of(long_path_with(os.path.abspath(checkout), files, platform))


def records_of_checkouts_inside(folder: str, records: str, files: RecordListing, platform: str = os.name) -> list[str]:
    prefix = checkout_key_with(folder, files, platform) + "-"
    names = files.list_dir(records) if files.is_dir(records) else []
    return [os.path.join(records, name) for name in names if name.startswith(prefix)]


def extended_length_path(path: str) -> str:
    absolute = os.path.abspath(path)
    if absolute.startswith(EXTENDED_PREFIX):
        return absolute
    if absolute.startswith(UNC_PREFIX):
        return EXTENDED_UNC_PREFIX + absolute[len(UNC_PREFIX) :]
    return EXTENDED_PREFIX + absolute


def long_path_form(path: str, platform: str = os.name) -> str:
    if platform != os_names.WINDOWS or len(path) < LONG_PATH_THRESHOLD:
        return path
    return extended_length_path(path)


def remove_tree_with(path: str, files: TreeRemoval, platform: str = os.name) -> list[str]:
    windows = platform == os_names.WINDOWS
    spelled = extended_length_path(path) if windows else path
    if not files.entry_exists(spelled):
        return []
    try:
        if windows:
            remove_posix(spelled, files)
        else:
            files.remove_tree(spelled)
    except OSError:
        pass
    if not files.entry_exists(spelled):
        return []
    return [*files.files_under(spelled), path]


def remove_posix(path: str, files: TreeRemoval) -> None:
    spelled = extended_length_path(path)
    if files.is_dir(spelled) and not files.is_link(spelled) and not files.is_junction(spelled):
        for entry, real_folder in files.subfolders_and_files(spelled):
            try:
                if real_folder:
                    remove_posix(entry, files)
                else:
                    files.unlink_posix(extended_length_path(entry))
            except OSError:
                continue
    files.unlink_posix(spelled)


HOME_MARK = "~"
HOME_PREFIXES = (HOME_MARK + "/", HOME_MARK + "\\")
RE_VARIABLE = deferred_pattern.deferred(
    lambda: re.compile(r"%(?P<percent>[^%]+)%|\$\{(?P<braced>[^}]+)\}|\$(?P<bare>\w+)")
)


def home_named(environ: Mapping[str, str]) -> str | None:
    return environ.get(env_names.USERPROFILE) or environ.get(env_names.HOME) or None


def home_in(environ: Mapping[str, str]) -> str:
    return home_named(environ) or HOME_MARK


def config_folder(environ: Mapping[str, str], home: str | None = None) -> str:
    return environ.get(claude_code_protocol.CONFIG_DIR_ENV) or os.path.join(home or home_in(environ), CLAUDE_FOLDER)


def expand_in(path: str, environ: Mapping[str, str]) -> str:
    if path == HOME_MARK or path.startswith(HOME_PREFIXES):
        path = home_in(environ) + path[len(HOME_MARK) :]
    return RE_VARIABLE.sub(
        lambda found: environ.get(found[PERCENT_GROUP] or found[BRACED_GROUP] or found[BARE_GROUP], found.group()), path
    )


def temp_root_of(adapters: Adapters) -> str:
    return temp_root_in(adapters.environ, adapters.files)


def scratch_root_of(adapters: Adapters) -> str:
    return scratch_root_in(adapters.environ, adapters.files)


def account_root_of(adapters: Adapters) -> str:
    return account_root_in(adapters.environ, adapters.files)


def stop_hook_state_root_of(adapters: Adapters) -> str:
    return stop_hook_state_under(account_root_of(adapters))


def index_stores_root_of(adapters: Adapters) -> str:
    return index_stores_under(account_root_of(adapters))


def quarantine_root_of(adapters: Adapters) -> str:
    return quarantine_under(account_root_of(adapters))


def audits_root_of(adapters: Adapters) -> str:
    return audits_under(account_root_of(adapters))


def gate_slot_root_of(adapters: Adapters) -> str:
    return gate_slot_root_in(adapters.environ, adapters.files)


def gate_records_root_of(adapters: Adapters) -> str:
    return gate_records_under_root(gate_slot_root_of(adapters))


def gate_records_dir_of(checkout: str, adapters: Adapters) -> str:
    return os.path.join(gate_records_root_of(adapters), checkout_key_with(checkout, adapters.files))


def scratch_dir_of(adapters: Adapters) -> str:
    folder = scratch_root_of(adapters)
    adapters.files.make_dirs(folder)
    return folder


def remove_fixture_tree_with(path: str, files: FixtureRemoval) -> None:
    if files.exists(path):
        files.remove_tree(path)
    if files.exists(path):
        raise OSError(FIXTURE_LEFT.format(path=path))
