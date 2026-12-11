import os
import sys
from collections.abc import Iterable, Sequence

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io, file_io
from harness.shared import doc_sections, exit_codes
from harness.shared.doc_sections import SECTIONS, WRITE, Section

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def read_doc(relative: str) -> str:
    return file_io.read_text(os.path.join(ROOT, *relative.split("/")))


def write_doc(relative: str, text: str) -> None:
    file_io.write_text(os.path.join(ROOT, *relative.split("/")), text, newline="\n")


def write(sections: Iterable[Section]) -> list[str]:
    changed = []
    for section in sections:
        text = read_doc(section.doc)
        updated = doc_sections.regenerated(text, section.name, section.render(read_doc))
        if updated != text:
            write_doc(section.doc, updated)
            changed.append(section.name)
    return changed


def main(argv: Sequence[str]) -> int:
    if WRITE in argv:
        for name in write(SECTIONS):
            console_io.write_out(f"REGENERATED {name}\n")
        return exit_codes.SUCCEEDED
    found = doc_sections.problems(SECTIONS, read_doc)
    console_io.write_out("".join(line + "\n" for line in found))
    console_io.write_out("DOC SECTIONS: " + ("FAILED" if found else "PASSED") + "\n")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
