import os

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.backlog_audit import reconcile, repo_truth
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

OTHER_FILE = generated.extension()
TICK = "`"
HEADING = "## "
UNDER = reconcile.WORKTREE + plain_words.SPACE + reconcile.UNDER_WORD + plain_words.SPACE
COMMIT_COLUMNS = (reconcile.REPO, reconcile.HASH, reconcile.DATE, reconcile.SUBJECT)
BRANCH_COLUMNS = (reconcile.BRANCH, reconcile.REPO, reconcile.STATE)
DIRTY_COLUMNS = (reconcile.REPO, reconcile.CODE, reconcile.PATH)


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def branch_name() -> str:
    return generated.lowercase_token() + reconcile.SLASH + generated.lowercase_token()


def on_branch(name: str) -> str:
    return generated.text() + plain_words.SPACE + TICK + name + TICK + plain_words.SPACE + reconcile.BRANCH_WORD


def subject(verb: str, *subject_words: str) -> str:
    return plain_words.SPACE.join([verb.capitalize(), *subject_words])


def commit(repo: str, text: str) -> reconcile.Row:
    return {
        reconcile.REPO: repo,
        reconcile.HASH: generated.lowercase_token(),
        reconcile.DATE: generated.lowercase_token(),
        reconcile.SUBJECT: text,
    }


def dirty_row(repo: str) -> reconcile.Row:
    return {
        reconcile.REPO: repo,
        reconcile.CODE: generated.upper_letter(),
        reconcile.PATH: generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    }


def claim(*claim_words: str) -> str:
    return plain_words.SPACE.join([*claim_words, picks.first(reconcile.COMPLETION_TOKENS)])


class Dump:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.folder = drive_folder()
        self.doc = os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.out = os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.table(reconcile.COMMITS_FILE, COMMIT_COLUMNS, [])

    def table(self, name: str, columns: tuple[str, ...], rows: list[reconcile.Row]) -> None:
        lines = [reconcile.TAB.join(columns), *(reconcile.TAB.join(row[column] for column in columns) for row in rows)]
        self.files.write_text(os.path.join(self.folder, name), text_lines.LINE_END.join(lines) + text_lines.LINE_END)

    def run(self, *doc_lines: str, options: tuple[str, ...] = ()) -> tuple[int, list[str]]:
        self.files.write_text(self.doc, text_lines.LINE_END.join(doc_lines))
        parsed = reconcile.parser().parse_args([self.doc, self.folder, *options])
        return reconcile.run(parsed, self.files)


def probe(name: str, state: str) -> reconcile.Row:
    return {reconcile.BRANCH: name, reconcile.REPO: generated.repo_name(), reconcile.STATE: state}


def test_must_fail_a_branch_every_probe_finds_absent() -> None:
    dump, name = Dump(), branch_name()
    probes = [probe(name, repo_truth.ABSENT_STATE), probe(name, repo_truth.ABSENT_STATE)]
    dump.table(reconcile.BRANCHES_FILE, BRANCH_COLUMNS, probes)
    code, lines = dump.run(on_branch(name))
    assert (code, reconcile.PHANTOM.format(name=name, count=len(probes)) in lines) == (exit_codes.FAILED, True)


def test_control_a_branch_one_probe_finds_is_ok() -> None:
    dump, name = Dump(), branch_name()
    dump.table(
        reconcile.BRANCHES_FILE,
        BRANCH_COLUMNS,
        [probe(name, repo_truth.ABSENT_STATE), probe(name, reconcile.PRESENT_STATE)],
    )
    code, lines = dump.run(on_branch(name))
    assert (code, reconcile.PROBED_PRESENT.format(name=name) in lines) == (exit_codes.SUCCEEDED, True)


def test_must_report_an_unprobed_branch_as_a_lead_naming_its_last_part() -> None:
    first, last = generated.lowercase_token(), generated.lowercase_token()
    found = reconcile.branch_verdict(first + reconcile.SLASH + last, [], {})
    assert found == (False, reconcile.UNPROBED.format(name=first + reconcile.SLASH + last, base=last))


def test_must_accept_an_unprobed_branch_a_worktree_listing_names() -> None:
    first, last = generated.lowercase_token(), generated.lowercase_token()
    listing = reconcile.WORKTREE + plain_words.SPACE + drive_folder() + os.sep + last
    found = reconcile.branch_verdict(first + reconcile.SLASH + last, [], {generated.repo_name(): listing})
    assert found == (False, reconcile.LISTED.format(name=first + reconcile.SLASH + last))


def test_control_a_listing_naming_the_branch_but_no_worktree_counts_for_nothing() -> None:
    first, last = generated.lowercase_token(), generated.lowercase_token()
    found = reconcile.branch_verdict(
        first + reconcile.SLASH + last, [], {generated.repo_name(): generated.text() + plain_words.SPACE + last}
    )
    assert picks.second(found) == reconcile.UNPROBED.format(name=first + reconcile.SLASH + last, base=last)


def test_must_reject_a_keyword_near_the_word_branch() -> None:
    keyword = picks.first(reconcile.NOT_A_BRANCH)
    assert reconcile.branch_candidates(on_branch(keyword)) == (set(), {keyword})


def test_must_reject_a_keyword_in_capitals_near_the_word_branch() -> None:
    keyword = picks.first(reconcile.NOT_A_BRANCH).upper()
    assert reconcile.branch_candidates(on_branch(keyword)) == (set(), {keyword})


def test_must_reject_a_name_with_no_separator() -> None:
    name = generated.lowercase_token().capitalize()
    assert reconcile.branch_candidates(on_branch(name)) == (set(), {name})


def test_must_reject_a_worktree_folder_spelled_as_a_windows_path() -> None:
    name = branch_name() + reconcile.BACKSLASH + generated.lowercase_token()
    assert reconcile.branch_candidates(UNDER + name) == (set(), {name})


def test_must_find_a_worktree_folder_named_after_worktrees_under() -> None:
    name = branch_name()
    assert reconcile.branch_candidates(UNDER + name) == ({name}, set())


def test_must_skip_a_worktree_name_that_strips_to_nothing() -> None:
    assert reconcile.branch_candidates(UNDER + picks.second(reconcile.NAME_MARKS)) == (set(), set())


def test_must_name_the_words_ignored_as_not_branch_shaped() -> None:
    keyword = picks.first(reconcile.NOT_A_BRANCH)
    ignored = [keyword]
    failed, paragraphs = reconcile.phantom_paragraphs(on_branch(keyword), [], {})
    expected = [
        reconcile.PHANTOM_HEADING,
        reconcile.NO_BRANCH,
        reconcile.IGNORED.format(count=len(ignored), names=keyword),
    ]
    assert (failed, paragraphs) == (False, expected)


def test_must_name_no_lead_verb_for_a_subject_opening_with_no_letter() -> None:
    assert reconcile.lead_verb(str(generated.number()) + plain_words.SPACE + generated.text()) is None


def test_control_a_subject_with_no_lead_verb_pairs_with_no_inverse_verb() -> None:
    shared = generated.text()
    first = str(generated.number()) + plain_words.SPACE + shared
    assert reconcile.reversal_overlap(first, subject(picks.second(picks.first(reconcile.INVERSE)), shared)) is None


def test_must_pair_inverse_verbs_over_a_shared_subject() -> None:
    repo, shared = generated.repo_name(), sorted([generated.lowercase_token(), generated.lowercase_token()])
    removed, restored = picks.first(reconcile.INVERSE)
    first, second = commit(repo, subject(removed, *shared)), commit(repo, subject(restored, *shared))
    assert reconcile.find_reversals([first, second], reconcile.MIN_OVERLAP) == [(repo, first, second, shared)]


def test_control_inverse_verbs_over_different_subjects_are_no_pair() -> None:
    repo = generated.repo_name()
    removed, restored = picks.first(reconcile.INVERSE)
    rows = [commit(repo, subject(removed, generated.text())), commit(repo, subject(restored, generated.text()))]
    assert reconcile.find_reversals(rows, reconcile.MIN_OVERLAP) == []


def test_control_inverse_verbs_over_a_shared_subject_in_two_repos_are_no_pair() -> None:
    shared = [generated.lowercase_token(), generated.lowercase_token()]
    removed, restored = picks.first(reconcile.INVERSE)
    rows = [
        commit(generated.repo_name(), subject(removed, *shared)),
        commit(generated.repo_name(), subject(restored, *shared)),
    ]
    assert reconcile.find_reversals(rows, reconcile.MIN_OVERLAP) == []


def test_control_a_shared_subject_short_of_the_minimum_overlap_is_no_pair() -> None:
    repo, shared = generated.repo_name(), [generated.lowercase_token(), generated.lowercase_token()]
    removed, restored = picks.first(reconcile.INVERSE)
    rows = [commit(repo, subject(removed, *shared)), commit(repo, subject(restored, *shared))]
    assert reconcile.find_reversals(rows, generated.above(len(shared))) == []


def test_control_verbs_that_are_no_inverse_pair_cannot_be_a_reversal() -> None:
    shared = generated.text()
    verb = picks.first(picks.first(reconcile.INVERSE))
    assert reconcile.reversal_overlap(subject(verb, shared), subject(verb, shared)) is None


def test_must_take_a_revert_anywhere_in_either_subject_as_a_reversal() -> None:
    shared = generated.lowercase_token()
    first = subject(generated.lowercase_token(), shared)
    second = subject(generated.lowercase_token(), reconcile.REVERT, shared)
    assert reconcile.reversal_overlap(first, second) == {shared}


def test_must_leave_stop_words_and_the_lead_verbs_out_of_the_overlap() -> None:
    shared = generated.lowercase_token()
    removed, restored = picks.first(reconcile.INVERSE)
    stop = picks.first(reconcile.STOP)
    assert reconcile.reversal_overlap(subject(removed, stop, shared), subject(restored, stop, shared)) == {shared}


def test_must_print_a_reversal_pair_with_both_commits_and_the_shared_words() -> None:
    repo, shared = generated.repo_name(), [generated.lowercase_token()]
    first, second = commit(repo, generated.text()), commit(repo, generated.text())
    found = reconcile.reversal_paragraphs([(repo, first, second, shared)])
    pair = [
        reconcile.REVERSAL_FIRST.format(
            repo=repo, hash=first[reconcile.HASH], date=first[reconcile.DATE], subject=first[reconcile.SUBJECT]
        ),
        reconcile.REVERSAL_SECOND.format(
            hash=second[reconcile.HASH], date=second[reconcile.DATE], subject=second[reconcile.SUBJECT]
        ),
        reconcile.REVERSAL_SHARED.format(words=picks.first(shared)),
        reconcile.REVERSAL_ADVICE,
    ]
    assert found == [reconcile.REVERSAL_HEADING, text_lines.LINE_END.join(pair)]


def test_must_say_no_reversal_was_detected_when_none_was() -> None:
    expected = [reconcile.REVERSAL_HEADING, text_lines.LINE_END.join(reconcile.NO_REVERSAL)]
    assert reconcile.reversal_paragraphs([]) == expected


def test_must_say_no_working_tree_is_dirty_when_none_is() -> None:
    assert reconcile.uncommitted_paragraphs([]) == [reconcile.DIRTY_HEADING, reconcile.NO_DIRTY]


def dirty_path(row: dict[str, str]) -> str:
    return reconcile.DIRTY_PATH.format(code=row[reconcile.CODE], path=row[reconcile.PATH])


def test_must_list_the_first_dirty_paths_and_count_the_rest() -> None:
    repo = generated.repo_name()
    shown = [dirty_row(repo) for _ in range(reconcile.LISTED_DIRTY)]
    rest = [dirty_row(repo) for _ in range(generated.count())]
    rows = [*shown, *rest]
    listed = picks.second(reconcile.uncommitted_paragraphs(rows)).split(text_lines.LINE_END)
    assert listed == [
        reconcile.DIRTY_REPO.format(repo=repo, count=len(rows)),
        *(dirty_path(row) for row in shown),
        reconcile.DIRTY_MORE.format(count=len(rest)),
        reconcile.DIRTY_ADVICE.format(repo=repo),
    ]


def test_control_exactly_the_listed_number_of_dirty_paths_counts_no_remainder() -> None:
    repo = generated.repo_name()
    rows = [dirty_row(repo) for _ in range(reconcile.LISTED_DIRTY)]
    listed = picks.second(reconcile.uncommitted_paragraphs(rows)).split(text_lines.LINE_END)
    assert listed == [
        reconcile.DIRTY_REPO.format(repo=repo, count=len(rows)),
        *(dirty_path(row) for row in rows),
        reconcile.DIRTY_ADVICE.format(repo=repo),
    ]


def test_must_report_a_completion_claim_sharing_too_few_words_with_the_commits() -> None:
    title, line = generated.lowercase_token(), claim(generated.lowercase_token())
    doc_lines, unmatched = [HEADING + title, line], [line]
    shared_words: set[str] = set()
    found = reconcile.unmatched_paragraphs(doc_lines, shared_words, reconcile.CLAIM_OVERLAP)
    claimed = [
        reconcile.UNMATCHED_CLAIM.format(line=len(doc_lines), section=title, text=line),
        reconcile.UNMATCHED_OVERLAP.format(count=len(shared_words)),
    ]
    assert found == [
        reconcile.UNMATCHED_HEADING,
        text_lines.LINE_END.join(claimed),
        reconcile.UNMATCHED_COUNT.format(count=len(unmatched)),
    ]


def test_control_a_completion_claim_sharing_enough_words_is_matched() -> None:
    shared = {generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()}
    found = reconcile.unmatched_paragraphs([claim(*sorted(shared))], shared, reconcile.CLAIM_OVERLAP)
    assert found == [reconcile.UNMATCHED_HEADING, text_lines.LINE_END.join(reconcile.ALL_MATCHED)]


def test_must_own_a_claim_under_a_heading_with_no_title_by_the_untitled_section() -> None:
    line = claim(generated.lowercase_token())
    doc_lines = [HEADING, line]
    found = list(reconcile.completion_lines(doc_lines))
    assert found == [(len(doc_lines), line, reconcile.UNTITLED)]


def test_control_a_heading_carrying_a_completion_marker_is_no_claim() -> None:
    found = list(reconcile.completion_lines([HEADING + claim(generated.lowercase_token())]))
    assert found == []


def test_must_own_a_claim_before_any_heading_by_the_preamble() -> None:
    line = claim(generated.lowercase_token())
    assert list(reconcile.completion_lines([line])) == [(text_lines.FIRST_LINE, line, reconcile.PREAMBLE)]


def test_must_leave_out_a_tsv_row_whose_column_count_differs_from_the_header() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    value = generated.lowercase_token()
    lines = [
        first + reconcile.TAB + second + text_lines.LINE_END,
        value + text_lines.LINE_END,
        value + reconcile.TAB + value + text_lines.LINE_END,
    ]
    assert reconcile.tsv_rows(lines) == [{first: value, second: value}]


def test_must_read_no_rows_from_a_tsv_holding_no_lines() -> None:
    assert reconcile.tsv_rows([]) == []


def test_must_read_no_rows_from_a_tsv_the_dump_does_not_hold() -> None:
    assert reconcile.load_tsv(drive_folder(), reconcile.DIRTY_FILE, FakeFiles()) == []


def test_must_read_every_status_file_but_the_summary() -> None:
    folder, repo, text = drive_folder(), generated.repo_name(), generated.text()
    files = FakeFiles(
        {
            os.path.join(folder, repo + reconcile.DUMP_SUFFIX): text,
            os.path.join(folder, reconcile.SUMMARY_FILE): generated.text(),
            os.path.join(folder, generated.file_name(OTHER_FILE)): generated.text(),
        }
    )
    assert reconcile.load_dumps(folder, files) == {repo: text}


def test_must_refuse_a_dump_with_no_commits_file() -> None:
    dump = Dump()
    dump.files.remove(os.path.join(dump.folder, reconcile.COMMITS_FILE))
    path = os.path.join(dump.folder, reconcile.COMMITS_FILE)
    assert dump.run(generated.text()) == (exit_codes.FAILED, [reconcile.MISSING_COMMITS.format(path=path)])


def test_must_open_the_report_with_the_document_and_the_window() -> None:
    dump, repo = Dump(), generated.repo_name()
    repos, commits = [repo], [commit(repo, generated.text())]
    dump.table(reconcile.COMMITS_FILE, COMMIT_COLUMNS, commits)
    dump.files.write_text(os.path.join(dump.folder, repo + reconcile.DUMP_SUFFIX), generated.text())
    code, lines = dump.run(generated.text())
    title = reconcile.TITLE.format(name=os.path.basename(dump.doc))
    first, second, *_ = lines
    window = reconcile.WINDOW.format(commits=len(commits), repos=len(repos))
    assert (code, first, second) == (exit_codes.SUCCEEDED, title, window)


def test_must_close_the_report_with_the_thresholds_the_options_set() -> None:
    dump, pairs, claims = Dump(), generated.number(), generated.number()
    options = (reconcile.MIN_OVERLAP_OPTION, str(pairs), reconcile.CLAIM_OVERLAP_OPTION, str(claims))
    _, lines = dump.run(generated.text(), options=options)
    assert picks.last(lines) == reconcile.THRESHOLDS.format(pairs=pairs, claims=claims)


def test_must_write_the_report_to_the_out_file_and_say_so() -> None:
    dump = Dump()
    _, lines = dump.run(generated.text(), options=(reconcile.OUT, dump.out))
    *report, wrote = lines
    assert (dump.files.stored(dump.out), wrote) == (
        text_lines.PARAGRAPH_BREAK.join(report) + text_lines.LINE_END,
        reconcile.WROTE.format(path=dump.out),
    )
