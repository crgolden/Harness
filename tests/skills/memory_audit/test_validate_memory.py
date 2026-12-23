import os

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.memory_audit import validate_memory as memory
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

COLON = ":"
INDENT = "  "
QUOTE = picks.first(memory.QUOTES)
ESCAPE = "\\"


def present(*parts: str | None) -> str:
    return "".join(part for part in parts if part is not None)


def key(name: str, value: str, indent: str | None = None) -> str:
    return present(indent, name + memory.KEY_END + plain_words.SPACE + value + text_lines.LINE_END)


def topic(
    name: str, link: str, *, description: str | None = None, modified: bool = True, body: str | None = None
) -> str:
    frontmatter = key(memory.NAME_KEY, name) + key(memory.DESCRIPTION_KEY, description or generated.text())
    frontmatter += (
        generated.lowercase_token()
        + memory.KEY_END
        + text_lines.LINE_END
        + key(memory.TYPE_KEY, picks.first(memory.TYPES), INDENT)
    )
    if modified:
        frontmatter += key(memory.MODIFIED_KEY, generated.lowercase_token(), INDENT)
    mark = memory.FRONTMATTER_MARK + text_lines.LINE_END
    return present(
        mark + frontmatter + mark + text_lines.LINE_END + generated.text() + " [[" + link + "]]." + text_lines.LINE_END,
        body,
    )


def index_line(name: str) -> str:
    return (
        "- [" + generated.lowercase_token() + "](" + name + workspace_names.MARKDOWN_SUFFIX + ")" + text_lines.LINE_END
    )


class Store:
    def __init__(self) -> None:
        self.folder = os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())
        self.first, self.second = generated.lowercase_token(), generated.lowercase_token()
        self.files = FakeFiles()
        self.put(self.first, topic(self.first, self.second))
        self.put(self.second, topic(self.second, self.first))
        self.index(index_line(self.first) + index_line(self.second))

    def put(self, name: str, text: str) -> str:
        self.files.write_text(os.path.join(self.folder, name + workspace_names.MARKDOWN_SUFFIX), text)
        return name + workspace_names.MARKDOWN_SUFFIX

    def index(self, text: str) -> None:
        self.files.write_text(os.path.join(self.folder, memory.INDEX_NAME), text)

    def run(self) -> tuple[int, list[str]]:
        return memory.run(self.folder, self.files)

    def printed(self) -> list[str]:
        _, lines = self.run()
        return lines


def test_control_a_well_formed_store_passes() -> None:
    code, lines = Store().run()
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, memory.OK)


def test_must_count_the_topic_files_and_their_bytes() -> None:
    store = Store()
    paths = [os.path.join(store.folder, name + workspace_names.MARKDOWN_SUFFIX) for name in (store.first, store.second)]
    size = sum(store.files.size(path) for path in paths)
    assert picks.first(store.printed()) == memory.TOTALS.format(files=len(paths), size=size)


def test_must_fail_an_unindexed_topic_file() -> None:
    store = Store()
    extra = store.put(generated.lowercase_token(), topic(generated.lowercase_token(), store.first))
    assert memory.UNINDEXED.format(missing=extra) in store.printed()


def test_must_fail_a_ghost_index_entry() -> None:
    store, ghost = Store(), generated.lowercase_token()
    store.index(index_line(store.first) + index_line(store.second) + index_line(ghost))
    code, lines = store.run()
    assert (code, memory.INDEX_GHOST.format(ghost=ghost + workspace_names.MARKDOWN_SUFFIX) in lines) == (
        exit_codes.FAILED,
        True,
    )


def test_must_fail_a_dangling_link() -> None:
    store, nowhere = Store(), generated.lowercase_token()
    name = store.put(store.second, topic(store.second, nowhere))
    assert memory.DANGLING.format(file=name, link=nowhere) in store.printed()


def test_must_fail_a_name_that_differs_from_the_file() -> None:
    store, other = Store(), generated.lowercase_token()
    name = store.put(store.second, topic(other, store.first))
    assert memory.NAME_MISMATCH.format(file=name, name=other) in store.printed()


def test_must_fail_a_multi_line_description() -> None:
    store = Store()
    name = store.put(store.second, topic(store.second, store.first, description=picks.first(memory.BLOCK_SCALARS)))
    assert memory.MULTI_LINE.format(file=name) in store.printed()


def test_must_fail_a_topic_with_no_modified_stamp() -> None:
    store = Store()
    name = store.put(store.second, topic(store.second, store.first, modified=False))
    assert memory.NO_MODIFIED.format(file=name) in store.printed()


def test_must_fail_an_invalid_type() -> None:
    store = Store()
    text = topic(store.second, store.first).replace(picks.first(memory.TYPES), generated.lowercase_token())
    name = store.put(store.second, text)
    assert memory.NO_TYPE.format(file=name) in store.printed()


def test_must_fail_a_missing_name() -> None:
    store = Store()
    text = topic(store.second, store.first).replace(key(memory.NAME_KEY, store.second), "")
    name = store.put(store.second, text)
    assert memory.NO_NAME.format(file=name) in store.printed()


def test_must_fail_a_topic_with_no_frontmatter() -> None:
    store = Store()
    name = store.put(store.second, generated.text() + text_lines.LINE_END)
    assert memory.NO_FRONTMATTER.format(file=name) in store.printed()


def test_must_count_each_em_dash_in_a_topic() -> None:
    store, dashes = Store(), generated.count()
    name = store.put(store.second, topic(store.second, store.first, body=memory.EM_DASH * dashes + text_lines.LINE_END))
    assert memory.TOPIC_EM_DASH.format(file=name, count=dashes) in store.printed()


def test_must_fail_an_em_dash_in_the_index() -> None:
    store = Store()
    store.index(index_line(store.first) + index_line(store.second) + memory.EM_DASH + text_lines.LINE_END)
    assert memory.INDEX_EM_DASH in store.printed()


def test_must_fail_a_hardcoded_profile_path() -> None:
    store = Store()
    hit = memory.PROFILE_PREFIX + generated.lowercase_token()
    name = store.put(store.second, topic(store.second, store.first, body=hit + text_lines.LINE_END))
    assert memory.PROFILE.format(file=name, hit=hit) in store.printed()


def test_must_fail_an_index_over_its_line_budget() -> None:
    store = Store()
    entries, over = (index_line(store.first), index_line(store.second)), generated.count()
    filler = (generated.lowercase_token() + text_lines.LINE_END) * (memory.LINE_BUDGET - len(entries) + over)
    store.index("".join(entries) + filler)
    expected = memory.OVER_LINES.format(lines=memory.LINE_BUDGET + over, budget=memory.LINE_BUDGET)
    assert expected in store.printed()


def test_control_an_index_at_its_line_budget_passes() -> None:
    store = Store()
    entries = (index_line(store.first), index_line(store.second))
    filler = (generated.lowercase_token() + text_lines.LINE_END) * (memory.LINE_BUDGET - len(entries))
    store.index("".join(entries) + filler)
    assert picks.first(store.run()) == exit_codes.SUCCEEDED


def test_must_fail_an_index_over_its_byte_budget() -> None:
    store = Store()
    listed = index_line(store.first) + index_line(store.second)
    store.index(listed + generated.lowercase_token(memory.BYTE_BUDGET))
    size = len(listed.encode()) + memory.BYTE_BUDGET
    assert memory.OVER_BYTES.format(size=size, budget=memory.BYTE_BUDGET) in store.printed()


def test_must_fail_a_topic_over_its_line_budget() -> None:
    store = Store()
    text = topic(store.second, store.first)
    lines = memory.LINE_BUDGET + generated.count()
    name = store.put(
        store.second, text + (generated.lowercase_token() + text_lines.LINE_END) * (lines - len(text.splitlines()))
    )
    assert memory.TOPIC_OVER_LINES.format(budget=memory.LINE_BUDGET, file=name, lines=lines) in store.printed()


def test_must_fail_a_store_with_no_index() -> None:
    store = Store()
    store.files.remove(os.path.join(store.folder, memory.INDEX_NAME))
    code, lines = store.run()
    assert (code, memory.NO_INDEX in lines) == (exit_codes.FAILED, True)


def description(value: str) -> str:
    return memory.DESCRIPTION_KEY + memory.KEY_END + plain_words.SPACE + value


def test_must_read_a_plain_value_followed_by_a_key_as_one_line() -> None:
    lines = [
        description(generated.text()),
        memory.TYPE_KEY + memory.KEY_END + plain_words.SPACE + picks.first(memory.TYPES),
    ]
    assert memory.description_is_one_line(lines) is True


def test_must_read_a_plain_value_ending_the_frontmatter_as_one_line() -> None:
    assert memory.description_is_one_line([description(generated.text())]) is True


def test_must_read_a_closed_quoted_value_as_one_line() -> None:
    assert memory.description_is_one_line([description(QUOTE + generated.text() + QUOTE)]) is True


def test_must_read_a_quote_closed_only_by_an_escaped_terminator_as_open() -> None:
    assert memory.description_is_one_line([description(QUOTE + generated.text() + ESCAPE + QUOTE)]) is False


def test_must_read_an_unclosed_quote_as_open() -> None:
    assert memory.description_is_one_line([description(QUOTE + generated.text())]) is False


def test_must_read_a_block_scalar_as_multi_line() -> None:
    lines = [description(picks.last(memory.BLOCK_SCALARS)), INDENT + generated.text()]
    assert memory.description_is_one_line(lines) is False


def test_must_read_a_wrapped_plain_value_as_multi_line() -> None:
    assert memory.description_is_one_line([description(generated.text()), INDENT + generated.text()]) is False


def test_must_read_frontmatter_with_no_description_as_failing() -> None:
    assert (
        memory.description_is_one_line([memory.NAME_KEY + memory.KEY_END + plain_words.SPACE + generated.text()])
        is False
    )
