import json
import os

import pytest

from harness.hooks import declaration, declaration_fields
from harness.shared import allowed_paths, claude_code_protocol, exit_codes, git_args, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeGit
from tests.hooks.declaration_bench import Bench, bench, repo_file


class CountingFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.reads: dict[str, list[str]] = {}

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        self.reads.setdefault(path, []).append(path)
        return super().read_text(path, errors)


class HeldFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.tries: list[str] = []

    def replace_existing(self, source: str, target: str) -> None:
        self.tries.append(target)
        raise PermissionError(target)


def counting_bench() -> tuple[Bench, CountingFiles]:
    files = CountingFiles()
    return Bench(files=files), files


def written(place: Bench, doc: object) -> None:
    place.files.write_text(place.path, json.dumps(doc))


def a_doc() -> declaration.Doc:
    doc = declaration.empty()
    declaration.add(doc, generated.repo_name(), generated.text(), None, baseline=True)
    return doc


def test_control_an_absent_declaration_loads_as_none() -> None:
    place = bench()
    assert declaration.load(place.path, place.store) is None


def test_must_refuse_a_declaration_that_is_not_json_naming_the_file() -> None:
    place = bench()
    place.files.write_text(place.path, generated.text())
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.load(place.path, place.store)
    assert str(refused.value) == declaration.NOT_JSON.format(place.path, refused.value.__cause__)


def test_must_refuse_a_declaration_holding_no_items_object_naming_the_file() -> None:
    place = bench()
    written(place, {declaration_fields.REPOS: {}})
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.load(place.path, place.store)
    assert str(refused.value) == declaration.NO_ITEMS_OBJECT.format(place.path)


def test_must_refuse_a_declaration_that_is_no_mapping() -> None:
    place = bench()
    written(place, [generated.lowercase_token()])
    with pytest.raises(declaration.DeclarationError) as refused:
        declaration.load(place.path, place.store)
    assert str(refused.value) == declaration.NO_ITEMS_OBJECT.format(place.path)


def test_control_a_declaration_with_items_and_nothing_else_views_empty() -> None:
    place = bench()
    written(place, {declaration_fields.ITEMS: {}})
    assert place.view() == {
        declaration_fields.REPOS: {},
        declaration_fields.STANDING: [],
        declaration_fields.DROPPED: {},
        declaration_fields.ASKS: [],
    }


def test_control_an_absent_declaration_views_as_none() -> None:
    place = bench()
    assert declaration.read_view(place.path, place.store) is None


def test_must_parse_an_unchanged_declaration_once() -> None:
    place, files = counting_bench()
    written(place, a_doc())
    declaration.load(place.path, place.store)
    declaration.load(place.path, place.store)
    assert files.reads[place.path] == [place.path]


def test_must_parse_a_rewritten_declaration_again() -> None:
    place, files = counting_bench()
    written(place, a_doc())
    declaration.load(place.path, place.store)
    doc = a_doc()
    written(place, doc)
    assert (declaration.load(place.path, place.store), files.reads[place.path]) == (doc, [place.path, place.path])


def test_must_hand_every_caller_its_own_copy_of_a_load() -> None:
    place = bench()
    written(place, a_doc())
    first = place.doc()
    first[declaration_fields.ITEMS].clear()
    assert place.doc()[declaration_fields.ITEMS] != {}


def test_must_build_the_view_of_an_unchanged_declaration_once() -> None:
    place, files = counting_bench()
    written(place, a_doc())
    place.view()
    place.store.parsed.clear()
    place.view()
    assert files.reads[place.path] == [place.path]


def test_must_hand_every_caller_its_own_copy_of_a_view() -> None:
    place = bench()
    written(place, a_doc())
    place.view()[declaration_fields.REPOS].clear()
    assert place.view()[declaration_fields.REPOS] != {}


def test_must_build_the_view_of_a_rewritten_declaration_again() -> None:
    place = bench()
    written(place, a_doc())
    place.view()
    doc = a_doc()
    written(place, doc)
    assert place.view() == declaration.view(doc)


def test_must_write_a_saved_declaration_as_indented_json() -> None:
    place, doc = bench(), a_doc()
    declaration.save(place.path, doc, {}, place.store)
    assert place.files.texts[place.path] == json.dumps(doc, indent=declaration.JSON_INDENT)


def test_must_make_the_declaration_s_folder_on_a_save() -> None:
    place = bench()
    declaration.save(place.path, a_doc(), {}, place.store)
    assert os.path.normpath(place.folder) in place.files.folders


def test_must_append_the_event_stamped_with_the_store_s_clock() -> None:
    place, key, value = bench(), generated.lowercase_token(), generated.lowercase_token()
    declaration.save(place.path, a_doc(), {key: value}, place.store)
    assert declaration.events(place.path, place.store) == [
        {key: value, declaration_fields.EVENT_AT: place.now.isoformat()}
    ]


def test_must_keep_the_events_in_the_order_they_were_saved() -> None:
    place, first, second = bench(), generated.lowercase_token(), generated.lowercase_token()
    declaration.save(place.path, a_doc(), {declaration_fields.EVENT_COMMAND: first}, place.store)
    declaration.save(place.path, a_doc(), {declaration_fields.EVENT_COMMAND: second}, place.store)
    commands = [event[declaration_fields.EVENT_COMMAND] for event in declaration.events(place.path, place.store)]
    assert commands == [first, second]


def test_control_a_declaration_with_no_log_has_no_events() -> None:
    place = bench()
    assert declaration.events(place.path, place.store) == []


def test_must_parse_an_unchanged_log_once() -> None:
    place, files = counting_bench()
    declaration.save(place.path, a_doc(), {}, place.store)
    declaration.events(place.path, place.store)
    declaration.events(place.path, place.store)
    log = place.path + declaration.EVENTS_SUFFIX
    assert files.reads[log] == [log]


def test_must_skip_a_blank_line_of_the_log() -> None:
    place, key, value = bench(), generated.lowercase_token(), generated.lowercase_token()
    place.files.write_text(
        place.path + declaration.EVENTS_SUFFIX,
        json.dumps({key: value}) + text_lines.LINE_END + generated.blank() + text_lines.LINE_END,
    )
    assert declaration.events(place.path, place.store) == [{key: value}]


def test_must_fail_at_once_and_leave_the_old_declaration_when_its_replace_is_refused() -> None:
    files = HeldFiles()
    place = Bench(files=files)
    old = generated.text()
    files.write_text(place.path, old)
    given = a_doc()
    with pytest.raises(PermissionError):
        declaration.write_whole(place.path, given, place.store)
    assert (files.texts, files.tries) == ({place.path: old}, [place.path])


def test_must_read_the_time_of_the_declare_event() -> None:
    place = bench().declared()
    assert declaration.declared_at(place.path, place.store) == place.now.isoformat()


def test_control_an_undeclared_session_has_no_declare_time() -> None:
    place = bench()
    declaration.save(place.path, a_doc(), {declaration_fields.EVENT_COMMAND: declaration_fields.ADD}, place.store)
    assert declaration.declared_at(place.path, place.store) is None


def test_must_count_items_added_before_the_operator_writes_again_as_the_baseline() -> None:
    place = bench().declared()
    record = (generated.lowercase_token(), place.earlier(), generated.text())
    assert declaration.in_baseline(place.path, [record], place.store) is True


def test_control_an_operator_message_after_the_declare_ends_the_baseline() -> None:
    place = bench().declared()
    record = (generated.lowercase_token(), place.later(), generated.text())
    assert declaration.in_baseline(place.path, [record], place.store) is False


def test_control_an_undeclared_session_has_no_baseline() -> None:
    place = bench()
    assert declaration.in_baseline(place.path, [], place.store) is False


def answering(stdout: str, code: int | None = exit_codes.SUCCEEDED) -> FakeGit:
    return FakeGit(lambda checkout, arguments: (code, stdout))


def test_must_return_git_s_output_when_it_succeeds() -> None:
    output, checkout = generated.text(), generated.lowercase_token()
    assert declaration.git_output(answering(output), checkout, generated.lowercase_token()) == output


def test_must_return_none_when_git_fails() -> None:
    assert declaration.git_output(answering(generated.text(), exit_codes.FAILED), generated.lowercase_token()) is None


def test_must_return_none_when_git_cannot_start() -> None:
    assert declaration.git_output(answering(generated.text(), None), generated.lowercase_token()) is None


def test_must_run_git_in_the_checkout_with_the_arguments_given() -> None:
    git, checkout, argument = answering(generated.text()), generated.lowercase_token(), generated.lowercase_token()
    declaration.git_output(git, checkout, argument)
    assert git.calls == [(checkout, (argument,))]


def landed_git(main: str, worktree: str, status: str, ahead: str) -> FakeGit:
    listing = text_lines.LINE_END.join([declaration.WORKTREE_LINE + main, declaration.WORKTREE_LINE + worktree])

    def answer(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int, str]:
        replies = {declaration.WORKTREE: listing, git_args.STATUS: status, git_args.REV_LIST: ahead}
        return exit_codes.SUCCEEDED, replies[picks.first(arguments)]

    return FakeGit(answer)


def checkout(files: FakeFiles) -> str:
    main = os.path.join(files.working, generated.repo_name())
    files.make_dirs(os.path.join(main, session_home.DOT_GIT))
    return main


def test_must_count_a_clean_checkout_level_with_origin_as_landed() -> None:
    files = FakeFiles()
    main = checkout(files)
    git = landed_git(main, generated.lowercase_token(), generated.blank(), declaration.LEVEL + text_lines.LINE_END)
    assert declaration.checkout_landed(main, files, git) is True


def test_must_measure_every_worktree_the_checkout_lists() -> None:
    files, worktree = FakeFiles(), generated.lowercase_token()
    main = checkout(files)
    git = landed_git(main, worktree, generated.blank(), declaration.LEVEL)
    declaration.checkout_landed(main, files, git)
    assert [picks.first(call) for call in git.calls] == [main, main, main, worktree, worktree]


def test_must_not_count_a_checkout_with_an_uncommitted_change_as_landed() -> None:
    files = FakeFiles()
    main = checkout(files)
    git = landed_git(main, generated.lowercase_token(), repo_file(), declaration.LEVEL)
    assert declaration.checkout_landed(main, files, git) is False


def test_must_not_count_a_checkout_ahead_of_origin_as_landed() -> None:
    files = FakeFiles()
    main = checkout(files)
    git = landed_git(main, generated.lowercase_token(), generated.blank(), str(generated.number()))
    assert declaration.checkout_landed(main, files, git) is False


def test_must_not_count_a_folder_with_no_repository_as_landed() -> None:
    files, git = FakeFiles(), answering(generated.text())
    assert (declaration.checkout_landed(generated.lowercase_token(), files, git), git.calls) == (False, [])


def test_must_not_count_a_checkout_listing_no_worktree_as_landed() -> None:
    files = FakeFiles()
    assert declaration.checkout_landed(checkout(files), files, answering(generated.text())) is False


def test_must_not_count_a_checkout_git_cannot_read_as_landed() -> None:
    files = FakeFiles()
    assert declaration.checkout_landed(checkout(files), files, answering(generated.text(), exit_codes.FAILED)) is False


def test_must_measure_each_repo_once() -> None:
    files, root = FakeFiles(), generated.lowercase_token()
    git = answering(generated.text())
    repo = generated.repo_name()
    files.make_dirs(os.path.join(root, repo, session_home.DOT_GIT))
    landed = declaration.landed_judge(root, files, git)
    landed(repo)
    landed(repo)
    assert git.calls == [(os.path.join(root, repo), (declaration.WORKTREE, declaration.LIST, git_args.PORCELAIN))]


def done_item(doc: declaration.Doc, repo: str, peer: str | None = None) -> str:
    item_id = declaration.add(doc, repo, generated.text(), None, peer=peer, baseline=True)
    declaration.set_done(doc, item_id)
    return item_id


def test_must_archive_a_done_item_once_its_repo_has_landed() -> None:
    place, doc, repo = bench(), declaration.empty(), generated.repo_name()
    item_id = done_item(doc, repo)
    found = doc[declaration_fields.ITEMS][item_id]
    assert declaration.archive_landed(place.path, doc, {repo}.__contains__, place.store) == [item_id]
    archived = declaration.load(place.path + declaration.ARCHIVE_SUFFIX, place.store)
    assert (doc[declaration_fields.ITEMS], archived) == (
        {},
        {declaration_fields.ITEMS: {item_id: found}, declaration_fields.DROPPED: {}},
    )


def test_must_add_to_an_existing_archive() -> None:
    place, repo = bench(), generated.repo_name()
    first, second = declaration.empty(), declaration.empty()
    kept = done_item(first, repo)
    declaration.archive_landed(place.path, first, {repo}.__contains__, place.store)
    moved = done_item(second, generated.repo_name())
    declaration.archive_landed(place.path, second, lambda name: True, place.store)
    archived = declaration.load(place.path + declaration.ARCHIVE_SUFFIX, place.store)
    assert archived is not None
    assert sorted(archived[declaration_fields.ITEMS]) == sorted([kept, moved])


def test_control_an_open_item_of_a_landed_repo_stays_live() -> None:
    place, doc, repo = bench(), declaration.empty(), generated.repo_name()
    item_id = declaration.add(doc, repo, generated.text(), None, baseline=True)
    assert (
        declaration.archive_landed(place.path, doc, lambda name: True, place.store),
        list(doc[declaration_fields.ITEMS]),
    ) == (
        [],
        [item_id],
    )


def test_control_a_done_item_of_a_repo_not_landed_stays_live() -> None:
    place, doc = bench(), declaration.empty()
    item_id = done_item(doc, generated.repo_name())
    assert declaration.archive_landed(place.path, doc, lambda name: False, place.store) == []
    assert (list(doc[declaration_fields.ITEMS]), place.files.exists(place.path + declaration.ARCHIVE_SUFFIX)) == (
        [item_id],
        False,
    )


def test_control_a_done_standing_item_stays_live() -> None:
    place, doc = bench(), declaration.empty()
    done_item(doc, generated.repo_name(), generated.session_id())
    assert declaration.archive_landed(place.path, doc, lambda name: True, place.store) == []


def test_control_a_done_ask_stays_live() -> None:
    place, doc = bench(), declaration.empty()
    ask_id = declaration.add_ask(doc, generated.text(), None, baseline=True)
    declaration.set_done(doc, ask_id)
    assert declaration.archive_landed(place.path, doc, lambda name: True, place.store) == []


def transcript_place(files: FakeFiles, home: str, session: str) -> str:
    folder = os.path.join(
        home, allowed_paths.CLAUDE_HOME, claude_code_protocol.PROJECTS_FOLDER, generated.lowercase_token()
    )
    path = os.path.join(folder, session + claude_code_protocol.TRANSCRIPT_SUFFIX)
    files.write_text(path, generated.text())
    return path


def test_must_find_a_session_s_transcript_under_the_home_folder() -> None:
    files, home, session = FakeFiles(), generated.lowercase_token(), generated.session_id()
    path = transcript_place(files, home, session)
    assert declaration.session_transcript(session, {}, files, home) == path


def test_must_find_a_session_s_transcript_under_the_config_folder_it_names() -> None:
    files, config, session = FakeFiles(), generated.lowercase_token(), generated.session_id()
    path = os.path.join(
        config,
        claude_code_protocol.PROJECTS_FOLDER,
        generated.lowercase_token(),
        session + claude_code_protocol.TRANSCRIPT_SUFFIX,
    )
    files.write_text(path, generated.text())
    environ = {claude_code_protocol.CONFIG_DIR_ENV: config}
    assert declaration.session_transcript(session, environ, files, generated.lowercase_token()) == path


def test_must_find_the_transcript_in_the_first_project_folder_holding_it() -> None:
    files, home, session = FakeFiles(), generated.lowercase_token(), generated.session_id()
    paths = sorted([transcript_place(files, home, session), transcript_place(files, home, session)])
    assert declaration.session_transcript(session, {}, files, home) == picks.first(paths)


def test_control_no_projects_folder_holds_no_transcript() -> None:
    assert declaration.session_transcript(generated.session_id(), {}, FakeFiles(), generated.lowercase_token()) is None


def test_control_project_folders_without_the_session_hold_no_transcript() -> None:
    files, home = FakeFiles(), generated.lowercase_token()
    transcript_place(files, home, generated.session_id())
    assert declaration.session_transcript(generated.session_id(), {}, files, home) is None
