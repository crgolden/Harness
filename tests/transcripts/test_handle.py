import os

from harness.transcripts import handle
from tests.words import folder, word


def unnormalized() -> str:
    return os.path.join(folder(word()), os.curdir, word())


def test_must_build_a_payloads_transcript_as_named_builds_it() -> None:
    path = unnormalized()
    assert handle.of({handle._TRANSCRIPT_PATH: path}) == handle.named(path)


def test_control_a_payload_holding_no_transcript_is_the_empty_handle() -> None:
    assert handle.of({word(): word()}) is handle.EMPTY


def test_control_a_payload_transcript_that_is_no_string_is_the_empty_handle() -> None:
    assert handle.of({handle._TRANSCRIPT_PATH: [word()]}) is handle.EMPTY


def test_must_key_two_handles_of_one_transcript_alike() -> None:
    path = unnormalized()
    assert {handle.named(path): path}[handle.named(path)] == path


def test_control_a_handle_equals_no_other_transcript_and_no_text() -> None:
    path = unnormalized()
    assert handle.named(path) not in (handle.named(unnormalized()), path, handle.EMPTY)


def test_must_print_a_handle_without_its_path() -> None:
    stem = word()
    assert stem not in repr(handle.named(folder(stem)))


def test_must_strip_the_transcript_from_a_split_payload() -> None:
    path, key, value = unnormalized(), word(), word()
    assert handle.split({handle._TRANSCRIPT_PATH: path, key: value}) == (handle.named(path), {key: value})
