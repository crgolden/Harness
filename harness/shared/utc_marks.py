from datetime import UTC, datetime

ZULU = "Z"
UTC_OFFSET = "+00:00"
SECONDS = "seconds"
MILLISECONDS = "milliseconds"
MILLISECONDS_PER_SECOND = 1000.0
CENTURY = "20"
DATE_SEPARATOR = "-"


def record_stamp(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec=MILLISECONDS).replace(UTC_OFFSET, ZULU)


def later(moment: str | None, than: str | None) -> bool:
    return moment is not None and (than is None or moment > than)


def order(moment: str | None) -> tuple[bool, str | None]:
    return moment is not None, moment
