import os

from harness.skills.docs_audit import citers, repo_copies
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import SPACE, folder


def phrase(words: int = repo_copies.MIN_WORDS) -> str:
    return SPACE.join(generated.lowercase_token() for _ in range(words))


class Repo:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.path = folder(generated.lowercase_token())
        self.files.make_dirs(self.path)

    def doc(self, name: str, *lines: str) -> str:
        path = os.path.join(self.path, name)
        self.files.write_text(path, "".join(line + "\n" for line in lines))
        return path

    def run(self, *phrases: str) -> tuple[int, list[str]]:
        return repo_copies.run(self.path, list(phrases), self.files)


def test_must_find_a_phrase_whose_spacing_and_case_differ_in_a_top_level_doc() -> None:
    repo, words = Repo(), phrase().split(SPACE)
    lines = (generated.text(), (SPACE + generated.blank()).join(words).upper())
    path = repo.doc(citers.REPO_TOP_LEVEL[0], *lines)
    _, results = repo_copies.sweep(repo.path, [SPACE.join(words)], repo.files)
    assert results == {SPACE.join(words): [(path, len(lines), lines[-1])]}


def test_control_a_phrase_that_appears_nowhere_has_no_hit() -> None:
    repo, missing = Repo(), phrase()
    repo.doc(citers.REPO_TOP_LEVEL[0], phrase())
    _, results = repo_copies.sweep(repo.path, [missing], repo.files)
    assert results == {missing: []}


def test_control_a_nested_doc_is_never_swept() -> None:
    repo, found = Repo(), phrase()
    top = repo.doc(citers.REPO_TOP_LEVEL[-1], generated.text())
    repo.doc(os.path.join(generated.lowercase_token(), citers.REPO_TOP_LEVEL[0]), found)
    assert repo_copies.sweep(repo.path, [found], repo.files) == ([top], {found: []})


def test_must_sweep_the_top_level_docs_in_their_fixed_order() -> None:
    repo = Repo()
    last = repo.doc(citers.REPO_TOP_LEVEL[-1], generated.text())
    first = repo.doc(citers.REPO_TOP_LEVEL[0], generated.text())
    assert repo_copies.sweep(repo.path, [], repo.files)[0] == [first, last]


def test_must_refuse_a_phrase_under_four_words() -> None:
    repo, short = Repo(), phrase(repo_copies.MIN_WORDS - 1)
    assert repo.run(short) == (repo_copies.REFUSED_EXIT, [repo_copies.TOO_SHORT.format(phrase=short)])


def test_control_must_accept_a_phrase_of_exactly_four_words() -> None:
    repo, found = Repo(), phrase()
    assert repo.run(found)[0] == 0


def test_must_refuse_a_repo_that_is_no_folder() -> None:
    repo = Repo()
    missing = os.path.join(repo.path, generated.lowercase_token())
    result = repo_copies.run(missing, [phrase()], repo.files)
    assert result == (repo_copies.REFUSED_EXIT, [repo_copies.NOT_A_DIRECTORY.format(path=missing)])


def test_must_print_the_swept_docs_and_each_hit_as_file_line_and_text() -> None:
    repo, found = Repo(), phrase()
    lines = (generated.text(), found)
    path = repo.doc(citers.REPO_TOP_LEVEL[0], *lines)
    assert repo.run(found) == (
        0,
        [
            repo_copies.SWEPT.format(names=citers.REPO_TOP_LEVEL[0]),
            repo_copies.PHRASE.format(phrase=found),
            repo_copies.HIT.format(path=path, number=len(lines), text=found),
        ],
    )


def test_must_print_none_under_a_phrase_with_no_hit() -> None:
    repo, missing = Repo(), phrase()
    repo.doc(citers.REPO_TOP_LEVEL[0], generated.text())
    assert repo.run(missing)[1][1:] == [repo_copies.PHRASE.format(phrase=missing), repo_copies.NO_HIT]


def test_must_cut_a_printed_hit_to_its_width() -> None:
    repo, found = Repo(), phrase()
    line = found + SPACE + generated.lowercase_token() * repo_copies.HIT_WIDTH
    path = repo.doc(citers.REPO_TOP_LEVEL[0], line)
    printed = repo.run(found)[1][-1]
    assert printed == repo_copies.HIT.format(path=path, number=1, text=line[: repo_copies.HIT_WIDTH])


def test_must_collapse_whitespace_and_lowercase_when_normalizing() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    assert repo_copies.normalize(SPACE + first.upper() + "\t\n " + second + SPACE) == first + SPACE + second
