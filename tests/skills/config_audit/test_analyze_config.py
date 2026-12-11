import json
import os
from typing import Any

from harness.shared import exit_codes, plain_words, session_home, text_lines, workspace_names
from harness.skills.config_audit import analyze_config as analysis
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

OWNER = "/"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def literal(app: str, name: str, value_hash: str | None = None) -> dict[str, Any]:
    return {
        analysis.APP: app,
        analysis.NAME: name,
        analysis.KIND: analysis.LITERAL,
        analysis.HASH: value_hash or generated.lowercase_token(),
        analysis.LENGTH: generated.number(),
    }


def kv_ref(app: str, name: str, secret: str) -> dict[str, Any]:
    return {analysis.APP: app, analysis.NAME: name, analysis.KIND: analysis.KV_REF, analysis.KV_SECRET: secret}


def secret(name: str, value_hash: str | None = None, expires: str | None = None) -> dict[str, Any]:
    return {analysis.NAME: name, analysis.HASH: value_hash or generated.lowercase_token(), analysis.EXPIRES: expires}


def item(repo: str, name: str, value_hash: str | None = None) -> dict[str, Any]:
    return {analysis.REPO: repo, analysis.NAME: name, analysis.HASH: value_hash or generated.lowercase_token()}


def unremarkable_name() -> str:
    return str(generated.number())


class Dump:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.dump = drive_folder()
        self.readers = drive_folder()
        self.files.make_dirs(self.readers)

    def write(self, folder: str, name: str, document: Any) -> str:
        path = os.path.join(folder, name)
        self.files.write_text(path, json.dumps(document))
        return path

    def run(self, *options: str) -> tuple[int, list[str]]:
        parsed = analysis.parser().parse_args([self.dump, analysis.READERS, self.readers, *options])
        return analysis.run(parsed, self.files)


def test_must_list_a_setting_no_code_reads_as_a_cull_candidate() -> None:
    app = generated.lowercase_token()
    setting = literal(app, generated.uppercase_token())
    kind = analysis.LITERAL_KIND.format(length=setting[analysis.LENGTH])
    assert analysis.cull_section([app], [setting], {app: set()}) == (
        [
            analysis.CULL_HEADING,
            text_lines.LINE_END.join(
                [analysis.APP_HEADING.format(app=app), analysis.CULL_ROW.format(name=setting[analysis.NAME], kind=kind)]
            ),
        ],
        analysis.NONE_UNKNOWN,
    )


def test_must_name_the_secret_a_key_vault_reference_cull_candidate_holds() -> None:
    app, name, secret_name = generated.lowercase_token(), generated.uppercase_token(), generated.lowercase_token()
    found, _ = analysis.cull_section([app], [kv_ref(app, name, secret_name)], {app: set()})
    row = analysis.CULL_ROW.format(name=name, kind=analysis.KV_REF_KIND.format(secret=secret_name))
    assert picks.second(found) == text_lines.LINE_END.join([analysis.APP_HEADING.format(app=app), row])


def test_control_a_setting_a_bound_section_covers_is_no_cull_candidate() -> None:
    app, section = generated.lowercase_token(), generated.uppercase_token()
    setting = literal(app, section + analysis.SECTION_SEPARATOR + generated.uppercase_token())
    assert analysis.cull_section([app], [setting], {app: {section}}) == ([analysis.CULL_HEADING], analysis.NONE_UNKNOWN)


def test_control_an_indexed_array_entry_its_array_covers_is_no_cull_candidate() -> None:
    app, array = generated.lowercase_token(), generated.uppercase_token()
    setting = literal(app, array + analysis.SECTION_SEPARATOR + str(generated.number()))
    assert analysis.consumes(setting[analysis.NAME], {array}) is True


def test_control_a_platform_setting_is_no_cull_candidate() -> None:
    app = generated.lowercase_token()
    setting = literal(app, picks.first(analysis.PLATFORM_PREFIXES) + generated.uppercase_token())
    assert analysis.cull_section([app], [setting], {app: set()}) == ([analysis.CULL_HEADING], analysis.NONE_UNKNOWN)


def test_must_count_the_settings_of_an_app_with_no_reader_model_as_unknown() -> None:
    app = generated.lowercase_token()
    settings = [literal(app, generated.uppercase_token()), literal(app, generated.uppercase_token())]
    assert analysis.cull_section([app], settings, {}) == ([analysis.CULL_HEADING], len(settings))


def test_must_cover_a_setting_by_the_app_setting_spelling_of_a_consumed_colon_key() -> None:
    section, name = generated.uppercase_token(), generated.uppercase_token()
    keys = analysis.consumed_keys({section + analysis.KEY_SEPARATOR + name: {}})
    assert analysis.consumes(section + analysis.SECTION_SEPARATOR + name, keys) is True


def test_control_an_unrelated_name_is_not_consumed() -> None:
    assert analysis.consumes(generated.uppercase_token(), {generated.uppercase_token()}) is False


def test_must_report_a_secret_nothing_references_as_an_orphan_and_a_referenced_one_by_its_setting() -> None:
    app, name = generated.lowercase_token(), generated.lowercase_token()
    referenced, orphan = generated.lowercase_token(), generated.lowercase_token()
    expires = generated.lowercase_token()
    found = analysis.secret_store_section(
        [kv_ref(app, name, referenced)], [secret(referenced, expires=expires), secret(orphan, expires=expires)]
    )
    shown = analysis.SETTING_REFERENCE.format(app=app, name=name)
    rows = picks.second(found).split(text_lines.LINE_END)
    assert (
        analysis.SECRET_ROW.format(name=referenced, shown=shown, expires=expires) in rows,
        analysis.SECRET_ROW.format(name=orphan, shown=analysis.ORPHAN, expires=expires) in rows,
    ) == (True, True)


def test_must_count_the_secrets_with_no_expiry() -> None:
    unexpiring = [secret(generated.lowercase_token())]
    secrets = [*unexpiring, secret(generated.lowercase_token(), expires=generated.text())]
    found = analysis.secret_store_section([], secrets)
    assert picks.last(found) == analysis.NO_EXPIRY_COUNT.format(count=len(unexpiring), total=len(secrets))


def test_must_name_a_reference_to_a_secret_the_store_does_not_hold() -> None:
    missing = generated.lowercase_token()
    found = analysis.secret_store_section(
        [kv_ref(generated.lowercase_token(), generated.uppercase_token(), missing)],
        [secret(generated.lowercase_token(), expires=generated.text())],
    )
    assert picks.last(found) == analysis.DANGLING.format(secrets=missing)


def test_control_no_secret_store_dump_is_no_section() -> None:
    assert analysis.secret_store_section([], []) == []


def test_must_count_a_secret_only_a_reference_file_names_as_referenced() -> None:
    dump, secret_name, repo, key = Dump(), generated.lowercase_token(), generated.lowercase_token(), generated.text()
    path = dump.write(
        dump.dump, generated.file_name(session_home.JSON_SUFFIX), {repo: {key: {analysis.KEY_VAULT: secret_name}}}
    )
    references = analysis.file_references([path], dump.files)
    steps = analysis.POINTER_STEP.format(step=repo) + analysis.POINTER_STEP.format(step=key)
    where = analysis.FILE_REFERENCE.format(label=os.path.basename(path), where=steps)
    found = analysis.secret_store_section([], [secret(secret_name)], references)
    assert analysis.SECRET_ROW.format(name=secret_name, shown=where, expires=analysis.NO_EXPIRY) in picks.second(
        found
    ).split(text_lines.LINE_END)


def test_control_a_secret_no_reference_file_names_is_an_orphan() -> None:
    dump, secret_name = Dump(), generated.lowercase_token()
    path = dump.write(
        dump.dump, generated.file_name(session_home.JSON_SUFFIX), {analysis.KEY_VAULT: generated.lowercase_token()}
    )
    found = analysis.secret_store_section([], [secret(secret_name)], analysis.file_references([path], dump.files))
    row = analysis.SECRET_ROW.format(name=secret_name, shown=analysis.ORPHAN, expires=analysis.NO_EXPIRY)
    assert row in picks.second(found).split(text_lines.LINE_END)


def test_must_find_a_secret_a_reference_file_names_inside_a_list() -> None:
    dump, secret_name, key = Dump(), generated.lowercase_token(), generated.lowercase_token()
    path = dump.write(
        dump.dump, generated.file_name(session_home.JSON_SUFFIX), {key: [{analysis.KEY_VAULT: secret_name}]}
    )
    where = analysis.POINTER_STEP.format(step=key) + analysis.POINTER_STEP.format(step=analysis.FIRST_INDEX)
    found = analysis.file_references([path], dump.files)
    assert found == {secret_name: [analysis.FILE_REFERENCE.format(label=os.path.basename(path), where=where)]}


def test_must_tag_a_value_the_secret_store_also_holds_as_sensitive() -> None:
    app, name = generated.lowercase_token(), generated.lowercase_token()
    value_hash, secret_name = generated.lowercase_token(), generated.lowercase_token()
    found = analysis.duplicate_section([literal(app, name, value_hash)], [secret(secret_name, value_hash)], [], [])
    shown = [
        analysis.MEMBER.format(source=app, name=name),
        analysis.MEMBER.format(source=analysis.SECRET_STORE, name=secret_name),
    ]
    rows = {
        analysis.DUPLICATE_ROW.format(
            tag=analysis.SENSITIVE, count=len(shown), members=analysis.LIST_SEPARATOR.join(shown)
        ),
        analysis.DUPLICATE_ROW.format(
            tag=analysis.SENSITIVE, count=len(shown), members=analysis.LIST_SEPARATOR.join(reversed(shown))
        ),
    }
    assert picks.second(found) in rows


def test_must_group_a_github_variable_under_its_repo() -> None:
    app, name, repo = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    variable, value_hash = generated.lowercase_token(), generated.lowercase_token()
    found = analysis.duplicate_section([literal(app, name, value_hash)], [], [item(repo, variable, value_hash)], [])
    assert analysis.MEMBER.format(source=analysis.GITHUB_SOURCE.format(repo=repo), name=variable) in picks.second(found)


def test_must_group_a_value_two_local_files_hold_in_order() -> None:
    value_hash, key = generated.lowercase_token(), generated.uppercase_token()
    first = generated.lowercase_token()
    second = first + generated.lowercase_token()
    local = [
        {analysis.HASH: value_hash, analysis.FILE: second, analysis.KEY: key},
        {analysis.HASH: value_hash, analysis.FILE: first, analysis.KEY: key},
    ]
    found = analysis.duplicate_section([], [], [], local)
    members = [analysis.MEMBER.format(source=first, name=key), analysis.MEMBER.format(source=second, name=key)]
    assert picks.second(found).endswith(analysis.LIST_SEPARATOR.join(members))


def test_control_a_value_one_source_holds_twice_is_no_duplicate_group() -> None:
    app, value_hash = generated.lowercase_token(), generated.lowercase_token()
    settings = [
        literal(app, generated.uppercase_token(), value_hash),
        literal(app, generated.uppercase_token(), value_hash),
    ]
    assert analysis.duplicate_section(settings, [], [], []) == [analysis.DUPLICATES_HEADING]


def test_must_tag_a_shared_value_whose_names_all_look_benign_as_expected() -> None:
    hint = picks.first(analysis.BENIGN_HINTS)
    members = [
        (generated.lowercase_token(), generated.uppercase_token() + hint),
        (generated.lowercase_token(), hint + generated.uppercase_token()),
    ]
    assert analysis.duplicate_tag(generated.lowercase_token(), members, set()) == analysis.EXPECTED


def test_control_a_shared_value_with_an_unremarkable_name_is_for_review() -> None:
    members = [(generated.lowercase_token(), unremarkable_name()), (generated.lowercase_token(), unremarkable_name())]
    assert analysis.duplicate_tag(generated.lowercase_token(), members, set()) == analysis.REVIEW


def test_must_list_a_github_secret_and_variable_no_workflow_reads() -> None:
    repo, secret_name, variable = generated.lowercase_token(), generated.uppercase_token(), generated.uppercase_token()
    found = analysis.github_section([item(repo, secret_name)], [item(repo, variable)], {repo: {}})
    rows = [
        analysis.GITHUB_ROW.format(repo=repo, kind=analysis.SECRET_ITEM, name=secret_name),
        analysis.GITHUB_ROW.format(repo=repo, kind=analysis.VAR_ITEM, name=variable),
    ]
    assert found == [analysis.GITHUB_HEADING, text_lines.LINE_END.join(rows)]


def test_control_a_github_item_its_workflows_read_is_no_cull_candidate() -> None:
    repo, name = generated.lowercase_token(), generated.uppercase_token()
    model = {name: {analysis.MECHANISMS: [analysis.WORKFLOW_SECRET]}}
    found = analysis.github_section([item(repo, name)], [], {repo: model})
    assert found == [analysis.GITHUB_HEADING, analysis.ALL_READ]


def test_must_list_a_github_secret_read_only_as_a_variable() -> None:
    repo, name = generated.lowercase_token(), generated.uppercase_token()
    model = {name: {analysis.MECHANISMS: [analysis.WORKFLOW_VAR]}}
    found = analysis.github_section([item(repo, name)], [], {repo: model})
    assert picks.second(found) == analysis.GITHUB_ROW.format(repo=repo, kind=analysis.SECRET_ITEM, name=name)


def test_must_report_a_repo_with_no_reader_model_as_unknown_never_dead() -> None:
    repo, name = generated.lowercase_token(), generated.uppercase_token()
    items = [item(repo, name)]
    found = analysis.github_section(items, [], {repo: None})
    assert found == [
        analysis.GITHUB_HEADING,
        text_lines.LINE_END.join([analysis.NO_REPO_MODEL.format(repo=repo, count=len(items)), analysis.ALL_READ]),
    ]


def test_control_no_github_items_is_no_section() -> None:
    assert analysis.github_section([], [], {}) == []


def test_must_find_a_repo_model_by_its_name_without_the_owner_in_any_case() -> None:
    dump, name = Dump(), generated.lowercase_token()
    dump.write(dump.readers, name.upper() + session_home.JSON_SUFFIX, {})
    repo = generated.lowercase_token() + OWNER + name
    assert analysis.repo_models(dump.readers, {repo}, dump.files) == {repo: {}}


def test_control_a_repo_with_no_readers_file_has_no_model() -> None:
    dump, repo = Dump(), generated.lowercase_token()
    assert analysis.repo_models(dump.readers, {repo}, dump.files) == {repo: None}


def test_must_find_an_app_model_under_its_name_without_the_app_prefix() -> None:
    dump, prefix, stem, key = (
        Dump(),
        generated.lowercase_token(),
        generated.lowercase_token(),
        generated.uppercase_token(),
    )
    dump.write(dump.readers, stem + session_home.JSON_SUFFIX, {key: {}})
    assert analysis.reader_keys(dump.readers, prefix + stem, {}, prefix, dump.files) == {key}


def test_control_an_app_model_under_a_prefix_never_named_is_not_found() -> None:
    dump, prefix, stem = Dump(), generated.lowercase_token(), generated.lowercase_token()
    dump.write(dump.readers, stem + session_home.JSON_SUFFIX, {generated.uppercase_token(): {}})
    assert analysis.reader_keys(dump.readers, prefix + stem, {}, None, dump.files) is None


def test_must_find_an_app_model_under_the_stem_the_map_names() -> None:
    dump, app, stem, key = Dump(), generated.lowercase_token(), generated.lowercase_token(), generated.uppercase_token()
    dump.write(dump.readers, stem + session_home.JSON_SUFFIX, {key: {}})
    assert analysis.reader_keys(dump.readers, app, {app: stem}, None, dump.files) == {key}


def test_must_read_a_dump_file_that_opens_with_a_byte_order_mark() -> None:
    files, path, value = (
        FakeFiles(),
        os.path.join(drive_folder(), generated.file_name(session_home.JSON_SUFFIX)),
        generated.number(),
    )
    files.write_text(path, plain_words.BYTE_ORDER_MARK + json.dumps([value]))
    assert analysis.load(path, None, files) == [value]


def test_control_a_missing_dump_file_reads_as_the_default() -> None:
    default = generated.text()
    assert (
        analysis.load(os.path.join(drive_folder(), generated.file_name(session_home.JSON_SUFFIX)), default, FakeFiles())
        == default
    )


def test_control_every_app_with_a_reader_model_has_no_warning() -> None:
    assert analysis.model_warning([]) == []


def test_must_refuse_a_dump_with_no_classified_settings() -> None:
    dump = Dump()
    assert dump.run() == (analysis.NO_SETTINGS_EXIT, [analysis.NO_SETTINGS.format(folder=dump.dump)])


def test_must_warn_and_mark_coverage_incomplete_for_an_app_with_no_reader_model() -> None:
    dump, app = Dump(), generated.lowercase_token()
    dump.write(dump.dump, analysis.SETTINGS_FILE, [literal(app, generated.uppercase_token())])
    code, lines = dump.run()
    assert (code, picks.second(lines), picks.last(lines)) == (
        exit_codes.SUCCEEDED,
        text_lines.LINE_END.join([analysis.INCOMPLETE_MODEL.format(apps=app), analysis.UNKNOWN_NOT_DEAD]),
        analysis.COVERAGE_INCOMPLETE,
    )


def test_must_close_the_report_with_the_dump_s_counts() -> None:
    dump, app, repo = Dump(), generated.lowercase_token(), generated.lowercase_token()
    settings, variables = [literal(app, generated.uppercase_token())], [item(repo, generated.uppercase_token())]
    stored, github_secrets, local = list[str](), list[str](), list[str]()
    dump.write(dump.dump, analysis.SETTINGS_FILE, settings)
    dump.write(dump.dump, analysis.GITHUB_VARS_FILE, variables)
    dump.write(dump.readers, app + session_home.JSON_SUFFIX, {})
    _, lines = dump.run()
    coverage = [
        analysis.COVERAGE_SETTINGS.format(rows=len(settings), unknown=analysis.NONE_UNKNOWN),
        analysis.COVERAGE_SECRETS.format(count=len(stored)),
        analysis.COVERAGE_GITHUB.format(variables=len(variables), secrets=len(github_secrets)),
        analysis.COVERAGE_LOCAL.format(count=len(local)),
    ]
    assert lines[lines.index(analysis.COVERAGE_HEADING) :] == [
        analysis.COVERAGE_HEADING,
        text_lines.LINE_END.join(coverage),
    ]


def test_must_write_the_report_to_the_out_file_with_lf_newlines_and_say_so() -> None:
    dump, app = Dump(), generated.lowercase_token()
    dump.write(dump.dump, analysis.SETTINGS_FILE, [literal(app, generated.uppercase_token())])
    out = os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    _, printed = dump.run()
    code, lines = dump.run(analysis.OUT, out)
    assert (code, lines, dump.files.read_bytes(out)) == (
        exit_codes.SUCCEEDED,
        [analysis.WRITTEN.format(path=out)],
        (text_lines.PARAGRAPH_BREAK.join(printed) + text_lines.LINE_END).encode(),
    )
