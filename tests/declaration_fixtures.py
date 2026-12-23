import json
import os
from typing import Any, Protocol

from harness.hooks import declaration, declaration_fields, parking_lot_fields, work_product_items
from harness.shared import claude_temp, text_lines
from harness.testing import generated

LINKS = (
    declaration_fields.PENDING,
    declaration_fields.AFTER,
    declaration_fields.UNTIL,
    declaration_fields.PLANT,
    declaration_fields.WAITS_ON,
)


class DeclarationFiles(Protocol):
    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


def bound(entry: dict[str, Any], key: str = declaration_fields.APPROVAL) -> dict[str, Any] | None:
    if isinstance(entry.get(declaration_fields.APPROVED_BY), str):
        return {
            parking_lot_fields.QUESTION: entry[declaration_fields.APPROVED_BY],
            parking_lot_fields.ANSWERED_AT: None,
        }
    if isinstance(entry.get(key), str):
        return {declaration_fields.WORDS: entry[key], declaration.MESSAGEID: None, declaration_fields.EVENT_AT: None}
    return None


def item(entry: dict[str, Any], repo: str, peer: str | None = None) -> dict[str, Any]:
    text = entry[declaration_fields.ITEM]
    files = [] if peer is not None else sorted(set(work_product_items.item_paths(text)))
    found = {
        declaration_fields.REPO: repo,
        declaration_fields.TEXT: text.strip(),
        declaration.FILES_KEY: entry.get(declaration.FILES_KEY, files),
        declaration.NEWFILES: entry.get(declaration.NEWFILES, []),
        declaration_fields.DONE: entry.get(declaration_fields.DONE) is True,
        declaration_fields.APPROVAL: bound(entry),
        declaration_fields.PEER: peer,
    }
    found.update({name: entry[name] for name in LINKS if name in entry})
    if entry.get(declaration_fields.BASELINE, found[declaration_fields.APPROVAL] is None):
        found[declaration_fields.BASELINE] = True
    return found


def document(data: dict[str, Any]) -> dict[str, Any]:
    doc = declaration.empty()
    for repo, entries in (data.get(declaration_fields.REPOS) or {}).items():
        for entry in entries:
            doc[declaration_fields.ITEMS][declaration.new_id(doc, repo, entry[declaration_fields.ITEM])] = item(
                entry, repo
            )
    for entry in data.get(declaration_fields.STANDING) or []:
        repo = entry.get(declaration_fields.REPO, declaration_fields.STANDING)
        named = entry.get(declaration_fields.PEER)
        peer = generated.session_id() if named is None else str(named)
        doc[declaration_fields.ITEMS][declaration.new_id(doc, repo, entry[declaration_fields.ITEM])] = item(
            entry, repo, peer
        )
    for repo, entries in (data.get(declaration_fields.DROPPED) or {}).items():
        for entry in entries:
            dropped = item(entry, repo)
            dropped[declaration.DROP_APPROVAL] = bound(entry)
            doc[declaration_fields.DROPPED][declaration.new_id(doc, repo, entry[declaration_fields.ITEM])] = dropped
    if data.get(declaration_fields.ACCEPTANCE):
        doc[declaration_fields.ACCEPTANCE] = [
            dict(
                entry,
                **{
                    declaration_fields.APPROVAL: {
                        declaration_fields.WORDS: entry.get(declaration_fields.APPROVAL),
                        declaration.MESSAGEID: None,
                        declaration_fields.EVENT_AT: None,
                    }
                },
            )
            for entry in data[declaration_fields.ACCEPTANCE]
        ]
    return doc


def write(
    path: str | os.PathLike[str], data: dict[str, Any], declared_at: str | None = None, *, files: DeclarationFiles
) -> str:
    path = str(path)
    files.make_dirs(os.path.dirname(path) or os.curdir)
    files.write_text(path, json.dumps(document(data)))
    if declared_at is not None:
        event = {declaration_fields.EVENT_COMMAND: declaration.DECLARE, declaration_fields.EVENT_AT: declared_at}
        files.write_text(path + claude_temp.EVENTS_SUFFIX, json.dumps(event) + text_lines.LINE_END)
    return path
