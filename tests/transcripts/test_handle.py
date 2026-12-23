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


def test_must_strip_the_transcript_from_a_split_payload() -> None:
    path, key, value = unnormalized(), word(), word()
    assert handle.split({handle._TRANSCRIPT_PATH: path, key: value}) == (handle.named(path), {key: value})
