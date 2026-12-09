from datetime import UTC, datetime, timedelta

from harness.shared import utc_marks
from harness.testing import generated


def moments() -> tuple[str, str]:
    earlier = datetime.now(UTC) - timedelta(seconds=generated.number())
    later = earlier + timedelta(seconds=generated.number())
    return earlier.isoformat(), later.isoformat()


def test_must_read_a_later_moment_as_later() -> None:
    earlier, later = moments()
    assert utc_marks.later(later, earlier) is True


def test_control_an_earlier_moment_is_not_later() -> None:
    earlier, later = moments()
    assert utc_marks.later(earlier, later) is False


def test_control_the_same_moment_is_not_later() -> None:
    moment, _ = moments()
    assert utc_marks.later(moment, moment) is False


def test_must_read_any_moment_as_later_than_none() -> None:
    moment, _ = moments()
    assert utc_marks.later(moment, None) is True


def test_control_no_moment_is_never_later() -> None:
    moment, _ = moments()
    assert utc_marks.later(None, moment) is False


def test_must_order_no_moment_before_every_moment() -> None:
    earlier, later = moments()
    assert sorted([later, None, earlier], key=utc_marks.order) == [None, earlier, later]
