import functools
import json
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, NamedTuple, Protocol

from harness import ports
from harness.hooks import declaration, declaration_fields, parking_lot_commits, session_name_check
from harness.ports import ErrorRecorder
from harness.shared import (
    allowed_paths,
    claude_temp,
    gate_status,
    json_fields,
    messages,
    plain_words,
    session_home,
    workspace_names,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

SCRIPT_PATH_GROUP = "path"
NEVER_REMEMBERED = 0.0

type Record = dict[str, Any]

SEEN_SUFFIX = ".seen"
PUBLISHED_SUFFIX = ".published"
WAITERS_FILE = "gate-waiters.json"
STOP_WAITS_FOLDER = "stop-waits"
TOLD_FILE = "verdicts.told"
GATE_QUEUE_FILE = "gate-queue.json"
MEMO_FOLDER = "card-owed"
LAUNCHES_FOLDER = "card-launches"
WITNESS_FOLDER = "card-witnesses"
MEMO_SECONDS = 60

FINISHED_FIELDS = (
    gate_status.COMPLETEDAT,
    gate_status.FIELD_VERDICT,
    gate_status.SESSION,
    gate_status.PID,
    gate_status.MACHINE,
)
RED_VERDICTS = (gate_status.VERDICT_FAILED, gate_status.VERDICT_DRIFTED)


STAMP = "stamp"
WAIT_PEER = "peer"
WAIT_FILES = "files"
WAIT_AT = "at"
STOP_WAITER = "waiter"
STOP_PEERS = "peers"
QUEUE_SESSION = "sessionId"
QUEUE_REPO = "repo"
NEWEST_REPO = "repo"
CHECKOUT = "checkout"
MEMO_AT = "at"
MEMO_RECORDS = "records"
MEMO_FINGERPRINT = "fingerprint"
MEMO_OWED = "owed"
WITNESS_HEAD = "head"
WITNESS_FILE = "file"

VERDICT_OWED = messages.Message(
    "card_owed.VERDICT_OWED",
    "session {waiter} waits on you and was never told your gate finished {verdict} at {at}; SendMessage it at "
    "{address}, saying the verdict, that your gate released the slot and what you do next (one message pays every "
    "line here naming that session)",
)
DRIFTED_LINE = messages.Message(
    "card_owed.DRIFTED_LINE",
    "your {repo} gate finished DRIFTED at {at}: an input changed while it ran, so no step failed; run the {repo} "
    "gate again once nothing is editing it",
)
RED_LINE = messages.Message(
    "card_owed.RED_LINE",
    "your {repo} gate finished {verdict} at {at} and no {repo} item is open to fix it; declare one per failing "
    "step with declaration_cli.py add",
)
REFRESH = messages.Message(
    "card_owed.REFRESH",
    'run parking_lot.py commit {repo} with its message file --checkout "{checkout}", then take the page step it '
    "prints for commits/{key}",
)
STALE_LINE = messages.Message(
    "card_owed.STALE_LINE",
    "{key}: its gate finished a run the card does not show; {refresh}",
)
RUNNING_UNSHOWN_LINE = messages.Message(
    "card_owed.RUNNING_UNSHOWN_LINE",
    "{key}: a gate is running on its checkout and the card does not show it; {refresh}",
)
NOT_THERE_LINE = messages.Message(
    "card_owed.NOT_THERE_LINE",
    "{key}: the card shows a gate running and none is; {refresh}",
)
EDITED_LINE = messages.Message(
    "card_owed.EDITED_LINE",
    "{key}: an edit followed this card while it read ready to commit; run parking_lot.py commit {repo} with its "
    "message file, then take the page step it prints for commits/{key}, so the page stops offering an ungated tree",
)
EDITING_LINE = messages.Message(
    "card_owed.EDITING_LINE",
    "{key}: an item of {repo} is being edited while the card reads ready to commit; {refresh}",
)
UNPUBLISHED_LINE = messages.Message(
    "card_owed.UNPUBLISHED_LINE",
    "{key}: the operator cannot see this card yet; its page step is owed: db_write set {card}.json on commits/{key}, "
    "or parking_lot.py show in a session with a record, which writes the card there",
)
LANDED_LINE = messages.Message(
    "card_owed.LANDED_LINE",
    "{key}: its checkout holds no uncommitted file, so the change this card shows has landed; run parking_lot.py "
    "committed {repo}, then take the page step it prints for commits/{key}",
)
SET_ASIDE_LINE = messages.Message(
    "card_owed.SET_ASIDE_LINE",
    "{key}: its checkout holds no uncommitted file only because your work is set aside under {ref}, so nothing "
    'has landed; restore it with git -C "{checkout}" stash apply {ref} and resolve any conflict, then git -C '
    '"{checkout}" update-ref -d {ref}',
)
LAUNCH_REFUSAL = messages.Message(
    "card_owed.LAUNCH_REFUSAL",
    "Blocked: the page must show this gate starting before it runs, since the operator reads only the page and its "
    "card {key} would read as before while the gate decides. Run parking_lot.py commit {repo} with its message "
    'file --checkout "{checkout}" --gate-starting, take the page step it prints for commits/{key}, then launch the '
    "gate.",
)
EDIT_REFUSAL = messages.Message(
    "card_owed.EDIT_REFUSAL",
    "Blocked: the page shows card {key} as ready to commit, and this edit would change that tree while the "
    "operator reads it as ready. Declare the item this edit serves (declaration_cli.py add {repo} ...), run "
    'parking_lot.py commit {repo} with its message file --checkout "{checkout}", take the page step it prints for '
    "commits/{key}, then make the edit.",
)
LINE_MESSAGES = {
    message.key: message
    for message in (
        VERDICT_OWED,
        DRIFTED_LINE,
        RED_LINE,
        REFRESH,
        STALE_LINE,
        RUNNING_UNSHOWN_LINE,
        NOT_THERE_LINE,
        EDITED_LINE,
        EDITING_LINE,
        UNPUBLISHED_LINE,
        LANDED_LINE,
        SET_ASIDE_LINE,
    )
}


class CardFiles(ports.RecordFolders, Protocol):
    def stamp(self, path: str) -> tuple[int, int] | None: ...

    def list_stamps(self, path: str) -> list[tuple[str, int, int]]: ...

    def modified(self, path: str) -> float: ...


class Cards(NamedTuple):
    files: CardFiles
    commits_dir: Callable[[str], str]
    held_messages: Callable[[str], list[tuple[str, Record]]]
    items_in_flight: Callable[[str], dict[str, list[str]]]
    repos_with_open_items: Callable[[str], set[str]]
    head: Callable[[str], str | None]
    uncommitted: Callable[[str], list[str]]
    set_aside: Callable[[str, str], bool]
    record_path: Callable[[str, str], str]
    read_record: Callable[[str, str], Record | None]
    run_is_gone: Callable[[Record], bool]
    declaration_path: Callable[[str], str]
    read_view: Callable[[str], Record | None]
    events: Callable[[str], list[Record]]
    starting: Callable[[str, str], list[str]]
    launch_watch: Callable[[str], list[str]]
    peer_wait_max: Callable[[], float | None]
    addresses: Callable[[str], dict[str, str]]
    gate_slot_root: str
    account_root: str
    clock: Callable[[], float]
    record_error: ErrorRecorder


def read_text(path: str, files: CardFiles) -> str | None:
    try:
        return files.read_text(path).strip()
    except OSError:
        return None


def read_json(path: str, files: CardFiles) -> Any:
    try:
        return json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return None


def write(path: str, text: str, cards: Cards) -> None:
    try:
        cards.files.make_dirs(os.path.dirname(path))
        cards.files.write_text(path, text)
    except OSError as hook_error:
        cards.record_error(hook_error)


def write_json(path: str, value: Any, cards: Cards) -> None:
    write(path, json.dumps(value), cards)


def stamp_of(path: str, files: CardFiles) -> list[int] | None:
    found = files.stamp(path)
    return list(found) if found is not None else None


def record_finish(repo: str, checkout: str, seen_path: str, cards: Cards) -> Record | None:
    stamp = stamp_of(cards.record_path(repo, checkout), cards.files)
    if stamp is None:
        return None
    seen = read_json(seen_path, cards.files)
    if isinstance(seen, dict) and seen.get(STAMP) == stamp and all(name in seen for name in FINISHED_FIELDS):
        return {name: seen.get(name) for name in FINISHED_FIELDS}
    record = cards.read_record(repo, checkout)
    if record is None:
        return None
    finish = {name: record.get(name) for name in FINISHED_FIELDS}
    write_json(seen_path, {STAMP: stamp, **finish}, cards)
    return finish


def stale(entry: Record, finish: Record | None, session_id: str) -> bool:
    if finish is None or not finish.get(gate_status.COMPLETEDAT):
        return False
    own = finish.get(gate_status.SESSION) == session_id
    shown = (finish.get(gate_status.COMPLETEDAT), finish.get(gate_status.FIELD_VERDICT)) if own else (None, None)
    return shown != (entry.get(parking_lot_commits.GATECOMPLETEDAT), entry.get(parking_lot_commits.GATE_VERDICT))


def waiters_path(cards: Cards) -> str:
    return os.path.join(cards.gate_slot_root, WAITERS_FILE)


def wait_rows(cards: Cards) -> Record:
    rows = read_json(waiters_path(cards), cards.files)
    return rows if isinstance(rows, dict) else {}


def register_wait(waiter: str, peer: str, named: list[str], cards: Cards | Adapters) -> None:
    cards = built(cards, process_cards)
    rows = wait_rows(cards)
    rows[waiter] = {WAIT_PEER: peer, WAIT_FILES: sorted(named), WAIT_AT: cards.clock()}
    write_json(waiters_path(cards), rows, cards)


def clear_wait(waiter: str, cards: Cards | Adapters) -> None:
    cards = built(cards, process_cards)
    rows = wait_rows(cards)
    if rows.pop(waiter, None) is not None:
        write_json(waiters_path(cards), rows, cards)


def waiters_of(session_id: str, cards: Cards) -> list[str]:
    max_age = cards.peer_wait_max()
    if max_age is None:
        return []
    moment = cards.clock()
    return sorted(
        waiter
        for waiter, row in wait_rows(cards).items()
        if isinstance(row, dict)
        and row.get(WAIT_PEER) == session_id
        and isinstance(row.get(WAIT_AT), (int, float))
        and moment - float(row[WAIT_AT]) <= max_age
    )


def queue_path(cards: Cards) -> str:
    return os.path.join(cards.gate_slot_root, GATE_QUEUE_FILE)


def queue_entries(cards: Cards) -> list[Any]:
    entries = read_json(queue_path(cards), cards.files)
    return entries if isinstance(entries, list) else [entries]


def stop_waits_folder(cards: Cards) -> str:
    return os.path.join(cards.gate_slot_root, STOP_WAITS_FOLDER)


def listed(folder: str, cards: Cards) -> list[tuple[str, int, int]]:
    try:
        return cards.files.list_stamps(folder)
    except OSError:
        return []


def note_stop(waiter: str, peers: Sequence[str], cards: Cards | Adapters) -> None:
    cards = built(cards, process_cards)
    path = os.path.join(stop_waits_folder(cards), waiter + session_home.JSON_SUFFIX)
    held = json_fields.mapping(read_json(path, cards.files), STOP_PEERS)
    at = datetime.fromtimestamp(cards.clock(), UTC).isoformat()
    waited = {peer: json_fields.text(held, peer) or at for peer in sorted(peers)}
    if waited != held:
        write_json(path, {STOP_WAITER: waiter, STOP_PEERS: waited}, cards)


def waited_before(at: datetime | None, finished: datetime | None) -> bool:
    return at is None or finished is None or at <= finished


def queued_waiters(finished: datetime | None, cards: Cards) -> set[str]:
    return {
        waiter
        for entry in queue_entries(cards)
        for waiter in (json_fields.text(entry, QUEUE_SESSION),)
        if waiter
        and waited_before(
            declaration.parse_at(json_fields.text(entry, claude_temp.GATE_QUEUE_JOINED_AT)),
            finished,
        )
    }


def stopped_waiters(session_id: str, finished: datetime | None, cards: Cards) -> set[str]:
    folder = stop_waits_folder(cards)
    rows = [read_json(os.path.join(folder, name), cards.files) for name, _, _ in listed(folder, cards)]
    return {
        waiter
        for row in rows
        for waiter, waited in ((json_fields.text(row, STOP_WAITER), json_fields.mapping(row, STOP_PEERS)),)
        if waiter
        and session_id in waited
        and waited_before(declaration.parse_at(json_fields.text(waited, session_id)), finished)
    }


def waiting_on(session_id: str, completed_at: object, cards: Cards) -> list[str]:
    finished = declaration.parse_at(completed_at)
    waiters = {
        *waiters_of(session_id, cards),
        *queued_waiters(finished, cards),
        *stopped_waiters(session_id, finished, cards),
    }
    return sorted(waiters - {session_id})


def told_path(session_id: str, cards: Cards) -> str:
    return os.path.join(cards.commits_dir(session_id), TOLD_FILE)


def told_rows(session_id: str, cards: Cards) -> Record:
    told = read_json(told_path(session_id, cards), cards.files)
    return told if isinstance(told, dict) else {}


def verdict_owed(session_id: str, newest: Record | None, cards: Cards) -> list[messages.Text]:
    if newest is None:
        return []
    told, completed = told_rows(session_id, cards), newest.get(gate_status.COMPLETEDAT)
    untold = [waiter for waiter in waiting_on(session_id, completed, cards) if told.get(waiter) != completed]
    addresses = cards.addresses(session_id) if untold else {}
    return [
        messages.text(
            VERDICT_OWED,
            waiter=waiter,
            verdict=newest.get(gate_status.FIELD_VERDICT),
            at=completed,
            address=addresses[waiter],
        )
        for waiter in untold
        if waiter in addresses
    ]


def untold_waiters(lines: Sequence[messages.Text]) -> list[messages.Text]:
    return [line for line in lines if messages.holds(line, VERDICT_OWED)]


def stamp_told(
    session_id: str, recipient: str, transcript: handle.Session, newest_at: str, cards: Cards | Adapters
) -> None:
    cards = built(cards, process_cards)
    told = told_rows(session_id, cards)
    target = recipient.lower()
    registered = [
        (entry.get(protocol.REGISTRY_SESSION_ID), socket.lower() if socket else None)
        for entry in session_name_check.registry_entries(session.registry_folder(transcript), cards.files)
        for socket in (json_fields.text(entry, protocol.REGISTRY_SOCKET),)
    ]
    for waiter in waiting_on(session_id, newest_at, cards):
        if any(found == waiter and socket and socket in target for found, socket in registered):
            told[waiter] = newest_at
    write_json(told_path(session_id, cards), told, cards)


def newest_own_verdict(session_id: str, cards: Cards | Adapters) -> Record | None:
    cards = built(cards, process_cards)
    folder = cards.commits_dir(session_id)
    newest: Record | None = None
    for key, entry in cards.held_messages(session_id):
        checkout = entry.get(parking_lot_commits.CHECKOUT)
        if not isinstance(checkout, str) or not checkout:
            continue
        repo = parking_lot_commits.key_repo(key, entry)
        finish = record_finish(repo, checkout, os.path.join(folder, key + SEEN_SUFFIX), cards)
        if (
            finish
            and finish.get(gate_status.SESSION) == session_id
            and finish.get(gate_status.COMPLETEDAT)
            and (newest is None or str(finish[gate_status.COMPLETEDAT]) > str(newest.get(gate_status.COMPLETEDAT)))
        ):
            newest = {**finish, NEWEST_REPO: repo, CHECKOUT: checkout}
    return newest


def fixed_since(session_id: str, repo: str, completed_at: object, cards: Cards) -> bool:
    finished = declaration.parse_at(completed_at)
    path = cards.declaration_path(session_id)
    shown = cards.read_view(path)
    if finished is None or shown is None:
        return False
    items = shown.get(declaration_fields.REPOS, {}).get(repo, [])
    done = {entry.get(declaration_fields.ID) for entry in items if entry.get(declaration_fields.DONE)}
    return any(
        event.get(declaration_fields.EVENT_COMMAND) == declaration.DONE_COMMAND
        and event.get(declaration_fields.ID) in done
        and (marked := declaration.parse_at(event.get(declaration_fields.EVENT_AT))) is not None
        and marked > finished
        for event in cards.events(path)
    )


def queued_for(session_id: str, repo: str, cards: Cards) -> bool:
    return any(
        json_fields.same_text(entry, QUEUE_SESSION, session_id) and json_fields.same_text(entry, QUEUE_REPO, repo)
        for entry in queue_entries(cards)
    )


def card_shows_running(session_id: str, checkout: str, cards: Cards) -> bool:
    for _, entry in cards.held_messages(session_id):
        held = entry.get(parking_lot_commits.CHECKOUT)
        if (
            entry.get(parking_lot_commits.GATESTATE) == gate_status.VERDICT_RUNNING
            and isinstance(held, str)
            and same_checkout(held, checkout)
        ):
            return True
    return False


def rerun_started(session_id: str, repo: str, checkout: str | None, watched: list[str], cards: Cards) -> bool:
    if queued_for(session_id, repo, cards):
        return True
    if checkout is None:
        return False
    if card_shows_running(session_id, checkout, cards):
        return True
    starting = cards.starting(session_id, checkout)
    watched.extend(starting or cards.launch_watch(session_id))
    return bool(starting)


def witness_path(session_id: str, cards: Cards) -> str:
    return os.path.join(cards.account_root, WITNESS_FOLDER, session_id + session_home.JSON_SUFFIX)


def witness_rows(session_id: str, cards: Cards) -> Record:
    rows = read_json(witness_path(session_id, cards), cards.files)
    return rows if isinstance(rows, dict) else {}


def still_uncommitted(session_id: str, checkout: str, head: str, cards: Cards) -> bool:
    row = json_fields.mapping(witness_rows(session_id, cards), checkout_key(checkout))
    path = json_fields.text(row, WITNESS_FILE)
    if path is None or not json_fields.same_text(row, WITNESS_HEAD, head):
        return False
    stamp = stamp_of(path, cards.files)
    return stamp is not None and stamp == row.get(STAMP)


def settled_stamp(path: str, before: float, cards: Cards) -> list[int] | None:
    stamp = stamp_of(path, cards.files)
    try:
        return stamp if stamp is not None and cards.files.modified(path) < before else None
    except OSError:
        return None


def keep_witness(session_id: str, checkout: str, head: str, found: Sequence[str], before: float, cards: Cards) -> None:
    for name in found:
        path = os.path.join(checkout, name)
        stamp = settled_stamp(path, before, cards)
        if stamp is not None:
            row = {WITNESS_HEAD: head, WITNESS_FILE: path, STAMP: stamp}
            rows = {**witness_rows(session_id, cards), checkout_key(checkout): row}
            write_json(witness_path(session_id, cards), rows, cards)
            return


def holds_uncommitted(session_id: str, checkout: str, cards: Cards) -> bool:
    head = cards.head(checkout)
    if head is not None and still_uncommitted(session_id, checkout, head, cards):
        return True
    before = cards.clock()
    found = cards.uncommitted(checkout)
    if head is not None:
        keep_witness(session_id, checkout, head, found, before, cards)
    return bool(found)


def nothing_uncommitted(session_id: str, checkout: str, cards: Cards) -> bool:
    return not holds_uncommitted(session_id, checkout, cards) and not cards.set_aside(checkout, session_id)


def red_owed(session_id: str, newest: Record | None, watched: list[str], cards: Cards) -> list[messages.Text]:
    if newest is None or newest.get(gate_status.FIELD_VERDICT) not in RED_VERDICTS:
        return []
    repo = json_fields.text(newest, NEWEST_REPO)
    if repo is None or repo in cards.repos_with_open_items(session_id):
        return []
    checkout = json_fields.text(newest, CHECKOUT)
    if checkout is not None and nothing_uncommitted(session_id, checkout, cards):
        return []
    at = newest.get(gate_status.COMPLETEDAT)
    if newest.get(gate_status.FIELD_VERDICT) == gate_status.VERDICT_DRIFTED:
        if rerun_started(session_id, repo, checkout, watched, cards):
            return []
        return [messages.text(DRIFTED_LINE, repo=repo, at=at, checkout=checkout)]
    if fixed_since(session_id, repo, at, cards):
        return []
    verdict = newest.get(gate_status.FIELD_VERDICT)
    return [messages.text(RED_LINE, repo=repo, verdict=verdict, at=at, checkout=checkout)]


def running_unshown(entry: Record, finish: Record | None, session_id: str, cards: Cards) -> bool:
    if (
        finish is None
        or finish.get(gate_status.FIELD_VERDICT) != gate_status.VERDICT_RUNNING
        or finish.get(gate_status.SESSION) != session_id
    ):
        return False
    return entry.get(parking_lot_commits.GATESTATE) != gate_status.VERDICT_RUNNING and not cards.run_is_gone(finish)


def running_not_there(entry: Record, finish: Record | None, session_id: str, watched: list[str], cards: Cards) -> bool:
    if entry.get(parking_lot_commits.GATESTATE) != gate_status.VERDICT_RUNNING:
        return False
    if finish is not None and finish.get(gate_status.FIELD_VERDICT) == gate_status.VERDICT_RUNNING:
        if not cards.run_is_gone(finish):
            return False
    elif finish is not None and finish.get(gate_status.COMPLETEDAT) != entry.get(parking_lot_commits.GATECOMPLETEDAT):
        return False
    checkout = json_fields.text(entry, parking_lot_commits.CHECKOUT)
    starting = cards.starting(session_id, checkout) if checkout else []
    watched.extend(starting or cards.launch_watch(session_id))
    return not starting


def launch_checkout(command: str | None) -> str | None:
    if not command or workspace_names.GATE_PS1 not in command.lower():
        return None
    from harness.hooks import gate_cadence_check

    call = gate_cadence_check.script_call(command)
    if call is None:
        return None
    path = call.group(SCRIPT_PATH_GROUP).strip(plain_words.TOKEN_QUOTES)
    if os.path.basename(path).lower() != workspace_names.GATE_PS1 or gate_cadence_check.is_probe_command(command):
        return None
    return os.path.dirname(path)


def edited_after_ready(entry: Record, card: str, cards: Cards) -> bool:
    if entry.get(parking_lot_commits.READY) is not True:
        return False
    edited = declaration.parse_at(read_text(card + parking_lot_commits.EDITED_SUFFIX, cards.files))
    written = declaration.parse_at(entry.get(parking_lot_commits.WRITTEN_AT))
    return edited is not None and (written is None or edited > written)


def memo_path(session_id: str, cards: Cards) -> str:
    return os.path.join(cards.account_root, MEMO_FOLDER, session_id + session_home.JSON_SUFFIX)


def fingerprint(session_id: str, records: list[str], cards: Cards) -> list[Any]:
    listings = [
        sorted([name, size, modified] for name, size, modified in listed(folder, cards))
        for folder in (cards.commits_dir(session_id), stop_waits_folder(cards))
    ]
    others = [cards.declaration_path(session_id), waiters_path(cards), queue_path(cards), *records]
    return [*listings, [stamp_of(path, cards.files) for path in others]]


def remembered(memo: Record) -> list[messages.Text] | None:
    lines = memo.get(MEMO_OWED)
    if not isinstance(lines, list):
        return None
    rebuilt = [messages.from_data(line, LINE_MESSAGES) for line in lines]
    return None if any(line is None for line in rebuilt) else [line for line in rebuilt if line is not None]


def owed(session_id: str, cards: Cards | Adapters) -> list[messages.Text]:
    cards = built(cards, process_cards)
    moment = cards.clock()
    memo = read_json(memo_path(session_id, cards), cards.files)
    if isinstance(memo, dict) and moment - float(memo.get(MEMO_AT) or NEVER_REMEMBERED) < MEMO_SECONDS:
        records = [str(path) for path in memo.get(MEMO_RECORDS) or []]
        if memo.get(MEMO_FINGERPRINT) == fingerprint(session_id, records, cards):
            lines = remembered(memo)
            if lines is not None:
                return lines
    watched: list[str] = []
    found = owed_now(session_id, watched, cards)
    records = record_paths(session_id, cards) + watched
    memo = {MEMO_AT: moment, MEMO_RECORDS: records, MEMO_FINGERPRINT: fingerprint(session_id, records, cards)}
    write_json(memo_path(session_id, cards), {**memo, MEMO_OWED: [messages.as_data(line) for line in found]}, cards)
    return found


def record_paths(session_id: str, cards: Cards) -> list[str]:
    paths: list[str] = []
    for key, entry in cards.held_messages(session_id):
        checkout = entry.get(parking_lot_commits.CHECKOUT)
        if isinstance(checkout, str) and checkout:
            paths.append(cards.record_path(parking_lot_commits.key_repo(key, entry), checkout))
    return paths


class Held(NamedTuple):
    key: str
    entry: Record
    checkout: str
    card: str

    @property
    def repo(self) -> str:
        return parking_lot_commits.key_repo(self.key, self.entry)


def card_line(
    held: Held, session_id: str, editing: dict[str, list[str]], watched: list[str], cards: Cards
) -> messages.Text | None:
    entry, key, repo, checkout = held.entry, held.key, held.repo, held.checkout
    finish = record_finish(repo, checkout, held.card + SEEN_SUFFIX, cards)
    refresh = messages.text(REFRESH, repo=repo, checkout=checkout, key=key)
    if not holds_uncommitted(session_id, checkout, cards):
        if cards.set_aside(checkout, session_id):
            ref = parking_lot_commits.session_stash_ref(session_id)
            return messages.text(SET_ASIDE_LINE, key=key, ref=ref, checkout=checkout)
        return messages.text(LANDED_LINE, key=key, repo=repo, checkout=checkout)
    if stale(entry, finish, session_id):
        return messages.text(STALE_LINE, key=key, refresh=refresh, checkout=checkout)
    if running_unshown(entry, finish, session_id, cards):
        return messages.text(RUNNING_UNSHOWN_LINE, key=key, refresh=refresh, checkout=checkout)
    if running_not_there(entry, finish, session_id, watched, cards):
        return messages.text(NOT_THERE_LINE, key=key, refresh=refresh, checkout=checkout)
    if edited_after_ready(entry, held.card, cards):
        return messages.text(EDITED_LINE, key=key, repo=repo, checkout=checkout)
    if editing.get(repo) and entry.get(parking_lot_commits.READY) is True:
        return messages.text(EDITING_LINE, key=key, repo=repo, refresh=refresh, checkout=checkout)
    if read_text(held.card + PUBLISHED_SUFFIX, cards.files) != entry.get(parking_lot_commits.WRITTEN_AT):
        return messages.text(UNPUBLISHED_LINE, key=key, card=held.card, checkout=checkout)
    return None


def owed_now(session_id: str, watched: list[str], cards: Cards) -> list[messages.Text]:
    folder = cards.commits_dir(session_id)
    editing = cards.items_in_flight(session_id)
    newest = newest_own_verdict(session_id, cards)
    found = verdict_owed(session_id, newest, cards) + red_owed(session_id, newest, watched, cards)
    for key, entry in cards.held_messages(session_id):
        checkout = entry.get(parking_lot_commits.CHECKOUT)
        card = os.path.join(folder, key)
        if not isinstance(checkout, str) or not checkout:
            continue
        if read_text(card + parking_lot_commits.PENDING_SUFFIX, cards.files) != entry.get(
            parking_lot_commits.WRITTEN_AT
        ):
            continue
        line = card_line(Held(key, entry, checkout, card), session_id, editing, watched, cards)
        if line is not None:
            found.append(line)
    return found


def owed_checkouts(lines: Sequence[messages.Text]) -> list[str] | None:
    checkouts: list[str] = []
    for line in lines:
        checkout = line.values.get(CHECKOUT)
        if not isinstance(checkout, str) or not checkout:
            return None
        checkouts.append(checkout)
    return checkouts


def same_checkout(left: str, right: str) -> bool:
    return checkout_key(left) == checkout_key(right)


def inside(path: str, checkout: str) -> bool:
    target = os.path.normcase(os.path.normpath(path))
    root = os.path.normcase(os.path.normpath(checkout))
    return allowed_paths.within(target, root)


def launch_unshown(session_id: str, checkout: str, cards: Cards | Adapters) -> messages.Text | None:
    cards = built(cards, process_cards)
    folder = cards.commits_dir(session_id)
    for key, entry in cards.held_messages(session_id):
        held = entry.get(parking_lot_commits.CHECKOUT)
        if not isinstance(held, str) or not held or not same_checkout(held, checkout):
            continue
        published = read_text(os.path.join(folder, key + PUBLISHED_SUFFIX), cards.files) == entry.get(
            parking_lot_commits.WRITTEN_AT
        )
        if published and entry.get(parking_lot_commits.GATESTATE) == gate_status.VERDICT_RUNNING:
            return None
        return messages.text(LAUNCH_REFUSAL, key=key, repo=parking_lot_commits.key_repo(key, entry), checkout=held)
    return None


def edit_unshown(session_id: str, path: str, cards: Cards | Adapters) -> messages.Text | None:
    cards = built(cards, process_cards)
    for key, entry in cards.held_messages(session_id):
        held = entry.get(parking_lot_commits.CHECKOUT)
        if (
            not isinstance(held, str)
            or not held
            or not inside(path, held)
            or entry.get(parking_lot_commits.READY) is not True
        ):
            continue
        return messages.text(EDIT_REFUSAL, key=key, repo=parking_lot_commits.key_repo(key, entry), checkout=held)
    return None


def stamp_published(session_id: str, key: str, written_at: object, cards: Cards | Adapters) -> None:
    if not isinstance(written_at, str) or not written_at:
        return
    cards = built(cards, process_cards)
    write(os.path.join(cards.commits_dir(session_id), key + PUBLISHED_SUFFIX), written_at, cards)


def launches_path(session_id: str, account_root: str) -> str:
    return os.path.join(account_root, LAUNCHES_FOLDER, session_id + session_home.JSON_SUFFIX)


def checkout_key(checkout: str) -> str:
    return os.path.normcase(os.path.normpath(checkout))


def record_launch(payload: Record, cards: Cards) -> None:
    session_id = json_fields.text(payload, protocol.SESSION_ID)
    command = json_fields.text(json_fields.mapping(payload, protocol.TOOL_INPUT), protocol.COMMAND)
    response = payload.get(protocol.TOOL_RESPONSE)
    written = json_fields.text(response, protocol.BACKGROUND_OUTPUT_PATH) if isinstance(response, dict) else None
    if not session_id or written is None:
        return
    checkout = launch_checkout(command)
    if checkout is None:
        return
    from harness.hooks import gate_cadence_check

    path = launches_path(session_id, cards.account_root)
    rows = read_json(path, cards.files)
    launches = rows if isinstance(rows, dict) else {}
    launches[checkout_key(checkout)] = {
        protocol.COMMAND: command,
        gate_cadence_check.STATE: gate_cadence_check.BACKGROUND,
        gate_cadence_check.OUTPUT_FILE: written,
    }
    write_json(path, launches, cards)


def live_launch_watch(session_id: str, *, adapters: Adapters) -> list[str]:
    return [launches_path(session_id, claude_temp.account_root_of(adapters))]


def live_starting(session_id: str, checkout: str, *, adapters: Adapters) -> list[str]:
    import time

    from harness.hooks import gate_cadence_check

    path = launches_path(session_id, claude_temp.account_root_of(adapters))
    rows = read_json(path, adapters.files)
    if not checkout or not isinstance(rows, dict):
        return []
    gates = [row for row in rows.values() if isinstance(row, dict)]
    reads = MarkerLaunches(adapters.files, gate_cadence_check.BACKGROUND_STALE_SECONDS)
    started = started_on(gates, checkout, time.time(), reads)
    return [*started, path] if started else []


class LaunchReads(Protocol):
    STATE: str
    BACKGROUND: str
    OUTPUT_FILE: str

    def is_live(self, gate: Record, now: float) -> bool: ...


class MarkerLaunches:
    def __init__(self, files: CardFiles, stale_seconds: float) -> None:
        from harness.hooks import gate_cadence_check

        self.files, self.stale_seconds = files, stale_seconds
        self.STATE = gate_cadence_check.STATE
        self.BACKGROUND = gate_cadence_check.BACKGROUND
        self.OUTPUT_FILE = gate_cadence_check.OUTPUT_FILE

    def is_live(self, gate: Record, now: float) -> bool:
        written = json_fields.text(gate, self.OUTPUT_FILE)
        if written is None:
            return False
        try:
            return now - self.files.modified(written) <= self.stale_seconds
        except OSError:
            return False


def started_on(gates: list[Record], checkout: str, now: float, reads: LaunchReads) -> list[str]:
    for gate in gates:
        launched = launch_checkout(json_fields.text(gate, protocol.COMMAND))
        live = gate.get(reads.STATE) == reads.BACKGROUND and reads.is_live(gate, now)
        if live and launched is not None and same_checkout(launched, checkout):
            return [str(gate.get(reads.OUTPUT_FILE))]
    return []


def live_peer_wait_max(environ: Mapping[str, str]) -> float | None:
    from harness.hooks import work_product_closure

    return work_product_closure.peer_wait_max_in(environ)


def live_addresses(session_id: str, *, adapters: Adapters) -> dict[str, str]:
    from harness.hooks import stop_check

    return stop_check.running_addresses(session_id, adapters=adapters)


def process_cards(adapters: Adapters) -> Cards:
    import time

    held: list[parking_lot_commits.Commits] = []

    def lot() -> parking_lot_commits.Commits:
        if not held:
            held.append(parking_lot_commits.process_commits(adapters))
        return next(iter(held))

    return Cards(
        files=adapters.files,
        commits_dir=lambda session: parking_lot_commits.commits_dir(session, commits=lot()),
        held_messages=lambda session: parking_lot_commits.held_messages(session, commits=lot()),
        items_in_flight=lambda session: parking_lot_commits.items_in_flight(session, commits=lot()),
        repos_with_open_items=lambda session: parking_lot_commits.repos_with_open_items(session, commits=lot()),
        head=lambda checkout: parking_lot_commits.head_sha(checkout, commits=lot()),
        uncommitted=lambda checkout: parking_lot_commits.landed_files(checkout, commits=lot()),
        set_aside=lambda checkout, session: parking_lot_commits.set_aside(checkout, session, commits=lot()),
        record_path=lambda repo, checkout: gate_status.record_path(
            repo, gate_status.checkout_state_dir(checkout, statuses=adapters), statuses=adapters
        ),
        read_record=lambda repo, checkout: gate_status.read_record(
            repo, gate_status.checkout_state_dir(checkout, statuses=adapters), statuses=adapters
        ),
        run_is_gone=functools.partial(gate_status.run_is_gone, statuses=adapters),
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        read_view=lambda path: declaration.read_view(path, adapters),
        events=lambda path: declaration.events(path, adapters),
        starting=functools.partial(live_starting, adapters=adapters),
        launch_watch=functools.partial(live_launch_watch, adapters=adapters),
        peer_wait_max=functools.partial(live_peer_wait_max, adapters.environ),
        addresses=functools.partial(live_addresses, adapters=adapters),
        gate_slot_root=claude_temp.gate_slot_root_of(adapters),
        account_root=claude_temp.account_root_of(adapters),
        clock=time.time,
        record_error=adapters.record,
    )
