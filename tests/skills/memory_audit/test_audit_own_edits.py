import os

from harness.shared import allowed_paths, exit_codes, plain_words, text_lines
from harness.skills.memory_audit import audit_own_edits as audit
from harness.testing import generated
from tests import picks
from tests.fakes import Answer, FakeFiles, FakeGit

COLON = ":"
OPEN = "("
CLOSE = ")"


def field() -> str:
    return generated.digits(audit.FIELD_DIGITS)


def sentence(shape: str) -> str:
    return generated.lowercase_token() + plain_words.SPACE + shape + plain_words.SPACE + generated.lowercase_token()


def repo() -> str:
    return os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())


def options(place: str, staged: bool = False) -> audit.Options:
    path = os.path.join(place, generated.file_name(os.extsep + generated.lowercase_token()))
    return audit.Options(place, [path], staged)


def added(*lines: str) -> str:
    return "".join(audit.DIFF_ADDED + line + text_lines.LINE_END for line in lines)


def listed(*names: str) -> str:
    return "".join(name + text_lines.LINE_END for name in names)


def answering(
    diff: str, untracked: str = listed(), code: int = exit_codes.SUCCEEDED, error: str | None = None
) -> FakeGit:
    said = generated.lowercase_token() if error is None else error

    def answer(checkout: str | None, arguments: tuple[str, ...]) -> Answer:
        return (
            (code, diff, said)
            if picks.first(arguments) == audit.DIFF
            else (exit_codes.SUCCEEDED, untracked, generated.lowercase_token())
        )

    return FakeGit(answer)


def test_must_flag_an_iso_date() -> None:
    assert audit.scan(sentence(generated.calendar_day().isoformat())) == audit.ISO_DATE


def test_must_flag_a_timestamp() -> None:
    separator = audit.TIME_SEPARATOR
    stamp = field() + separator + field() + separator + field()
    assert audit.scan(sentence(stamp)) == audit.TIMESTAMP


def test_must_flag_run_narrative_in_any_case() -> None:
    assert audit.scan(sentence(picks.first(audit.RUN_NARRATIVE_WORDS).upper())) == audit.RUN_NARRATIVE


def test_must_flag_a_present_tense_status() -> None:
    assert (
        audit.scan(sentence(audit.PRESENT_LEAD + plain_words.SPACE + picks.first(audit.PRESENT_VERBS)))
        == audit.PRESENT_STATUS
    )


def test_must_flag_a_pending_work_claim() -> None:
    assert audit.scan(sentence(picks.first(audit.PENDING_WORDS))) == audit.PENDING_WORK


def test_must_flag_work_not_yet_landed() -> None:
    assert (
        audit.scan(sentence(audit.NOT_YET + plain_words.SPACE + picks.first(audit.NOT_YET_STATES)))
        == audit.PENDING_WORK
    )


def test_must_flag_an_incident_count() -> None:
    assert (
        audit.scan(sentence(picks.first(audit.COUNT_WORDS) + plain_words.SPACE + picks.first(audit.COUNTED_NOUNS)))
        == audit.INCIDENT_COUNT
    )


def test_control_a_word_no_count_names_before_a_counted_noun_stays_quiet() -> None:
    assert (
        audit.scan(sentence(generated.lowercase_token() + plain_words.SPACE + picks.first(audit.COUNTED_NOUNS))) is None
    )


def test_must_flag_a_measured_share() -> None:
    assert (
        audit.scan(sentence(generated.digits(audit.SHARE_DIGITS) + audit.PERCENT + plain_words.SPACE + audit.SHARE_OF))
        == audit.MEASURED_FIGURE
    )


def test_must_flag_a_measured_length() -> None:
    length = generated.digits(audit.LENGTH_DIGITS) + audit.HYPHEN + audit.CHARACTER
    assert audit.scan(sentence(length)) == audit.MEASURED_FIGURE


def test_must_flag_a_measured_size() -> None:
    size = str(generated.number()) + picks.first(audit.SIZE_UNITS) + plain_words.SPACE + picks.first(audit.SIZE_NOUNS)
    assert audit.scan(sentence(size)) == audit.MEASURED_FIGURE


def test_must_flag_first_person() -> None:
    assert (
        audit.scan(sentence(audit.FIRST_PERSON_SUBJECT + plain_words.SPACE + picks.first(audit.FIRST_PERSON_VERBS)))
        == audit.FIRST_PERSON
    )


def test_control_a_lowercase_subject_is_no_first_person() -> None:
    assert (
        audit.scan(
            sentence(audit.FIRST_PERSON_SUBJECT.lower() + plain_words.SPACE + picks.first(audit.FIRST_PERSON_VERBS))
        )
        is None
    )


def test_control_the_subject_ending_a_word_is_no_first_person() -> None:
    word = generated.uppercase_token() + audit.FIRST_PERSON_SUBJECT
    assert audit.scan(sentence(word + plain_words.SPACE + picks.first(audit.FIRST_PERSON_VERBS))) is None


def test_must_flag_a_recurrence_word() -> None:
    assert audit.scan(sentence(picks.first(audit.RECURRENCE_WORDS))) == audit.RECURRENCE_TALLY


def test_must_flag_a_recurrence_tally() -> None:
    assert audit.scan(sentence(OPEN + str(generated.number()) + audit.TALLY_MARK + CLOSE)) == audit.RECURRENCE_TALLY


def test_control_a_quoted_shape_is_named_not_asserted() -> None:
    shape = audit.QUOTE + picks.first(audit.RECURRENCE_WORDS) + audit.QUOTE
    assert audit.scan(sentence(shape)) is None


def test_control_a_line_with_no_shape_stays_quiet() -> None:
    assert audit.scan(generated.text()) is None


def test_must_keep_only_the_added_lines_of_a_diff() -> None:
    kept = generated.text()
    diff = (
        audit.DIFF_HEADER
        + generated.text()
        + text_lines.LINE_END
        + audit.DIFF_ADDED
        + kept
        + text_lines.LINE_END
        + generated.text()
        + text_lines.LINE_END
    )
    assert audit.added_lines(diff) == [kept]


def test_must_fail_a_banned_shape_in_an_added_line() -> None:
    line = sentence(picks.first(audit.RECURRENCE_WORDS))
    code, lines = audit.run(options(repo()), FakeFiles(), answering(added(line)))
    assert (code, audit.HIT.format(label=audit.RECURRENCE_TALLY, line=line) in lines) == (exit_codes.FAILED, True)


def test_must_cut_a_flagged_line_to_its_width() -> None:
    line = (
        sentence(picks.first(audit.RECURRENCE_WORDS)) + plain_words.SPACE + generated.lowercase_token(audit.HIT_WIDTH)
    )
    _, lines = audit.run(options(repo()), FakeFiles(), answering(added(line)))
    assert audit.HIT.format(label=audit.RECURRENCE_TALLY, line=line[: audit.HIT_WIDTH]) in lines


def test_must_fail_a_banned_shape_in_an_untracked_file() -> None:
    place, name = repo(), generated.file_name(os.extsep + generated.lowercase_token())
    files = FakeFiles({os.path.join(place, name): sentence(picks.first(audit.RECURRENCE_WORDS)) + text_lines.LINE_END})
    code, lines = audit.run(options(place), files, answering(added(), listed(name)))
    assert (code, picks.first(lines)) == (exit_codes.FAILED, audit.UNTRACKED.format(files=name))


def test_must_end_the_run_when_an_untracked_file_leads_outside_the_repo() -> None:
    place, outside = repo(), os.path.join(os.pardir, generated.lowercase_token())
    code, lines = audit.run(options(place), FakeFiles(), answering(added(), listed(outside)))
    refusal = allowed_paths.OUTSIDE.format(path=os.path.join(place, outside))
    assert (code, lines) == (exit_codes.FAILED, [audit.CANNOT_READ.format(rel=outside, error=refusal)])


def test_control_a_clean_diff_passes() -> None:
    added_lines = [generated.text()]
    code, lines = audit.run(options(repo()), FakeFiles(), answering(added(*added_lines)))
    assert (code, lines) == (exit_codes.SUCCEEDED, [audit.ADDED_COUNT.format(count=len(added_lines)), *audit.CLEAN])


def test_must_say_an_empty_diff_proves_nothing() -> None:
    added_lines: list[str] = []
    code, lines = audit.run(options(repo()), FakeFiles(), answering(added(*added_lines)))
    expected = [audit.ADDED_COUNT.format(count=len(added_lines)), audit.PROVES_NOTHING]
    assert (code, lines) == (exit_codes.SUCCEEDED, expected)


def test_must_end_the_run_when_git_diff_fails() -> None:
    error = generated.text()
    code, lines = audit.run(
        options(repo()), FakeFiles(), answering(added(), code=exit_codes.FAILED, error=error + text_lines.LINE_END)
    )
    assert (code, lines) == (exit_codes.FAILED, [audit.GIT_DIFF_FAILED.format(error=error)])


def test_must_read_the_staged_diff_when_asked() -> None:
    place, git = repo(), answering(added())
    chosen = options(place, staged=True)
    audit.run(chosen, FakeFiles(), git)
    assert (place, tuple(audit.diff_command(chosen.paths, True))) in git.calls


def test_control_the_working_tree_diff_reads_nothing_staged() -> None:
    git = answering(added())
    audit.run(options(repo()), FakeFiles(), git)
    assert all(audit.CACHED not in arguments for _, arguments in git.calls)
