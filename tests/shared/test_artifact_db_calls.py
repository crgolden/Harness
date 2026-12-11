import json
import uuid

import pytest

from harness.shared import artifact_db_calls as calls
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from tests import picks
from tests.artifact_results import fetched, listed, tagged, text_block, written

WIDTH = len(uuid.NIL.bytes)
FIRST, SECOND = picks.first(calls.BASE58_ALPHABET), picks.second(calls.BASE58_ALPHABET)


def short(member: str = SECOND) -> str:
    return member + generated.lowercase_token()


def collection() -> str:
    return generated.lowercase_token()


def path(folder: str, doc_id: str) -> str:
    return protocol.DB_PATH_SEPARATOR.join((folder, doc_id))


def op(action: str, folder: str, doc_id: str, data: object = None) -> dict[str, object]:
    found: dict[str, object] = {protocol.WRITE_OP: action, protocol.DB_PATH: path(folder, doc_id)}
    return found if data is None else {**found, protocol.DOCUMENT_DATA: data}


def write(*ops: dict[str, object], slug: str | None = None) -> dict[str, object]:
    return {protocol.DB_SLUG: slug or short(), protocol.DB_OPS: list(ops)}


def data() -> dict[str, str]:
    return {generated.lowercase_token(): generated.text()}


def test_must_spell_a_uuid_of_leading_zero_bytes_as_that_many_first_digits() -> None:
    assert calls.short_id(str(uuid.NIL)) == FIRST * WIDTH


def test_must_spell_a_uuid_in_base58_after_its_leading_zero_bytes() -> None:
    radix = len(calls.BASE58_ALPHABET)
    leading = WIDTH - len(radix.to_bytes())
    assert calls.short_id(str(uuid.UUID(int=radix))) == FIRST * leading + SECOND + FIRST


def test_control_a_segment_that_is_no_uuid_is_kept() -> None:
    segment = short()
    assert calls.short_id(segment) == segment


def test_must_spell_a_bare_short_id_as_its_page_url() -> None:
    segment = short()
    assert calls.page_url(segment) == protocol.ARTIFACT_PAGE_URL + segment


def test_must_spell_a_page_url_naming_a_uuid_by_its_short_id() -> None:
    url = protocol.ARTIFACT_PAGE_URL + str(uuid.NIL) + calls.URL_SLASH
    assert calls.page_url(url) == protocol.ARTIFACT_PAGE_URL + FIRST * WIDTH


def test_must_spell_a_bare_uuid_by_its_short_id() -> None:
    assert calls.page_url(str(uuid.NIL)) == protocol.ARTIFACT_PAGE_URL + FIRST * WIDTH


def test_control_another_sites_url_is_kept() -> None:
    url = calls.URL_SCHEME.join((generated.lowercase_token(), generated.lowercase_token()))
    assert calls.page_url(url) == url


def test_control_a_blank_or_missing_slug_names_no_page() -> None:
    assert (calls.page_url(generated.blank()), calls.page_url(None)) == (None, None)


def test_control_a_bare_slug_holding_a_slash_names_no_page() -> None:
    assert calls.page_url(path(short(), short())) is None


def test_must_split_a_path_into_its_collection_and_document() -> None:
    folder, doc_id = collection(), generated.lowercase_token()
    assert calls.split_path(path(folder, doc_id)) == (folder, doc_id)


def test_control_a_path_naming_only_a_collection_names_no_document() -> None:
    folder = collection()
    assert calls.split_path(folder) == (folder, None)


def test_must_judge_a_one_op_db_write_as_that_one_write() -> None:
    slug, folder, doc_id, body = short(), collection(), generated.lowercase_token(), data()
    form = calls.artifact_form(protocol.DB_WRITE, write(op(protocol.ARTIFACT_SET, folder, doc_id, body), slug=slug))
    assert form == (
        protocol.ARTIFACT_DATA,
        {
            protocol.ACTION: protocol.ARTIFACT_SET,
            protocol.ARTIFACT_URL: protocol.ARTIFACT_PAGE_URL + slug,
            protocol.COLLECTION: folder,
            protocol.DOC_ID: doc_id,
            protocol.DOCUMENT_DATA: body,
        },
    )


def test_must_judge_a_merge_as_a_set() -> None:
    form = calls.artifact_form(protocol.DB_WRITE, write(op(calls.MERGE, collection(), short(), data())))
    assert form is not None
    _, shaped = form
    assert shaped[protocol.ACTION] == protocol.ARTIFACT_SET


def test_must_judge_a_db_write_of_several_ops_as_a_batch() -> None:
    first = op(protocol.ARTIFACT_UPDATE, collection(), short(), data())
    second = op(protocol.ARTIFACT_DELETE, collection(), short())
    form = calls.artifact_form(protocol.DB_WRITE, write(first, second))
    assert form is not None
    _, shaped = form
    actions = [entry[protocol.WRITE_OP] for entry in shaped[protocol.WRITES]]
    assert (shaped[protocol.ACTION], actions) == (
        protocol.ARTIFACT_BATCH,
        [protocol.ARTIFACT_UPDATE, protocol.ARTIFACT_DELETE],
    )


def test_must_judge_a_db_str_replace_as_a_str_replace_of_its_field() -> None:
    folder, doc_id = collection(), short()
    field, old, new = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    tool_input = {
        protocol.DB_SLUG: short(),
        protocol.DB_PATH: path(folder, doc_id),
        protocol.DB_FIELD: field,
        protocol.ARTIFACT_OLD_STR: old,
        protocol.NEW_STR: new,
    }
    form = calls.artifact_form(protocol.DB_STR_REPLACE, tool_input)
    assert form is not None
    _, shaped = form
    judged = shaped
    assert (judged[protocol.ACTION], judged[protocol.DOC_ID], judged[protocol.ARTIFACT_FIELD]) == (
        protocol.STR_REPLACE,
        doc_id,
        field,
    )


def test_must_judge_a_db_get_as_a_get_of_its_document() -> None:
    folder, doc_id = collection(), short()
    form = calls.artifact_form(protocol.DB_GET, {protocol.DB_SLUG: short(), protocol.DB_PATH: path(folder, doc_id)})
    assert form is not None
    _, shaped = form
    judged = shaped
    assert (judged[protocol.ACTION], judged[protocol.COLLECTION], judged[protocol.DOC_ID]) == (
        protocol.ARTIFACT_GET,
        folder,
        doc_id,
    )


def test_must_judge_a_db_list_as_a_list_of_its_collection() -> None:
    folder = collection()
    form = calls.artifact_form(protocol.DB_LIST, {protocol.DB_SLUG: short(), protocol.COLLECTION: folder})
    assert form is not None
    _, shaped = form
    assert (shaped[protocol.ACTION], shaped[protocol.COLLECTION]) == (
        protocol.ARTIFACT_LIST,
        folder,
    )


@pytest.mark.parametrize("member", list(calls.OPERATOR_WORDS))
def test_must_read_a_db_query_filter_list_with_named_operators_as_symbols(member: str) -> None:
    field, value = generated.lowercase_token(), generated.text()
    word = member
    clause = {protocol.DB_FIELD: field, protocol.DB_FILTER_OP: word, protocol.DB_FILTER_VALUE: value}
    tool_input = {protocol.DB_SLUG: short(), protocol.COLLECTION: collection(), protocol.ARTIFACT_WHERE: [clause]}
    form = calls.artifact_form(protocol.DB_QUERY, tool_input)
    assert form is not None
    _, shaped = form
    query = shaped[protocol.ARTIFACT_QUERY]
    assert query[protocol.ARTIFACT_WHERE] == [[field, calls.OPERATOR_WORDS[word], value]]


def test_must_read_a_db_query_filter_object_as_equalities() -> None:
    field, value = generated.lowercase_token(), generated.text()
    tool_input = {protocol.DB_SLUG: short(), protocol.COLLECTION: collection(), protocol.ARTIFACT_WHERE: {field: value}}
    form = calls.artifact_form(protocol.DB_QUERY, tool_input)
    assert form is not None
    _, shaped = form
    assert shaped[protocol.ARTIFACT_QUERY][protocol.ARTIFACT_WHERE] == [[field, calls.EQUALS, value]]


def test_must_carry_a_db_querys_order_and_limit_into_its_query() -> None:
    order, limit = generated.lowercase_token(), generated.number()
    tool_input = {
        protocol.DB_SLUG: short(),
        protocol.COLLECTION: collection(),
        protocol.DB_ORDER_BY: order,
        protocol.ARTIFACT_LIMIT: limit,
    }
    form = calls.artifact_form(protocol.DB_QUERY, tool_input)
    assert form is not None
    _, shaped = form
    assert shaped[protocol.ARTIFACT_QUERY] == {
        protocol.ARTIFACT_ORDER_BY: order,
        protocol.ARTIFACT_LIMIT: limit,
    }


def test_control_a_read_with_no_filter_carries_no_query() -> None:
    form = calls.artifact_form(protocol.DB_LIST, {protocol.DB_SLUG: short(), protocol.COLLECTION: collection()})
    assert form is not None
    _, shaped = form
    assert protocol.ARTIFACT_QUERY not in shaped


def entry_file(path: str) -> dict[str, str]:
    return {protocol.DB_FILE_AS: protocol.DB_ENTRY_FILE, protocol.DB_FILE_PATH: path}


def other_file() -> dict[str, str]:
    return {protocol.DB_FILE_AS: generated.lowercase_token(), protocol.DB_FILE_PATH: generated.lowercase_token()}


def test_must_judge_publish_files_as_a_publish_of_its_entry_file() -> None:
    slug, entry = short(), generated.lowercase_token()
    form = calls.artifact_form(protocol.PUBLISH_FILES, {protocol.DB_SLUG: slug, protocol.DB_FILES: [entry_file(entry)]})
    assert form == (
        protocol.ARTIFACT,
        {
            protocol.ACTION: protocol.PUBLISH_ACTION,
            protocol.ARTIFACT_URL: protocol.ARTIFACT_PAGE_URL + slug,
            protocol.FILE_PATH: entry,
        },
    )


def test_must_mark_publish_files_carrying_another_file_as_carrying_assets() -> None:
    files = [other_file(), entry_file(generated.lowercase_token())]
    form = calls.artifact_form(protocol.PUBLISH_FILES, {protocol.DB_SLUG: short(), protocol.DB_FILES: files})
    assert form is not None
    _, shaped = form
    assert shaped[protocol.ARTIFACT_ASSET] is True


def test_must_mark_publish_files_removing_a_file_as_carrying_assets() -> None:
    tool_input = {
        protocol.DB_SLUG: short(),
        protocol.DB_FILES: [entry_file(generated.lowercase_token())],
        protocol.DB_REMOVE: [generated.lowercase_token()],
    }
    form = calls.artifact_form(protocol.PUBLISH_FILES, tool_input)
    assert form is not None
    _, shaped = form
    assert shaped[protocol.ARTIFACT_ASSET] is True


def test_must_judge_delete_artifact_as_a_delete_of_its_page() -> None:
    slug = short()
    form = calls.artifact_form(protocol.DELETE_ARTIFACT, {protocol.DB_SLUG: slug})
    assert form == (
        protocol.ARTIFACT,
        {protocol.ACTION: protocol.ARTIFACT_DELETE, protocol.ARTIFACT_URL: protocol.ARTIFACT_PAGE_URL + slug},
    )


@pytest.mark.parametrize("asset_tool", protocol.ASSET_TOOLS)
def test_must_judge_an_asset_tool_as_a_publish_carrying_assets(asset_tool: str) -> None:
    slug = short()
    assert calls.artifact_form(asset_tool, {protocol.DB_SLUG: slug}) == (
        protocol.ARTIFACT,
        {
            protocol.ACTION: protocol.PUBLISH_ACTION,
            protocol.ARTIFACT_URL: protocol.ARTIFACT_PAGE_URL + slug,
            protocol.ARTIFACT_ASSET: True,
        },
    )


def test_must_judge_publish_version_as_a_publish_of_its_inline_content() -> None:
    content = generated.text()
    form = calls.artifact_form(protocol.PUBLISH_VERSION, {protocol.CONTENT: content})
    assert form == (protocol.ARTIFACT, {protocol.ACTION: protocol.PUBLISH_ACTION, protocol.CONTENT: content})


def test_control_edit_version_publishes_its_page_with_no_file_or_content() -> None:
    slug = short()
    form = calls.artifact_form(protocol.EDIT_VERSION, {protocol.DB_SLUG: slug, protocol.CONTENT: generated.text()})
    assert form == (
        protocol.ARTIFACT,
        {protocol.ACTION: protocol.PUBLISH_ACTION, protocol.ARTIFACT_URL: protocol.ARTIFACT_PAGE_URL + slug},
    )


def test_control_another_tool_or_an_input_that_is_no_mapping_has_no_artifact_form() -> None:
    assert calls.artifact_form(protocol.READ, {}) is None
    assert calls.artifact_form(protocol.DB_WRITE, generated.text()) is None


def test_must_translate_a_db_tool_use_part_keeping_its_id() -> None:
    block_id, folder = generated.lowercase_token(), collection()
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: block_id,
        protocol.TOOL_NAME_FIELD: protocol.DB_LIST,
        protocol.TOOL_INPUT_FIELD: {protocol.DB_SLUG: short(), protocol.COLLECTION: folder},
    }
    translated = calls.translated_part(part)
    assert (translated[protocol.BLOCK_ID], translated[protocol.TOOL_NAME_FIELD]) == (block_id, protocol.ARTIFACT_DATA)


def test_control_a_tool_result_part_is_returned_unchanged() -> None:
    part = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: generated.lowercase_token()}
    assert calls.translated_part(part) is part


def test_control_a_part_of_another_tool_is_returned_unchanged() -> None:
    part = {protocol.TYPE: protocol.TOOL_USE, protocol.TOOL_NAME_FIELD: protocol.READ, protocol.TOOL_INPUT_FIELD: {}}
    assert calls.translated_part(part) is part


def test_must_translate_a_pre_tool_use_payload() -> None:
    payload = {
        protocol.SESSION_ID: generated.lowercase_token(),
        protocol.TOOL_NAME: protocol.DB_GET,
        protocol.TOOL_INPUT: {protocol.DB_SLUG: short(), protocol.DB_PATH: path(collection(), short())},
    }
    translated = calls.translated_payload(payload)
    assert (translated[protocol.SESSION_ID], translated[protocol.TOOL_NAME]) == (
        payload[protocol.SESSION_ID],
        protocol.ARTIFACT_DATA,
    )


def test_must_translate_every_call_of_a_tool_batch() -> None:
    call = {protocol.TOOL_NAME: protocol.DB_WRITE, protocol.TOOL_INPUT: write(op(calls.MERGE, collection(), short()))}
    other = {protocol.TOOL_NAME: protocol.READ, protocol.TOOL_INPUT: {}}
    translated = calls.translated_payload({protocol.TOOL_CALLS: [call, other]})
    names = [entry[protocol.TOOL_NAME] for entry in translated[protocol.TOOL_CALLS]]
    assert names == [protocol.ARTIFACT_DATA, protocol.READ]


def test_must_join_a_results_text_blocks() -> None:
    first, second = generated.text(), generated.text()
    content = [text_block(first), {protocol.TYPE: generated.lowercase_token()}, text_block(second)]
    assert calls.result_text(content) == first + text_lines.LINE_END + second


def test_must_read_a_response_holding_its_content() -> None:
    said = generated.text()
    assert calls.result_text({protocol.CONTENT: [text_block(said)]}) == said


def test_control_content_with_no_text_reads_as_none() -> None:
    assert calls.result_text([{protocol.TYPE: generated.lowercase_token()}]) is None


def test_control_content_that_is_no_text_or_list_reads_as_none() -> None:
    assert calls.result_text(generated.number()) is None


def test_must_read_a_write_result_as_landed_and_committed() -> None:
    result = written(protocol.ARTIFACT_PAGE_URL + short())
    assert (calls.landed(result), calls.committed(result)) == (True, True)


def test_must_read_a_parsed_write_summary_as_committed() -> None:
    assert calls.committed({protocol.DB_RESULTS: []})


def test_must_read_a_list_result_as_landed_and_not_committed() -> None:
    result = listed([(short(), data())])
    assert (calls.landed(result), calls.committed(result)) == (True, False)


def test_control_an_error_text_is_neither_landed_nor_committed() -> None:
    result = generated.text()
    assert (calls.landed(result), calls.committed(result)) == (False, False)


def test_must_read_a_result_naming_a_next_cursor_as_incomplete() -> None:
    assert not calls.complete(listed([(short(), data())], cursor=generated.lowercase_token()))


def test_control_a_blank_next_cursor_reads_as_complete() -> None:
    assert calls.complete(listed([(short(), data())]))


def test_must_read_every_listed_document_under_its_id() -> None:
    first, second = (short(), data()), (short(), data())
    assert calls.documents(listed([first, second])) == dict([first, second])


def test_must_read_a_listed_document_whose_data_comes_before_its_id() -> None:
    doc_id, body = short(), data()
    line = json.dumps({protocol.DOCUMENT_DATA: body, protocol.BLOCK_ID: doc_id})
    content = [text_block(json.dumps({protocol.DB_NOTICE: generated.text()})), text_block(tagged([line]))]
    assert calls.documents(content) == {doc_id: body}


def test_must_read_a_fetched_document_under_the_id_it_was_asked_by() -> None:
    doc_id, body = short(), data()
    assert calls.documents(fetched(body), doc_id) == {doc_id: body}


def test_control_a_fetched_document_asked_by_no_id_reads_nothing() -> None:
    assert calls.documents(fetched(data())) == {}


def test_control_a_document_line_outside_the_tag_is_not_read() -> None:
    line = json.dumps({protocol.BLOCK_ID: short(), protocol.DOCUMENT_DATA: data()})
    assert calls.documents([text_block(json.dumps({protocol.DB_NOTICE: generated.text()})), text_block(line)]) == {}


def test_control_a_line_inside_the_tag_that_is_no_document_is_skipped() -> None:
    doc_id, body = short(), data()
    line = json.dumps({protocol.BLOCK_ID: doc_id, protocol.DOCUMENT_DATA: body})
    content = [text_block(generated.text()), text_block(tagged([generated.text(), json.dumps(short()), line]))]
    assert calls.documents(content) == {doc_id: body}
