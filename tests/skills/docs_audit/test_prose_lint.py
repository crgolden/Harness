import os
from argparse import Namespace

from harness.shared import text_lines, workspace_names, workspace_repos
from harness.skills.docs_audit import prose_lint as pl
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import drive

FENCE = "```"


def word() -> str:
    return generated.short_word()


def filler() -> str:
    return f"{word()} {word()} {word()}"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


class Doc:
    def __init__(self, *lines: str) -> None:
        self.files = FakeFiles()
        self.workspace = drive_folder()
        self.repo = generated.repo_name()
        index = f"| `{self.repo}/` | {filler()} |\n"
        self.files.write_text(os.path.join(self.workspace, workspace_names.AGENTS_MD), index)
        self.path = os.path.join(self.workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.files.write_text(self.path, text_lines.LINE_END.join(lines))

    def run(self, fleet: bool = False, record: str | None = None) -> tuple[int, list[str]]:
        return pl.run(Namespace(doc=self.path, fleet=fleet, record=record), self.workspace, self.files)


def test_control_a_plain_line_holds_no_definitive_hit() -> None:
    assert pl.scan_line(filler()) == []


def test_must_fire_on_an_iso_date() -> None:
    day = generated.calendar_day()
    assert pl.scan_line(f"{word()} {day.isoformat()} {word()}.") == [(pl.DATE, day.isoformat())]


def test_must_fire_on_a_commit_sha() -> None:
    sha = generated.hex_token()
    assert pl.scan_line(f"{word()} {sha} {word()}.") == [(pl.SHA, sha)]


def test_must_fire_on_an_em_dash() -> None:
    assert pl.scan_line(f"{word()} {pl.EM_DASH} {word()}.") == [(pl.EMDASH, pl.EM_DASH)]


def test_must_fire_on_a_first_person_sentence() -> None:
    phrase = f"{pl.FIRST_PERSON_SUBJECTS[0]} {pl.FIRST_PERSON_VERBS[1]}"
    assert pl.scan_line(f"{phrase} {filler()}.") == [(pl.FIRST_PERSON, phrase)]


def test_control_a_first_person_subject_inside_a_word_is_no_sentence() -> None:
    subject = pl.FIRST_PERSON_SUBJECTS[1]
    assert pl.scan_line(f"{word()}{subject} {pl.FIRST_PERSON_VERBS[1]} {word()}.") == []


def test_must_fire_on_a_tell_phrase() -> None:
    tell = pl.TELL_WORDS[1]
    assert pl.scan_line(f"{word()} {tell} {word()}.") == [(pl.TELL, tell)]


def test_must_fire_on_a_tell_in_any_case() -> None:
    tell = pl.TELL_WORDS[0]
    assert pl.scan_line(f"{word()} {tell.upper()} {word()}.") == [(pl.TELL, tell.upper())]


def test_control_a_tell_inside_quotes_is_named_not_used() -> None:
    assert pl.scan_line(f'{word()} "{pl.TELL_WORDS[0]}" {word()}.') == []


def test_control_a_tell_inside_a_code_span_is_named_not_used() -> None:
    assert pl.scan_line(f"{word()} `{pl.TELL_WORDS[0]}` {word()}.") == []


def test_must_fire_on_a_shouted_status_word() -> None:
    shouted = pl.SHOUTED_WORDS[0]
    assert pl.scan_line(f"{shouted} {filler()}.") == [(pl.SHOUTED_STATUS, shouted)]


def test_control_a_status_word_in_lowercase_is_not_shouted() -> None:
    assert pl.scan_line(f"{pl.SHOUTED_WORDS[0].lower()} {filler()}.") == []


def test_must_fire_on_a_british_plural() -> None:
    spelling = pl.BRITISH_PLURALS[0] + pl.PLURAL_ENDING
    assert pl.scan_line(f"{word()} {spelling} {word()}.") == [(pl.BRITISH, spelling)]


def test_must_fire_on_a_british_word_lowercased() -> None:
    spelling = pl.BRITISH_WORDS[0]
    assert pl.scan_line(f"{word()} {spelling.capitalize()} {word()}.") == [(pl.BRITISH, spelling)]


def test_must_fire_on_a_british_ise_stem() -> None:
    spelling = pl.BRITISH_ISE_STEMS[0] + pl.ISE_ENDING
    assert pl.scan_line(f"{word()} {spelling} {word()}.") == [(pl.BRITISH, spelling)]


def test_control_an_american_ize_stem_is_not_british() -> None:
    assert pl.british_hit(f"{word()} {pl.BRITISH_ISE_STEMS[0]}{pl.AMERICAN_IZE_ENDING} {word()}.") is None


def test_must_find_a_british_spelling_after_an_american_one_on_the_same_line() -> None:
    american, british = pl.BRITISH_ISE_STEMS[0] + pl.AMERICAN_IZE_ENDING, pl.BRITISH_PLURALS[1]
    assert pl.british_hit(f"{american} {word()}, {word()} {british} {word()}.") == british


def test_must_report_the_first_british_spelling_on_a_line() -> None:
    first, second = pl.BRITISH_WORDS[1], pl.BRITISH_PLURALS[0]
    assert pl.british_hit(f"{word()} {first} {word()} {second}.") == first


def test_must_report_a_sentence_over_the_word_limit_as_advisory_only() -> None:
    sentence = " ".join(word() for _ in range(pl.LONG_SENTENCE_WORDS + 1)) + "."
    expected = [(pl.LONG_SENTENCE, pl.WORDS.format(count=pl.LONG_SENTENCE_WORDS + 1))]
    assert (pl.advisory_line(sentence, None), pl.scan_line(sentence)) == (expected, [])


def sentence_at_the_limit() -> str:
    return " ".join(word() for _ in range(pl.LONG_SENTENCE_WORDS)) + "."


def test_control_a_sentence_at_the_word_limit_is_no_long_sentence() -> None:
    assert pl.advisory_line(sentence_at_the_limit(), None) == []


def test_must_judge_each_sentence_of_a_line_apart() -> None:
    assert pl.advisory_line(f"{sentence_at_the_limit()} {sentence_at_the_limit()}", None) == []


def test_must_report_a_reasoning_connective_as_advisory_only() -> None:
    connective = pl.REASONING_WORDS[0]
    text = f"{word()} {connective} {word()}."
    assert (pl.advisory_line(text, None), pl.scan_line(text)) == ([(pl.REASONING, connective)], [])


def test_must_report_a_figure_with_a_unit_as_advisory_only() -> None:
    figure = f"{generated.number()} {pl.UNITS[0]}"
    text = f"{word()} {figure} {word()}."
    assert (pl.advisory_line(text, None), pl.scan_line(text)) == ([(pl.FIGURE, figure)], [])


def test_must_report_a_repo_name_only_in_a_fleet_doc() -> None:
    repo = generated.repo_name()
    repos = workspace_repos.pattern([repo, generated.repo_name()])
    text = f"{repo} {filler()}."
    assert (pl.advisory_line(text, repos), pl.advisory_line(text, None)) == ([(pl.REPO_NAME, repo)], [])


def test_must_skip_a_fenced_line_and_judge_the_line_after_the_fence() -> None:
    told = f"{word()} {pl.TELL_WORDS[1]} {word()}"
    doc_lines = (FENCE, told, FENCE, told)
    doc = Doc(*doc_lines)
    assert pl.lint(doc.path, None, doc.files) == ([(len(doc_lines), pl.TELL, pl.TELL_WORDS[1], told)], [])


def test_must_skip_a_blank_line() -> None:
    doc = Doc(generated.blank(), filler())
    assert pl.lint(doc.path, None, doc.files) == ([], [])


def test_must_exit_1_printing_each_definitive_and_advisory_hit() -> None:
    told = f"{word()} {pl.TELL_WORDS[1]} {pl.REASONING_WORDS[0]} {word()}"
    doc = Doc(told)
    assert doc.run() == (
        pl.DEFINITIVE_EXIT,
        [
            pl.DEFINITIVE_ROW.format(doc=doc.path, number=1, label=pl.TELL, found=pl.TELL_WORDS[1], text=told),
            pl.ADVISORY_ROW.format(doc=doc.path, number=1, label=pl.REASONING, found=pl.REASONING_WORDS[0]),
            pl.SUMMARY.format(definitive=1, advisory=1),
        ],
    )


def test_must_cut_a_printed_line_to_its_width() -> None:
    told = f"{pl.TELL_WORDS[1]} {generated.lowercase_token(pl.TEXT_WIDTH)}"
    doc = Doc(told)
    assert doc.run()[1][0].endswith(told[: pl.TEXT_WIDTH])


def test_must_name_the_workspaces_repos_with_fleet() -> None:
    doc = Doc()
    doc.files.write_text(doc.path, f"{doc.repo} {filler()}.")
    assert doc.run(fleet=True)[1][0] == pl.ADVISORY_ROW.format(
        doc=doc.path, number=1, label=pl.REPO_NAME, found=doc.repo
    )


def test_must_write_the_receipt_naming_the_doc_on_a_clean_pass() -> None:
    doc = Doc(filler())
    record = os.path.join(doc.workspace, generated.lowercase_token())
    code, lines = doc.run(record=record)
    receipt = doc.files.read_bytes(os.path.join(record, pl.RECEIPT_NAME))
    assert (code, lines[-1], receipt) == (
        0,
        pl.RECORDED.format(record=record),
        (doc.path + text_lines.LINE_END).encode(),
    )


def test_control_a_clean_pass_naming_no_record_writes_no_receipt() -> None:
    doc = Doc(filler())
    before = set(doc.files.texts)
    assert (doc.run(), set(doc.files.texts)) == ((0, [pl.SUMMARY.format(definitive=0, advisory=0)]), before)


def test_control_a_definitive_hit_writes_no_receipt() -> None:
    doc = Doc(f"{word()} {pl.TELL_WORDS[1]} {word()}")
    record = os.path.join(doc.workspace, generated.lowercase_token())
    doc.run(record=record)
    assert doc.files.exists(os.path.join(record, pl.RECEIPT_NAME)) is False
