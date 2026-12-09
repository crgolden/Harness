ZULU = "Z"
UTC_OFFSET = "+00:00"
SECONDS = "seconds"
MILLISECONDS_PER_SECOND = 1000.0
CENTURY = "20"
DATE_SEPARATOR = "-"


def later(moment: str | None, than: str | None) -> bool:
    return moment is not None and (than is None or moment > than)


def order(moment: str | None) -> tuple[bool, str | None]:
    return moment is not None, moment
