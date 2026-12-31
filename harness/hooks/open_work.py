from harness.hooks import (
    answered_questions,
    declaration,
    declaration_fields,
    parking_lot_fields,
    session_record,
)
from harness.shared import messages, text_lines

HEADING = messages.Message(
    "open_work.HEADING",
    "This session's open work, read back from its own files. It is still owed, so carry on with it:",
)
GOAL_LINE = messages.Message("open_work.GOAL_LINE", "Goal, verbatim: {goal}")
ITEM_LINE = messages.Message("open_work.ITEM_LINE", "- open item {id} ({repo}): {text}")
BLOCKED_ITEM_LINE = messages.Message(
    "open_work.BLOCKED_ITEM_LINE", "- item {id} ({repo}), waiting on question {question}: {text}"
)
QUESTION_LINE = messages.Message(
    "open_work.QUESTION_LINE", "- question {id}, asked and not answered, never ask it again: {question}"
)


def item_line(item_id: str, found: session_record.Doc) -> messages.Text:
    repo = found[declaration_fields.REPO]
    text = answered_questions.one_line(found[declaration_fields.TEXT])
    pending = found.get(declaration_fields.PENDING)
    if pending:
        return messages.text(BLOCKED_ITEM_LINE, id=item_id, repo=repo, question=pending, text=text)
    return messages.text(ITEM_LINE, id=item_id, repo=repo, text=text)


def item_lines(records: session_record.Records) -> list[messages.Text]:
    held = declaration.load(records.declaration_path, records.declarations) or declaration.empty()
    return [
        item_line(item_id, found)
        for item_id, found in held[declaration_fields.ITEMS].items()
        if not found.get(declaration_fields.DONE)
    ]


def question_lines(records: session_record.Records) -> list[messages.Text]:
    found = session_record.open_questions(records, session_record.started(records))
    return [
        messages.text(
            QUESTION_LINE, id=question_id, question=answered_questions.one_line(row[parking_lot_fields.QUESTION])
        )
        for question_id, row in found.items()
    ]


def record_lines(records: session_record.Records) -> list[messages.Text]:
    if not records.files.is_file(session_record.record_path(records)):
        return []
    return [*question_lines(records), *(messages.Text(line) for line in session_record.unread(records).values())]


def render(records: session_record.Records) -> messages.Text | None:
    lines = [*item_lines(records), *record_lines(records)]
    if not lines:
        return None
    goal = records.goal()
    named = [messages.text(GOAL_LINE, goal=goal)] if goal else []
    return messages.joined(text_lines.LINE_END, [messages.text(HEADING), *lines, *named])
