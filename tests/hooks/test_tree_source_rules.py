import os

from harness.shared import claude_temp, env_names, plain_words, pytest_args, text_lines, workspace_names
from harness.shared import tree_source_lint as lint
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import folder, line, word

OPEN_CALL, CLOSE_CALL, OPEN_KEY, CLOSE_KEY = "(", ")", "[", "]"
MEMBER, ARGUMENT_JOIN, ASSIGN, KEYWORD, NAME_JOIN = ".", ", ", " = ", "=", "_"
SPLIT_CREATOR = """with tempfile.{creator}(
        {argument}) as handle:"""


def called(function: str, *arguments: str) -> str:
    return function + OPEN_CALL + ARGUMENT_JOIN.join(arguments) + CLOSE_CALL


def assigned(value: str) -> str:
    return word() + ASSIGN + value


def single(text: str) -> str:
    return plain_words.APOSTROPHE + text + plain_words.APOSTROPHE


def environ() -> str:
    return os.__name__ + MEMBER + lint.ENVIRON


def tmpdir_read() -> str:
    return assigned(called(environ() + lint.GET_SUFFIX, single(env_names.CLAUDE_CODE_TMPDIR)))


def temp_claude() -> str:
    variable = OPEN_KEY + single(generated.one_of(lint.TEMP_VARIABLES)) + CLOSE_KEY
    return assigned(called(lint.OS_PATH_JOIN, environ() + variable, single(claude_temp.CLAUDE_FOLDER)))


def created(argument: str) -> str:
    return assigned(called(lint.TEMPFILE_MODULE + MEMBER + creator(), argument))


def workspace_join(workspace: str, name: str) -> str:
    return assigned(called(lint.OS_PATH_JOIN, workspace, name))


def workspace() -> str:
    return generated.one_of(lint.WORKSPACE_WORDS)


def creator() -> str:
    return generated.one_of(lint.TEMP_CREATORS)


class Tree:
    def __init__(self) -> None:
        self.root, self.files = folder(word()), FakeFiles()
        self.lead = [word()]
        self.text_line = len(self.lead) + 1
        self.write(lint.RESOLVER, word())

    def write(self, relative: str, text: str) -> str:
        self.files.write_text(os.path.join(self.root, relative), text)
        return relative

    def module(self, text: str) -> str:
        return self.write(
            os.path.join(word(), word() + workspace_names.PYTHON_SUFFIX), text_lines.LINE_END.join((*self.lead, text))
        )

    def problems(self) -> list[str]:
        return lint.problems(self.root, self.files)


def test_must_report_a_module_reading_the_temp_override_itself() -> None:
    tree = Tree()
    relative = tree.module(tmpdir_read())
    assert tree.problems() == [lint.TEMP_READ.format(path=relative, line=tree.text_line, resolver=lint.RESOLVER)]


def test_must_report_a_module_joining_the_claude_folder_onto_temp() -> None:
    tree = Tree()
    relative = tree.module(temp_claude())
    assert tree.problems() == [lint.TEMP_READ.format(path=relative, line=tree.text_line, resolver=lint.RESOLVER)]


def test_control_the_resolver_reads_the_temp_root() -> None:
    tree = Tree()
    tree.write(lint.RESOLVER, tmpdir_read())
    assert tree.problems() == []


def test_control_a_test_file_reading_the_override_is_not_judged() -> None:
    tree = Tree()
    tree.write(pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX, tmpdir_read())
    assert tree.problems() == []


def test_control_a_commented_read_is_not_reported() -> None:
    tree = Tree()
    tree.module(line(lint.COMMENT_MARK, tmpdir_read()))
    assert tree.problems() == []


def test_must_report_a_temp_file_created_outside_the_scratch_root() -> None:
    tree = Tree()
    relative = tree.module(created(word() + KEYWORD + single(word())))
    assert tree.problems() == [lint.BARE_CREATOR.format(path=relative, line=tree.text_line)]


def test_must_read_a_creator_call_across_lines() -> None:
    tree = Tree()
    relative = tree.module(SPLIT_CREATOR.format(creator=creator(), argument=word()))
    assert tree.problems() == [lint.BARE_CREATOR.format(path=relative, line=tree.text_line)]


def test_control_a_creator_given_its_folder_is_not_reported() -> None:
    tree = Tree()
    tree.module(created(lint.SCOPED_ARGUMENT + word()))
    assert tree.problems() == []


def test_control_a_creator_given_its_folder_on_a_later_line_is_not_reported() -> None:
    tree = Tree()
    tree.module(SPLIT_CREATOR.format(creator=creator(), argument=lint.SCOPED_ARGUMENT + word()))
    assert tree.problems() == []


def test_must_report_a_literal_joined_onto_the_workspace_root() -> None:
    tree = Tree()
    relative = tree.module(workspace_join(workspace() + NAME_JOIN + word(), single(word())))
    assert tree.problems() == [lint.WORKSPACE_LITERAL.format(path=relative, line=tree.text_line)]


def test_must_report_a_literal_joined_onto_a_workspace_named_by_its_bare_word() -> None:
    tree = Tree()
    relative = tree.module(workspace_join(workspace(), single(word())))
    assert tree.problems() == [lint.WORKSPACE_LITERAL.format(path=relative, line=tree.text_line)]


def test_control_a_name_joined_onto_the_workspace_root_is_no_literal() -> None:
    tree = Tree()
    tree.module(workspace_join(workspace(), word()))
    assert tree.problems() == []


def test_control_a_skipped_folder_is_not_walked() -> None:
    tree = Tree()
    tree.write(
        os.path.join(generated.one_of(sorted(lint.SKIPPED_FOLDERS)), word() + workspace_names.PYTHON_SUFFIX),
        tmpdir_read(),
    )
    assert tree.problems() == []


def test_must_report_a_tree_holding_no_resolver() -> None:
    root = folder(word())
    assert lint.problems(root, FakeFiles()) == [lint.NO_SOURCE.format(resolver=lint.RESOLVER, root=root)]
