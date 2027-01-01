import json
import os
from argparse import Namespace
from typing import Any

import pytest

from harness.shared import allowed_paths, exit_codes, page_markup, report_page, text_lines, workspace_names
from harness.skills.docs_audit import audit_artifact as aa
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, exactly
from tests.words import drive, other_drive, word


def doc_name() -> str:
    return generated.file_name("." + workspace_names.MARKDOWN_EXTENSION)


def code_cite() -> str:
    source = word() + generated.extension()
    return f"{word()}{aa.SLASH}{source}:{generated.number()}"


def doc_pointer() -> str:
    return f"{aa.DOC_PREFIX}{word()}{aa.SLASH}{doc_name()}:{generated.number()}"


def claim_id() -> str:
    return generated.uppercase_token()


def claim_line(cid: str, mech: str, text: str) -> str:
    return aa.TAB.join([cid, str(generated.number()), word(), mech, text])


def verdict_line(cid: str, verdict: str, evidence: str) -> str:
    return aa.TAB.join([word(), cid, verdict, evidence])


class Run:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.drive = drive()
        self.docs = os.path.join(self.drive, word())
        self.run = os.path.join(self.drive, word())
        self.allowed = [self.drive]

    def manifest(self, *rows: dict[str, Any]) -> None:
        document = {aa.ROOT_KEY: self.docs, aa.EXCLUDED_KEY: [], aa.FILES_KEY: list(rows)}
        self.files.write_text(os.path.join(self.run, aa.MANIFEST_FILE), json.dumps(document))

    def ledger(self, rel: str, claims: list[str], verdicts: list[str]) -> str:
        folder = os.path.join(self.run, aa.LEDGERS, rel.replace(aa.SLASH, aa.LEDGER_SEPARATOR))
        header = aa.TAB.join(word() for _ in range(aa.CLAIM_COLUMNS))
        self.files.write_text(
            os.path.join(folder, aa.CLAIMS_FILE), text_lines.LINE_END.join([header, *claims]) + text_lines.LINE_END
        )
        self.files.write_text(
            os.path.join(folder, aa.VERDICTS_FILE), text_lines.LINE_END.join(verdicts) + text_lines.LINE_END
        )
        return folder

    def gather(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        return aa.gather(self.run, None, self.allowed, self.files)


def row(rel: str, state: str = aa.DONE, **extra: Any) -> dict[str, Any]:
    return {aa.PATH_KEY: rel, aa.BYTES_KEY: generated.number(), aa.STATE_KEY: state, **extra}


def first_tally(gathered: tuple[dict[str, Any], list[dict[str, Any]]]) -> dict[str, Any]:
    _, tallies = gathered
    return picks.first(tallies)


def one_file(claims: list[str], verdicts: list[str]) -> dict[str, Any]:
    run = Run()
    rel = doc_name()
    run.manifest(row(rel))
    run.ledger(rel, claims, verdicts)
    return first_tally(run.gather())


def test_must_tally_each_claim_by_its_latest_verdict() -> None:
    first, second, third = claim_id(), claim_id(), claim_id()
    tally = one_file(
        [claim_line(cid, word(), generated.text()) for cid in (first, second, third)],
        [
            verdict_line(first, aa.FALSE, code_cite()),
            verdict_line(first, aa.VERIFIED, code_cite()),
            verdict_line(second, aa.UNRESOLVED, generated.text()),
        ],
    )
    expected = dict.fromkeys(aa.VERDICTS, aa.NO_TALLY) | {
        aa.VERIFIED: len([first]),
        aa.UNRESOLVED: len([second]),
        aa.OPEN: len([third]),
    }
    assert tally[aa.COUNTS_KEY] == expected


def test_must_keep_a_claim_disproved_then_re_verified_as_a_fixed_false_claim() -> None:
    cid, text, disproof = claim_id(), generated.text(), code_cite()
    tally = one_file(
        [claim_line(cid, word(), text)],
        [verdict_line(cid, aa.FALSE, disproof), verdict_line(cid, aa.VERIFIED, code_cite())],
    )
    assert tally[aa.FALSE_KEY] == [(cid, disproof, text, True)]


def test_control_a_claim_still_false_is_not_fixed() -> None:
    cid, text, disproof = claim_id(), generated.text(), code_cite()
    tally = one_file([claim_line(cid, word(), text)], [verdict_line(cid, aa.FALSE, disproof)])
    assert tally[aa.FALSE_KEY] == [(cid, disproof, text, False)]


def test_must_list_an_unresolved_claim_with_its_settling_probe() -> None:
    cid, text, probe = claim_id(), generated.text(), generated.text()
    tally = one_file([claim_line(cid, word(), text)], [verdict_line(cid, aa.UNRESOLVED, probe)])
    assert tally[aa.UNRESOLVED_KEY] == [(cid, probe, text)]


def test_must_tally_each_detector_class_a_claim_carries() -> None:
    known, other = picks.first(aa.CLASSES), picks.last(aa.CLASSES)
    mech = aa.MECH_SEPARATOR.join([f"{known}{aa.NAME_SEPARATOR}{word()}", other, word()])
    tally = one_file([claim_line(claim_id(), mech, generated.text())], [])
    assert tally[aa.CLASSES_KEY] == dict.fromkeys(aa.CLASSES, aa.NO_TALLY) | {known: len([known]), other: len([other])}


def test_must_count_evidence_kinds_of_verified_claims_only() -> None:
    verified, unresolved = claim_id(), claim_id()
    tally = one_file(
        [claim_line(cid, word(), generated.text()) for cid in (verified, unresolved)],
        [verdict_line(verified, aa.VERIFIED, doc_pointer()), verdict_line(unresolved, aa.UNRESOLVED, code_cite())],
    )
    assert tally[aa.KINDS_KEY] == dict.fromkeys(aa.EVIDENCE_KINDS, aa.NO_TALLY) | {aa.DOC: len([verified])}


def test_must_keep_content_words_and_drop_stop_and_short_words() -> None:
    content, stop, short = (
        word(),
        picks.first(sorted(aa.STOP)),
        generated.lowercase_token(generated.positive_below(aa.SHORTEST_WORD)),
    )
    tally = one_file([claim_line(claim_id(), word(), f"{stop} {short} {content.upper()}")], [])
    assert tally[aa.WORDS_KEY] == {content: len([content])}


def test_must_size_an_also_row_through_its_absolute_path() -> None:
    run = Run()
    rel, outside = f"{word()}{aa.SLASH}{doc_name()}", os.path.join(run.drive, doc_name())
    body = generated.text()
    run.files.write_text(outside, body)
    run.manifest(row(rel, **{aa.ABS_KEY: outside}))
    assert first_tally(run.gather())[aa.AFTER_KEY] == len(body.encode())


def test_must_size_a_listed_doc_under_the_docs_root() -> None:
    run = Run()
    rel, body = f"{word()}{aa.SLASH}{doc_name()}", generated.text()
    run.files.write_text(os.path.join(run.docs, rel.replace(aa.SLASH, os.sep)), body)
    run.manifest(row(rel))
    assert first_tally(run.gather())[aa.AFTER_KEY] == len(body.encode())


def test_must_never_size_a_live_doc_outside_every_allowed_folder() -> None:
    run = Run()
    outside = os.path.join(other_drive(run.drive), doc_name())
    run.files.write_text(outside, generated.text())
    run.manifest(row(doc_name(), **{aa.ABS_KEY: outside}))
    assert first_tally(run.gather())[aa.AFTER_KEY] is None


def test_control_a_missing_live_doc_has_no_size() -> None:
    run = Run()
    run.manifest(row(doc_name()))
    assert first_tally(run.gather())[aa.AFTER_KEY] is None


def test_must_take_the_size_before_from_the_snapshot_archive() -> None:
    run = Run()
    rel, size = doc_name(), generated.number()
    run.files.zips[os.path.join(run.run, generated.file_name(aa.ARCHIVE))] = [(rel, bytes(size))]
    run.manifest(row(rel))
    assert first_tally(run.gather())[aa.BEFORE_KEY] == size


def test_control_a_doc_no_archive_holds_keeps_its_manifest_size() -> None:
    run = Run()
    listed = row(doc_name())
    run.manifest(listed)
    assert first_tally(run.gather())[aa.BEFORE_KEY] == listed[aa.BYTES_KEY]


def test_must_read_the_first_archive_by_name_for_an_entry_two_archives_hold() -> None:
    run, name, first, second = Run(), word(), generated.number(), generated.number()
    earlier, later = sorted({generated.file_name(aa.ARCHIVE), generated.file_name(aa.ARCHIVE)})
    run.files.zips[os.path.join(run.run, later)] = [(name, bytes(second))]
    run.files.zips[os.path.join(run.run, earlier)] = [(name, bytes(first))]
    assert aa.archived_sizes(run.run, run.files) == {name: first}


def test_control_a_file_that_is_no_archive_holds_no_sizes() -> None:
    run = Run()
    run.files.write_text(os.path.join(run.run, doc_name()), generated.text())
    assert aa.archived_sizes(run.run, run.files) == {}


def test_must_refuse_a_manifest_path_that_leads_outside_the_runs_ledgers() -> None:
    run = Run()
    climbed = os.path.join(os.pardir, os.pardir, doc_name())
    refusal = allowed_paths.OUTSIDE.format(path=os.path.join(run.run, aa.LEDGERS, climbed))
    with pytest.raises(ValueError, match=exactly(refusal)):
        aa.ledger_dir(run.run, climbed, run.files)


def test_control_a_slashed_manifest_path_stays_one_ledger_inside_the_run() -> None:
    run = Run()
    found = aa.ledger_dir(run.run, aa.SLASH.join([os.pardir, os.pardir, doc_name()]), run.files)
    assert os.path.dirname(found) == os.path.join(run.run, aa.LEDGERS)


def test_must_drop_a_claims_row_with_too_few_columns() -> None:
    run = Run()
    folder = run.ledger(
        doc_name(), [aa.TAB.join(word() for _ in range(generated.positive_below(aa.CLAIM_COLUMNS)))], []
    )
    assert aa.read_claims(folder, run.files) == []


def test_control_a_full_claims_row_is_read() -> None:
    run, cid, mech, text = Run(), claim_id(), word(), generated.text()
    folder = run.ledger(doc_name(), [claim_line(cid, mech, text)], [])
    assert aa.read_claims(folder, run.files) == [{aa.CLAIM_ID_KEY: cid, aa.MECH_KEY: mech, aa.TEXT_KEY: text}]


def test_must_drop_a_verdicts_row_with_too_few_columns() -> None:
    run = Run()
    folder = run.ledger(
        doc_name(), [], [aa.TAB.join(word() for _ in range(generated.positive_below(aa.VERDICT_COLUMNS)))]
    )
    assert aa.read_verdicts(folder, run.files) == ({}, {})


def test_control_a_full_verdicts_row_is_read() -> None:
    run, cid, evidence = Run(), claim_id(), code_cite()
    folder = run.ledger(doc_name(), [], [verdict_line(cid, aa.VERIFIED, evidence)])
    verdict = (aa.VERIFIED, evidence)
    assert aa.read_verdicts(folder, run.files) == ({cid: verdict}, {cid: [verdict]})


def test_must_read_no_rows_from_a_ledger_folder_without_its_files() -> None:
    run = Run()
    folder = os.path.join(run.run, aa.LEDGERS, doc_name())
    assert (aa.read_claims(folder, run.files), aa.read_verdicts(folder, run.files)) == ([], ({}, {}))


def test_must_find_no_kind_in_a_bare_markdown_citation() -> None:
    assert aa.evidence_kinds(f"{word()}{aa.SLASH}{doc_name()}:{generated.number()}") == set()


def test_must_find_code_in_a_source_file_and_line() -> None:
    assert aa.evidence_kinds(code_cite()) == {aa.CODE}


def test_must_find_a_command_in_a_probe() -> None:
    assert aa.evidence_kinds(aa.COMMAND_MARK + generated.text()) == {aa.COMMAND}


def test_must_find_vendor_and_code_in_a_vendor_source_and_line() -> None:
    assert aa.evidence_kinds(f"{aa.VENDOR_PREFIX} {code_cite()}") == {aa.VENDOR, aa.CODE}


def test_must_find_a_url_in_a_web_link() -> None:
    assert aa.evidence_kinds(f"{generated.URL_SCHEME}{generated.host()}{aa.SLASH}{word()}") == {aa.URL}


def test_must_find_only_a_doc_in_an_explicit_doc_pointer() -> None:
    assert aa.evidence_kinds(doc_pointer()) == {aa.DOC}


def test_control_a_mechanism_outside_the_classes_is_not_counted() -> None:
    assert aa.classes_of(f"{word()}{aa.NAME_SEPARATOR}{word()}") == {}


def test_must_count_a_known_mechanism_each_time_it_appears() -> None:
    name = picks.first(aa.CLASSES)
    named = (f"{name}{aa.NAME_SEPARATOR}{word()}", name)
    mech = aa.MECH_SEPARATOR.join([picks.first(named), generated.blank(), picks.last(named)])
    assert aa.classes_of(mech) == {name: len(named)}


def test_must_place_every_word_of_a_small_corpus_inside_the_canvas() -> None:
    words = generated.count()
    corpus = [(word(), words - index) for index in range(words)]
    cloud = list(aa.spiral_layout(corpus, aa.CLOUD_WIDTH, aa.CLOUD_HEIGHT))
    inside = all(
        aa.CANVAS_MARGIN <= x <= aa.CLOUD_WIDTH - aa.CANVAS_MARGIN
        and aa.CANVAS_MARGIN <= y <= aa.CLOUD_HEIGHT - aa.CANVAS_MARGIN
        for _, _, x, y, _ in cloud
    )
    assert ([placed for placed, *_ in cloud], inside) == ([name for name, _ in corpus], True)


def test_must_drop_a_word_too_wide_for_the_canvas() -> None:
    text = word() * generated.count()
    assert list(aa.spiral_layout([(text, generated.number())], len(text), aa.CLOUD_HEIGHT)) == []


def test_must_say_so_when_no_claim_holds_a_word() -> None:
    assert aa.NO_CLAIM_WORDS in aa.wordcloud([])


def test_must_draw_an_open_bar_for_a_row_with_no_total() -> None:
    bar = aa.stacked_row(word(), {}, aa.NO_TALLY, [aa.CODE], word())
    found = (aa.SEGMENT_COLORS[aa.OPEN_SEGMENT] in bar, aa.SEGMENT_COLORS[aa.CODE] in bar)
    assert found == (True, False)


def test_control_a_row_with_a_total_draws_its_segments() -> None:
    count = generated.number()
    bar = aa.stacked_row(word(), {aa.CODE: count}, count, [aa.CODE, aa.DOC], word())
    found = (
        aa.SEGMENT_COLORS[aa.OPEN_SEGMENT] in bar,
        aa.SEGMENT_COLORS[aa.CODE] in bar,
        aa.SEGMENT_COLORS[aa.DOC] in bar,
    )
    assert found == (False, True, False)


@pytest.mark.parametrize("kind", [*(verdict.lower() for verdict in aa.VERDICTS), *aa.EVIDENCE_KINDS])
def test_must_color_every_verdict_and_every_kind_of_evidence(kind: str) -> None:
    assert kind in aa.SEGMENT_COLORS


def test_must_render_the_title_each_probe_and_each_disproof() -> None:
    run, rel = Run(), doc_name()
    unresolved, disproved, probe, disproof = claim_id(), claim_id(), generated.text(), code_cite()
    run.manifest(row(rel))
    run.ledger(
        rel,
        [claim_line(cid, word(), generated.text()) for cid in (unresolved, disproved)],
        [verdict_line(unresolved, aa.UNRESOLVED, probe), verdict_line(disproved, aa.FALSE, disproof)],
    )
    page = aa.build(*run.gather(), run.run, generated.text())
    assert (aa.TITLE in page, probe in page, disproof in page) == (True, True, True)


def test_must_open_the_page_with_the_shared_head() -> None:
    run, head = Run(), generated.text()
    run.manifest(row(doc_name()))
    assert aa.build(*run.gather(), run.run, head).startswith(report_page.opening(aa.TITLE, head))


def test_must_leave_the_document_skeleton_to_the_publisher() -> None:
    run = Run()
    run.manifest(row(doc_name()))
    page = aa.build(*run.gather(), run.run, generated.text()).lower()
    assert [mark for mark in page_markup.SKELETON_MARKS if mark in page] == []


def test_must_render_a_run_with_no_ledgers() -> None:
    run = Run()
    run.manifest(row(doc_name(), generated.lowercase_token()))
    assert aa.NOTHING_INVENTORIED in aa.build(*run.gather(), run.run, generated.text())


def test_must_write_the_page_and_report_it() -> None:
    run, rel = Run(), doc_name()
    out = os.path.join(run.drive, word())
    rows, claims = [row(rel)], [claim_line(claim_id(), word(), generated.text())]
    run.manifest(*rows)
    run.ledger(rel, claims, [])
    code, lines = aa.run(Namespace(run=run.run, out=out, docs_root=None), run.allowed, run.files, generated.text())
    page = run.files.read_text(out)
    summary = aa.SUMMARY.format(out=out, size=len(page), done=len(rows), files=len(rows), claims=len(claims))
    assert (code, lines, aa.TITLE in page) == (exit_codes.SUCCEEDED, [summary], True)


def test_must_read_live_docs_under_the_docs_root_it_is_handed() -> None:
    run, rel, body = Run(), doc_name(), generated.text()
    other = os.path.join(run.drive, word())
    run.files.write_text(os.path.join(other, rel), body)
    run.manifest(row(rel))
    tally = first_tally(aa.gather(run.run, other, run.allowed, run.files))
    assert tally[aa.AFTER_KEY] == len(body.encode())


def test_control_a_command_naming_no_page_ends_through_the_parser() -> None:
    parser = aa.parser()
    arguments = [word()]
    with pytest.raises(SystemExit):
        parser.parse_args(arguments)
