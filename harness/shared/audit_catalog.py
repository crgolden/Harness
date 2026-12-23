RESIDUE_FIELD = "residue"
MID_TURN_CHANNEL = "mid-turn"
SLASH_CHANNEL = "slash"
RIDER_CHANNEL = "with-tool-result"
REJECTION_CHANNEL = "rejection-feedback"
ANSWER_CHANNEL = "question-answer"
AFTER_INTERRUPT_CHANNEL = "after-interrupt"
ID_SUFFIX_MARK = ":"
NO_FIELD = "-"
TEXT_SHAPE = "text"
META_SHAPE = "meta"
COMPACT_SHAPE = "compact"


def row_id(base: str | None, suffix: str | None) -> str | None:
    parts = [part for part in (base, suffix) if part]
    return "".join(parts) if parts else None
