from harness.testing import generated
from harness.transcripts import session, store
from tests.fakes import FakeFiles, FakeStores
from tests.words import folder, word

STALE_AFTER = float(generated.number())
NOW = STALE_AFTER + float(generated.number())
STALE_AT = NOW - STALE_AFTER - generated.SMALLEST_POSITIVE


def stale_store_naming(path: str) -> tuple[FakeStores, str]:
    stores, group = FakeStores(), folder(word())
    stores.changes[group] = STALE_AT
    created = (store.TABLES[store.TRANSCRIPT_TABLE], store.NO_VALUES)
    stores.write(group, [created, (store.NAME_TRANSCRIPT, (path,))])
    return stores, group


def test_must_keep_a_stale_store_while_its_transcript_exists_and_count_it_changed_now() -> None:
    path = folder(word())
    stores, group = stale_store_naming(path)
    sweep = session.StoreSweep(word(), stores, FakeFiles({path: word()}))
    assert sweep.removed(group, NOW, STALE_AFTER) is False
    assert (stores.removed, stores.lock_removals, stores.refreshed) == ([], [], [group])


def test_control_a_stale_store_whose_transcript_is_gone_is_removed() -> None:
    stores, group = stale_store_naming(folder(word()))
    assert session.StoreSweep(word(), stores, FakeFiles()).removed(group, NOW, STALE_AFTER) is True
    assert (stores.removed, stores.lock_removals, stores.refreshed) == ([group], [group], [])
