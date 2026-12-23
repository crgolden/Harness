import dataclasses

from harness.hooks import transcript_read_lint as lint
from harness.transcripts import store


def test_must_name_the_store_types_as_the_store_defines_them() -> None:
    assert set(lint.STORE_TYPES) == {store.Query.__name__, store.Boundary.__name__}


def test_must_name_the_query_types_field_as_the_store_defines_it() -> None:
    assert lint.QUERY_TYPES in {field.name for field in dataclasses.fields(store.Query)}
