from collections.abc import Callable

from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

type Counted = Callable[[handle.Session, session.WorkMark | None], session.WorkSince | None]


def process_counted(adapters: Adapters) -> Counted:
    def counted(transcript: handle.Session, after: session.WorkMark | None) -> session.WorkSince | None:
        return session.otherwise(session.work_since(transcript, after, transcripts=adapters), None)

    return counted


def work_since(
    transcript: handle.Session, after: session.WorkMark | None, *, counted: Counted | Adapters
) -> session.WorkSince | None:
    if not transcript:
        return session.WorkSince(session.NO_WORK, 0)
    return built(counted, process_counted)(transcript, after)


def work_mark(transcript: handle.Session, *, counted: Counted | Adapters) -> list[int | str] | None:
    found = work_since(transcript, None, counted=counted)
    return None if found is None else found.mark.saved()
