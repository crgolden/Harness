import copy
import json
import os
from datetime import UTC, datetime

from harness.hooks import commit_blocks, declaration, declaration_fields, parking_lot_fields
from harness.hooks import parking_lot_commits as commits
from harness.shared import gate_status, safe_names, session_home
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingFolders
from tests.hooks.commits_bench import Bench, later, moment, naming, repo_file


class RefusingWrites(FakeFiles):
    def write_text(self, path: str, text: str) -> None:
        raise PermissionError(path)


def item(text: object, done: bool = False, **extra: object) -> dict[str, object]:
    return {declaration_fields.ITEM: text, declaration_fields.DONE: done, **extra}


def listing(path: str) -> str:
    return declaration.named_text({declaration.FILES_KEY: [path]})


def stamp(bench: Bench) -> str:
    return datetime.fromtimestamp(bench.now, UTC).isoformat()


def test_must_read_each_items_named_files_by_repo() -> None:
    bench = Bench()
    named = generated.text()
    bench.items({declaration_fields.NAMED: named}, {declaration_fields.ITEM: generated.text()})
    assert commits.declared_items(bench.session, commits=bench.commits()) == {bench.repo: [named]}


def test_control_no_declaration_names_nothing() -> None:
    bench = Bench()
    assert commits.declared_items(bench.session, commits=bench.commits()) == {}


def test_must_skip_a_repo_whose_items_are_no_list_and_an_item_that_is_no_mapping() -> None:
    view = {
        declaration_fields.REPOS: {generated.repo_name(): generated.text(), generated.repo_name(): [generated.text()]}
    }
    assert commits.declared_in_flight(view) == {}


def test_must_read_an_open_item_waiting_on_nothing_as_in_flight() -> None:
    bench = Bench()
    text = generated.text()
    bench.items(item(text))
    assert commits.items_in_flight(bench.session, commits=bench.commits()) == {bench.repo: [text]}


def test_control_a_done_item_is_not_in_flight() -> None:
    bench = Bench()
    bench.items(item(generated.text(), True))
    assert commits.items_in_flight(bench.session, commits=bench.commits()) == {}


def test_control_an_item_pending_on_a_parked_question_is_not_in_flight() -> None:
    bench = Bench()
    bench.items({**item(generated.text()), declaration_fields.PENDING: generated.lowercase_token()})
    assert commits.items_in_flight(bench.session, commits=bench.commits()) == {}


def test_control_an_item_waiting_on_a_peer_is_not_in_flight() -> None:
    bench = Bench()
    bench.items(
        {**item(generated.text()), declaration_fields.WAITS_ON: {generated.lowercase_token(): generated.text()}}
    )
    assert commits.items_in_flight(bench.session, commits=bench.commits()) == {}


def test_control_an_item_whose_text_is_no_text_is_not_in_flight() -> None:
    bench = Bench()
    bench.items(item(generated.number()))
    assert commits.items_in_flight(bench.session, commits=bench.commits()) == {}


def test_control_a_declaration_that_does_not_parse_has_nothing_in_flight() -> None:
    assert commits.declared_in_flight(None) == {}


def test_must_hold_a_repo_open_while_an_item_waits_on_a_question() -> None:
    bench = Bench()
    bench.items(item(generated.text(), True), {**item(generated.text()), declaration_fields.PENDING: generated.text()})
    assert commits.repos_with_open_items(bench.session, commits=bench.commits()) == {bench.repo}


def test_control_a_repo_whose_every_item_is_done_is_not_open() -> None:
    bench = Bench()
    bench.items(item(generated.text(), True))
    assert commits.repos_with_open_items(bench.session, commits=bench.commits()) == set()


def test_must_name_a_state_file_by_the_sessions_safe_name() -> None:
    bench = Bench()
    session, suffix = generated.text(), generated.lowercase_token()
    found = commits.state_file(session, suffix, bench.state_root, commits=bench.commits())
    assert found == os.path.join(bench.state_root, safe_names.safe_name(session) + suffix)


def test_control_with_no_state_root_named_the_commits_root_is_used() -> None:
    bench = Bench()
    found = commits.state_file(bench.session, commits.WORKED_JSON, commits=bench.commits())
    assert found == bench.state_path(commits.WORKED_JSON)


def test_must_remember_the_written_checkouts_and_each_written_repos_main_checkout() -> None:
    bench = Bench()
    own, other = bench.own_worktree(), generated.repo_name()
    bench.worked({bench.repo: [own]})
    bench.repos([other, bench.repo])
    found = commits.worked_checkouts(bench.session, bench.state_root, commits=bench.commits())
    assert found == {bench.repo: [own], other: []}


def test_must_skip_a_remembered_name_that_is_no_repo_and_a_checkout_that_is_no_text() -> None:
    bench = Bench()
    bench.worked({generated.blank(): [generated.text()], bench.repo: [generated.number()]})
    bench.repos([generated.blank(), generated.number()])
    assert commits.worked_checkouts(bench.session, bench.state_root, commits=bench.commits()) == {bench.repo: []}


def test_control_a_session_with_no_state_remembers_nothing() -> None:
    bench = Bench()
    assert commits.worked_checkouts(bench.session, bench.state_root, commits=bench.commits()) == {}


def test_must_union_new_checkouts_into_the_remembered_set_and_keep_it() -> None:
    bench = Bench()
    own, peer = bench.own_worktree(), bench.worktree()
    bench.worked({bench.repo: [own]})
    found = commits.remember_worked(bench.session, {bench.repo: [peer]}, bench.state_root, commits=bench.commits())
    assert (found, commits.worked_checkouts(bench.session, bench.state_root, commits=bench.commits())) == (
        {bench.repo: [own, peer]},
        {bench.repo: [own, peer]},
    )


def test_must_remember_a_checkout_once_whatever_its_case() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.worked({bench.repo: [own]})
    found = commits.remember_worked(
        bench.session, {bench.repo: [own.upper()]}, bench.state_root, commits=bench.commits()
    )
    assert found == {bench.repo: [own]}


def test_must_skip_a_written_name_that_is_no_repo() -> None:
    bench = Bench()
    found = commits.remember_worked(
        bench.session, {generated.blank(): [generated.text()]}, None, commits=bench.commits()
    )
    assert found == {}


def test_control_an_unchanged_set_writes_nothing() -> None:
    bench = Bench()
    own = bench.own_worktree()
    bench.worked({bench.repo: [own]})
    before = dict(bench.files.texts)
    commits.remember_worked(bench.session, {bench.repo: [own]}, bench.state_root, commits=bench.commits())
    assert bench.files.texts == before


def test_must_return_the_set_and_record_the_error_when_it_cannot_be_kept() -> None:
    bench = Bench()
    refusing = copy.replace(bench.commits(), files=RefusingFolders())
    checkout = generated.text()
    found = commits.remember_worked(bench.session, {bench.repo: [checkout]}, bench.state_root, commits=refusing)
    assert (found, bench.errors) == ({bench.repo: [checkout]}, [picks.first(bench.errors)])


def test_must_read_the_paths_written_in_a_repo_with_forward_slashes() -> None:
    bench = Bench()
    folder, name = generated.lowercase_token(), repo_file()
    bench.wrote(folder + commits.WINDOWS_SEPARATOR + name)
    found = commits.session_paths(bench.session, bench.repo, bench.state_root, commits=bench.commits())
    assert found == {folder + declaration.PATH_SEPARATOR + name}


def test_control_a_repo_whose_paths_are_no_list_has_none() -> None:
    bench = Bench()
    bench.write_json(
        bench.state_path(commit_blocks.REPOS_SUFFIX), {commit_blocks.PATHS: {bench.repo: generated.text()}}
    )
    assert commits.session_paths(bench.session, bench.repo, bench.state_root, commits=bench.commits()) == set()


def test_control_a_session_with_no_write_record_wrote_no_paths() -> None:
    bench = Bench()
    assert commits.session_paths(bench.session, bench.repo, bench.state_root, commits=bench.commits()) == set()


def test_must_read_the_digest_of_each_file_this_session_last_wrote_in_the_repo() -> None:
    bench = Bench()
    name, digest = repo_file(), generated.hex_token()
    bench.digests({name: digest, repo_file(): generated.number()})
    assert commits.written_digests(bench.session, bench.repo, bench.state_root, commits=bench.commits()) == {
        name: digest
    }


def test_control_a_session_with_no_digests_wrote_nothing() -> None:
    bench = Bench()
    assert commits.written_digests(bench.session, bench.repo, bench.state_root, commits=bench.commits()) == {}


def test_control_a_repo_whose_digests_are_no_mapping_wrote_nothing() -> None:
    bench = Bench()
    bench.write_json(bench.state_path(commit_blocks.WRITTEN_SUFFIX), {bench.repo: generated.text()})
    assert commits.written_digests(bench.session, bench.repo, bench.state_root, commits=bench.commits()) == {}


def test_must_ask_which_written_paths_a_later_writer_changed_with_this_sessions_digests() -> None:
    bench = Bench()
    name, digest = repo_file(), generated.hex_token()
    bench.digests({name: digest})
    bench.landed = {name}
    bench.committed[name] = moment().isoformat()
    since = bench.files.born_at(bench.state_path(commit_blocks.WRITTEN_SUFFIX))
    found = commits.superseded_files(
        bench.main, bench.repo, bench.session, bench.state_root, owed=[name], commits=bench.commits()
    )
    assert (found, bench.landed_asked) == ({name: bench.committed[name]}, [(bench.main, {name: digest}, since)])


def test_must_bound_the_landed_read_by_when_this_sessions_written_record_began() -> None:
    bench = Bench()
    name = repo_file()
    bench.digests({name: generated.hex_token()})
    since = bench.files.born_at(bench.state_path(commit_blocks.WRITTEN_SUFFIX))
    bench.digests({name: generated.hex_token()})
    commits.superseded_files(
        bench.main, bench.repo, bench.session, bench.state_root, owed=[name], commits=bench.commits()
    )
    assert [asked for _, _, asked in bench.landed_asked] == [since]


def test_must_ask_about_only_the_owed_files_of_every_path_this_session_wrote() -> None:
    bench = Bench()
    owed, clean = repo_file(), repo_file()
    digest = generated.hex_token()
    bench.digests({owed: digest, clean: generated.hex_token()})
    commits.superseded_files(
        bench.main, bench.repo, bench.session, bench.state_root, owed=[owed], commits=bench.commits()
    )
    assert [(checkout, asked) for checkout, asked, _ in bench.landed_asked] == [(bench.main, {owed: digest})]


def test_control_with_no_owed_file_among_the_digests_nothing_is_asked() -> None:
    bench = Bench()
    bench.digests({repo_file(): generated.hex_token()})
    found = commits.superseded_files(
        bench.main, bench.repo, bench.session, bench.state_root, owed=[repo_file()], commits=bench.commits()
    )
    assert (found, bench.landed_asked) == ({}, [])


def test_control_with_no_digests_nothing_is_superseded_and_nothing_is_asked() -> None:
    bench = Bench()
    found = commits.superseded_files(
        bench.main, bench.repo, bench.session, bench.state_root, owed=[repo_file()], commits=bench.commits()
    )
    assert (found, bench.landed_asked) == ({}, [])


def test_must_owe_every_uncommitted_file_of_this_sessions_own_worktree() -> None:
    bench = Bench()
    own = bench.own_worktree()
    dirty = bench.dirty(own, repo_file())
    assert commits.owed_files(own, bench.repo, bench.session, bench.state_root, None, commits=bench.commits()) == dirty


def test_must_owe_only_this_sessions_files_in_a_shared_checkout() -> None:
    bench = Bench()
    mine = repo_file()
    bench.dirty(bench.main, mine, repo_file())
    bench.wrote(mine)
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, None, commits=bench.commits())
    assert found == [mine]


def test_must_owe_a_file_one_of_this_sessions_items_names_in_a_shared_checkout() -> None:
    bench = Bench()
    named = repo_file()
    bench.dirty(bench.main, named, repo_file())
    bench.items({declaration_fields.NAMED: naming(named)})
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, None, commits=bench.commits())
    assert found == [named]


def test_must_owe_a_file_one_of_this_sessions_items_lists_by_its_full_path() -> None:
    bench = Bench()
    listed = repo_file()
    bench.dirty(bench.main, listed, repo_file())
    bench.items({declaration_fields.NAMED: listing(os.path.join(bench.main, listed))})
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, None, commits=bench.commits())
    assert found == [listed]


def test_control_an_item_listing_the_same_file_of_another_checkout_owes_nothing_here() -> None:
    bench = Bench()
    listed = repo_file()
    bench.dirty(bench.main, listed)
    bench.items({declaration_fields.NAMED: listing(os.path.join(bench.worktree(), listed))})
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, None, commits=bench.commits())
    assert found == []


def test_must_owe_a_file_a_command_of_this_session_wrote_in_a_shared_checkout() -> None:
    bench = Bench()
    mine = repo_file()
    bench.dirty(bench.main, mine, repo_file())
    bench.written = {os.path.normcase(bench.main): {mine: bench.now}}
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, None, commits=bench.commits())
    assert found == [mine]


def test_control_a_command_write_in_another_checkout_owes_nothing_here() -> None:
    bench = Bench()
    mine = repo_file()
    bench.dirty(bench.main, mine)
    bench.written = {os.path.normcase(bench.own_worktree()): {mine: bench.now}}
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, None, commits=bench.commits())
    assert found == []


def test_must_read_the_items_it_is_handed_in_place_of_the_declaration() -> None:
    bench = Bench()
    named = repo_file()
    bench.dirty(bench.main, named, repo_file())
    bench.items({declaration_fields.NAMED: naming(repo_file())})
    items = [naming(named)]
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, items, commits=bench.commits())
    assert found == [named]


def test_control_a_clean_checkout_owes_no_file() -> None:
    bench = Bench()
    bench.dirty(bench.main)
    found = commits.owed_files(bench.main, bench.repo, bench.session, bench.state_root, None, commits=bench.commits())
    assert found == []


def test_must_leave_a_file_a_running_peer_wrote_or_declared_to_that_peer() -> None:
    bench = Bench()
    written, named, unowned = repo_file(), repo_file(), repo_file()
    bench.peers = [generated.session_id()]
    bench.written = {os.path.normcase(bench.main): {written: bench.now}}
    bench.items({declaration_fields.NAMED: naming(named)})
    files = [written, named, unowned]
    found = commits.unowned_files(bench.main, bench.repo, bench.session, files, commits=bench.commits())
    assert found == [unowned]


def test_must_count_a_file_only_a_session_no_longer_running_wrote_as_no_ones() -> None:
    bench = Bench()
    written = repo_file()
    bench.written = {os.path.normcase(bench.main): {written: bench.now}}
    found = commits.unowned_files(bench.main, bench.repo, bench.session, [written], commits=bench.commits())
    assert found == [written]


def test_must_answer_for_every_uncommitted_file_of_a_worktree() -> None:
    bench = Bench()
    peer = bench.worktree()
    dirty = bench.dirty(peer, repo_file())
    found = commits.answered_files(
        peer, bench.repo, bench.workspace, bench.session, None, None, commits=bench.commits()
    )
    assert found == dirty


def test_must_leave_out_a_file_a_peer_changed_after_this_sessions_edit_of_it_landed() -> None:
    bench = Bench()
    mine, other = repo_file(), repo_file()
    bench.dirty(bench.main, mine, other)
    bench.wrote(mine, other)
    bench.digests({mine: generated.hex_token()})
    bench.landed = {mine}
    found = commits.answered_files(
        bench.main, bench.repo, bench.workspace, bench.session, None, None, commits=bench.commits()
    )
    assert found == [other]


def test_must_keep_a_superseded_file_an_item_approved_after_its_last_commit_names() -> None:
    bench = Bench()
    mine, committed = repo_file(), moment()
    bench.dirty(bench.main, mine)
    bench.wrote(mine)
    bench.digests({mine: generated.hex_token()})
    bench.landed = {mine}
    bench.committed[mine] = committed.isoformat()
    bench.approved(naming(mine), later(committed))
    found = commits.answered_files(
        bench.main, bench.repo, bench.workspace, bench.session, None, None, commits=bench.commits()
    )
    assert found == [mine]


def test_control_an_item_approved_before_the_files_last_commit_leaves_it_to_the_peer() -> None:
    bench = Bench()
    mine, approved = repo_file(), moment()
    bench.dirty(bench.main, mine)
    bench.wrote(mine)
    bench.digests({mine: generated.hex_token()})
    bench.landed = {mine}
    bench.committed[mine] = later(approved).isoformat()
    bench.approved(naming(mine), approved)
    found = commits.answered_files(
        bench.main, bench.repo, bench.workspace, bench.session, None, None, commits=bench.commits()
    )
    assert found == []


def test_must_keep_a_superseded_file_a_command_of_this_session_wrote_after_its_last_commit() -> None:
    bench = Bench()
    mine, committed = repo_file(), moment()
    bench.dirty(bench.main, mine)
    bench.wrote(mine)
    bench.digests({mine: generated.hex_token()})
    bench.landed = {mine}
    bench.committed[mine] = committed.isoformat()
    bench.written = {os.path.normcase(bench.main): {mine: later(committed).timestamp()}}
    found = commits.answered_files(
        bench.main, bench.repo, bench.workspace, bench.session, None, None, commits=bench.commits()
    )
    assert found == [mine]


def test_control_a_write_before_the_files_last_commit_reclaims_nothing() -> None:
    mine, written = repo_file(), moment()
    landed = {mine: later(written).isoformat()}
    found = commits.reclaimed_files(generated.lowercase_token(), landed, [], {mine: written.timestamp()})
    assert found == set()


def test_must_reclaim_a_file_written_after_its_last_commit() -> None:
    mine, committed = repo_file(), moment()
    landed = {mine: committed.isoformat()}
    found = commits.reclaimed_files(generated.lowercase_token(), landed, [], {mine: later(committed).timestamp()})
    assert found == {mine}


def test_control_a_file_with_no_readable_commit_time_is_never_reclaimed() -> None:
    mine = repo_file()
    unread = {mine: generated.lowercase_token()}
    found = commits.reclaimed_files(generated.lowercase_token(), unread, [], {mine: float(generated.number())})
    assert found == set()


def test_must_read_each_approved_item_of_the_repo_with_its_named_files() -> None:
    bench = Bench()
    at = moment()
    approved = bench.approved(naming(repo_file()), at)
    found = commits.item_approvals(bench.session, bench.repo, commits=bench.commits())
    assert found == [(declaration.named_text(approved), at.isoformat())]


def test_control_an_item_of_another_repo_approves_nothing_here() -> None:
    bench = Bench()
    bench.approved(naming(repo_file()), moment(), generated.repo_name())
    assert commits.item_approvals(bench.session, bench.repo, commits=bench.commits()) == []


def test_control_an_item_with_no_timed_approval_approves_nothing() -> None:
    bench = Bench()
    approved = bench.approved(naming(repo_file()), moment())
    approved[declaration_fields.APPROVAL] = generated.text()
    assert commits.item_approvals(bench.session, bench.repo, commits=bench.commits()) == []


def test_control_no_declaration_approves_nothing() -> None:
    bench = Bench()
    assert commits.item_approvals(bench.session, bench.repo, commits=bench.commits()) == []


def test_must_count_a_peers_green_checkout_this_sessions_when_it_holds_a_file_this_session_wrote() -> None:
    bench = Bench()
    mine = repo_file()
    bench.dirty(bench.main, mine, repo_file())
    bench.wrote(mine)
    found = commits.peer_green_is_ours(bench.main, bench.repo, bench.session, bench.state_root, commits=bench.commits())
    assert found is True


def test_control_a_written_file_no_longer_dirty_leaves_the_checkout_the_peers() -> None:
    bench = Bench()
    bench.dirty(bench.main, repo_file())
    bench.wrote(repo_file())
    found = commits.peer_green_is_ours(bench.main, bench.repo, bench.session, bench.state_root, commits=bench.commits())
    assert found is False


def test_must_count_a_peers_green_checkout_whose_status_cannot_be_read_this_sessions() -> None:
    bench = Bench()
    bench.failing[bench.main] = generated.text()
    found = commits.peer_green_is_ours(bench.main, bench.repo, bench.session, bench.state_root, commits=bench.commits())
    assert found is True


def test_must_record_a_write_and_its_digest_the_moment_it_lands() -> None:
    bench = Bench()
    folder, name, text = generated.lowercase_token(), repo_file(), generated.text()
    bench.files.write_text(os.path.join(bench.main, folder, name), text)
    commits.record_write(
        bench.session, os.path.join(bench.main, folder, name), bench.workspace, None, commits=bench.commits()
    )
    relative = folder + declaration.PATH_SEPARATOR + name
    assert (
        commits.session_paths(bench.session, bench.repo, bench.state_root, commits=bench.commits()),
        commits.written_digests(bench.session, bench.repo, bench.state_root, commits=bench.commits()),
    ) == ({relative}, {relative: commit_blocks.content_digest(text.encode())})


def test_control_a_write_outside_every_repo_records_nothing() -> None:
    bench = Bench()
    path = os.path.join(bench.root, repo_file())
    bench.files.write_text(path, generated.text())
    commits.record_write(bench.session, path, bench.workspace, None, commits=bench.commits())
    assert bench.files.exists(bench.state_path(commit_blocks.REPOS_SUFFIX)) is False


def test_must_record_the_path_and_the_error_when_the_written_file_cannot_be_read() -> None:
    bench = Bench()
    name = repo_file()
    commits.record_write(bench.session, os.path.join(bench.main, name), bench.workspace, None, commits=bench.commits())
    found = commits.session_paths(bench.session, bench.repo, bench.state_root, commits=bench.commits())
    assert (found, bench.errors) == ({name}, [picks.first(bench.errors)])


def test_must_stamp_a_ready_main_checkout_card_a_write_follows() -> None:
    bench = Bench()
    bench.card(**{commits.GATESTATE: commits.GREEN_CURRENT})
    path = os.path.join(bench.main, repo_file())
    bench.files.write_text(path, generated.text())
    commits.record_write(bench.session, path, bench.workspace, None, commits=bench.commits())
    assert bench.files.read_text(commits.card_marker(bench.card_path(), commits.EDITED_SUFFIX)) == stamp(bench)


def test_control_a_card_that_is_not_ready_is_never_stamped() -> None:
    bench = Bench()
    bench.card(**{commits.GATESTATE: commits.GREEN_STALE})
    commits.stamp_edited(bench.card_path(), commits=bench.commits())
    assert bench.files.exists(commits.card_marker(bench.card_path(), commits.EDITED_SUFFIX)) is False


def test_control_an_unreadable_card_is_never_stamped() -> None:
    bench = Bench()
    bench.files.write_text(bench.card_path(), generated.text())
    commits.stamp_edited(bench.card_path(), commits=bench.commits())
    assert bench.files.exists(commits.card_marker(bench.card_path(), commits.EDITED_SUFFIX)) is False


def test_control_a_card_holding_no_mapping_is_never_stamped() -> None:
    bench = Bench()
    bench.files.write_text(bench.card_path(), json.dumps([commits.GREEN_CURRENT]))
    commits.stamp_edited(bench.card_path(), commits=bench.commits())
    assert bench.files.exists(commits.card_marker(bench.card_path(), commits.EDITED_SUFFIX)) is False


def test_must_record_the_error_when_a_stamp_cannot_be_written() -> None:
    bench = Bench()
    card = bench.card_path()
    refusing = RefusingWrites({card: json.dumps({commits.GATESTATE: commits.GREEN_CURRENT})})
    commits.stamp_edited(card, commits=copy.replace(bench.commits(), files=refusing))
    assert bench.errors == [picks.first(bench.errors)]


def test_must_mark_beside_a_card_when_commit_wrote_it() -> None:
    bench = Bench()
    written = moment().isoformat()
    commits.mark_pending(bench.card_path(), written, commits=bench.commits())
    assert bench.files.read_text(commits.card_marker(bench.card_path(), commits.PENDING_SUFFIX)) == written


def test_must_clear_the_pending_mark_beside_a_card() -> None:
    bench = Bench()
    commits.mark_pending(bench.card_path(), moment().isoformat(), commits=bench.commits())
    commits.clear_pending(bench.card_path(), commits=bench.commits())
    assert bench.files.exists(commits.card_marker(bench.card_path(), commits.PENDING_SUFFIX)) is False


def test_control_clearing_a_card_with_no_mark_changes_nothing() -> None:
    bench = Bench()
    before = dict(bench.files.texts)
    commits.clear_pending(bench.card_path(), commits=bench.commits())
    assert bench.files.texts == before


def worktree_card(bench: Bench, written: datetime) -> tuple[str, str]:
    own = bench.own_worktree()
    key = commits.commit_key(bench.repo, own, bench.workspace, commits=bench.commits())
    bench.card(
        key,
        **{commits.CHECKOUT: own, commits.GATESTATE: commits.GREEN_CURRENT, commits.WRITTEN_AT: written.isoformat()},
    )
    return own, key


def test_must_stamp_a_ready_worktree_card_an_edit_inside_its_worktree_follows() -> None:
    bench = Bench()
    own, key = worktree_card(bench, moment())
    commits.mark_worktree_edit(bench.session, os.path.join(own, repo_file()), commits=bench.commits())
    assert bench.files.read_text(commits.card_marker(bench.card_path(key), commits.EDITED_SUFFIX)) == stamp(bench)


def test_control_an_edit_outside_the_worktree_stamps_nothing() -> None:
    bench = Bench()
    _, key = worktree_card(bench, moment())
    commits.mark_worktree_edit(bench.session, os.path.join(bench.main, repo_file()), commits=bench.commits())
    assert bench.files.exists(commits.card_marker(bench.card_path(key), commits.EDITED_SUFFIX)) is False


def test_control_a_worktree_card_whose_tree_landed_after_it_is_never_stamped() -> None:
    bench = Bench()
    written = moment()
    own, key = worktree_card(bench, written)
    bench.git_layout(own, later(written), commits.REFLOG_COMMIT + generated.blank() + generated.text())
    commits.mark_worktree_edit(bench.session, os.path.join(own, repo_file()), commits=bench.commits())
    assert bench.files.exists(commits.card_marker(bench.card_path(key), commits.EDITED_SUFFIX)) is False


def test_control_the_main_checkouts_card_is_no_worktree_card() -> None:
    bench = Bench()
    bench.card(**{commits.CHECKOUT: bench.main, commits.GATESTATE: commits.GREEN_CURRENT})
    commits.mark_worktree_edit(bench.session, os.path.join(bench.main, repo_file()), commits=bench.commits())
    assert bench.files.exists(commits.card_marker(bench.card_path(), commits.EDITED_SUFFIX)) is False


def test_must_keep_every_card_in_the_sessions_parking_lot_under_the_account_root() -> None:
    bench = Bench()
    found = commits.commits_dir(bench.session, commits=bench.commits())
    assert found == os.path.join(
        session_home.parking_dir(bench.account_root, bench.session), parking_lot_fields.COMMITS
    )


def test_must_file_a_card_under_its_key_or_its_repo() -> None:
    bench = Bench()
    key = generated.lowercase_token()
    folder = commits.commits_dir(bench.session, commits=bench.commits())
    assert (
        commits.commit_path(bench.session, bench.repo, key, commits=bench.commits()),
        commits.commit_path(bench.session, bench.repo, commits=bench.commits()),
    ) == (
        os.path.join(folder, key + session_home.JSON_SUFFIX),
        os.path.join(folder, bench.repo + session_home.JSON_SUFFIX),
    )


def test_must_keep_a_landed_copy_beside_the_cards_under_a_name_no_card_reader_reads() -> None:
    bench = Bench()
    folder = commits.commits_dir(bench.session, commits=bench.commits())
    found = commits.landed_path(bench.session, bench.repo, None, commits=bench.commits())
    assert found == os.path.join(folder, bench.repo + commits.LANDED_SUFFIX)


def test_must_judge_a_landed_change_in_the_checkout_it_was_made_in() -> None:
    bench, state = Bench(), generated.lowercase_token()
    checkout = os.path.join(bench.workspace, generated.lowercase_token())
    bench.files.make_dirs(checkout)
    bench.gates.states = {checkout: state}
    assert commits.landed_state(bench.repo, bench.workspace, checkout, commits=bench.commits()) == state


def test_must_count_a_removed_worktree_s_change_as_landed_whatever_the_main_checkout_holds() -> None:
    bench = Bench()
    removed = os.path.join(bench.workspace, generated.lowercase_token())
    bench.gates.states = {os.path.join(bench.workspace, bench.repo): gate_status.RED}
    found = commits.landed_state(bench.repo, bench.workspace, removed, commits=bench.commits())
    assert found == gate_status.CURRENT_IMPLICIT


def test_must_call_a_landed_state_it_cannot_read_unreadable() -> None:
    bench = Bench()
    checkout = os.path.join(bench.workspace, generated.lowercase_token())
    bench.files.make_dirs(checkout)
    bench.gates.unreadable = {checkout}
    found = commits.landed_state(bench.repo, bench.workspace, checkout, commits=bench.commits())
    assert found == gate_status.UNREADABLE


def test_must_read_a_cards_repo_from_the_card() -> None:
    repo = generated.repo_name()
    key = generated.repo_name() + commits.KEY_SEPARATOR + generated.lowercase_token()
    assert commits.key_repo(key, {commits.CARD_REPO: repo}) == repo


def test_must_read_a_cards_repo_from_its_key_when_the_card_names_no_repo() -> None:
    repo = generated.repo_name()
    key = repo + commits.KEY_SEPARATOR + generated.lowercase_token()
    assert commits.key_repo(key, {commits.CARD_REPO: generated.blank()}) == repo


def test_control_a_card_that_is_no_mapping_is_read_by_its_key() -> None:
    repo = generated.repo_name()
    assert commits.key_repo(repo, generated.text()) == repo


def test_must_list_every_sessions_message_then_its_landed_copy_under_one_key() -> None:
    bench = Bench()
    bench.card()
    message, landed = bench.card_path(), commits.landed_path(bench.session, bench.repo, None, commits=bench.commits())
    bench.files.write_text(landed, generated.text())
    bench.files.make_dirs(session_home.parking_dir(bench.account_root, generated.session_id()))
    assert commits.written_messages(bench.repo, commits=bench.commits()) == [message, landed]


def test_control_no_parking_lot_holds_no_message() -> None:
    bench = Bench()
    assert commits.written_messages(bench.repo, commits=bench.commits()) == []


def test_must_read_each_held_card_by_key_an_unreadable_one_as_empty_and_no_landed_copy() -> None:
    bench = Bench()
    entry = bench.card()
    broken = bench.repo + commits.KEY_SEPARATOR + generated.lowercase_token()
    listed = bench.repo + commits.KEY_SEPARATOR + generated.lowercase_token()
    bench.files.write_text(bench.card_path(broken), generated.text())
    bench.files.write_text(bench.card_path(listed), json.dumps([generated.text()]))
    bench.files.write_text(
        commits.landed_path(bench.session, bench.repo, None, commits=bench.commits()), json.dumps(entry)
    )
    found = dict(commits.held_messages(bench.session, commits=bench.commits()))
    assert found == {bench.repo: entry, broken: {}, listed: {}}


def test_control_a_session_with_no_parking_lot_holds_no_card() -> None:
    bench = Bench()
    assert commits.held_messages(bench.session, commits=bench.commits()) == []
