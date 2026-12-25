import itertools
import os
from datetime import UTC, date, datetime
from typing import Any

import pytest

from harness.hooks import doc_state_check as check
from harness.shared import claude_temp, env_names, messages, plain_words, session_home, text_lines, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, fake_adapters


class UnreadableDocs(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.refusal = OSError(generated.text())

    def read_text(self, path: str, errors: str = text_lines.REPLACE) -> str:
        raise self.refusal


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = FakeFiles() if files is None else files
        self.doc = os.path.join(self.files.temp, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.account = os.path.join(self.files.temp, generated.lowercase_token())
        self.gate_root = os.path.join(self.files.temp, generated.lowercase_token())
        self.widened: messages.Text | None = None
        self.raised: Exception | None = None
        self.asked: list[object] = []
        self.recorded: list[BaseException] = []
        self.status_doc = generated.file_name(workspace_names.MARKDOWN_SUFFIX)

    def roots(self) -> tuple[str, ...]:
        return check.state_roots_under(self.account, self.gate_root)

    def widening(self, file_path: object) -> messages.Text | None:
        self.asked.append(file_path)
        if self.raised is not None:
            raise self.raised
        return self.widened

    def docs(self) -> check.Docs:
        return check.Docs(self.files, self.roots, self.widening, self.recorded.append, frozenset({self.status_doc}))

    def evaluate(self, text: object, path: str | None = None, old: str | None = None) -> check.Verdict:
        return check.evaluate(self.doc if path is None else path, text, old, docs=self.docs())


def day() -> date:
    return datetime.fromtimestamp(generated.number(), UTC).date()


def iso_date() -> str:
    return day().isoformat()


SLASH_SHAPES = tuple(itertools.product(check.SLASH_FIELD_WIDTHS, check.SLASH_FIELD_WIDTHS, check.SLASH_YEAR_WIDTHS))


def slash_date(widths: tuple[int, int, int]) -> str:
    return check.DATE_SLASH.join(generated.digits(width) for width in widths)


def month_date(month: str) -> str:
    moment = day()
    return month + generated.blank() + str(moment.day) + check.DAY_COMMA + generated.blank() + str(moment.year)


def words(*parts: str) -> str:
    return generated.blank().join(parts)


PHRASE_FREE_STATUSES = tuple(word for word in check.SHOUTED_STATUS_WORDS if word.lower() not in check.STATE_PHRASES)
PHRASE_STATUSES = tuple(word for word in check.SHOUTED_STATUS_WORDS if word.lower() in check.STATE_PHRASES)
STATUS = picks.first(check.SHOUTED_STATUS_WORDS)
STATE_PHRASE = picks.first(check.STATE_PHRASES)
HEADING_ONLY = picks.first(check.HEADING_ONLY_WORDS)
HEADER_NAME = picks.first(check.HEADER_NAMES)
ROOT_COUNT = len(check.state_roots_under(generated.lowercase_token(), generated.lowercase_token()))


def dated_status() -> str:
    return words(generated.text(), STATUS, iso_date())


def heading(*parts: str) -> str:
    return words(check.HEADING_MARK, *parts)


def header(name: str = HEADER_NAME) -> str:
    return name + check.HEADER_SEPARATOR + generated.blank() + generated.lowercase_token()


def reason(path: str, finding: str, line: str) -> str:
    what, remedy = check.FINDINGS[finding]
    return check.REASON_TEMPLATE.format(path=path, what=what, line=line, remedy=remedy)


@pytest.mark.parametrize("status", check.SHOUTED_STATUS_WORDS)
def test_must_deny_each_shouted_status_beside_an_iso_date(status: str) -> None:
    bench, line = Bench(), words(generated.text(), status, iso_date())
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.DATED_STATUS, line))


@pytest.mark.parametrize("widths", SLASH_SHAPES)
def test_must_deny_a_shouted_status_beside_each_shape_of_slashed_date(widths: tuple[int, int, int]) -> None:
    bench, line = Bench(), words(STATUS, slash_date(widths))
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.DATED_STATUS, line))


@pytest.mark.parametrize("month", check.MONTHS)
def test_must_deny_a_shouted_status_beside_a_date_naming_each_month(month: str) -> None:
    bench, line = Bench(), words(month_date(month), STATUS)
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.DATED_STATUS, line))


@pytest.mark.parametrize("status", PHRASE_FREE_STATUSES)
def test_control_each_shouted_status_no_state_phrase_matches_with_no_date_defers(status: str) -> None:
    assert Bench().evaluate(words(generated.text(), status)) == (check.DEFER, None)


@pytest.mark.parametrize("status", PHRASE_STATUSES)
def test_must_deny_each_shouted_status_a_state_phrase_matches_with_no_date(status: str) -> None:
    bench, line = Bench(), words(generated.text(), status)
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.GIT_DEPLOY_STATE, line))


def test_control_a_date_with_no_status_word_defers() -> None:
    assert Bench().evaluate(words(generated.text(), iso_date())) == (check.DEFER, None)


def test_control_a_number_grouped_by_commas_defers() -> None:
    grouped = check.DAY_COMMA.join((str(generated.number()), str(generated.number())))
    assert Bench().evaluate(words(generated.text(), grouped, generated.text())) == (check.DEFER, None)


def test_control_a_count_of_anything_defers() -> None:
    line = words(generated.text(), str(generated.number()), generated.lowercase_token())
    assert Bench().evaluate(line) == (check.DEFER, None)


def test_control_a_dated_finding_with_no_status_word_defers() -> None:
    line = words(generated.lowercase_token().capitalize(), iso_date() + check.HEADER_SEPARATOR, generated.text())
    assert Bench().evaluate(line) == (check.DEFER, None)


@pytest.mark.parametrize("status", PHRASE_FREE_STATUSES)
def test_control_each_status_word_no_state_phrase_matches_in_lowercase_beside_a_date_defers(status: str) -> None:
    assert Bench().evaluate(words(status.lower(), iso_date())) == (check.DEFER, None)


@pytest.mark.parametrize("status", PHRASE_STATUSES)
def test_must_deny_each_status_word_a_state_phrase_matches_in_lowercase_beside_a_date(status: str) -> None:
    bench, line = Bench(), words(status.lower(), iso_date())
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.GIT_DEPLOY_STATE, line))


@pytest.mark.parametrize("status", check.SHOUTED_STATUS_WORDS)
def test_control_each_status_word_run_into_a_longer_word_defers(status: str) -> None:
    word = generated.uppercase_token() + status + generated.uppercase_token()
    assert Bench().evaluate(words(word, iso_date())) == (check.DEFER, None)


@pytest.mark.parametrize("phrase", check.STATE_PHRASES)
def test_must_deny_each_phrase_of_the_writers_own_git_or_deploy_state(phrase: str) -> None:
    bench = Bench()
    line = words(generated.text(), phrase, generated.text())
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.GIT_DEPLOY_STATE, line))


@pytest.mark.parametrize("phrase", check.STATE_PHRASES)
def test_must_deny_each_state_phrase_in_capitals_with_any_whitespace_between_its_words(phrase: str) -> None:
    shouted = generated.blank().join(phrase.upper().split())
    assert picks.first(Bench().evaluate(words(generated.text(), shouted))) == check.DENY


@pytest.mark.parametrize("phrase", check.STATE_PHRASES)
def test_control_each_state_phrase_run_into_a_longer_word_defers(phrase: str) -> None:
    line = words(generated.text(), phrase + generated.lowercase_token())
    assert Bench().evaluate(line) == (check.DEFER, None)


@pytest.mark.parametrize("status", check.HEADING_ONLY_WORDS)
def test_must_deny_each_heading_word_asserting_a_present_condition(status: str) -> None:
    bench = Bench()
    line = heading(generated.text(), status)
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.HEADING_STATUS_FINDING, line))


def test_must_deny_a_heading_saying_what_is_currently_so() -> None:
    bench = Bench()
    line = heading(generated.text(), check.CURRENTLY, generated.lowercase_token())
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.HEADING_STATUS_FINDING, line))


@pytest.mark.parametrize("status", check.SHOUTED_STATUS_WORDS)
def test_must_deny_a_heading_carrying_each_shouted_status_with_no_date(status: str) -> None:
    bench = Bench()
    line = heading(generated.text(), status)
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.HEADING_STATUS_FINDING, line))


def test_must_deny_a_heading_at_the_deepest_level() -> None:
    line = words(check.HEADING_MARK * check.HEADING_DEPTH_LIMIT, generated.text(), HEADING_ONLY)
    assert picks.first(Bench().evaluate(line)) == check.DENY


def test_control_a_heading_deeper_than_markdown_allows_defers() -> None:
    line = words(check.HEADING_MARK * (check.HEADING_DEPTH_LIMIT + generated.count()), generated.text(), HEADING_ONLY)
    assert Bench().evaluate(line) == (check.DEFER, None)


def test_control_a_heading_indented_past_the_limit_defers() -> None:
    indent = generated.blank() * (check.HEADING_INDENT_LIMIT + generated.count())
    line = indent + heading(generated.text(), HEADING_ONLY)
    assert Bench().evaluate(line) == (check.DEFER, None)


def test_control_a_heading_mark_with_no_space_after_it_defers() -> None:
    line = check.HEADING_MARK + words(generated.lowercase_token(), HEADING_ONLY)
    assert Bench().evaluate(line) == (check.DEFER, None)


def test_control_a_heading_word_in_prose_defers() -> None:
    line = words(generated.text(), HEADING_ONLY)
    assert Bench().evaluate(line) == (check.DEFER, None)


@pytest.mark.parametrize("name", check.HEADER_NAMES)
def test_must_deny_each_pasted_response_header(name: str) -> None:
    bench, line = Bench(), words(generated.text(), header(name))
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.PASTED_HEADER_FINDING, line))


@pytest.mark.parametrize("name", check.HEADER_NAMES)
def test_must_deny_each_pasted_header_in_any_case(name: str) -> None:
    assert picks.first(Bench().evaluate(words(generated.text(), header(name).lower()))) == check.DENY


@pytest.mark.parametrize("name", check.HEADER_NAMES)
def test_control_each_header_name_with_no_value_after_it_defers(name: str) -> None:
    line = words(generated.text(), name + check.HEADER_SEPARATOR)
    assert Bench().evaluate(line) == (check.DEFER, None)


def test_must_name_a_heading_before_a_header_on_its_line() -> None:
    bench = Bench()
    line = heading(header(), HEADING_ONLY)
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.HEADING_STATUS_FINDING, line))


def test_must_name_a_header_before_a_dated_status_on_its_line() -> None:
    bench, line = Bench(), words(header(), STATUS, iso_date())
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.PASTED_HEADER_FINDING, line))


def test_must_name_a_dated_status_before_a_state_phrase_on_its_line() -> None:
    bench = Bench()
    line = words(STATE_PHRASE, STATUS, iso_date())
    assert bench.evaluate(line) == (check.DENY, reason(bench.doc, check.DATED_STATUS, line))


def test_must_name_the_first_offending_line() -> None:
    bench, first = Bench(), words(generated.text(), header())
    text = text_lines.LINE_END.join((generated.text(), first, dated_status()))
    assert bench.evaluate(text) == (check.DENY, reason(bench.doc, check.PASTED_HEADER_FINDING, first))


def test_must_quote_the_offending_line_stripped() -> None:
    bench, line = Bench(), dated_status()
    assert picks.second(bench.evaluate(generated.blank() + line + generated.blank())) == reason(
        bench.doc, check.DATED_STATUS, line
    )


def test_must_cut_the_quoted_line_at_its_limit() -> None:
    bench = Bench()
    line = words(dated_status(), generated.lowercase_token(check.LINE_LIMIT))
    assert picks.second(bench.evaluate(line)) == reason(bench.doc, check.DATED_STATUS, line[: check.LINE_LIMIT])


def test_control_a_status_inside_inline_code_defers() -> None:
    line = words(generated.text(), check.CODE_MARK + dated_status() + check.CODE_MARK)
    assert Bench().evaluate(line) == (check.DEFER, None)


def test_control_a_status_inside_double_quotes_defers() -> None:
    opening, closing = picks.first(check.QUOTE_PAIRS)
    assert Bench().evaluate(words(generated.text(), opening + dated_status() + closing)) == (check.DEFER, None)


def test_control_a_status_inside_single_quotes_defers() -> None:
    opening, closing = picks.second(check.QUOTE_PAIRS)
    assert Bench().evaluate(words(generated.text(), opening + dated_status() + closing)) == (check.DEFER, None)


def test_control_a_status_inside_curly_quotes_defers() -> None:
    opening, closing = picks.last(check.QUOTE_PAIRS)
    assert Bench().evaluate(words(generated.text(), opening + dated_status() + closing)) == (check.DEFER, None)


def test_must_judge_the_text_outside_a_quoted_span() -> None:
    opening, closing = picks.first(check.QUOTE_PAIRS)
    line = words(opening + generated.text() + closing, STATUS, iso_date())
    assert picks.first(Bench().evaluate(line)) == check.DENY


def test_control_a_status_inside_a_fence_in_the_new_text_defers() -> None:
    fence = picks.first(plain_words.FENCE_MARKS)
    assert Bench().evaluate(text_lines.LINE_END.join((fence, dated_status(), fence))) == (check.DEFER, None)


def test_control_a_tilde_fence_hides_its_lines_too() -> None:
    fence = picks.last(plain_words.FENCE_MARKS)
    assert Bench().evaluate(text_lines.LINE_END.join((fence, dated_status(), fence))) == (check.DEFER, None)


def test_control_an_indented_fence_hides_its_lines_too() -> None:
    fence = generated.blank() + picks.first(plain_words.FENCE_MARKS)
    assert Bench().evaluate(text_lines.LINE_END.join((fence, dated_status(), fence))) == (check.DEFER, None)


def test_must_judge_a_line_after_the_fence_closes() -> None:
    bench, fence, line = Bench(), picks.first(plain_words.FENCE_MARKS), dated_status()
    text = text_lines.LINE_END.join((fence, generated.text(), fence, line))
    assert bench.evaluate(text) == (check.DENY, reason(bench.doc, check.DATED_STATUS, line))


def test_control_plain_prose_defers() -> None:
    assert Bench().evaluate(text_lines.LINE_END.join((generated.text(), generated.text()))) == (check.DEFER, None)


def test_control_a_file_that_is_not_markdown_defers() -> None:
    bench = Bench()
    path = os.path.join(bench.files.temp, generated.lowercase_token())
    assert bench.evaluate(dated_status(), path) == (check.DEFER, None)


def test_must_judge_a_markdown_file_whose_suffix_is_in_capitals() -> None:
    bench = Bench()
    path = os.path.join(bench.files.temp, generated.lowercase_token() + workspace_names.MARKDOWN_SUFFIX.upper())
    assert picks.first(bench.evaluate(dated_status(), path)) == check.DENY


def test_control_no_path_defers_and_asks_nothing() -> None:
    bench = Bench()
    assert check.evaluate(None, dated_status(), None, docs=bench.docs()) == (check.DEFER, None)
    assert bench.asked == []


def test_must_build_the_live_docs_over_the_handed_adapters() -> None:
    adapters = fake_adapters()
    docs = check.process_docs(adapters)
    roots = check.state_roots_under(claude_temp.account_root_of(adapters), claude_temp.gate_slot_root_of(adapters))
    widening: Any = docs.widening
    assert (docs.files, docs.state_roots(), widening.func, widening.keywords, docs.record, docs.status_docs) == (
        adapters.files,
        roots,
        check.live_widening,
        dict(adapters=adapters),
        adapters.record,
        check.status_docs_in(adapters.environ),
    )


def test_must_read_the_status_docs_setting_as_lowercase_names_dropping_blanks() -> None:
    first, second = (
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    )
    named = os.pathsep.join((first.upper(), generated.blank(), generated.blank() + second))
    assert check.status_docs_in({env_names.HARNESS_STATUS_DOCS: named}) == frozenset({first, second})


def test_control_no_status_docs_setting_names_none() -> None:
    assert check.status_docs_in({}) == frozenset()


def test_must_refuse_an_edit_of_a_declaration_in_the_adapters_work_products_folder() -> None:
    adapters = fake_adapters()
    products = session_home.work_products_dir(claude_temp.account_root_of(adapters))
    path = os.path.join(products, generated.session_id() + session_home.JSON_SUFFIX)
    assert check.live_widening(path, adapters=adapters) is not None


def test_control_a_file_outside_the_adapters_work_products_folder_is_no_declaration() -> None:
    adapters = fake_adapters()
    path = os.path.join(os.path.abspath(generated.lowercase_token()), generated.session_id() + session_home.JSON_SUFFIX)
    assert check.live_widening(path, adapters=adapters) is None


def test_control_a_doc_in_the_handed_accounts_state_folder_defers() -> None:
    adapters = fake_adapters()
    folder = os.path.join(claude_temp.account_root_of(adapters), claude_temp.PARKING_LOT)
    path = os.path.join(folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    assert check.evaluate(path, dated_status(), docs=adapters) == (check.DEFER, None)


def test_control_text_that_is_no_string_defers() -> None:
    assert Bench().evaluate(generated.number()) == (check.DEFER, None)


def test_control_blank_text_defers() -> None:
    assert Bench().evaluate(generated.blank()) == (check.DEFER, None)


def test_control_a_doc_exempt_by_its_name_defers() -> None:
    bench = Bench()
    path = os.path.join(bench.files.temp, bench.status_doc.upper())
    assert bench.evaluate(dated_status(), path) == (check.DEFER, None)


@pytest.mark.parametrize("prefix", check.EXEMPT_PREFIXES)
def test_control_a_doc_exempt_by_each_prefix_defers(prefix: str) -> None:
    bench = Bench()
    name = prefix + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    assert bench.evaluate(dated_status(), os.path.join(bench.files.temp, name)) == (check.DEFER, None)


@pytest.mark.parametrize("part", sorted(check.EXEMPT_DIR_PARTS))
def test_control_a_doc_in_each_exempt_folder_in_capitals_defers(part: str) -> None:
    bench = Bench()
    folder = part.upper()
    path = check.SLASH.join((bench.files.temp, folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX)))
    assert bench.evaluate(dated_status(), path) == (check.DEFER, None)


@pytest.mark.parametrize("index", range(ROOT_COUNT))
def test_control_a_doc_under_each_session_state_folder_defers(index: int) -> None:
    bench = Bench()
    path = os.path.join(bench.roots()[index], generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    assert bench.evaluate(dated_status(), path) == (check.DEFER, None)


@pytest.mark.parametrize("index", range(ROOT_COUNT))
def test_must_judge_a_doc_in_a_folder_whose_name_starts_with_each_session_state_folders(index: int) -> None:
    bench = Bench()
    folder = bench.roots()[index] + generated.lowercase_token()
    path = os.path.join(folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    assert picks.first(bench.evaluate(dated_status(), path)) == check.DENY


def test_must_name_the_three_session_state_folders_and_the_gate_root() -> None:
    account, gate_root = generated.lowercase_token(), generated.lowercase_token()
    assert check.state_roots_under(account, gate_root) == (
        os.path.join(account, claude_temp.AUDITS),
        os.path.join(account, claude_temp.PARKING_LOT),
        os.path.join(account, claude_temp.WORK_PRODUCTS),
        gate_root,
    )


def fenced_doc(bench: Bench) -> tuple[str, str]:
    inside, after, fence = generated.text(), generated.text(), picks.first(plain_words.FENCE_MARKS)
    bench.files.texts[bench.doc] = text_lines.LINE_END.join((generated.text(), fence, inside, fence, after))
    return inside, after


def test_control_an_edit_landing_inside_a_fence_the_file_opened_earlier_defers() -> None:
    bench = Bench()
    inside, _ = fenced_doc(bench)
    assert bench.evaluate(dated_status(), old=inside) == (check.DEFER, None)


def test_must_judge_an_edit_landing_after_that_fence_closed() -> None:
    bench = Bench()
    _, after = fenced_doc(bench)
    assert picks.first(bench.evaluate(dated_status(), old=after)) == check.DENY


def test_must_judge_an_edit_whose_anchor_the_file_lacks() -> None:
    bench = Bench()
    fenced_doc(bench)
    assert picks.first(bench.evaluate(dated_status(), old=generated.text())) == check.DENY


def test_must_judge_an_edit_to_a_file_that_does_not_exist() -> None:
    assert picks.first(Bench().evaluate(dated_status(), old=generated.text())) == check.DENY


def test_must_judge_an_edit_to_an_unreadable_file_and_record_why() -> None:
    files = UnreadableDocs()
    bench = Bench(files)
    files.texts[bench.doc] = generated.text()
    assert picks.first(bench.evaluate(dated_status(), old=generated.text())) == check.DENY
    assert bench.recorded == [files.refusal]


def test_control_a_write_never_reads_the_file() -> None:
    files = UnreadableDocs()
    bench = Bench(files)
    files.texts[bench.doc] = generated.text()
    assert picks.first(bench.evaluate(dated_status())) == check.DENY
    assert bench.recorded == []


def declaration(bench: Bench) -> str:
    return os.path.join(bench.files.temp, claude_temp.WORK_PRODUCTS, generated.lowercase_token())


def test_must_deny_an_edit_of_a_declaration_with_the_cadence_checks_reason() -> None:
    bench = Bench()
    bench.widened, path = messages.Text(generated.text()), declaration(bench)
    assert bench.evaluate(generated.text(), path) == (check.DENY, bench.widened)
    assert bench.asked == [path]


def test_must_deny_a_blank_write_of_a_declaration() -> None:
    bench = Bench()
    bench.widened = messages.Text(generated.text())
    assert bench.evaluate(generated.blank(), declaration(bench)) == (check.DENY, bench.widened)


def test_must_ask_about_a_declaration_named_with_backslashes_in_capitals() -> None:
    bench = Bench()
    path = check.BACKSLASH.join(
        (generated.lowercase_token(), claude_temp.WORK_PRODUCTS.upper(), generated.lowercase_token())
    )
    bench.evaluate(generated.text(), path)
    assert bench.asked == [path]


def test_must_judge_a_doc_the_cadence_check_passes_like_any_doc() -> None:
    bench = Bench()
    path = os.path.join(
        bench.files.temp, claude_temp.WORK_PRODUCTS, generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )
    line = dated_status()
    assert bench.evaluate(line, path) == (check.DENY, reason(path, check.DATED_STATUS, line))


def test_control_a_path_outside_every_work_products_folder_asks_nothing() -> None:
    bench = Bench()
    bench.evaluate(dated_status())
    assert bench.asked == []


def test_must_deny_a_declaration_edit_the_cadence_check_could_not_judge_and_record_why() -> None:
    bench = Bench()
    bench.raised = RuntimeError(generated.text())
    expected = check.WIDENING_FAILED.format(kind=RuntimeError.__name__, detail=str(bench.raised))
    assert bench.evaluate(generated.text(), declaration(bench)) == (check.DENY, expected)
    assert bench.recorded == [bench.raised]


def test_must_cut_the_detail_of_an_error_the_cadence_check_raised() -> None:
    bench = Bench()
    detail = generated.lowercase_token(check.DETAIL_LIMIT + generated.count())
    bench.raised = RuntimeError(detail)
    expected = check.WIDENING_FAILED.format(kind=RuntimeError.__name__, detail=detail[: check.DETAIL_LIMIT])
    assert picks.second(bench.evaluate(generated.text(), declaration(bench))) == expected
