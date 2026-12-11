from harness.hooks import work_product_closure as closure
from harness.hooks import work_product_items as items
from harness.testing import generated
from tests.words import folder, line, phrase, word


def new_file() -> str:
    return items.SLASH.join((word(), generated.file_name(generated.extension())))


def edited_path(relative: str) -> str:
    return folder(word(), *relative.split(items.SLASH))


def first_seen() -> float:
    return float(generated.number())


def after(seen: float) -> float:
    return seen + generated.number()


def before(seen: float) -> float:
    return seen - generated.number()


def edited_at(at: float, *paths: str) -> dict[str, float | None]:
    return {edited_path(path): at for path in paths}


def naming(*paths: str) -> str:
    return line(*paths, word())


def test_an_item_whose_every_file_this_session_edited_after_it_appeared_is_made_work() -> None:
    first, second, seen = new_file(), new_file(), first_seen()
    assert closure.made_work_item(naming(first, second), edited_at(after(seen), first, second), seen)


def test_must_not_count_an_edit_made_before_the_item_appeared() -> None:
    path, seen = new_file(), first_seen()
    assert not closure.made_work_item(naming(path), edited_at(before(seen), path), seen)


def test_control_an_item_never_seen_in_the_declaration_is_not_made_work() -> None:
    path = new_file()
    assert not closure.made_work_item(naming(path), edited_at(first_seen(), path), None)


def test_control_an_item_with_a_file_not_yet_edited_is_not_made_work() -> None:
    first, second, seen = new_file(), new_file(), first_seen()
    assert not closure.made_work_item(naming(first, second), edited_at(after(seen), first), seen)


def test_control_an_item_naming_no_file_is_not_made_work() -> None:
    seen = first_seen()
    assert not closure.made_work_item(phrase(), edited_at(after(seen), new_file()), seen)


def test_a_file_is_matched_whatever_its_case_and_slashes() -> None:
    path, seen = new_file(), first_seen()
    assert closure.made_work_item(naming(path), {edited_path(path).upper(): after(seen)}, seen)


def test_an_operator_item_an_after_link_holds_is_told_to_name_the_operator() -> None:
    item = phrase()
    reason = closure.standing_reason([(item, closure.OPERATOR_PEER)], {item})
    assert reason == closure.STANDING_AFTER_REASON.format(items=item)


def test_control_an_operator_item_no_link_holds_is_told_to_park_its_decision() -> None:
    item = phrase()
    reason = closure.standing_reason([(item, closure.OPERATOR_PEER)], set())
    assert reason == closure.STANDING_OPERATOR_REASON.format(items=item)
