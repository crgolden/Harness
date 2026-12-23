import base64
import json
import os

import pytest

from harness.shared import plain_words, text_lines, workspace_names
from harness.skills.repos_audit import common, findings_ledger, inventory
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, narrowed
from tests.words import drive, folder

TAB = "\t"
KEY_JOIN = "_"
PLACEHOLDER_OPEN = "<"
PLACEHOLDER_CLOSE = ">"
STATEMENT_JOIN = "; "
ASSIGN = " = "
PEM_BEGIN = inventory.PEM_BEGIN + inventory.PEM_TAIL
PEM_END = inventory.PEM_END + inventory.PEM_TAIL


def assigned(name: str, value: str) -> str:
    return name + ASSIGN + plain_words.APOSTROPHE + value + plain_words.APOSTROPHE


def tree_of(texts: dict[str, str]) -> inventory.Tree:
    root = os.path.join(drive(), generated.lowercase_token())
    files = FakeFiles()
    for rel, text in texts.items():
        files.write_text(os.path.join(root, rel), text)
    return inventory.Tree(root, sorted(texts), files)


def findings_of(texts: dict[str, str], terms: list[str] | None = None, markers: bool = True) -> inventory.Findings:
    tree = tree_of(texts)
    found = inventory.Findings(inventory.scrubber(terms or []), tree)
    inventory.file_criteria(tree, terms or [], found, markers)
    return found


def kinds(found: inventory.Findings) -> set[str]:
    return {row[findings_ledger.KIND_COLUMN] for row in found.rows.values()}


def line_kinds(line: str, terms: list[str] | None = None, markers: bool = True, rel: str | None = None) -> set[str]:
    return kinds(
        findings_of(
            {rel or generated.file_name(workspace_names.PYTHON_SUFFIX): line + text_lines.LINE_END}, terms, markers
        )
    )


def password(password_word: str = picks.first(inventory.PASSWORD_WORDS)) -> str:
    return password_word


def secret_value() -> str:
    return generated.hex_token(inventory.PASSWORD_LENGTH)


def lan_address() -> str:
    return inventory.HOME_NETWORK_PREFIX + generated.OCTET_JOIN.join((generated.octet(), generated.octet()))


def jwt(claims: dict[str, str]) -> str:
    def part(value: dict[str, str]) -> str:
        return base64.urlsafe_b64encode(json.dumps(value).encode()).decode().rstrip(inventory.BASE64_PAD)

    header = {generated.lowercase_token(): generated.lowercase_token()}
    signature = generated.lowercase_token() + generated.lowercase_token()
    return inventory.JWT_PART_SEPARATOR.join([part(header), part(claims), signature])


def table_row(found: inventory.Findings) -> dict[str, str]:
    table, _ = found.table()
    cells = picks.second(table.splitlines()).split(findings_ledger.COLUMN_SEPARATOR)
    return dict(zip(findings_ledger.FINDINGS_COLUMNS, cells, strict=True))


def content_of(tree: inventory.Tree, rel: str, line: int, detail: str) -> str:
    found = inventory.Findings(inventory.scrubber([]), tree)
    found.add(generated.lowercase_token(), common.ADVISORY, rel, line, detail)
    _, ordered = found.table()
    return narrowed(picks.first(ordered)[findings_ledger.CONTENT_KEY], str)


def secret(name: str) -> str:
    return inventory.SECRET_PREFIX + name


def private(name: str) -> str:
    return inventory.PRIVATE_PREFIX + name


def github_token(length: int, github_token_prefix: str = picks.first(inventory.GITHUB_TOKEN_PREFIXES)) -> str:
    return github_token_prefix + generated.lowercase_token(length)


@pytest.mark.parametrize("github_token_prefix", inventory.GITHUB_TOKEN_PREFIXES)
def test_must_report_a_github_token(github_token_prefix: str) -> None:
    token = github_token(inventory.GITHUB_TOKEN_LENGTH, github_token_prefix=github_token_prefix)
    assert secret(inventory.TOKEN) in line_kinds(assigned(generated.lowercase_token(), token))


def test_must_report_an_aws_access_key() -> None:
    key = inventory.AWS_KEY_PREFIX + generated.uppercase_token(inventory.AWS_KEY_LENGTH)
    assert secret(inventory.TOKEN) in line_kinds(assigned(generated.lowercase_token(), key))


@pytest.mark.parametrize("openai_kind", inventory.OPENAI_KINDS)
def test_must_report_an_openai_project_key(openai_kind: str) -> None:
    kind = openai_kind
    key = inventory.OPENAI_PREFIX + kind + generated.lowercase_token(inventory.OPENAI_LENGTH)
    assert secret(inventory.TOKEN) in line_kinds(assigned(generated.lowercase_token(), key))


@pytest.mark.parametrize("live_key_prefix", inventory.LIVE_KEY_PREFIXES)
def test_must_report_a_stripe_live_key(live_key_prefix: str) -> None:
    prefix = live_key_prefix
    key = prefix + generated.lowercase_token(inventory.LIVE_KEY_LENGTH)
    assert secret(inventory.TOKEN) in line_kinds(assigned(generated.lowercase_token(), key))


def test_must_report_a_google_api_key() -> None:
    key = inventory.GOOGLE_KEY_PREFIX + generated.uppercase_token(inventory.GOOGLE_KEY_LENGTH)
    assert secret(inventory.TOKEN) in line_kinds(assigned(generated.lowercase_token(), key))


def test_control_a_token_prefix_with_too_short_a_body_is_no_token() -> None:
    short = github_token(generated.positive_below(inventory.GITHUB_TOKEN_LENGTH))
    assert secret(inventory.TOKEN) not in line_kinds(assigned(generated.lowercase_token(), short))


@pytest.mark.parametrize("hex_key_owner", inventory.HEX_KEY_OWNERS)
def test_must_report_a_key_named_value_of_thirty_two_hex_digits(hex_key_owner: str) -> None:
    name = KEY_JOIN.join((hex_key_owner, inventory.HEX_KEY_WORD))
    line = assigned(name, generated.hex_token(inventory.HEX_KEY_LENGTH))
    assert secret(inventory.KEY_LIKE_HEX) in line_kinds(line)


@pytest.mark.parametrize("account_key_name", inventory.ACCOUNT_KEY_NAMES)
def test_must_report_an_account_key_in_a_connection_string(account_key_name: str) -> None:
    name = account_key_name + inventory.SETTING_EQUALS
    line = name + generated.uppercase_token(inventory.ACCOUNT_KEY_LENGTH)
    assert secret(inventory.ACCOUNT_KEY) in line_kinds(line)


def test_must_report_a_private_key_block_whose_body_spans_lines() -> None:
    body = (generated.uppercase_token(inventory.PEM_STUB_BODY_MAX) for _ in range(generated.count()))
    block = text_lines.LINE_END.join((PEM_BEGIN, *body, PEM_END)) + text_lines.LINE_END
    found = findings_of({generated.file_name(workspace_names.PYTHON_SUFFIX): block})
    assert secret(inventory.PRIVATE_KEY) in kinds(found)


def test_must_report_a_one_line_key_block_long_enough_to_hold_key_material() -> None:
    line = PEM_BEGIN + generated.uppercase_token(inventory.PEM_STUB_BODY_MAX) + PEM_END
    assert secret(inventory.PRIVATE_KEY) in line_kinds(line)


def test_control_a_one_line_placeholder_key_block_is_no_private_key() -> None:
    line = PEM_BEGIN + generated.uppercase_token(generated.positive_below(inventory.PEM_STUB_BODY_MAX)) + PEM_END
    assert secret(inventory.PRIVATE_KEY) not in line_kinds(line)


@pytest.mark.parametrize("password_word", inventory.PASSWORD_WORDS)
def test_must_report_a_password_literal(password_word: str) -> None:
    assert secret(inventory.PASSWORD_LITERAL) in line_kinds(
        assigned(password(password_word=password_word), secret_value())
    )


def test_control_a_value_that_names_a_password_is_a_name() -> None:
    line = assigned(password(), generated.lowercase_token() + password())
    assert secret(inventory.PASSWORD_LITERAL) not in line_kinds(line)


def test_control_a_placeholder_value_is_no_password_literal() -> None:
    line = assigned(password(), PLACEHOLDER_OPEN + generated.lowercase_token() + PLACEHOLDER_CLOSE)
    assert secret(inventory.PASSWORD_LITERAL) not in line_kinds(line)


@pytest.mark.parametrize("lockfile_name", inventory.LOCKFILE_NAMES)
def test_control_a_lockfile_package_key_is_no_password_literal(lockfile_name: str) -> None:
    line = assigned(password(), secret_value())
    lockfile = lockfile_name
    assert secret(inventory.PASSWORD_LITERAL) not in line_kinds(line, rel=lockfile)


def test_a_literal_after_a_vetoed_setting_name_on_the_same_line_still_fires() -> None:
    vetoed = assigned(password(), generated.lowercase_token() + password())
    line = vetoed + STATEMENT_JOIN + assigned(password(), secret_value())
    assert secret(inventory.PASSWORD_LITERAL) in line_kinds(line)


def test_must_report_a_token_that_is_not_the_published_sample() -> None:
    token = jwt({inventory.SUBJECT_CLAIM: generated.lowercase_token(), inventory.NAME_CLAIM: generated.text()})
    assert secret(inventory.JWT) in line_kinds(assigned(generated.lowercase_token(), token))


def test_control_the_published_sample_token_is_no_secret() -> None:
    token = jwt({inventory.SUBJECT_CLAIM: inventory.SAMPLE_SUBJECT, inventory.NAME_CLAIM: inventory.SAMPLE_NAME})
    assert secret(inventory.JWT) not in line_kinds(assigned(generated.lowercase_token(), token))


def test_control_a_token_whose_claims_do_not_decode_is_never_the_sample() -> None:
    token = inventory.JWT_PART_SEPARATOR.join(
        [generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()]
    )
    assert inventory.sample_jwt(token) is False


def test_must_report_a_lan_address_in_a_public_repo() -> None:
    assert private(inventory.LAN_ADDRESS) in line_kinds(lan_address())


def test_control_a_private_repo_may_hold_a_lan_address() -> None:
    assert private(inventory.LAN_ADDRESS) not in line_kinds(lan_address(), markers=False)


def test_must_report_a_user_profile_path_in_a_public_repo() -> None:
    line = folder(inventory.PROFILES_FOLDER, generated.lowercase_token(), generated.lowercase_token())
    assert private(inventory.USER_PROFILE_PATH) in line_kinds(line)


def test_must_report_a_private_term_in_a_public_repo() -> None:
    term = generated.lowercase_token()
    assert inventory.PRIVATE_TERM in line_kinds(generated.text() + " " + term, terms=[term])


def test_control_a_private_repo_may_hold_a_private_term() -> None:
    term = generated.lowercase_token()
    assert inventory.PRIVATE_TERM not in line_kinds(generated.text() + " " + term, terms=[term], markers=False)


@pytest.mark.parametrize("sensitive_extension", inventory.SENSITIVE_EXTENSIONS)
def test_must_report_a_tracked_key_file_in_any_repo(sensitive_extension: str) -> None:
    extension = generated.EXTENSION_MARK + sensitive_extension
    found = findings_of({generated.file_name(extension): generated.text()}, markers=False)
    assert inventory.SENSITIVE_FILE in kinds(found)


def test_control_a_vendored_file_is_never_read_for_a_secret() -> None:
    rel = workspace_names.NODE_MODULES + common.SLASH + generated.file_name(workspace_names.PYTHON_SUFFIX)
    found = findings_of({rel: assigned(password(), secret_value()) + text_lines.LINE_END})
    assert found.rows == {}


def test_no_matched_secret_or_private_value_reaches_the_table() -> None:
    token = github_token(inventory.GITHUB_TOKEN_LENGTH)
    term = generated.lowercase_token()
    address = lan_address()
    found = findings_of(
        {
            generated.file_name(workspace_names.PYTHON_SUFFIX): text_lines.LINE_END.join([token, term, address])
            + text_lines.LINE_END
        },
        terms=[term],
    )
    table, _ = found.table()
    assert [value for value in (token, term, address) if value in table] == []


def test_must_redact_a_private_term_in_a_findings_detail() -> None:
    term = generated.lowercase_token()
    found = inventory.Findings(inventory.scrubber([term]))
    found.add(
        generated.lowercase_token(),
        common.ADVISORY,
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.number(),
        term,
    )
    assert next(iter(found.rows.values()))[findings_ledger.DETAIL_COLUMN] == inventory.REDACTED


def test_a_finding_id_is_the_same_for_the_same_kind_and_file() -> None:
    kind, rel = generated.lowercase_token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    first = inventory.finding_id(kind, rel)
    assert inventory.finding_id(kind, rel) == first


def test_a_finding_id_differs_for_another_kind_in_the_same_file() -> None:
    rel = generated.file_name(workspace_names.PYTHON_SUFFIX)
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert inventory.finding_id(first, rel) != inventory.finding_id(first + second, rel)


def test_a_finding_id_is_its_prefix_and_a_digest_of_the_id_limit() -> None:
    found = inventory.finding_id(generated.lowercase_token(), generated.file_name(workspace_names.PYTHON_SUFFIX))
    assert (found[: len(inventory.FINDING_PREFIX)], len(found)) == (
        inventory.FINDING_PREFIX,
        len(inventory.FINDING_PREFIX) + inventory.ID_LIMIT,
    )


def test_must_raise_an_advisory_row_to_definitive_when_a_definitive_hit_joins_it() -> None:
    found = inventory.Findings(inventory.scrubber([]))
    kind, rel = generated.lowercase_token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    found.add(kind, common.ADVISORY, rel, generated.number())
    found.add(kind, common.DEFINITIVE, rel, generated.number())
    assert found.rows[(kind, rel)][findings_ledger.SEVERITY_COLUMN] == common.DEFINITIVE


def test_control_a_later_advisory_hit_never_lowers_a_definitive_row() -> None:
    found = inventory.Findings(inventory.scrubber([]))
    kind, rel = generated.lowercase_token(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    found.add(kind, common.DEFINITIVE, rel, generated.number())
    found.add(kind, common.ADVISORY, rel, generated.number())
    assert found.rows[(kind, rel)][findings_ledger.SEVERITY_COLUMN] == common.DEFINITIVE


def test_must_record_a_repeated_line_once_and_keep_each_distinct_detail_in_order() -> None:
    found = inventory.Findings(inventory.scrubber([]))
    kind, rel, line = (
        generated.lowercase_token(),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.number(),
    )
    first, second = generated.lowercase_token(), generated.uppercase_token()
    found.add(kind, common.ADVISORY, rel, line, first)
    found.add(kind, common.ADVISORY, rel, line, second)
    row = found.rows[(kind, rel)]
    assert (row[inventory.LINES_KEY], row[findings_ledger.DETAIL_COLUMN]) == (
        [line],
        first + inventory.DETAIL_JOIN + second,
    )


def test_control_a_detail_already_held_is_kept_once() -> None:
    found = inventory.Findings(inventory.scrubber([]))
    kind, rel, detail = (
        generated.lowercase_token(),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.lowercase_token(),
    )
    found.add(kind, common.ADVISORY, rel, generated.number(), detail)
    found.add(kind, common.ADVISORY, rel, generated.number(), detail)
    assert found.rows[(kind, rel)][findings_ledger.DETAIL_COLUMN] == detail


def test_must_put_the_first_line_in_the_table_and_name_every_further_one_in_its_detail() -> None:
    found = inventory.Findings(inventory.scrubber([]))
    kind, rel, detail = (
        generated.lowercase_token(),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.lowercase_token(),
    )
    first = generated.number()
    further = [generated.above(first)]
    found.add(kind, common.ADVISORY, rel, first, detail)
    found.add(kind, common.ADVISORY, rel, picks.first(further))
    row = table_row(found)
    numbers = inventory.NUMBER_SEPARATOR.join(str(number) for number in further)
    more = inventory.MORE_LINES.format(count=len(further), numbers=numbers)
    assert (row[findings_ledger.LINE_COLUMN], row[findings_ledger.DETAIL_COLUMN]) == (str(first), detail + more)


def test_must_flatten_tabs_and_newlines_in_a_table_detail() -> None:
    found = inventory.Findings(inventory.scrubber([]))
    first, second, third = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    detail = first + TAB + second + text_lines.LINE_END + third
    found.add(
        generated.lowercase_token(),
        common.ADVISORY,
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        inventory.NO_LINE_NUMBER,
        detail,
    )
    assert table_row(found)[findings_ledger.DETAIL_COLUMN] == plain_words.SPACE.join([first, second, third])


def test_must_order_definitive_rows_before_advisory_ones() -> None:
    found = inventory.Findings(inventory.scrubber([]))
    advisory, definitive = (
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
    )
    found.add(generated.lowercase_token(), common.ADVISORY, advisory, inventory.NO_LINE_NUMBER)
    found.add(generated.lowercase_token(), common.DEFINITIVE, definitive, inventory.NO_LINE_NUMBER)
    _, ordered = found.table()
    assert [row[findings_ledger.FILE_COLUMN] for row in ordered] == [definitive, advisory]


def test_must_open_the_table_with_the_findings_header() -> None:
    table, _ = inventory.Findings(inventory.scrubber([])).table()
    assert table == findings_ledger.FINDINGS_HEADER + text_lines.LINE_END


def test_must_hash_a_findings_matched_lines_never_its_detail() -> None:
    rel = generated.file_name(workspace_names.PYTHON_SUFFIX)
    tree = tree_of({rel: generated.text() + text_lines.LINE_END})
    first = content_of(tree, rel, text_lines.FIRST_LINE, generated.text())
    assert first == content_of(tree, rel, text_lines.FIRST_LINE, generated.text())


def test_must_hash_a_change_to_a_findings_matched_line_as_new_content() -> None:
    rel = generated.file_name(workspace_names.PYTHON_SUFFIX)
    detail = generated.text()
    first = content_of(tree_of({rel: generated.text() + text_lines.LINE_END}), rel, text_lines.FIRST_LINE, detail)
    assert first != content_of(
        tree_of({rel: generated.text() + text_lines.LINE_END}), rel, text_lines.FIRST_LINE, detail
    )


def test_control_a_finding_whose_file_is_gone_hashes_its_detail() -> None:
    tree, rel = tree_of({}), generated.file_name(workspace_names.PYTHON_SUFFIX)
    first, second = generated.text(), generated.text()
    hashed = content_of(tree, rel, text_lines.FIRST_LINE, first)
    assert hashed != content_of(tree, rel, text_lines.FIRST_LINE, second)


def test_control_a_finding_with_no_line_hashes_its_detail() -> None:
    rel = generated.file_name(workspace_names.PYTHON_SUFFIX)
    tree = tree_of({rel: generated.text() + text_lines.LINE_END})
    first, second = generated.text(), generated.text()
    hashed = content_of(tree, rel, inventory.NO_LINE_NUMBER, first)
    assert hashed != content_of(tree, rel, inventory.NO_LINE_NUMBER, second)


def test_must_read_private_terms_one_per_line_without_comments_or_blanks() -> None:
    files = FakeFiles()
    path = os.path.join(drive(), generated.file_name(generated.extension()))
    terms = [generated.lowercase_token(), generated.lowercase_token()]
    comment = inventory.COMMENT + generated.text()
    files.write_text(
        path,
        text_lines.LINE_END.join([picks.first(terms), comment, generated.blank(), picks.second(terms)])
        + text_lines.LINE_END,
    )
    assert inventory.load_terms(path, files) == terms


def test_control_no_terms_file_is_no_terms() -> None:
    assert inventory.load_terms(None, FakeFiles()) == []
