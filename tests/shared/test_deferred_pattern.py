import re

from harness.shared import deferred_pattern
from harness.testing import generated


class Build:
    def __init__(self, text: str) -> None:
        self.text = text
        self.built: list[re.Pattern[str]] = []

    def __call__(self) -> re.Pattern[str]:
        self.built.append(re.compile(re.escape(self.text)))
        return self.built[-1]


def test_must_not_compile_a_pattern_nothing_has_used() -> None:
    build = Build(generated.lowercase_token())
    deferred_pattern.deferred(build)
    assert build.built == []


def test_must_compile_once_however_often_it_is_used() -> None:
    build = Build(generated.lowercase_token())
    pattern = deferred_pattern.deferred(build)
    pattern.search(build.text)
    pattern.search(build.text)
    [compiled] = build.built
    assert pattern.pattern == compiled.pattern


def test_must_match_what_the_compiled_pattern_matches() -> None:
    text = generated.lowercase_token()
    assert deferred_pattern.deferred(Build(text)).findall(text + text) == [text, text]


def test_control_must_not_match_other_text() -> None:
    text, other = generated.distinct_letters(len((str, str)))
    assert deferred_pattern.deferred(Build(text)).search(other) is None


def test_must_give_the_compiled_patterns_own_text() -> None:
    text = generated.lowercase_token()
    assert deferred_pattern.deferred(Build(text)).pattern == re.escape(text)
