import os
import stat
import struct

from harness.ports import LinkTree
from harness.shared import session_home, workspace_names

TAG_FIELD = 0

TAG_FORMAT = "<I"
LENGTH_FORMAT = "<H"
NAME_SPAN_FORMAT = "<HH"
TAG_AT = 0
LENGTH_AT = 4
NAME_SPAN_AT = 8
NAME_ENCODING = "utf-16-le"
JUNCTION_HEADER_BYTES = 16
SYMLINK_HEADER_BYTES = 20
JUNCTION = "JUNCTION"
SYMLINK = "SYMLINK"
LINK_KINDS = (JUNCTION, SYMLINK)
MOUNT_POINT_TAG = 0xA0000003
SYMLINK_TAG = 0xA000000C
CLOUD_TAG_FIRST = 0x90000000
CLOUD_TAG_LAST = 0x9000FFFF
OTHER_TAG = "TAG 0x{tag:08x}"
LINK_LINE = "{kind:9s} {path}\n          -> {target}"
OTHER_LINE = "{kind:9s} {path}"
SUMMARY = "\n{found} link(s) under {root}"
PRUNE = {
    workspace_names.NODE_MODULES,
    session_home.DOT_GIT,
    "cache",
    "chrome",
    "shell-snapshots",
    "paste-cache",
    "file-history",
    workspace_names.VIRTUAL_ENV,
}
USAGE = "Usage: python find_links.py <root>"


def decode_reparse(raw: bytes) -> tuple[str, str | None]:
    (tag,) = struct.unpack_from(TAG_FORMAT, raw, TAG_AT)
    headers = {
        MOUNT_POINT_TAG: (JUNCTION, JUNCTION_HEADER_BYTES),
        SYMLINK_TAG: (SYMLINK, SYMLINK_HEADER_BYTES),
    }
    if tag not in headers:
        return OTHER_TAG.format(tag=tag), None
    kind, header = headers[tag]
    sub_off, sub_len = struct.unpack_from(NAME_SPAN_FORMAT, raw, NAME_SPAN_AT)
    (length,) = struct.unpack_from(LENGTH_FORMAT, raw, LENGTH_AT)
    data = raw[header : header + length]
    return kind, data[sub_off : sub_off + sub_len].decode(NAME_ENCODING)


def run(root: str, files: LinkTree) -> list[str]:
    reported: list[str] = []
    for dirpath, dirnames, filenames in files.walk(root):
        for name in list(dirnames) + filenames:
            link = link_line(os.path.join(dirpath, name), files)
            if link is None:
                continue
            kind, line = link
            reported.append(line)
            if kind in LINK_KINDS and name in dirnames:
                dirnames.remove(name)
        dirnames[:] = [x for x in dirnames if x not in PRUNE]
    return [*reported, SUMMARY.format(found=len(reported), root=root)]


def link_line(p: str, files: LinkTree) -> tuple[str, str] | None:
    attrs = files.attributes(p)
    if attrs is None:
        target = files.symlink_target(p)
        return None if target is None else (SYMLINK, LINK_LINE.format(kind=SYMLINK, path=p, target=target))
    if not attrs & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        return None
    raw = files.reparse_data(p)
    if raw is None or CLOUD_TAG_FIRST <= struct.unpack_from(TAG_FORMAT, raw, TAG_AT)[TAG_FIELD] <= CLOUD_TAG_LAST:
        return None
    kind, target = decode_reparse(raw)
    line = LINK_LINE if kind in LINK_KINDS else OTHER_LINE
    return kind, line.format(kind=kind, path=p, target=target)
