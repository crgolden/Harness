import os

from harness.shared import allowed_paths, text_lines
from harness.skills.memory_audit import audit_own_edits as audit
from harness.testing import generated
from tests.fakes import Answer, FakeFiles, FakeGit

SPACE = " "
COLON = ":"
OPEN = "("
CLOSE = ")"


def field() -> str:
    return generated.digits(audit.FIELD_DIGITS)


def sentence(shape: str) -> str:
    return generated.lowercase_token() + SPACE + shape + SPACE + generated.lowercase_token()


def repo() -> str:
    return os.path.join(generated.uppercase_token(1) + COLON + os.sep, generated.lowercase_token())


def options(place: str, staged: bool = False) -> audit.Options:
    path = os.path.join(place, generated.file_name(os.extsep + generated.lowercase_token()))
    return audit.Options(place, [path], staged)


def added(*lines: str) -> str:
    return "".join(audit.DIFF_ADDED + line + text_lines.LINE_END for line in lines)


def listed(*names: str) -> str:
    return "".join(name + text_lines.LINE_END for name in names)


def answering(diff: str, untracked: str = listed(), code: int = 0, error: str | None = None) -> FakeGit:
    said = generated.lowercase_token() if error is None else error

    def answer(checkout: str | None, arguments: tuple[str, ...]) -> Answer:
        return (code, diff, said) if arguments[0] == audit.DIFF else (0, untracked, generated.lowercase_token())

    return FakeGit(answer)


def test_must_flag_an_iso_date() -> None:
    assert audit.scan(sentence(generated.calendar_day().isoformat())) == audit.ISO_DATE


def test_must_flag_a_timestamp() -> None:
    separator = audit.TIME_SEPARATOR
    stamp = field() + separator + field() + separator + field()
    assert audit.scan(sentence(stamp)) == audit.TIMESTAMP


def test_must_flag_run_narrative_in_any_case() -> None:
    assert audit.scan(sentence(audit.RUN_NARRATIVE_WORDS[0].upper())) == audit.RUN_NARRATIVE


def test_must_flag_a_present_tense_status() -> None:
    assert audit.scan(sentence(audit.PRESENT_LEAD + SPACE + audit.PRESENT_VERBS[0])) == audit.PRESENT_STATUS


def test_must_flag_a_pending_work_claim() -> None:
    assert audit.scan(sentence(audit.PENDING_WORDS[0])) == audit.PENDING_WORK


def test_must_flag_work_not_yet_landed() -> None:
    assert audit.scan(sentence(audit.NOT_YET + SPACE + audit.NOT_YET_STATES[0])) == audit.PENDING_WORK


def test_must_flag_an_incident_count() -> None:
    assert audit.scan(sentence(audit.COUNT_WORDS[0] + SPACE + audit.COUNTED_NOUNS[0])) == audit.INCIDENT_COUNT


def test_control_a_word_no_count_names_before_a_counted_noun_stays_quiet() -> None:
    assert audit.scan(sentence(generated.lowercase_token() + SPACE + audit.COUNTED_NOUNS[0])) is None


def test_must_flag_a_measured_share() -> None:
    assert (
        audit.scan(sentence(generated.digits(audit.SHARE_DIGITS) + audit.PERCENT + SPACE + audit.SHARE_OF))
        == audit.MEASURED_FIGURE
    )


def test_must_flag_a_measured_length() -> None:
    length = generated.digits(audit.LENGTH_DIGITS) + audit.HYPHEN + audit.CHARACTER
    assert audit.scan(sentence(length)) == audit.MEASURED_FIGURE


def test_must_flag_a_measured_size() -> None:
    size = str(generated.number()) + audit.SIZE_UNITS[0] + SPACE + audit.SIZE_NOUNS[0]
    assert audit.scan(sentence(size)) == audit.MEASURED_FIGURE


def test_must_flag_first_person() -> None:
    assert audit.scan(sentence(audit.FIRST_PERSON_SUBJECT + SPACE + audit.FIRST_PERSON_VERBS[0])) == audit.FIRST_PERSON


def test_control_a_lowercase_subject_is_no_first_person() -> None:
    assert audit.scan(sentence(audit.FIRST_PERSON_SUBJECT.lower() + SPACE + audit.FIRST_PERSON_VERBS[0])) is None


def test_control_the_subject_ending_a_word_is_no_first_person() -> None:
    word = generated.uppercase_token() + audit.FIRST_PERSON_SUBJECT
    assert audit.scan(sentence(word + SPACE + audit.FIRST_PERSON_VERBS[0])) is None


def test_must_flag_a_recurrence_word() -> None:
    assert audit.scan(sentence(audit.RECURRENCE_WORDS[0])) == audit.RECURRENCE_TALLY


def test_must_flag_a_recurrence_tally() -> None:
    assert audit.scan(sentence(OPEN + str(generated.number()) + audit.TALLY_MARK + CLOSE)) == audit.RECURRENCE_TALLY


def test_control_a_quoted_shape_is_named_not_asserted() -> None:
    shape = audit.QUOTE + audit.RECURRENCE_WORDS[0] + audit.QUOTE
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
    line = sentence(audit.RECURRENCE_WORDS[0])
    code, lines = audit.run(options(repo()), FakeFiles(), answering(added(line)))
    assert (code, audit.HIT.format(label=audit.RECURRENCE_TALLY, line=line) in lines) == (1, True)


def test_must_cut_a_flagged_line_to_its_width() -> None:
    line = sentence(audit.RECURRENCE_WORDS[0]) + SPACE + generated.lowercase_token(audit.HIT_WIDTH)
    _, lines = audit.run(options(repo()), FakeFiles(), answering(added(line)))
    assert audit.HIT.format(label=audit.RECURRENCE_TALLY, line=line[: audit.HIT_WIDTH]) in lines


def test_must_fail_a_banned_shape_in_an_untracked_file() -> None:
    place, name = repo(), generated.file_name(os.extsep + generated.lowercase_token())
    files = FakeFiles({os.path.join(place, name): sentence(audit.RECURRENCE_WORDS[0]) + text_lines.LINE_END})
    code, lines = audit.run(options(place), files, answering(added(), listed(name)))
    assert (code, lines[0]) == (1, audit.UNTRACKED.format(files=name))


def test_must_end_the_run_when_an_untracked_file_leads_outside_the_repo() -> None:
    place, outside = repo(), os.path.join(os.pardir, generated.lowercase_token())
    code, lines = audit.run(options(place), FakeFiles(), answering(added(), listed(outside)))
    refusal = allowed_paths.OUTSIDE.format(path=os.path.join(place, outside))
    assert (code, lines) == (1, [audit.CANNOT_READ.format(rel=outside, error=refusal)])


def test_control_a_clean_diff_passes() -> None:
    code, lines = audit.run(options(repo()), FakeFiles(), answering(added(generated.text())))
    assert (code, lines) == (0, [audit.ADDED_COUNT.format(count=1), *audit.CLEAN])


def test_must_say_an_empty_diff_proves_nothing() -> None:
    code, lines = audit.run(options(repo()), FakeFiles(), answering(added()))
    assert (code, lines) == (0, [audit.ADDED_COUNT.format(count=0), audit.PROVES_NOTHING])


def test_must_end_the_run_when_git_diff_fails() -> None:
    error = generated.text()
    code, lines = audit.run(options(repo()), FakeFiles(), answering(added(), code=1, error=error + text_lines.LINE_END))
    assert (code, lines) == (1, [audit.GIT_DIFF_FAILED.format(error=error)])


def test_must_read_the_staged_diff_when_asked() -> None:
    place, git = repo(), answering(added())
    chosen = options(place, staged=True)
    audit.run(chosen, FakeFiles(), git)
    assert (place, tuple(audit.diff_command(chosen.paths, True))) in git.calls


def test_control_the_working_tree_diff_reads_nothing_staged() -> None:
    git = answering(added())
    audit.run(options(repo()), FakeFiles(), git)
    assert all(audit.CACHED not in arguments for _, arguments in git.calls)
