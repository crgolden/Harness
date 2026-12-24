import json
import os
import uuid

from harness.hooks import artifact_check as gate
from harness.hooks import parking_lot_fields
from harness.shared import artifact_db_calls, messages, session_home, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.fakes import narrowed
from tests.hooks.artifact_bench import Bench, page_url, short_url, uuid_url


def test_must_key_the_uuid_spelling_as_its_short_id() -> None:
    key = artifact_db_calls.page_key(uuid_url(generated.session_id()))
    assert artifact_db_calls.page_key(short_url(key)) == key


def test_must_key_a_uuid_in_either_case_alike() -> None:
    identifier = generated.session_id()
    assert artifact_db_calls.page_key(uuid_url(identifier.upper())) == artifact_db_calls.page_key(uuid_url(identifier))


def test_control_two_uuids_are_two_pages() -> None:
    first, second = uuid_url(generated.session_id()), uuid_url(generated.session_id())
    assert artifact_db_calls.page_key(first) != artifact_db_calls.page_key(second)


def test_must_keep_each_leading_zero_byte_as_the_alphabets_first_letter() -> None:
    key = artifact_db_calls.page_key(uuid_url(str(uuid.UUID(int=generated.number()))))
    assert narrowed(key, str).startswith(
        picks.first(artifact_db_calls.BASE58_ALPHABET) + picks.first(artifact_db_calls.BASE58_ALPHABET)
    )


def test_must_key_a_short_id_as_its_segment() -> None:
    segment = generated.lowercase_token()
    assert artifact_db_calls.page_key(short_url(segment) + artifact_db_calls.URL_SLASH) == segment


def test_must_key_a_url_that_is_no_artifact_as_itself_without_its_slash() -> None:
    url = generated.host()
    assert artifact_db_calls.page_key(url + artifact_db_calls.URL_SLASH) == url


def test_control_no_url_keys_as_nothing() -> None:
    assert (artifact_db_calls.page_key(None), artifact_db_calls.page_key(generated.blank())) == (None, None)


def test_must_find_every_page_a_session_recorded() -> None:
    bench = Bench()
    mine, peer = bench.own(), bench.peer()
    assert gate.parking_pages(bench.page()) == {artifact_db_calls.page_key(mine), artifact_db_calls.page_key(peer)}


def test_control_a_folder_with_no_state_records_no_page() -> None:
    bench = Bench()
    bench.lots.append(bench.session_dir(generated.session_id()))
    assert gate.parking_pages(bench.page()) == set()


def test_control_a_state_that_is_no_object_records_no_page() -> None:
    bench = Bench()
    folder = bench.session_dir(generated.session_id())
    bench.lots.append(folder)
    bench.files.write_text(os.path.join(folder, parking_lot_fields.STATE_FILE), generated.text())
    assert gate.parking_pages(bench.page()) == set()


def test_control_a_state_naming_no_url_records_no_page() -> None:
    bench = Bench()
    folder = bench.session_dir(generated.session_id())
    bench.lots.append(folder)
    bench.files.write_text(
        os.path.join(folder, parking_lot_fields.STATE_FILE), json.dumps({generated.lowercase_token(): page_url()})
    )
    assert gate.parking_pages(bench.page()) == set()


def test_must_find_this_sessions_recorded_page_without_its_slash() -> None:
    bench = Bench()
    url = bench.record_page(bench.session, page_url() + artifact_db_calls.URL_SLASH)
    assert gate.own_page(bench.session, bench.page()) == url.rstrip(artifact_db_calls.URL_SLASH)


def test_control_a_session_that_recorded_no_page_has_none() -> None:
    bench = Bench()
    bench.peer()
    assert gate.own_page(bench.session, bench.page()) is None


def test_control_no_session_has_no_page() -> None:
    assert gate.own_page(None, Bench().page()) is None


def test_control_this_sessions_page_is_no_foreign_page() -> None:
    bench = Bench()
    mine = bench.own()
    assert gate.foreign_page_problem(mine, bench.session, bench.page()) is None


def test_control_the_uuid_spelling_of_this_sessions_page_is_no_foreign_page() -> None:
    bench = Bench()
    identifier = generated.session_id()
    bench.record_page(bench.session, short_url(artifact_db_calls.page_key(uuid_url(identifier))))
    assert gate.foreign_page_problem(uuid_url(identifier), bench.session, bench.page()) is None


def test_must_name_this_sessions_page_when_refusing_a_peers() -> None:
    bench = Bench()
    mine, peer = bench.own(), bench.peer()
    assert gate.foreign_page_problem(peer, bench.session, bench.page()) == gate.FOREIGN_PAGE.format(url=peer, mine=mine)


def test_must_say_no_page_is_recorded_when_refusing_a_peers_page() -> None:
    bench = Bench()
    peer = bench.peer()
    expected = gate.FOREIGN_PAGE.format(url=peer, mine=gate.NO_OWN_PAGE)
    assert gate.foreign_page_problem(peer, bench.session, bench.page()) == expected


def test_must_accept_the_template_with_its_placeholders_filled() -> None:
    bench = Bench()
    template = bench.write_template()
    assert gate.rendered_template(bench.rendered(template), template) is True


def test_must_accept_a_render_whose_line_endings_differ() -> None:
    bench = Bench()
    template = bench.write_template()
    assert gate.rendered_template(bench.rendered(template).replace(text_lines.LINE_END, gate.CRLF), template) is True


def test_must_refuse_a_render_with_a_line_added() -> None:
    bench = Bench()
    template = bench.write_template()
    assert gate.rendered_template(bench.rendered(template) + generated.text(), template) is False


def test_must_refuse_a_session_id_that_is_no_uuid() -> None:
    bench = Bench()
    template = bench.write_template()
    filled = template.replace(gate.SESSION, generated.lowercase_token()).replace(gate.SESSION_ID, generated.text())
    assert gate.rendered_template(filled, template) is False


def page_path(bench: Bench) -> str:
    return os.path.join(bench.files.temp, generated.lowercase_token(), parking_lot_fields.PAGE_FILE)


def published(bench: Bench, url: str | None, content: str, **fields: object) -> dict[str, object]:
    path = page_path(bench)
    bench.files.write_text(path, content)
    return {protocol.ACTION: protocol.PUBLISH_ACTION, protocol.ARTIFACT_URL: url, protocol.FILE_PATH: path, **fields}


def test_control_a_publish_of_no_page_is_not_judged() -> None:
    bench = Bench()
    path = generated.file_name(session_home.JSON_SUFFIX)
    tool_input = {protocol.ACTION: protocol.PUBLISH_ACTION, protocol.ARTIFACT_URL: page_url(), protocol.FILE_PATH: path}
    assert gate.publish_problem(tool_input, set(), bench.page()) is None


def test_control_the_rendered_page_is_published() -> None:
    bench = Bench()
    tool_input = published(bench, bench.own(), bench.rendered(bench.write_template()))
    assert gate.publish_problem(tool_input, gate.parking_pages(bench.page()), bench.page()) is None


def test_control_a_publish_naming_no_action_is_a_publish() -> None:
    bench = Bench()
    tool_input = published(bench, None, bench.rendered(bench.write_template()))
    del tool_input[protocol.ACTION]
    assert gate.publish_problem(tool_input, set(), bench.page()) is None


def page_refusal(message: messages.Message) -> messages.Text:
    render = messages.text(gate.RENDER_ACTION, script=gate.RENDER_SCRIPT)
    return messages.text(message, template=gate.TEMPLATE_NAME, render=render)


def test_must_refuse_a_changed_page() -> None:
    bench = Bench()
    tool_input = published(bench, None, bench.rendered(bench.write_template()) + generated.text())
    assert gate.publish_problem(tool_input, set(), bench.page()) == page_refusal(gate.CHANGED_PAGE)


def test_must_refuse_deleting_a_recorded_page() -> None:
    bench = Bench()
    tool_input = {protocol.ACTION: protocol.ARTIFACT_DELETE, protocol.ARTIFACT_URL: bench.own()}
    assert gate.publish_problem(tool_input, gate.parking_pages(bench.page()), bench.page()) == messages.text(
        gate.DELETED_PAGE
    )


def test_control_another_action_on_a_recorded_page_is_not_judged() -> None:
    bench = Bench()
    tool_input = {protocol.ACTION: generated.lowercase_token(), protocol.ARTIFACT_URL: bench.own()}
    assert gate.publish_problem(tool_input, gate.parking_pages(bench.page()), bench.page()) is None


def test_must_refuse_a_page_published_with_assets() -> None:
    bench = Bench()
    extra = {protocol.ARTIFACT_ASSET: True}
    tool_input = published(bench, None, bench.rendered(bench.write_template()), **extra)
    assert gate.publish_problem(tool_input, set(), bench.page()) == messages.text(gate.PAGE_ASSETS)


def test_must_refuse_a_recorded_page_published_from_no_file() -> None:
    bench = Bench()
    tool_input = {protocol.ACTION: protocol.PUBLISH_ACTION, protocol.ARTIFACT_URL: bench.own()}
    assert gate.publish_problem(tool_input, gate.parking_pages(bench.page()), bench.page()) == page_refusal(
        gate.NO_PAGE_FILE
    )


def test_must_refuse_a_page_file_that_cannot_be_read() -> None:
    bench = Bench()
    bench.write_template()
    path = page_path(bench)
    tool_input = {protocol.ACTION: protocol.PUBLISH_ACTION, protocol.FILE_PATH: path}
    render = messages.text(gate.RENDER_ACTION, script=gate.RENDER_SCRIPT)
    expected = messages.text(gate.UNREADABLE_PAGE, path=path, render=render)
    assert gate.publish_problem(tool_input, set(), bench.page()) == expected


def test_must_refuse_a_page_when_the_template_cannot_be_read() -> None:
    bench = Bench()
    tool_input = published(bench, None, generated.text())
    assert gate.publish_problem(tool_input, set(), bench.page()) == page_refusal(gate.CHANGED_PAGE)


def test_must_refuse_a_file_tool_edit_of_a_pages_state() -> None:
    bench = Bench()
    path = os.path.join(bench.session_dir(generated.session_id()), parking_lot_fields.STATE_FILE)
    assert gate.state_file_problem({protocol.FILE_PATH: path}, bench.root) == messages.text(gate.STATE_FILE_EDIT)


def test_control_a_state_file_outside_the_parking_lots_is_not_judged() -> None:
    bench = Bench()
    path = os.path.join(bench.files.temp, generated.lowercase_token(), parking_lot_fields.STATE_FILE)
    assert gate.state_file_problem({protocol.FILE_PATH: path}, bench.root) is None


def test_control_another_file_in_a_parking_lot_is_not_judged() -> None:
    bench = Bench()
    path = os.path.join(bench.session_dir(generated.session_id()), parking_lot_fields.PAGE_FILE)
    assert gate.state_file_problem({protocol.FILE_PATH: path}, bench.root) is None
