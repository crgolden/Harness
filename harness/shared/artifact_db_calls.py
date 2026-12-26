import json
import re
from collections.abc import Iterator
from typing import Any, Final

from harness.shared import claude_code_protocol as protocol
from harness.shared import deferred_pattern, text_lines

ONE_WRITE = 1
DOCUMENTS_BODY_GROUP = 2

UUID_DASH = "-"
RE_UUID = deferred_pattern.deferred(
    lambda: re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
)
BYTE_ORDER: Final = "big"
NUL_BYTE = b"\0"
BASE58_ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
URL_SLASH = "/"
URL_SCHEME = "://"
ARTIFACT_ID_GROUP = 1
CODE_SEGMENT = "code/"
ARTIFACT_PREFIX = (
    re.escape(protocol.ARTIFACT_HOST) + "(?:" + re.escape(CODE_SEGMENT) + ")?" + re.escape(protocol.ARTIFACT_SEGMENT)
)
RE_ARTIFACT_URL = deferred_pattern.deferred(lambda: re.compile(ARTIFACT_PREFIX + "[A-Za-z0-9-]+"))
RE_ARTIFACT_ID = deferred_pattern.deferred(lambda: re.compile(ARTIFACT_PREFIX + "([A-Z0-9-]+)", re.IGNORECASE))
EQUALS = "=="
NOT_EQUALS = "!="
BEFORE = "<"
AT_OR_BEFORE = "<="
AFTER = ">"
AT_OR_AFTER = ">="
OPERATOR_WORDS = {
    "eq": EQUALS,
    "ne": NOT_EQUALS,
    "lt": BEFORE,
    "lte": AT_OR_BEFORE,
    "gt": AFTER,
    "gte": AT_OR_AFTER,
}
MERGE = "merge"
WRITE_ACTIONS = {
    protocol.ARTIFACT_SET: protocol.ARTIFACT_SET,
    MERGE: protocol.ARTIFACT_SET,
    protocol.ARTIFACT_UPDATE: protocol.ARTIFACT_UPDATE,
    protocol.ARTIFACT_DELETE: protocol.ARTIFACT_DELETE,
}
READ_ACTIONS = {
    protocol.DB_GET: protocol.ARTIFACT_GET,
    protocol.DB_LIST: protocol.ARTIFACT_LIST,
    protocol.DB_QUERY: protocol.ARTIFACT_QUERY,
}
DB_COUNT = "count"
LANDED_KEYS = (protocol.DB_RESULTS, DB_COUNT, protocol.DB_EXISTS, protocol.DB_SLUG)
RE_DOCUMENTS = deferred_pattern.deferred(
    lambda: re.compile(
        re.escape(protocol.TAG_OPEN)
        + "("
        + re.escape(protocol.DB_DOCUMENT_TAG)
        + "[0-9a-f]+)"
        + re.escape(protocol.TAG_CLOSE + text_lines.LINE_END)
        + "(.*?)"
        + re.escape(protocol.CLOSING_TAG_OPEN)
        + r"\1"
        + re.escape(protocol.TAG_CLOSE),
        re.DOTALL,
    )
)


def short_id(segment: str) -> str:
    if not RE_UUID.match(segment):
        return segment
    raw = bytes.fromhex(segment.replace(UUID_DASH, ""))
    number, digits = int.from_bytes(raw, BYTE_ORDER), []
    while number:
        number, remainder = divmod(number, len(BASE58_ALPHABET))
        digits.append(BASE58_ALPHABET[remainder])
    leading = len(raw) - len(raw.lstrip(NUL_BYTE))
    return next(iter(BASE58_ALPHABET)) * leading + "".join(reversed(digits))


def page_key(url: object) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    stripped = url.strip().rstrip(URL_SLASH)
    match = RE_ARTIFACT_ID.match(stripped)
    return short_id(match.group(ARTIFACT_ID_GROUP)) if match else stripped


def page_url(slug: object) -> str | None:
    if not isinstance(slug, str) or not slug.strip():
        return None
    segment = slug.strip().rstrip(URL_SLASH)
    if segment.startswith(protocol.ARTIFACT_PAGE_URL):
        segment = segment[len(protocol.ARTIFACT_PAGE_URL) :]
    elif URL_SCHEME in segment:
        return segment
    return None if URL_SLASH in segment else protocol.ARTIFACT_PAGE_URL + short_id(segment)


def split_path(path: object) -> tuple[str | None, str | None]:
    if not isinstance(path, str):
        return None, None
    collection, _, doc_id = path.partition(protocol.DB_PATH_SEPARATOR)
    return collection or None, doc_id or None


def present(fields: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in fields.items() if value is not None}


def write_entry(op: dict[str, Any]) -> dict[str, Any]:
    collection, doc_id = split_path(op.get(protocol.DB_PATH))
    action = op.get(protocol.WRITE_OP)
    return present(
        {
            protocol.WRITE_OP: WRITE_ACTIONS.get(action, action) if isinstance(action, str) else None,
            protocol.COLLECTION: collection,
            protocol.DOC_ID: doc_id,
            protocol.DOCUMENT_DATA: op.get(protocol.DOCUMENT_DATA),
        }
    )


def write_entries(tool_input: dict[str, Any]) -> list[dict[str, Any]]:
    action = tool_input.get(protocol.ACTION)
    if action == protocol.ARTIFACT_BATCH:
        writes = tool_input.get(protocol.WRITES)
        return [write for write in writes if isinstance(write, dict)] if isinstance(writes, list) else []
    kept = (
        protocol.COLLECTION,
        protocol.DOC_ID,
        protocol.DOCUMENT_DATA,
        protocol.FILE_PATH,
        protocol.ARTIFACT_FIELD,
        protocol.NEW_STR,
    )
    return [{protocol.WRITE_OP: action, **{name: tool_input.get(name) for name in kept}}]


def write_input(url: str | None, tool_input: dict[str, Any]) -> dict[str, Any]:
    ops = tool_input.get(protocol.DB_OPS)
    entries = [write_entry(op) for op in ops if isinstance(op, dict)] if isinstance(ops, list) else []
    if len(entries) != ONE_WRITE:
        return present({protocol.ACTION: protocol.ARTIFACT_BATCH, protocol.ARTIFACT_URL: url, protocol.WRITES: entries})
    entry = dict(next(iter(entries)))
    return present({protocol.ACTION: entry.pop(protocol.WRITE_OP, None), protocol.ARTIFACT_URL: url, **entry})


def replace_input(url: str | None, tool_input: dict[str, Any]) -> dict[str, Any]:
    collection, doc_id = split_path(tool_input.get(protocol.DB_PATH))
    return present(
        {
            protocol.ACTION: protocol.STR_REPLACE,
            protocol.ARTIFACT_URL: url,
            protocol.COLLECTION: collection,
            protocol.DOC_ID: doc_id,
            protocol.ARTIFACT_FIELD: tool_input.get(protocol.DB_FIELD),
            protocol.ARTIFACT_OLD_STR: tool_input.get(protocol.ARTIFACT_OLD_STR),
            protocol.NEW_STR: tool_input.get(protocol.NEW_STR),
        }
    )


def operator(word: object) -> object:
    return OPERATOR_WORDS.get(word, word) if isinstance(word, str) else word


def filters(where: object) -> list[list[Any]] | None:
    if isinstance(where, dict):
        return [[field, EQUALS, value] for field, value in where.items()]
    if not isinstance(where, list):
        return None
    return [
        [
            clause.get(protocol.DB_FIELD),
            operator(clause.get(protocol.DB_FILTER_OP)),
            clause.get(protocol.DB_FILTER_VALUE),
        ]
        for clause in where
        if isinstance(clause, dict)
    ]


def read_input(tool_name: str, url: str | None, tool_input: dict[str, Any]) -> dict[str, Any]:
    if tool_name == protocol.DB_GET:
        collection, doc_id = split_path(tool_input.get(protocol.DB_PATH))
    else:
        found = tool_input.get(protocol.COLLECTION)
        collection, doc_id = (found if isinstance(found, str) else None), None
    query = present(
        {
            protocol.ARTIFACT_WHERE: filters(tool_input.get(protocol.ARTIFACT_WHERE)),
            protocol.ARTIFACT_ORDER_BY: tool_input.get(protocol.DB_ORDER_BY),
            protocol.ARTIFACT_LIMIT: tool_input.get(protocol.ARTIFACT_LIMIT),
        }
    )
    return present(
        {
            protocol.ACTION: READ_ACTIONS[tool_name],
            protocol.ARTIFACT_URL: url,
            protocol.COLLECTION: collection,
            protocol.DOC_ID: doc_id,
            protocol.ARTIFACT_QUERY: query or None,
        }
    )


def entry_file(files: object) -> str | None:
    for entry in files if isinstance(files, list) else []:
        path = entry.get(protocol.DB_FILE_PATH) if isinstance(entry, dict) else None
        if isinstance(path, str) and entry.get(protocol.DB_FILE_AS) == protocol.DB_ENTRY_FILE:
            return path
    return None


def extra_files(tool_name: str, tool_input: dict[str, Any]) -> bool | None:
    if tool_name in protocol.ASSET_TOOLS:
        return True
    if tool_name != protocol.PUBLISH_FILES:
        return None
    files = tool_input.get(protocol.DB_FILES)
    listed = files if isinstance(files, list) else []
    return (
        bool(tool_input.get(protocol.DB_REMOVE))
        or any(
            not isinstance(entry, dict) or entry.get(protocol.DB_FILE_AS) != protocol.DB_ENTRY_FILE for entry in listed
        )
        or None
    )


def publish_input(tool_name: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    action = protocol.ARTIFACT_DELETE if tool_name == protocol.DELETE_ARTIFACT else protocol.PUBLISH_ACTION
    return present(
        {
            protocol.ACTION: action,
            protocol.ARTIFACT_URL: page_url(tool_input.get(protocol.DB_SLUG)),
            protocol.FILE_PATH: entry_file(tool_input.get(protocol.DB_FILES))
            if tool_name == protocol.PUBLISH_FILES
            else None,
            protocol.CONTENT: tool_input.get(protocol.CONTENT) if tool_name == protocol.PUBLISH_VERSION else None,
            protocol.ARTIFACT_ASSET: extra_files(tool_name, tool_input),
        }
    )


def form_name(tool_name: object) -> str | None:
    if tool_name in protocol.PAGE_TOOLS:
        return protocol.ARTIFACT
    if tool_name in protocol.DB_TOOLS:
        return protocol.ARTIFACT_DATA
    return None


def called_name(tool_name: str) -> str:
    return form_name(tool_name) or tool_name


def artifact_form(tool_name: object, tool_input: object) -> tuple[str, dict[str, Any]] | None:
    name = form_name(tool_name)
    if not isinstance(tool_input, dict) or name is None:
        return None
    if name == protocol.ARTIFACT:
        return name, publish_input(str(tool_name), tool_input)
    url = page_url(tool_input.get(protocol.DB_SLUG))
    if tool_name == protocol.DB_WRITE:
        return name, write_input(url, tool_input)
    if tool_name == protocol.DB_STR_REPLACE:
        return name, replace_input(url, tool_input)
    return name, read_input(str(tool_name), url, tool_input)


def raw_names(names: frozenset[str]) -> frozenset[str]:
    page = protocol.PAGE_TOOLS if protocol.ARTIFACT in names else ()
    data = protocol.DB_TOOLS if protocol.ARTIFACT_DATA in names else ()
    return frozenset((*names, *page, *data))


def translated(call: dict[str, Any], name_key: str, input_key: str) -> dict[str, Any]:
    form = artifact_form(call.get(name_key), call.get(input_key))
    if form is None:
        return call
    name, tool_input = form
    return {**call, name_key: name, input_key: tool_input}


def translated_payload(payload: dict[str, Any]) -> dict[str, Any]:
    changed = translated(payload, protocol.TOOL_NAME, protocol.TOOL_INPUT)
    calls = payload.get(protocol.TOOL_CALLS)
    if not isinstance(calls, list):
        return changed
    return {
        **changed,
        protocol.TOOL_CALLS: [
            translated(call, protocol.TOOL_NAME, protocol.TOOL_INPUT) if isinstance(call, dict) else call
            for call in calls
        ],
    }


def result_text(content: object) -> str | None:
    if isinstance(content, dict):
        content = content.get(protocol.CONTENT)
    if isinstance(content, list):
        texts = [
            said for block in content if isinstance(block, dict) and isinstance(said := block.get(protocol.TEXT), str)
        ]
        return text_lines.LINE_END.join(texts) if texts else None
    return content if isinstance(content, str) else None


def summary(content: object) -> dict[str, Any]:
    if isinstance(content, dict) and protocol.CONTENT not in content:
        return content
    text = result_text(content)
    if text is None:
        return {}
    try:
        found, _ = json.JSONDecoder().raw_decode(text.lstrip())
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def landed(content: object) -> bool:
    found = summary(content)
    return any(key in found for key in LANDED_KEYS)


def committed(content: object) -> bool:
    return isinstance(summary(content).get(protocol.DB_RESULTS), list)


def complete(content: object) -> bool:
    cursor = summary(content).get(protocol.DB_NEXT_CURSOR)
    return not (isinstance(cursor, str) and cursor.strip())


def document_pairs(content: object) -> list[tuple[str | None, dict[str, Any]]]:
    text = result_text(content)
    if text is None:
        return []
    single = protocol.DB_EXISTS in summary(content)
    pairs: list[tuple[str | None, dict[str, Any]]] = []
    for document in document_lines(text):
        if single:
            pairs.append((None, document))
            continue
        key, data = document.get(protocol.BLOCK_ID), document.get(protocol.DOCUMENT_DATA)
        if isinstance(key, str) and isinstance(data, dict):
            pairs.append((key, data))
    return pairs


def documents(content: object, doc_id: object = None) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for key, data in document_pairs(content):
        named = doc_id if key is None else key
        if isinstance(named, str):
            found[named] = data
    return found


def document_lines(text: str) -> Iterator[dict[str, Any]]:
    for block in RE_DOCUMENTS.finditer(text):
        for line in block.group(DOCUMENTS_BODY_GROUP).splitlines():
            try:
                document = json.loads(line)
            except ValueError:
                continue
            if isinstance(document, dict):
                yield document
