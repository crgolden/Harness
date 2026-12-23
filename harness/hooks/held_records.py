from collections.abc import Callable

from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

NO_WORK = 0

type Counted = Callable[[handle.Session], int | None]


def process_counted(adapters: Adapters) -> Counted:
    def counted(transcript: handle.Session) -> int | None:
        return session.otherwise(session.work_count(transcript, transcripts=adapters), None)

    return counted


def work_total(transcript: handle.Session, *, counted: Counted | Adapters) -> int | None:
    return built(counted, process_counted)(transcript) if transcript else NO_WORK
