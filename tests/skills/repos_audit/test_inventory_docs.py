import ast
import os

import pytest

from harness.shared import plain_words, pytest_args, session_home, text_lines, workspace_names
from harness.skills.repos_audit import common, findings_ledger, inventory
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

SLASH = "/"
HEADING = "## "
TITLE = "# "
LABEL_OPEN, LABEL_TARGET, TARGET_CLOSE, REFERENCE_JOIN = "[", "](", ")", "]: "
FENCE = "```"
CODE_MARK = "`"
NUMBER_MARK = ". "
EXCLAIMED = "!"
NUL = "\0"
AGENTS_FILE = picks.second(inventory.AGENT_FILE_NAMES)
WORKSPACE_PHRASE = picks.second(inventory.WORKSPACE_PHRASES)
APPSETTINGS = inventory.APPSETTINGS_STEM + session_home.JSON_SUFFIX
CSHARP_PROJECT = generated.EXTENSION_MARK + picks.first(inventory.PROJECT_EXTENSIONS)
TEST_FOLDER = picks.first(inventory.TEST_FOLDERS) + SLASH


def python_definition(name: str) -> str:
    function = ast.FunctionDef(name=name, args=ast.arguments(), body=[ast.Pass()])
    return picks.first(ast.unparse(ast.fix_missing_locations(ast.Module(body=[function]))).splitlines())


def ui_file(ui_extension: str = picks.first(inventory.UI_EXTENSIONS)) -> str:
    return generated.file_name(ui_extension)


def github(owner: str, name: str) -> str:
    return generated.url(inventory.GITHUB_HOST, inventory.GITHUB_REPO.format(owner=owner, name=name))


def tree_of(texts: dict[str, str], extra: dict[str, str] | None = None) -> inventory.Tree:
    root = os.path.join(drive(), generated.lowercase_token())
    files = FakeFiles()
    for rel, text in {**texts, **(extra or {})}.items():
        files.write_text(os.path.join(root, rel), text)
    return inventory.Tree(root, sorted(texts), files)


def doc(name: str | None = None) -> str:
    return name or generated.file_name(workspace_names.MARKDOWN_SUFFIX).upper()


def link(target: str) -> str:
    return LABEL_OPEN + generated.lowercase_token() + LABEL_TARGET + target + TARGET_CLOSE


def readme(*lines: str) -> str:
    covered = [HEADING + topic for topic in inventory.README_TOPICS]
    return text_lines.LINE_END.join([TITLE + generated.lowercase_token(), *covered, *lines]) + text_lines.LINE_END


def required(*extra: str) -> dict[str, str]:
    others = [name for name in inventory.REQUIRED_DOCS if name != workspace_names.README_MD]
    texts = {name: TITLE + generated.lowercase_token() + text_lines.LINE_END for name in others}
    texts[workspace_names.README_MD] = readme(*[link(name) for name in others], *extra)
    return texts


def judged(
    texts: dict[str, str],
    siblings: list[str] | None = None,
    origin: tuple[str, str] | None = None,
    extra: dict[str, str] | None = None,
    private: inventory.PrivateDocs | None = None,
) -> inventory.Findings:
    tree = tree_of(texts, extra)
    found = inventory.Findings(inventory.scrubber([]), tree)
    inventory.doc_criteria(tree, siblings or [], origin, found, private)
    return found


def keys(found: inventory.Findings) -> set[tuple[str, str]]:
    return set(found.rows)


def kinds(found: inventory.Findings) -> set[str]:
    return {kind for kind, _ in found.rows}


def test_control_a_repo_with_every_required_doc_linked_and_every_topic_raises_nothing() -> None:
    assert judged(required()).rows == {}


def test_must_report_a_missing_required_doc_at_the_root() -> None:
    texts = required()
    del texts[inventory.TESTING_DOC]
    found = judged(texts)
    assert (common.MISSING_DOC, inventory.TESTING_DOC) in keys(found)


@pytest.mark.parametrize("ui_extension", inventory.UI_EXTENSIONS)
def test_must_require_design_md_naming_the_ui_evidence_when_a_repo_renders_a_ui(ui_extension: str) -> None:
    page = generated.lowercase_token() + SLASH + ui_file(ui_extension=ui_extension)
    found = judged({**required(), page: generated.text()})
    evidence = inventory.UI_EVIDENCE.format(files=page)
    expected = inventory.REQUIRED_AT_ROOT.format(name=inventory.UI_DOC) + evidence
    assert found.rows[(common.MISSING_DOC, inventory.UI_DOC)][findings_ledger.DETAIL_COLUMN] == expected


def test_control_a_design_md_beside_a_ui_is_neither_missing_nor_unwarranted() -> None:
    page = generated.lowercase_token() + SLASH + ui_file()
    texts = required(link(inventory.UI_DOC))
    texts.update({inventory.UI_DOC: generated.text(), page: generated.text()})
    assert kinds(judged(texts)) & {common.MISSING_DOC, inventory.DESIGN_WITHOUT_UI} == set()


def test_must_report_a_design_md_in_a_repo_with_no_ui() -> None:
    texts = required(link(inventory.UI_DOC))
    texts[inventory.UI_DOC] = generated.text()
    assert (inventory.DESIGN_WITHOUT_UI, inventory.UI_DOC) in keys(judged(texts))


def test_control_a_vendored_template_is_no_ui_evidence() -> None:
    page = workspace_names.NODE_MODULES + SLASH + ui_file()
    assert inventory.ui_evidence([page]) == []


def test_must_name_every_topic_no_heading_covers() -> None:
    texts, (_, *linked) = required(), inventory.REQUIRED_DOCS
    texts[workspace_names.README_MD] = text_lines.LINE_END.join(
        [TITLE + generated.lowercase_token(), HEADING + generated.lowercase_token()] + [link(name) for name in linked]
    )
    topics = inventory.LIST_SEPARATOR.join(inventory.README_TOPICS)
    found = judged(texts)
    expected = inventory.TOPICS_UNCOVERED.format(topics=topics)
    assert found.rows[(inventory.README_TOPIC, workspace_names.README_MD)][findings_ledger.DETAIL_COLUMN] == expected


@pytest.mark.parametrize("run_command", inventory.RUN_COMMANDS)
def test_a_topic_covered_by_its_own_command_under_another_heading_is_covered(run_command: str) -> None:
    commands = [HEADING + topic for topic in inventory.README_TOPICS if topic != inventory.RUN_LOCALLY]
    run = run_command
    text = text_lines.LINE_END.join([*commands, HEADING + generated.lowercase_token(), FENCE, run, FENCE])
    assert inventory.readme_missing_topics(text) == []


def test_control_prose_words_alone_cover_no_topic() -> None:
    text = text_lines.LINE_END.join([HEADING + generated.lowercase_token(), *inventory.README_TOPICS])
    assert inventory.readme_missing_topics(text) == list(inventory.README_TOPICS)


def test_must_report_a_root_doc_readme_does_not_link() -> None:
    texts = required()
    unlinked = doc()
    texts[unlinked] = generated.text()
    assert (inventory.UNLINKED_DOC, unlinked) in keys(judged(texts))


def test_a_readme_link_to_a_parent_doc_does_not_link_the_root_one() -> None:
    texts = required()
    texts[workspace_names.README_MD] = readme(
        link(inventory.ARCHITECTURE_DOC), link(inventory.PARENT + SLASH + inventory.TESTING_DOC)
    )
    assert (inventory.UNLINKED_DOC, inventory.TESTING_DOC) in keys(judged(texts))


def test_control_a_link_with_an_anchor_still_links_its_doc() -> None:
    texts = required()
    anchored = inventory.TESTING_DOC + inventory.ANCHOR + generated.lowercase_token()
    texts[workspace_names.README_MD] = readme(link(inventory.ARCHITECTURE_DOC), link(anchored))
    assert inventory.UNLINKED_DOC not in kinds(judged(texts))


def test_must_report_an_agent_file_readme_does_not_link() -> None:
    texts = {**required(), AGENTS_FILE: generated.text()}
    assert (inventory.AGENT_FILE, AGENTS_FILE) in keys(judged(texts))


def test_must_report_a_doc_nested_below_the_root() -> None:
    nested = generated.lowercase_token() + SLASH + doc()
    assert (inventory.NESTED_DOC, nested) in keys(judged({**required(), nested: generated.text()}))


def test_control_a_vendored_nested_doc_is_no_finding() -> None:
    nested = workspace_names.NODE_MODULES + SLASH + doc()
    assert inventory.NESTED_DOC not in kinds(judged({**required(), nested: generated.text()}))


def private_docs() -> inventory.PrivateDocs:
    return inventory.PrivateDocs(generated.uppercase_token(), generated.uppercase_token())


def private_line(folder: str) -> str:
    return generated.text() + plain_words.SPACE + folder + SLASH + generated.file_name(workspace_names.MARKDOWN_SUFFIX)


def test_must_report_a_reference_to_the_configured_docs_folder() -> None:
    private = private_docs()
    found = judged(required(private_line(private.folder)), private=private)
    assert (inventory.PRIVATE_DOC_REF, workspace_names.README_MD) in keys(found)


def test_must_report_a_reference_to_a_doc_in_the_guide_folder() -> None:
    private = private_docs()
    found = judged(required(private_line(str(private.guides))), private=private)
    assert (inventory.PRIVATE_DOC_REF, workspace_names.README_MD) in keys(found)


def test_control_a_guide_folder_file_that_is_no_markdown_is_no_private_reference() -> None:
    private = private_docs()
    line = generated.text() + plain_words.SPACE + str(private.guides) + SLASH + generated.lowercase_token()
    assert inventory.PRIVATE_DOC_REF not in kinds(judged(required(line), private=private))


def test_control_with_no_docs_folder_configured_the_same_line_is_no_private_reference() -> None:
    line = private_line(private_docs().folder)
    assert inventory.PRIVATE_DOC_REF not in kinds(judged(required(line)))


def test_must_take_the_guide_folders_last_part_as_its_name() -> None:
    folder, outer, inner = generated.uppercase_token(), generated.uppercase_token(), generated.uppercase_token()
    found = inventory.private_docs_of(folder, SLASH.join((outer, inner)))
    assert found == inventory.PrivateDocs(folder, inner)


def test_control_no_docs_folder_names_no_private_docs() -> None:
    assert inventory.private_docs_of(None, generated.uppercase_token()) is None


def test_must_read_back_the_private_docs_a_receipt_records() -> None:
    private = private_docs()
    receipt = {inventory.PRIVATE_DOCS_KEY: inventory.private_docs_record(private)}
    assert inventory.private_docs_in(receipt) == private


def test_control_a_receipt_recording_no_folder_names_no_private_docs() -> None:
    receipt = {inventory.PRIVATE_DOCS_KEY: {inventory.PRIVATE_GUIDES_KEY: generated.uppercase_token()}}
    assert inventory.private_docs_in(receipt) is None


def test_must_report_a_workspace_reference() -> None:
    line = generated.text() + plain_words.SPACE + WORKSPACE_PHRASE
    assert (inventory.WORKSPACE_REF_KIND, workspace_names.README_MD) in keys(judged(required(line)))


def test_must_report_a_sibling_named_as_a_repo() -> None:
    sibling = generated.repo_name()
    line = plain_words.SPACE.join((generated.text(), sibling, picks.first(inventory.REPO_WORDS)))
    assert (inventory.CROSS_APP_NAME, workspace_names.README_MD) in keys(judged(required(line), siblings=[sibling]))


def test_must_report_a_github_link_to_another_repo_of_the_same_owner() -> None:
    owner, own, other = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    found = judged(required(github(owner, other)), origin=(owner, own))
    assert (
        found.rows[(inventory.CROSS_APP_LINK, workspace_names.README_MD)][findings_ledger.SEVERITY_COLUMN]
        == common.DEFINITIVE
    )


def test_control_a_github_link_to_the_repo_itself_is_no_cross_app_link() -> None:
    owner, own = generated.lowercase_token(), generated.lowercase_token()
    found = judged(required(github(owner, own + inventory.GIT_SUFFIX)), origin=(owner, own))
    assert inventory.CROSS_APP_LINK not in kinds(found)


def test_control_a_github_link_with_no_known_owner_is_no_cross_app_link() -> None:
    found = judged(required(github(generated.lowercase_token(), generated.lowercase_token())))
    assert inventory.CROSS_APP_LINK not in kinds(found)


def test_must_report_a_host_naming_a_sibling_repo_as_a_cross_app_host() -> None:
    sibling = generated.repo_name()
    host = sibling.lower() + inventory.JWT_PART_SEPARATOR + generated.host()
    found = judged(required(generated.url(host)), siblings=[sibling])
    assert (
        found.rows[(inventory.CROSS_APP_HOST, workspace_names.README_MD)][findings_ledger.SEVERITY_COLUMN]
        == common.ADVISORY
    )


def test_must_report_a_link_that_leaves_the_repo() -> None:
    target = inventory.PARENT + SLASH + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    assert (inventory.OUTSIDE_LINK, workspace_names.README_MD) in keys(judged(required(link(target))))


def test_must_report_a_link_to_a_file_the_clone_does_not_have() -> None:
    assert (inventory.DEAD_LINK, workspace_names.README_MD) in keys(
        judged(required(link(generated.file_name(workspace_names.MARKDOWN_SUFFIX))))
    )


def test_control_an_anchor_is_never_a_dead_or_outside_link() -> None:
    found = judged(required(link(inventory.ANCHOR + generated.lowercase_token())))
    assert kinds(found) & {inventory.DEAD_LINK, inventory.OUTSIDE_LINK} == set()


def test_control_a_url_is_never_a_dead_or_outside_link() -> None:
    found = judged(required(link(generated.url(generated.host()))))
    assert kinds(found) & {inventory.DEAD_LINK, inventory.OUTSIDE_LINK} == set()


def test_control_a_link_to_an_untracked_file_on_disk_is_not_dead() -> None:
    target = generated.file_name(workspace_names.PYTHON_SUFFIX)
    found = judged(required(link(target)), extra={target: generated.text()})
    assert inventory.DEAD_LINK not in kinds(found)


def test_must_resolve_a_link_beside_its_own_doc() -> None:
    folder = generated.lowercase_token()
    nested, target = folder + SLASH + doc(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    texts = {**required(), nested: link(target) + text_lines.LINE_END, folder + SLASH + target: generated.text()}
    assert inventory.DEAD_LINK not in kinds(judged(texts))


def test_must_list_a_reference_link_and_an_inline_link_but_never_one_in_code() -> None:
    first, second = (
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    )
    coded = generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    linked = link(second)
    lines = [
        LABEL_OPEN + generated.lowercase_token() + REFERENCE_JOIN + first,
        linked,
        CODE_MARK + link(coded) + CODE_MARK,
    ]
    text = text_lines.LINE_END.join(lines)
    first_line, linked_line = (lines.index(line) + text_lines.FIRST_LINE for line in (picks.first(lines), linked))
    assert list(inventory.link_targets(text)) == [(first_line, first), (linked_line, second)]


def test_control_a_link_inside_a_fenced_block_is_no_link() -> None:
    text = text_lines.LINE_END.join([FENCE, link(generated.file_name(workspace_names.MARKDOWN_SUFFIX)), FENCE])
    assert list(inventory.link_targets(text)) == []


def test_must_report_a_folder_and_a_nested_project_no_root_doc_names() -> None:
    folder, project = generated.lowercase_token(), generated.lowercase_token()
    rel = folder + SLASH + project + CSHARP_PROJECT
    tree = tree_of({workspace_names.README_MD: generated.text(), rel: generated.text()})
    found = inventory.Findings(inventory.scrubber([]))
    inventory.coverage(tree, found)
    assert keys(found) == {(inventory.UNCOVERED_PART, folder + SLASH), (inventory.UNCOVERED_PART, rel)}


def test_control_a_folder_and_project_the_readme_names_are_covered() -> None:
    folder, project = generated.lowercase_token(), generated.lowercase_token()
    rel = folder + SLASH + project + CSHARP_PROJECT
    tree = tree_of({workspace_names.README_MD: folder + plain_words.SPACE + project, rel: generated.text()})
    found = inventory.Findings(inventory.scrubber([]))
    inventory.coverage(tree, found)
    assert found.rows == {}


def test_must_name_a_configuration_file_as_a_configuration_source() -> None:
    rel = generated.lowercase_token() + SLASH + APPSETTINGS
    assert inventory.sources([rel]) == {inventory.CONFIGURATION_ROLE: [rel]}


def test_control_a_vendored_project_file_is_no_source() -> None:
    assert inventory.sources([workspace_names.NODE_MODULES + SLASH + APPSETTINGS]) == {}


def test_must_cap_each_source_role_at_its_limit() -> None:
    rels = [
        generated.lowercase_token() + SLASH + APPSETTINGS for _ in range(inventory.SOURCES_LIMIT + generated.count())
    ]
    assert inventory.sources(rels)[inventory.CONFIGURATION_ROLE] == rels[: inventory.SOURCES_LIMIT]


def test_must_normalize_level_two_headings_and_drop_repeated_and_fenced_ones() -> None:
    first, second, fenced = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    text = text_lines.LINE_END.join(
        [
            HEADING + str(generated.number()) + NUMBER_MARK + first.upper() + EXCLAIMED,
            HEADING + first,
            FENCE,
            HEADING + fenced,
            FENCE,
            HEADING + second,
        ]
    )
    assert inventory.section_names(text) == [first, second]


def test_must_list_sections_for_root_docs_only() -> None:
    heading = generated.lowercase_token()
    nested = generated.lowercase_token() + SLASH + doc()
    tree = tree_of({workspace_names.README_MD: HEADING + heading, nested: HEADING + generated.lowercase_token()})
    assert inventory.doc_sections(tree) == {workspace_names.README_MD: [heading]}


def test_must_list_a_python_test_helper_as_a_generator() -> None:
    name = inventory.PYTHON_GENERATOR_PREFIX + generated.lowercase_token()
    rel = TEST_FOLDER + pytest_args.TEST_PREFIX + generated.file_name(workspace_names.PYTHON_SUFFIX)
    tree = tree_of({rel: python_definition(name) + text_lines.LINE_END})
    assert inventory.test_data_generators(tree) == [
        inventory.GENERATOR_ROW.format(rel=rel, number=text_lines.FIRST_LINE, name=name)
    ]


def test_control_a_source_factory_outside_the_tests_is_no_generator() -> None:
    name = inventory.PYTHON_GENERATOR_PREFIX + generated.lowercase_token()
    tree = tree_of({generated.file_name(workspace_names.PYTHON_SUFFIX): python_definition(name) + text_lines.LINE_END})
    assert inventory.test_data_generators(tree) == []


def test_must_stop_listing_generators_at_the_limit() -> None:
    rel = TEST_FOLDER + generated.file_name(workspace_names.PYTHON_SUFFIX)
    lines = [
        python_definition(inventory.PYTHON_GENERATOR_PREFIX + generated.lowercase_token())
        for _ in range(inventory.GENERATORS_LIMIT + generated.count())
    ]
    assert (
        len(inventory.test_data_generators(tree_of({rel: text_lines.LINE_END.join(lines)})))
        == inventory.GENERATORS_LIMIT
    )


def test_control_a_vendored_test_helper_is_no_generator() -> None:
    rel = workspace_names.NODE_MODULES + SLASH + TEST_FOLDER + generated.file_name(workspace_names.PYTHON_SUFFIX)
    name = inventory.PYTHON_GENERATOR_PREFIX + generated.lowercase_token()
    assert inventory.test_data_generators(tree_of({rel: python_definition(name)})) == []


def test_must_list_top_level_folders_then_project_files_but_never_dot_or_vendored_folders() -> None:
    folder, project = generated.lowercase_token(), generated.lowercase_token()
    rel = folder + SLASH + project + CSHARP_PROJECT
    hidden = inventory.HIDDEN + generated.lowercase_token() + SLASH + generated.file_name(workspace_names.PYTHON_SUFFIX)
    vendored = workspace_names.NODE_MODULES + SLASH + generated.file_name(workspace_names.PYTHON_SUFFIX)
    assert inventory.parts([rel, hidden, vendored]) == [folder + SLASH, rel]


def test_control_a_binary_readme_links_nothing_and_reports_no_topic() -> None:
    texts = required()
    texts[workspace_names.README_MD] = NUL + generated.text()
    found = judged(texts)
    assert inventory.README_TOPIC not in kinds(found)
