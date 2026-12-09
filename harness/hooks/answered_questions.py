import re
from collections.abc import Iterable
from typing import Any

from harness.hooks import parking_lot_fields
from harness.shared import messages, text_lines

HEADING = messages.Message(
    "answered_questions.HEADING",
    "The operator's answers on this session's parking-lot page, read back before the compaction. They bind the "
    "work after them; never ask any of these again:",
)
ROW = "- {}: {}"
SPACE = " "
ANSWER_CHARS = 200
CUT_MARK = "..."
RE_SPACES = re.compile(r"\s+")


def one_line(answer: str) -> str:
    flat = RE_SPACES.sub(SPACE, answer).strip()
    return flat if len(flat) <= ANSWER_CHARS else flat[: ANSWER_CHARS - len(CUT_MARK)] + CUT_MARK


def render(questions: Iterable[dict[str, Any]]) -> messages.Text:
    rows = [
        messages.Text(ROW.format(question[parking_lot_fields.ROW_ID], one_line(question[parking_lot_fields.ANSWER])))
        for question in questions
        if isinstance(question.get(parking_lot_fields.ANSWER), str) and question[parking_lot_fields.ANSWER].strip()
    ]
    return messages.joined(text_lines.LINE_END, [messages.text(HEADING), *rows])
