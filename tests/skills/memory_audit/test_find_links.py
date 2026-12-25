import os
import struct

from harness.shared import workspace_names
from harness.skills.memory_audit import find_links
from harness.testing import generated
from tests.fakes import FakeFiles

CLOUD_TAGS = (find_links.CLOUD_TAG_FIRST, find_links.CLOUD_TAG_LAST)


def reparse_buffer(tag: int, header: int, target: str) -> bytes:
    lead, name = generated.lowercase_token().encode(find_links.NAME_ENCODING), target.encode(find_links.NAME_ENCODING)
    buffer = bytearray(header)
    struct.pack_into(find_links.TAG_FORMAT, buffer, find_links.TAG_AT, tag)
    struct.pack_into(find_links.LENGTH_FORMAT, buffer, find_links.LENGTH_AT, len(lead) + len(name))
    struct.pack_into(find_links.NAME_SPAN_FORMAT, buffer, find_links.NAME_SPAN_AT, len(lead), len(name))
    return bytes(buffer) + lead + name


def other_tag() -> int:
    gap = find_links.MOUNT_POINT_TAG - find_links.CLOUD_TAG_LAST
    return find_links.CLOUD_TAG_LAST + generated.positive_below(gap)


def tree() -> str:
    return os.path.join(generated.lowercase_token(), generated.lowercase_token())


def decoded(tag: int, header: int) -> tuple[tuple[str, str | None], str]:
    target = os.path.join(generated.lowercase_token(), generated.lowercase_token())
    return find_links.decode_reparse(reparse_buffer(tag, header, target)), target


def test_must_decode_a_junction_buffer_to_its_kind_and_target() -> None:
    found, target = decoded(find_links.MOUNT_POINT_TAG, find_links.JUNCTION_HEADER_BYTES)
    assert found == (find_links.JUNCTION, target)


def test_must_decode_a_symlink_buffer_to_its_kind_and_target() -> None:
    found, target = decoded(find_links.SYMLINK_TAG, find_links.SYMLINK_HEADER_BYTES)
    assert found == (find_links.SYMLINK, target)


NT_PREFIX = "\\??\\"
NAME_END = "\0"


def mount_point_buffer(target: str) -> bytes:
    encoding = find_links.NAME_ENCODING
    substitute, printed = (NT_PREFIX + target).encode(encoding), target.encode(encoding)
    end, lead = NAME_END.encode(encoding), generated.lowercase_token().encode(encoding)
    names = lead + substitute + end + printed + end
    substitute_span = struct.pack(find_links.NAME_SPAN_FORMAT, len(lead), len(substitute))
    printed_span = struct.pack(find_links.NAME_SPAN_FORMAT, len(lead) + len(substitute) + len(end), len(printed))
    fields = substitute_span + printed_span
    tag = struct.pack(find_links.TAG_FORMAT, find_links.MOUNT_POINT_TAG)
    length = struct.pack(find_links.LENGTH_FORMAT, len(fields) + len(names))
    reserved = struct.pack(find_links.LENGTH_FORMAT, generated.natural_below(len(names)))
    return tag + length + reserved + fields + names


def test_must_decode_a_documented_mount_point_buffer_to_its_substitute_name() -> None:
    target = os.path.join(generated.uppercase_token() + ":", generated.lowercase_token(), generated.lowercase_token())
    assert find_links.decode_reparse(mount_point_buffer(target)) == (find_links.JUNCTION, NT_PREFIX + target)


def test_control_another_tag_decodes_to_the_bare_tag() -> None:
    tag = other_tag()
    decoded = find_links.decode_reparse(reparse_buffer(tag, find_links.JUNCTION_HEADER_BYTES, generated.text()))
    assert decoded == (find_links.OTHER_TAG.format(tag=tag), None)


def test_a_junction_is_reported_with_its_target_and_not_descended_into() -> None:
    root, target = tree(), tree()
    link = os.path.join(root, generated.lowercase_token())
    files = FakeFiles(
        {
            os.path.join(
                root, generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
            ): generated.text()
        }
    )
    files.make_link(link, reparse_buffer(find_links.MOUNT_POINT_TAG, find_links.JUNCTION_HEADER_BYTES, target))
    files.write_text(os.path.join(link, generated.file_name(workspace_names.MARKDOWN_SUFFIX)), generated.text())
    reported = [find_links.LINK_LINE.format(kind=find_links.JUNCTION, path=link, target=target)]
    assert find_links.run(root, files) == [*reported, find_links.SUMMARY.format(found=len(reported), root=root)]


def test_must_report_a_symlink_with_no_windows_attributes_by_its_target_and_not_descend_into_it() -> None:
    root, target = tree(), tree()
    link = os.path.join(root, generated.lowercase_token())
    files = FakeFiles()
    files.make_symlink(link, target)
    files.write_text(os.path.join(link, generated.file_name(workspace_names.MARKDOWN_SUFFIX)), generated.text())
    reported = [find_links.LINK_LINE.format(kind=find_links.SYMLINK, path=link, target=target)]
    assert find_links.run(root, files) == [*reported, find_links.SUMMARY.format(found=len(reported), root=root)]


def test_control_an_entry_with_no_windows_attributes_and_no_link_is_no_link() -> None:
    files = FakeFiles()
    assert find_links.link_line(os.path.join(tree(), generated.lowercase_token()), files) is None


def test_another_reparse_tag_is_reported_by_its_tag() -> None:
    root, tag = tree(), other_tag()
    entry = os.path.join(root, generated.lowercase_token())
    files = FakeFiles()
    files.make_link(entry, reparse_buffer(tag, find_links.JUNCTION_HEADER_BYTES, generated.text()))
    reported = [find_links.OTHER_LINE.format(kind=find_links.OTHER_TAG.format(tag=tag), path=entry)]
    assert find_links.run(root, files) == [*reported, find_links.SUMMARY.format(found=len(reported), root=root)]


def test_control_a_cloud_placeholder_is_no_link() -> None:
    root, files = tree(), FakeFiles()
    buffer = reparse_buffer(generated.number(*CLOUD_TAGS), find_links.JUNCTION_HEADER_BYTES, generated.text())
    files.make_link(os.path.join(root, generated.lowercase_token()), buffer)
    reported: list[str] = []
    assert find_links.run(root, files) == [find_links.SUMMARY.format(found=len(reported), root=root)]


def test_control_a_tree_with_no_links_reports_none() -> None:
    root = tree()
    files = FakeFiles(
        {
            os.path.join(
                root, generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
            ): generated.text()
        }
    )
    reported: list[str] = []
    assert find_links.run(root, files) == [find_links.SUMMARY.format(found=len(reported), root=root)]
