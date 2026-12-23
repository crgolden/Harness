import os
import urllib.parse
from argparse import Namespace
from datetime import UTC, datetime

from harness.shared import exit_codes, plain_words, session_home, text_lines, workspace_names
from harness.skills.docs_audit import claim_inventory as ci
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.fleet import fleet_manifest
from tests.words import drive

FENCE = "```"
SEPARATOR_ROW = "|---|---|"
NESTED = "  "
ENCODED_SPACE = urllib.parse.quote(" ")


def word() -> str:
    return generated.short_word()


def filler() -> str:
    return f"{word()} {word()} {word()}"


def table_row() -> str:
    return f"| {word()} | {word()} |"


def found(*mechanisms: str) -> str:
    return ci.MECH_SEPARATOR.join(mechanisms)


def claim(line: int) -> str:
    return ci.CLAIM_ID.format(number=line)


def first_claim() -> str:
    return claim(text_lines.FIRST_LINE)


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def archive_of(folder: str, stamp: float) -> str:
    return os.path.join(
        folder, ci.SUPERSEDED.format(stamp=datetime.fromtimestamp(stamp, UTC).strftime(ci.STAMP_FORMAT))
    )


class Workspace:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.root = drive_folder()
        self.docs = os.path.join(self.root, generated.uppercase_token())
        self.doc = os.path.join(self.docs, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.repo = generated.repo_name()
        self.manifest = os.path.join(self.root, generated.file_name(session_home.JSON_SUFFIX))
        self.files.write_text(self.manifest, fleet_manifest(self.repo))

    def rows(self, *lines: str, doc: str | None = None) -> dict[str, str]:
        path = doc or self.doc
        self.files.write_text(path, text_lines.LINE_END.join(lines))
        found = ci.inventory(path, self.root, self.docs, self.files, manifest=self.manifest)
        return {claim: mech for claim, _, _, mech, _ in found}

    def beside(self, *parts: str, text: str) -> str:
        path = os.path.join(self.docs, *parts)
        self.files.write_text(path, text)
        return path

    def out(self) -> str:
        return os.path.join(self.root, generated.file_name(ci.DOT + word()))

    def run(self, out: str) -> tuple[int, list[str]]:
        options = Namespace(
            doc=self.doc, workspace=self.root, docs_root=self.docs, out=out, guides=None, manifest=self.manifest
        )
        return ci.run(options, self.files)


def test_control_a_plain_line_carries_no_finding() -> None:
    assert Workspace().rows(f"- {filler()}.") == {first_claim(): found()}


def test_must_find_a_narrative_tell() -> None:
    assert Workspace().rows(f"- {word()} {ci.LOAD_BEARING} {word()}.") == {first_claim(): ci.TELL + ci.LOAD_BEARING}


def test_control_a_quoted_tell_names_the_tell_rather_than_using_it() -> None:
    assert Workspace().rows(f'- {word()} "{ci.LOAD_BEARING}" {word()}.') == {first_claim(): found()}


def test_control_a_tell_in_a_code_span_is_no_prose() -> None:
    assert Workspace().rows(f"- {word()} `{ci.LOAD_BEARING}` {word()}.") == {first_claim(): found()}


def test_must_find_a_date_and_its_year_as_a_long_number() -> None:
    day = generated.calendar_day()
    rows = Workspace().rows(f"- {word()} {day.isoformat()} {word()}.")
    assert rows == {first_claim(): found(ci.DATE_MECH, ci.NUMBER_MECH)}


def test_must_find_a_sha() -> None:
    assert Workspace().rows(f"- {word()} {generated.hex_token()} {word()}.") == {first_claim(): ci.SHA_MECH}


def test_must_find_a_figure_with_a_unit() -> None:
    assert Workspace().rows(f"- {word()} {generated.number()} {picks.first(ci.UNITS)} {word()}.") == {
        first_claim(): ci.NUMBER_MECH
    }


def test_must_find_a_bare_long_number() -> None:
    assert Workspace().rows(f"- {word()} {generated.digits(ci.LONG_NUMBER_DIGITS)}.") == {first_claim(): ci.NUMBER_MECH}


def test_must_find_a_british_word_in_any_case() -> None:
    spelling = picks.first(ci.BRITISH_WORDS)
    assert Workspace().rows(f"- {word()} {spelling.capitalize()} {word()}.") == {
        first_claim(): ci.BRITISH_MECH + spelling
    }


def test_control_an_allowed_word_is_no_british_spelling() -> None:
    assert Workspace().rows(f"- {word()} {picks.first(ci.BRITISH_ALLOW)} {word()}.") == {first_claim(): found()}


def test_must_name_a_repo_the_workspace_table_lists() -> None:
    space = Workspace()
    assert space.rows(f"- {space.repo} {filler()}.") == {first_claim(): ci.REPO + space.repo}


def guide_folder(space: Workspace) -> tuple[str, str]:
    inner = generated.uppercase_token()
    relative = session_home.SLASH.join((os.path.basename(space.docs), inner))
    return relative, os.path.join(space.docs, inner, generated.file_name(workspace_names.MARKDOWN_SUFFIX))


def guide_rows(space: Workspace, doc: str, guides: str | None) -> dict[str, str]:
    space.files.write_text(doc, f"- {space.repo} {filler()}.")
    found = ci.inventory(doc, space.root, space.docs, space.files, guides, space.manifest)
    return {claim: mech for claim, _, _, mech, _ in found}


def test_control_a_doc_in_the_configured_guide_folder_names_no_repo_as_misplaced() -> None:
    space = Workspace()
    guides, doc = guide_folder(space)
    assert guide_rows(space, doc, guides) == {first_claim(): found()}


def test_must_name_a_repo_in_a_guide_folder_doc_when_no_guide_folder_is_configured() -> None:
    space = Workspace()
    doc = picks.second(guide_folder(space))
    assert guide_rows(space, doc, None) == {first_claim(): ci.REPO + space.repo}


def test_must_name_a_repo_in_a_doc_outside_the_configured_guide_folder() -> None:
    space = Workspace()
    doc = picks.second(guide_folder(space))
    assert guide_rows(space, doc, picks.first(guide_folder(space))) == {first_claim(): ci.REPO + space.repo}


def test_must_resolve_a_path_under_a_repo_folder() -> None:
    space = Workspace()
    folder, name = generated.lowercase_token(), generated.file_name(ci.DOT + word())
    space.files.write_text(os.path.join(space.root, space.repo, folder, name), filler())
    assert space.rows(f"- {word()} `{folder}/{name}`.") == {first_claim(): f"{ci.PATH_OK}{folder}/{name}"}


def test_must_resolve_a_path_under_a_repos_nested_project() -> None:
    space = Workspace()
    folder, name = generated.lowercase_token(), generated.file_name(ci.DOT + word())
    space.files.write_text(os.path.join(space.root, space.repo, space.repo, folder, name), filler())
    assert space.rows(f"- {word()} `{folder}/{name}`.") == {first_claim(): f"{ci.PATH_OK}{folder}/{name}"}


def test_must_report_a_path_that_resolves_nowhere() -> None:
    relative = f"{generated.lowercase_token()}/{generated.file_name(ci.DOT + word())}"
    assert Workspace().rows(f"- {word()} `{relative}`.") == {first_claim(): ci.PATH_UNRESOLVED + relative}


def test_control_a_wildcard_pattern_is_no_path() -> None:
    assert Workspace().rows(f"- {word()} `{generated.lowercase_token()}/*{ci.DOT}{word()}`.") == {
        first_claim(): found()
    }


def test_must_find_a_file_line_cite_and_no_path_in_it() -> None:
    cited, line = generated.file_name(ci.DOT + word()), generated.number()
    rows = Workspace().rows(f"| {word()} | `{cited}:{line}` |")
    assert rows == {first_claim(): ci.CITE_MECH.format(path=cited, line=line)}


def test_must_report_a_link_to_a_missing_file() -> None:
    target = generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    assert Workspace().rows(f"- {word()} [{word()}]({target}).") == {first_claim(): ci.LINK_MISSING + target}


def test_must_check_the_anchor_of_a_live_link_against_its_targets_headings() -> None:
    space = Workspace()
    first, second = generated.uppercase_token(), generated.uppercase_token()
    other = space.beside(generated.file_name(workspace_names.MARKDOWN_SUFFIX), text=f"# {first} {second}\n")
    anchor = f"{first.lower()}{ci.HYPHEN}{second.lower()}"
    rows = space.rows(f"- [{word()}]({os.path.basename(other)}#{anchor}).")
    assert rows == {first_claim(): found(ci.LINK_OK, ci.ANCHOR_OK)}


def test_must_report_a_dead_anchor_on_a_live_link() -> None:
    space = Workspace()
    other = space.beside(
        generated.file_name(workspace_names.MARKDOWN_SUFFIX), text=f"# {generated.uppercase_token()}\n"
    )
    dead = generated.lowercase_token()
    rows = space.rows(f"- [{word()}]({os.path.basename(other)}#{dead}).")
    assert rows == {first_claim(): found(ci.LINK_OK, ci.ANCHOR_MISSING + dead)}


def test_control_a_live_link_with_no_anchor_is_link_ok() -> None:
    space = Workspace()
    other = space.beside(generated.file_name(workspace_names.MARKDOWN_SUFFIX), text=filler())
    assert space.rows(f"- [{word()}]({os.path.basename(other)}).") == {first_claim(): ci.LINK_OK}


def test_must_resolve_a_link_whose_folder_name_is_percent_encoded() -> None:
    space = Workspace()
    first, second, name = word(), word(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    space.beside(f"{first} {second}", name, text=filler())
    assert space.rows(f"- [{word()}]({first}{ENCODED_SPACE}{second}/{name}).") == {first_claim(): ci.LINK_OK}


def test_must_check_a_same_file_anchor_against_the_docs_own_headings() -> None:
    title = generated.uppercase_token()
    lines = (f"# {title}", generated.blank(), f"- [{word()}](#{title.lower()}).")
    assert Workspace().rows(*lines) == {claim(len(lines)): ci.ANCHOR_OK}


def test_must_report_a_same_file_anchor_naming_no_heading() -> None:
    dead = generated.lowercase_token()
    lines = (f"# {generated.uppercase_token()}", generated.blank(), f"- [{word()}](#{dead}).")
    assert Workspace().rows(*lines) == {claim(len(lines)): ci.ANCHOR_MISSING + dead}


def test_must_record_a_web_link_as_a_url() -> None:
    url = f"{picks.second(ci.WEB_SCHEMES)}{generated.host()}/{generated.lowercase_token()}"
    assert Workspace().rows(f"- [{word()}]({url}).") == {first_claim(): ci.URL + url}


def test_must_read_no_headings_from_a_file_that_cannot_be_opened() -> None:
    space = Workspace()
    assert (
        ci.headings_of(os.path.join(space.docs, generated.file_name(workspace_names.MARKDOWN_SUFFIX)), space.files)
        == set()
    )


def test_control_must_read_the_headings_of_a_file_that_opens() -> None:
    space, title = Workspace(), generated.lowercase_token()
    path = space.beside(generated.file_name(workspace_names.MARKDOWN_SUFFIX), text=f"## {title}\n")
    assert ci.headings_of(path, space.files) == {title}


def test_must_read_no_heading_from_a_heading_line_with_no_title() -> None:
    space, title = Workspace(), generated.lowercase_token()
    path = space.beside(generated.file_name(workspace_names.MARKDOWN_SUFFIX), text=f"## \n## {title}\n")
    assert ci.headings_of(path, space.files) == {title}


def test_must_give_fence_content_no_row() -> None:
    lines = (FENCE, f"- {word()} {ci.LOAD_BEARING}", FENCE, f"- {filler()}")
    assert Workspace().rows(*lines) == {claim(len(lines)): found()}


def test_must_give_a_table_header_and_separator_no_row() -> None:
    lines = (table_row(), SEPARATOR_ROW, table_row())
    assert Workspace().rows(*lines) == {claim(len(lines)): found()}


def test_must_join_a_wrapped_continuation_line_to_its_bullet() -> None:
    space = Workspace()
    lines = (f"- {filler()}", f"{filler()} {generated.hex_token()}")
    space.files.write_text(space.doc, text_lines.LINE_END.join(lines))
    rows = ci.inventory(space.doc, space.root, space.docs, space.files, manifest=space.manifest)
    assert rows == [(first_claim(), text_lines.FIRST_LINE, ci.BULLET, ci.SHA_MECH, plain_words.SPACE.join(lines))]


def test_must_join_a_nested_bullets_four_space_continuation() -> None:
    rows = Workspace().rows(f"{NESTED}- {filler()}", f"{ci.INDENTED_CODE}{word()} {generated.hex_token()}")
    assert rows == {first_claim(): ci.SHA_MECH}


def test_control_an_indented_line_after_prose_is_its_own_row() -> None:
    lines = (filler(), f"{ci.INDENTED_CODE}{filler()}")
    assert Workspace().rows(*lines) == {first_claim(): found(), claim(len(lines)): found()}


def test_control_a_paragraph_after_a_blank_line_is_its_own_claim() -> None:
    lines = (f"- {filler()}", generated.blank(), filler())
    assert Workspace().rows(*lines) == {first_claim(): found(), claim(len(lines)): found()}


def test_control_a_line_after_a_table_row_is_its_own_claim() -> None:
    lines = (table_row(), filler())
    assert Workspace().rows(*lines) == {first_claim(): found(), claim(len(lines)): found()}


def test_must_write_the_inventory_with_lf_endings_and_tabs_in_text_as_spaces() -> None:
    space = Workspace()
    out = os.path.join(space.root, generated.lowercase_token(), generated.file_name(ci.DOT + word()))
    first, second = word(), word()
    line, mech = generated.number(), ci.SHA_MECH
    ci.write_tsv([(claim(line), line, ci.PROSE, mech, first + ci.TAB + second)], out, space.files)
    expected = (
        ci.HEADER
        + ci.TAB.join((claim(line), str(line), ci.PROSE, mech, first + plain_words.SPACE + second))
        + text_lines.LINE_END
    )
    assert (space.files.read_bytes(out), os.path.dirname(out) in space.files.folders) == (expected.encode(), True)


def test_must_move_the_previous_inventory_aside_under_its_stamp() -> None:
    space, previous = Workspace(), filler()
    out = space.out()
    space.files.write_text(out, previous)
    stamp = float(generated.number())
    space.files.stamps[out] = stamp
    ci.write_tsv([], out, space.files)
    assert (space.files.read_text(archive_of(space.root, stamp)), space.files.read_text(out)) == (previous, ci.HEADER)


def test_must_keep_an_archive_already_taken_at_the_same_stamp() -> None:
    space, kept = Workspace(), filler()
    out = space.out()
    space.files.write_text(out, filler())
    stamp = float(generated.number())
    space.files.stamps[out] = stamp
    space.files.write_text(archive_of(space.root, stamp), kept)
    ci.write_tsv([], out, space.files)
    assert (space.files.read_text(archive_of(space.root, stamp)), space.files.read_text(out)) == (kept, ci.HEADER)


def test_must_print_the_summary_counting_flagged_and_definitive_rows() -> None:
    space = Workspace()
    out = space.out()
    target = generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    definitive = (f"- [{word()}]({target}).",)
    flagged = (*definitive, f"- {word()} {ci.LOAD_BEARING}.")
    lines = (*flagged, f"- {filler()}.")
    space.files.write_text(space.doc, text_lines.LINE_END.join(lines))
    summary = ci.SUMMARY.format(rows=len(lines), out=out, flagged=len(flagged), definitive=len(definitive))
    assert space.run(out) == (exit_codes.SUCCEEDED, [summary])


def test_must_refuse_a_run_naming_no_docs_root() -> None:
    files, workspace = FakeFiles(), drive_folder()
    doc = os.path.join(workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    files.write_text(doc, filler())
    out = os.path.join(workspace, word())
    options = Namespace(doc=doc, workspace=workspace, docs_root=None, out=out, guides=None, manifest=None)
    assert ci.run(options, files) == (ci.REFUSED_EXIT, [ci.NO_DOCS_ROOT])


def test_must_refuse_a_docs_root_that_does_not_exist() -> None:
    files, workspace = FakeFiles(), drive_folder()
    doc, root = (
        os.path.join(workspace, generated.file_name(workspace_names.MARKDOWN_SUFFIX)),
        os.path.join(workspace, word()),
    )
    files.write_text(doc, filler())
    out = os.path.join(workspace, word())
    options = Namespace(doc=doc, workspace=workspace, docs_root=root, out=out, guides=None, manifest=None)
    assert ci.run(options, files) == (ci.REFUSED_EXIT, [ci.MISSING_DOCS_ROOT.format(root=root)])
