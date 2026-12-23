import os

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.backlog_audit import check_migrated
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

MAP_FILE = generated.extension()


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def row(phrase: str, target: str) -> str:
    return phrase + check_migrated.TAB + target


def repeated(phrase: str, times: int) -> str:
    return (plain_words.SPACE + phrase) * times + text_lines.LINE_END


class CountingFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.reads: list[str] = []

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        self.reads.append(path)
        return super().read_text(path, errors)


class Docs:
    def __init__(self) -> None:
        self.folder = drive_folder()
        self.files = CountingFiles()
        self.map = os.path.join(self.folder, generated.file_name(MAP_FILE))

    def target(self, text: str, folder: str | None = None) -> str:
        name = generated.file_name(workspace_names.MARKDOWN_SUFFIX)
        self.files.write_text(os.path.join(folder or self.folder, name), text)
        return name

    def run(self, *rows: str, options: tuple[str, ...] = ()) -> tuple[int, list[str]]:
        self.files.write_text(self.map, text_lines.LINE_END.join(rows) + text_lines.LINE_END)
        return check_migrated.run(check_migrated.parser().parse_args([self.map, *options]), self.files)


def summary(ok: tuple[str, ...] = (), missing: tuple[str, ...] = (), weak: tuple[str, ...] = ()) -> str:
    return check_migrated.SUMMARY.format(ok=len(ok), missing=len(missing), weak=len(weak))


def verified_hits() -> int:
    return generated.positive_below(check_migrated.MAX_HITS)


def test_must_verify_a_phrase_the_target_carries_in_another_case() -> None:
    docs, phrase, hits = Docs(), generated.text(), verified_hits()
    name = docs.target(repeated(phrase.upper(), hits))
    rows = (row(phrase, name),)
    found = docs.run(*rows)
    verified = check_migrated.VERIFIED.format(hits=hits, target=name, phrase=phrase)
    assert found == (exit_codes.SUCCEEDED, [verified, summary(ok=rows)])


def test_must_verify_a_short_distinct_identifier_matching_at_most_the_few_hits_allowed() -> None:
    docs, phrase = Docs(), generated.uppercase_token()
    name = docs.target(repeated(phrase, check_migrated.FEW_HITS))
    rows = (row(phrase, name),)
    code, lines = docs.run(*rows)
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, summary(ok=rows))


def test_must_judge_a_short_phrase_matching_more_than_the_few_hits_allowed_unfalsifiable() -> None:
    docs, phrase = Docs(), generated.uppercase_token()
    hits = generated.above(check_migrated.FEW_HITS, check_migrated.MAX_HITS)
    name = docs.target(repeated(phrase, hits))
    rows = (row(phrase, name),)
    found = docs.run(*rows)
    weak = check_migrated.UNFALSIFIABLE.format(target=name, hits=hits, phrase=phrase)
    assert found == (
        exit_codes.FAILED,
        [weak, text_lines.LINE_END.join([summary(weak=rows), check_migrated.WEAK_ADVICE])],
    )


def test_must_verify_a_long_phrase_matching_exactly_the_hit_limit() -> None:
    docs, phrase = Docs(), generated.text()
    name = docs.target(repeated(phrase, check_migrated.MAX_HITS))
    rows = (row(phrase, name),)
    code, lines = docs.run(*rows)
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, summary(ok=rows))


def test_must_judge_a_long_phrase_matching_more_than_the_hit_limit_unfalsifiable() -> None:
    docs, phrase = Docs(), generated.text()
    name = docs.target(
        repeated(phrase, generated.above(check_migrated.MAX_HITS, check_migrated.MAX_HITS + check_migrated.MAX_HITS))
    )
    rows = (row(phrase, name),)
    code, lines = docs.run(*rows)
    assert (code, picks.last(lines)) == (
        exit_codes.FAILED,
        text_lines.LINE_END.join([summary(weak=rows), check_migrated.WEAK_ADVICE]),
    )


def test_must_report_a_phrase_the_target_lacks_as_missing() -> None:
    docs, phrase = Docs(), generated.text()
    name = docs.target(repeated(generated.text(), verified_hits()))
    rows = (row(phrase, name),)
    found = docs.run(*rows)
    missing = check_migrated.MISSING_PHRASE.format(target=name, phrase=phrase)
    assert found == (
        exit_codes.FAILED,
        [missing, text_lines.LINE_END.join([summary(missing=rows), *check_migrated.MISSING_ADVICE])],
    )


def test_must_report_a_target_that_does_not_exist_as_a_missing_file() -> None:
    docs, phrase, name = Docs(), generated.text(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    code, lines = docs.run(row(phrase, name))
    assert (code, picks.first(lines)) == (
        exit_codes.FAILED,
        check_migrated.MISSING_FILE.format(target=name, phrase=phrase),
    )


def test_must_report_a_line_with_no_tab_as_a_bad_line() -> None:
    docs, raw = Docs(), generated.text()
    code, lines = docs.run(raw)
    assert (code, picks.first(lines)) == (exit_codes.FAILED, check_migrated.BAD_LINE.format(raw=raw))


def test_must_print_nothing_for_a_blank_line_or_a_comment() -> None:
    docs, phrase, hits = Docs(), generated.text(), verified_hits()
    name = docs.target(repeated(phrase, hits))
    comment = check_migrated.COMMENT + plain_words.SPACE + generated.text()
    rows = (row(phrase, name),)
    found = docs.run(comment, generated.blank(), *rows)
    verified = check_migrated.VERIFIED.format(hits=hits, target=name, phrase=phrase)
    assert found == (exit_codes.SUCCEEDED, [verified, summary(ok=rows)])


def test_must_read_targets_under_the_root_option_in_place_of_the_maps_folder() -> None:
    docs, phrase, root = Docs(), generated.text(), drive_folder()
    name = docs.target(repeated(phrase, verified_hits()), root)
    rows = (row(phrase, name),)
    code, lines = docs.run(*rows, options=(check_migrated.ROOT, root))
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, summary(ok=rows))


def test_must_honor_a_lower_hit_limit_option() -> None:
    docs, phrase, limit = Docs(), generated.text(), generated.number(check_migrated.FEW_HITS, check_migrated.MAX_HITS)
    name = docs.target(repeated(phrase, generated.above(limit, check_migrated.MAX_HITS)))
    rows = (row(phrase, name),)
    code, lines = docs.run(*rows, options=(check_migrated.MAX_HITS_OPTION, str(limit)))
    assert (code, picks.last(lines)) == (
        exit_codes.FAILED,
        text_lines.LINE_END.join([summary(weak=rows), check_migrated.WEAK_ADVICE]),
    )


def test_must_honor_a_shorter_specific_length_option() -> None:
    docs, phrase = Docs(), generated.uppercase_token()
    name = docs.target(repeated(phrase, generated.above(check_migrated.FEW_HITS, check_migrated.MAX_HITS)))
    rows = (row(phrase, name),)
    code, lines = docs.run(*rows, options=(check_migrated.MIN_LEN_OPTION, str(len(phrase))))
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, summary(ok=rows))


def test_must_read_a_target_named_by_two_rows_once() -> None:
    docs, first, second = Docs(), generated.text(), generated.text()
    name = docs.target(repeated(first, verified_hits()) + repeated(second, verified_hits()))
    docs.run(row(first, name), row(second, name))
    assert docs.files.reads == [docs.map, os.path.join(docs.folder, name)]


def test_must_count_every_verdict_of_a_mixed_map() -> None:
    docs, phrase = Docs(), generated.text()
    name = docs.target(repeated(phrase, verified_hits()))
    verified = (row(phrase, name),)
    missing = (generated.text(), row(generated.text(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)))
    code, lines = docs.run(*verified, *missing)
    report = text_lines.LINE_END.join([summary(ok=verified, missing=missing), *check_migrated.MISSING_ADVICE])
    assert (code, picks.last(lines)) == (exit_codes.FAILED, report)
