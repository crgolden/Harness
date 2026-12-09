from harness.shared import claude_code_protocol, json_fields, text_lines

LINE_NEEDLES = (
    claude_code_protocol.STOP_FEEDBACK_PREFIX.encode(),
    claude_code_protocol.HOOK_ADDITIONAL_CONTEXT.encode(),
)


def content_text(content: object) -> str | None:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    return text_lines.LINE_END.join(
        text
        for block in content
        if isinstance(block, dict)
        and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT
        and (text := json_fields.text(block, claude_code_protocol.TEXT)) is not None
    )


def feedback_text(record: object) -> str | None:
    if not isinstance(record, dict):
        return None
    if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ATTACHMENT:
        attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
        if (
            attachment.get(claude_code_protocol.TYPE) != claude_code_protocol.HOOK_ADDITIONAL_CONTEXT
            or attachment.get(claude_code_protocol.HOOK_EVENT) != claude_code_protocol.STOP_EVENT
        ):
            return None
        content = attachment.get(claude_code_protocol.CONTENT)
        parts = content if isinstance(content, list) else [content]
        return text_lines.LINE_END.join(part for part in parts if isinstance(part, str)).strip()
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.USER:
        return None
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    content = content_text(message.get(claude_code_protocol.CONTENT))
    text = content.lstrip() if content is not None else None
    if text is None or not text.startswith(claude_code_protocol.STOP_FEEDBACK_PREFIX):
        return None
    return text[len(claude_code_protocol.STOP_FEEDBACK_PREFIX) :].strip()


def may_hold_feedback(raw: bytes) -> bool:
    return any(needle in raw for needle in LINE_NEEDLES)
