import json
from typing import Any

from harness.shared import artifact_db_calls, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated

type Block = dict[str, Any]
type Documents = list[tuple[str, Any]]


def text_block(text: str) -> Block:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}


def tagged(lines: list[str]) -> str:
    tag = protocol.DB_DOCUMENT_TAG + generated.hex_token()
    return (
        protocol.opening(tag)
        + text_lines.LINE_END
        + "".join(line + text_lines.LINE_END for line in lines)
        + protocol.CLOSING_TAG_OPEN
        + tag
        + protocol.TAG_CLOSE
    )


def notice(**fields: Any) -> str:
    return json.dumps({protocol.DB_NOTICE: generated.text(), protocol.DB_SLUG: generated.hex_token(), **fields})


def listed(documents: Documents, cursor: str | None = None) -> list[Block]:
    lines = [
        json.dumps(
            {
                protocol.DOCUMENT_DATA: data,
                protocol.BLOCK_ID: doc_id,
                protocol.DB_VERSION: generated.number(),
            }
        )
        for doc_id, data in documents
    ]
    summary = notice(**{artifact_db_calls.DB_COUNT: len(lines), protocol.DB_NEXT_CURSOR: cursor or generated.blank()})
    return [text_block(summary), text_block(tagged(lines)), text_block(generated.text())]


def fetched(document: Any) -> list[Block]:
    summary = notice(**{protocol.DB_EXISTS: True, protocol.DB_VERSION: generated.number()})
    return [text_block(summary), text_block(tagged([json.dumps(document)])), text_block(generated.text())]


def written(url: str | None = None) -> list[Block]:
    results = [{protocol.DB_VERSION: generated.number()}]
    summary = {protocol.DB_RESULTS: results, protocol.DB_SLUG: generated.hex_token(), protocol.ARTIFACT_URL: url}
    return [text_block(json.dumps(summary))]


def as_text(blocks: list[Block]) -> str:
    return text_lines.LINE_END.join(block[protocol.TEXT] for block in blocks)
