import ast
import inspect
import os
import re
import sys
import types
from collections.abc import Callable, Iterable

from harness.hooks import (
    gate_cadence_check,
    hook_exit_reach,
    parked_questions,
    session_quarantine,
    shell_command_rules,
    stop_check,
    stop_tokens,
    transcript_fold,
    transcript_index,
    triage_check,
)
from harness.ports import ListedTextFiles, OpenedFiles, SourceFiles
from harness.shared import adapter_set, harness_root, hook_errors, messages, plain_words, text_lines, workspace_names

HERE = os.path.dirname(os.path.abspath(__file__))

STOP_GATE_MODULE = "harness.hooks.stop_check"
DISPATCHER_MODULE = "harness.hooks.invoke_hook_dispatcher"
UNREACHED_EXIT_RULE = "the in-process exit rule reached no module past " + DISPATCHER_MODULE + ", so it judged nothing"
IN_PROCESS_EXIT = "a module the hook dispatcher reaches ends the hook's process outside its main: {}"
GATE_INDEPENDENT = ("parked_questions.py", "session_obligations.py", "work_product_checks.py")
ONE_BINDING = 1
ATTRIBUTE_FIELD = "attr"
NAME_FIELD = "id"
SIMPLE_NAMESPACE = "SimpleNamespace"
DICT_BUILDER = "dict"
PATH_ARGUMENT = 0
DISPATCHER_AND_A_HOOK = 2
NEXT_STATEMENT = 1
MESSAGE_ARGUMENTS = 2
IMPORTS_THE_GATE = "{name} imports {module}, so loading it loads the gate"
BOUND_TWICE = "stop_check.py binds {name} twice at module level"
UNASSIGNED_ROW = "the refusal row {name} names a value no decide phase assigns"
IMPORT_CONTROL = "control: the import rule no longer sees a planted import of the gate"
REBINDING_CONTROL = "control: the rebinding rule no longer sees a planted second binding"
UNASSIGNED_CONTROL = "control: the refusal-row rule names a value nothing assigns as assigned"
KEYED_CONTROL = "control: the refusal-row rule no longer reads a key spelled through its module constant"
LOOSE_CONTROL = "control: the refusal-row rule reads a constant no key uses as assigned"
PLANTED_REBINDING = "A = 1\nA = 2\n"
PLANTED_REBOUND = "A"
PLANTED_UNASSIGNED = "never_assigned_name"
PLANTED_KEYED = "keyed_name"
PLANTED_LOOSE = "loose_name"
PLANTED_KEYED_SOURCE = 'KEY = "keyed_name"\nUNUSED = "loose_name"\nfacts = {KEY: 1}\n'
PLANTED_STOP_GATE = "values = dict(fired=True)\nholder.seen = 1\n"

TRANSCRIPT = "transcript"
TRANSCRIPT_LAYERS = ("transcript_fold.py", "transcript_view.py", "transcript_index.py")
BYTE_READS = ("read_bytes_from", "read_byte_range", "byte_lines_from")
RAW_CALLS = ("reverse_lines", "lines_newest_first", "transcript_tail", OpenedFiles.opened.__name__, *BYTE_READS)
LAYER_READS = (
    transcript_index.opened_file.__name__,
    transcript_index.bytes_from.__name__,
    transcript_index.byte_range.__name__,
    transcript_index.lines_from.__name__,
)
LAYER_READERS = frozenset(
    {
        "declared_items.py:records_since",
        "find_stop_hook_misfires.py:newest_assistant_text_before",
        "find_stop_hook_misfires.py:replay",
        "goal_check.py:session_start",
        "goal_pin.py:read_from_latch",
        "merged_branches.py:branches_made",
        "peer_message_check.py:scan",
        "stop_check.py:ends_on_a_line",
        "transcript_scan.py:read_scan",
    }
)
FILE_READS = (
    "open",
    "opened",
    "read_text",
    "read_first_line",
    "read_text_head",
    "read_bytes",
    "read_bytes_from",
    "byte_lines_from",
    "read_byte_range",
    "read_json",
    "read_lines",
    "stream_lines",
)
PATH_WRAPPERS = ("str", "fspath")
SEEK = "seek"
GETSIZE = "getsize"
ONE_OPEN_MODULE = os.path.basename(transcript_index.__file__)
FOLD_LINES_GROUPS = "groups"
NEEDLE_GROUPS = inspect.signature(transcript_fold.fold_lines).parameters[FOLD_LINES_GROUPS].name
FOLD_NEEDLES = "needles"
FOLD_NEEDLES_INDEX = list(inspect.signature(transcript_fold.fold).parameters).index(FOLD_NEEDLES)
FOLD_RESTART = "restart"
RESTART_ARGUMENT = inspect.signature(transcript_fold.fold_lines).parameters[FOLD_RESTART].name
PLANTED_EMPTY_FOLD = f"transcript_fold.{transcript_fold.fold.__name__}(path, kind, (), list, step)\n"
EMPTY_FOLD_CONTROL = "control: the needleless-fold rule no longer sees a planted fold handed an empty needle tuple"
PLANTED_BLANK_NEEDLE_FOLD = f"transcript_fold.{transcript_fold.fold.__name__}(path, kind, (b'',), list, step)\n"
BLANK_NEEDLE_CONTROL = "control: the needleless-fold rule no longer sees a planted fold handed an empty needle"
PLANTED_RESTARTED_FOLD = (
    f"transcript_fold.{transcript_fold.fold.__name__}(path, kind, (), list, step, {RESTART_ARGUMENT}=start)\n"
)
RESTARTED_FOLD_CONTROL = "control: the needleless-fold rule refuses a planted fold that names its restart point"
HOOKS_PACKAGE = "harness.hooks"
PACKAGE_INIT = "__init__.py"
KIND_SUFFIX = "_KIND"
KIND_NAME = "{module}.{name}"
KIND_JOIN = ", "
SHARED_KIND = "the kinds {names} share the value {kind!r}, so their folds read and write one cache: give each its own"
NO_KINDS = "no kind constant was found in " + HOOKS_PACKAGE + ", so the shared-kind rule judged nothing"
PLANTED_KIND_MODULE = "planted"
PLANTED_KINDS = ("FIRST_KIND", "SECOND_KIND")
PLANTED_KIND_VALUE = "planted kind"
PLANTED_KIND_LINE = "{name} = {value!r}"
SHARED_KIND_CONTROL = "control: the shared-kind rule no longer sees two planted kinds of one value"
REFUSED_MESSAGE_COMMAND = (
    "a hook message tells the agent to run {command!r}, which the shell rule refuses even where its program is allowed"
)
NO_MESSAGE_COMMANDS = (
    "no hook message in " + HOOKS_PACKAGE + " names a command, so the message-command rule judged nothing"
)
PLANTED_REFUSED_COMMAND = "`" + shell_command_rules.PYTHON + ' "{cli}"; {repo}`'
PLANTED_ALLOWED_COMMAND = "`" + shell_command_rules.PYTHON + ' "{cli}" {repo}`'
REFUSED_COMMAND_CONTROL = "control: the message-command rule no longer refuses a planted chained command"
ALLOWED_COMMAND_CONTROL = "control: the message-command rule refuses a planted bare command"
LATCH_CACHES = {"session_start": (1, "cache_path")}
READER = "{module}:{function}"
AT = "{module}:{line}"
RAW_READ = (
    "{reader} reads a session transcript raw: read it through transcript_fold, transcript_view or transcript_index, "
    "whose opened_file is the one open of a transcript"
)
SECOND_OPEN = "{opener} opens a file itself: every open in the transcript layer goes through {one}"
ONE_OPEN_GONE = "{one} opens no file now, so the one-open rule has no open to hold the transcript layer to"
PLANTED_OPENER = "second_opener"
PLANTED_OPENS = (
    f"def {transcript_index.opened_file.__name__}(files, path):\n"
    f"    return files.{OpenedFiles.opened.__name__}(path)\n\n\n"
    f"def {PLANTED_OPENER}(files, path):\n"
    f"    return files.{OpenedFiles.opened.__name__}(path)\n"
)
SECOND_OPEN_CONTROL = "control: the one-open rule no longer sees a planted second open in the transcript layer"
UNLISTED_READER = (
    "{reader} reads a session transcript through the transcript layer but is not in LAYER_READERS: list it only "
    "once it reads just the bytes past an offset it saved, or a bounded range, never the whole transcript"
)
LISTED_READER_GONE = "{reader} is in LAYER_READERS but reads nothing through the transcript layer: remove it"
PLANTED_LAYER_READER = "planted_reader"
PLANTED_LAYER_READ = (
    f"def {PLANTED_LAYER_READER}(files, path):\n"
    f"    return transcript_index.{transcript_index.bytes_from.__name__}(path, 0, files)\n"
)
LAYER_READER_CONTROL = "control: the layer-reader rule no longer sees a planted unlisted reader of the transcript layer"
UNCLAIMED_READER = (
    "{reader} reads a session transcript through the transcript layer without reserving its bytes: call "
    f"transcript_index.{transcript_index.claim.__name__} before the read, read no further than its grant, and "
    f"transcript_index.{transcript_index.settle_claim.__name__} after it"
)
PLANTED_CLAIMED_READ = (
    f"def {PLANTED_LAYER_READER}(files, path, size):\n"
    f"    stop = transcript_index.{transcript_index.claim.__name__}(0, size)\n"
    f"    return transcript_index.{transcript_index.bytes_from.__name__}(path, stop, files)\n"
)
CLAIMED_READER_CONTROL = (
    "control: the claim rule refuses a planted reader of the transcript layer that claims its bytes"
)
NEEDLELESS_FOLD = (
    "{at} folds a transcript with no searchable "
    + NEEDLE_GROUPS
    + " and no "
    + RESTART_ARGUMENT
    + ", so it hands Python every line of the whole history: name needles that lead with a non-empty part, "
    + "or a restart point"
)
UNCACHED_LATCH = "{at} calls an offset latch with no cache, so it reads the whole transcript from byte 0"
SWALLOWED = "{at} catches Exception broadly and neither records nor raises it again (hand it to the recorder)"
NO_HOOK_MODULES = "no hook module was found in {folder}, so the swallowed-exception rule judged nothing"
BROAD_EXCEPTION = "Exception"
PASS = "pass"
RECORD_CALL = "record"
PLANTED_SWALLOW = f"try:\n    run()\nexcept {BROAD_EXCEPTION}:\n    {PASS}\n"
PLANTED_SWALLOW_LINE = 3
SWALLOW_CONTROL = "control: the swallowed-exception rule no longer sees a planted broad handler that passes"
BUILDER_PREFIX = "process_"
BUILT_BUILDER_INDEX = 1
ADAPTER_PACKAGE = "harness.adapters"
DOT = "."
UNSCOPED_BUNDLE = (
    "{at} builds {builder} above its broad try, and {builder} imports a module this file does not, so a broken"
    " import escapes the reader: build the bundle inside the try"
)
NO_IMPORTING_BUILDER = "no bundle builder imports a module of its own, so the bundle-scope rule judged nothing"
PLANTED_MODULE = "planted.py"
READ_BACK = (
    stop_tokens.STOP_HOOK_MARK,
    stop_check.GATE_REASON_HEAD,
    gate_cadence_check.GATE_PROTOCOL_HEAD,
    parked_questions.TOLD_TO_END_ON_NEEDED,
    session_quarantine.EJECT_PREFIX,
    triage_check.TRIAGE_HEAD.strip(),
    triage_check.REPORT_MARKER,
)
MESSAGE_KINDS = (messages.Message.__name__, messages.Fixed.__name__)
MESSAGES_MODULE = messages.__name__.rsplit(".", 1)[-1]
UNREAD_MESSAGE = "{at}: the message {name} takes no literal key and default text, so its registry entry cannot be read"
WRONG_MESSAGE_KEY = "{at}: the message {name} is keyed {key}, not {expected}"
SHARED_MESSAGE_KEY = "{at}: the message {name} reuses the key {key} of {first}"
UNUSED_MESSAGE = "{at}: the message {name} is rendered nowhere"
READ_BACK_MESSAGE = (
    "{at}: the message {name} holds {text!r}, which a hook matches, so an override could change a decision: make it"
    " a messages.Fixed, or keep the matched words in a fixed head"
)
UNREGISTERED_SLOT = (
    "{at}: {name} is handed to messages.text but is no message, so an override never reaches its words: register it"
    " as a messages.Message"
)
NO_MESSAGES = "no hook module registers a message, so the message rules judged nothing"
PLANTED_MESSAGE_NAME = "PLANTED_REASON"
PLANTED_MESSAGE_KEY = "elsewhere." + PLANTED_MESSAGE_NAME
PLANTED_MESSAGE = (
    f'{PLANTED_MESSAGE_NAME} = messages.Message("{PLANTED_MESSAGE_KEY}", "text")\nprint({PLANTED_MESSAGE_NAME})\n'
)
MESSAGE_CONTROL = "control: the message rules no longer see a planted message keyed for another module"
FORMAT_METHOD = "format"
FORMATTED_MESSAGE = (
    "{at}: the message {name} is formatted directly, so an override never reaches it: build it with messages.text"
)
PLANTED_KEY = messages.module_key(PLANTED_MODULE.removesuffix(workspace_names.PYTHON_SUFFIX), PLANTED_MESSAGE_NAME)
PLANTED_FORMATTED = (
    f'{PLANTED_MESSAGE_NAME} = messages.Message("{PLANTED_KEY}", "text")\n'
    f"print({PLANTED_MESSAGE_NAME}.{FORMAT_METHOD}())\n"
)
PLANTED_FORMATTED_LINE = 2
FORMAT_CONTROL = "control: the message rules no longer see a planted message formatted directly"
PLANTED_FRAGMENT = "PLANTED_FRAGMENT"
PLANTED_SLOT = (
    f'{PLANTED_FRAGMENT} = "text"\n'
    f'{PLANTED_MESSAGE_NAME} = messages.Message("{PLANTED_KEY}", "{{found}}")\n'
    f"print(messages.{messages.text.__name__}({PLANTED_MESSAGE_NAME}, found={PLANTED_FRAGMENT}))\n"
)
PLANTED_SLOT_LINE = 3
SLOT_CONTROL = "control: the message rules no longer see a planted fragment handed to messages.text unregistered"
PLANTED_READ_BACK = '{name} = messages.{kind}("' + PLANTED_KEY + '", "{text}")\nprint({name})\n'
READ_BACK_CONTROL = (
    "control: the message rules no longer tell a planted plain message holding a matched head from a fixed one"
)
PLANTED_BUILDER = BUILDER_PREFIX + "planted"
PLANTED_UNSCOPED = (
    f"def {PLANTED_BUILDER}():\n    from planted import sibling\n    return sibling\n\n"
    f"def reader(planted=None):\n    reads = planted or {PLANTED_BUILDER}()\n    try:\n        return reads.value\n"
    f"    except {BROAD_EXCEPTION} as error:\n        record(error)\n"
)
PLANTED_UNSCOPED_LINE = 6
UNSCOPED_CONTROL = "control: the bundle-scope rule no longer sees a planted bundle built above its broad try"
TOKENS_OWNER = os.path.basename(stop_tokens.__file__)
HAND_ROLLED_WORDS = (
    stop_tokens.GOAL_TOKEN,
    stop_tokens.NEEDED,
    stop_tokens.REFUSING,
    stop_tokens.QUEUED,
    stop_tokens.WAITING,
    stop_tokens.IDLE,
    stop_tokens.DONE,
    stop_tokens.VERIFIED,
    stop_tokens.GOAL_TOKEN.lower(),
)
RAW_PREFIX = "r"
RE_HAND_ROLLED_TOKEN = re.compile(
    r"""(?<![\w'])"""
    + RAW_PREFIX
    + r"""["'][^"']*(?:"""
    + "|".join(HAND_ROLLED_WORDS)
    + r")\)?"
    + re.escape(stop_tokens.TOKEN_COLON)
)
HAND_ROLLED_TOKEN = "{at} spells a stop token in a raw pattern of its own; build the pattern from stop_tokens"
PLANTED_TOKEN_PATTERN = (
    "RE_PLANTED = re.compile(" + RAW_PREFIX + '"^' + stop_tokens.NEEDED + stop_tokens.TOKEN_COLON + '")\n'
)
TOKEN_CONTROL = "control: the token-pattern rule no longer sees a planted raw pattern spelling a stop token"


def parse(files: ListedTextFiles, path: str) -> ast.Module:
    return ast.parse(files.read_text(path))


def imported_modules(tree: ast.AST) -> set[str]:
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names}
    froms = [
        (node.module, node.names)
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module is not None
    ]
    return (
        imported
        | {module for module, _ in froms}
        | {f"{module}.{alias.name}" for module, names in froms for alias in names}
    )


def module_level_names(tree: ast.Module) -> list[str]:
    names = [node.name for node in tree.body if isinstance(node, (ast.FunctionDef, ast.ClassDef))]
    names += [
        target.id
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    ]
    return names


def bound_twice(tree: ast.Module) -> list[str]:
    names = module_level_names(tree)
    return sorted({name for name in names if names.count(name) > ONE_BINDING})


def single_target(statement: ast.Assign) -> str | None:
    only, *more = statement.targets
    return only.id if not more and isinstance(only, ast.Name) else None


def string_constants(tree: ast.AST) -> dict[str, str]:
    body = tree.body if isinstance(tree, ast.Module) else []
    return {
        name: node.value.value
        for node in body
        if isinstance(node, ast.Assign)
        and (name := single_target(node)) is not None
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
    }


def phase_assigned_names(tree: ast.AST) -> set[str | None]:
    constants = string_constants(tree)
    keywords = {
        keyword.arg
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and (
            getattr(node.func, ATTRIBUTE_FIELD, None) == SIMPLE_NAMESPACE
            or getattr(node.func, NAME_FIELD, None) == DICT_BUILDER
        )
        for keyword in node.keywords
    }
    attributes = {
        node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store)
    }
    keys = {
        key.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Dict)
        for key in node.keys
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }
    keys |= {
        constants[key.id]
        for node in ast.walk(tree)
        if isinstance(node, ast.Dict)
        for key in node.keys
        if isinstance(key, ast.Name) and key.id in constants
    }
    return keywords | attributes | keys


def called_name(call: ast.Call) -> str | None:
    return expression_name(call.func)


def names_a_transcript(argument: ast.expr) -> bool:
    if isinstance(argument, ast.Call) and called_name(argument) in PATH_WRAPPERS and argument.args:
        return names_a_transcript(argument.args[PATH_ARGUMENT])
    return isinstance(argument, (ast.Name, ast.Attribute)) and TRANSCRIPT in ast.unparse(argument).lower()


def raw_read(node: ast.Call) -> bool:
    name = called_name(node)
    if name in RAW_CALLS:
        return True
    if name == SEEK:
        return GETSIZE in ast.unparse(node)
    return name in FILE_READS and bool(node.args) and names_a_transcript(node.args[PATH_ARGUMENT])


def raw_readers(tree: ast.AST, module: str) -> set[str]:
    found = set()
    for function in ast.walk(tree):
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        nested = {
            id(node)
            for inner in ast.walk(function)
            if isinstance(inner, (ast.FunctionDef, ast.AsyncFunctionDef)) and inner is not function
            for node in ast.walk(inner)
        }
        if any(isinstance(node, ast.Call) and id(node) not in nested and raw_read(node) for node in ast.walk(function)):
            found.add(READER.format(module=module, function=function.name))
    return found


def line_fold_call(node: ast.Call) -> bool:
    if called_name(node) == transcript_fold.fold_lines.__name__:
        return True
    maker = node.func
    return isinstance(maker, ast.Call) and any(
        expression_name(part) == transcript_fold.fold_lines_with.__name__ for part in (maker.func, *maker.args)
    )


def blank_needle(value: ast.expr) -> bool:
    return isinstance(value, ast.Constant) and (
        value.value is None or (isinstance(value.value, bytes) and not value.value)
    )


def unsearchable_group(value: ast.expr) -> bool:
    if isinstance(value, (ast.Tuple, ast.List)):
        return not value.elts or blank_needle(next(iter(value.elts)))
    return blank_needle(value)


def unsearchable_needles(value: ast.expr) -> bool:
    if isinstance(value, (ast.Tuple, ast.List)):
        return not value.elts or any(unsearchable_group(group) for group in value.elts)
    return isinstance(value, ast.Constant) and value.value is None


def keyword_values(node: ast.Call, name: str) -> list[ast.expr]:
    return [keyword.value for keyword in node.keywords if keyword.arg == name]


def restarted(node: ast.Call) -> bool:
    return bool(keyword_values(node, RESTART_ARGUMENT))


def empty_needle_fold(node: ast.Call) -> bool:
    if called_name(node) != transcript_fold.fold.__name__:
        return False
    handed = keyword_values(node, FOLD_NEEDLES)
    if len(node.args) > FOLD_NEEDLES_INDEX:
        handed.append(node.args[FOLD_NEEDLES_INDEX])
    return any(unsearchable_needles(value) for value in handed)


def groupless_line_fold(node: ast.Call) -> bool:
    if not line_fold_call(node):
        return False
    handed = keyword_values(node, NEEDLE_GROUPS)
    return not handed or any(unsearchable_needles(value) for value in handed)


def needleless_folds(tree: ast.AST, module: str) -> set[str]:
    return {
        AT.format(module=module, line=node.lineno)
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and not restarted(node) and (groupless_line_fold(node) or empty_needle_fold(node))
    }


def uncached_latch_calls(tree: ast.AST, module: str) -> set[str]:
    found = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        name = called_name(node)
        if name is None or name not in LATCH_CACHES:
            continue
        position, keyword = LATCH_CACHES[name]
        if len(node.args) <= position and not any(given.arg == keyword for given in node.keywords):
            found.add(AT.format(module=module, line=node.lineno))
    return found


def own_kind_names(tree: ast.Module) -> list[str]:
    targets = [
        target
        for node in tree.body
        if isinstance(node, (ast.Assign, ast.AnnAssign))
        for target in (node.targets if isinstance(node, ast.Assign) else [node.target])
    ]
    return [target.id for target in targets if isinstance(target, ast.Name) and target.id.endswith(KIND_SUFFIX)]


def module_kinds(modules: Iterable[tuple[types.ModuleType, ast.Module]]) -> dict[str, str]:
    return {
        KIND_NAME.format(module=module.__name__, name=name): value
        for module, tree in modules
        for name in own_kind_names(tree)
        if isinstance(value := getattr(module, name, None), str)
    }


def shared_kinds(kinds: dict[str, str]) -> list[str]:
    by_kind: dict[str, list[str]] = {}
    for name, kind in sorted(kinds.items()):
        by_kind.setdefault(kind, []).append(name)
    return [
        SHARED_KIND.format(names=KIND_JOIN.join(names), kind=kind)
        for kind, names in sorted(by_kind.items())
        if len(names) > ONE_BINDING
    ]


def hook_files(files: ListedTextFiles) -> list[str]:
    return [
        name
        for name in sorted(files.list_dir(HERE))
        if name.endswith(workspace_names.PYTHON_SUFFIX) and name != PACKAGE_INIT
    ]


def hook_module(name: str, imported: Callable[[str], types.ModuleType]) -> types.ModuleType:
    return imported(KIND_NAME.format(module=HOOKS_PACKAGE, name=name.removesuffix(workspace_names.PYTHON_SUFFIX)))


def kind_problems(files: ListedTextFiles, imported: Callable[[str], types.ModuleType]) -> list[str]:
    kinds = module_kinds(
        (hook_module(name, imported), parse(files, os.path.join(HERE, name))) for name in hook_files(files)
    )
    return shared_kinds(kinds) if kinds else [NO_KINDS]


def message_command_problems(files: ListedTextFiles, imported: Callable[[str], types.ModuleType]) -> list[str]:
    texts = list(messages.registered(hook_module(name, imported) for name in hook_files(files)).values())
    if not shell_command_rules.message_commands(texts):
        return [NO_MESSAGE_COMMANDS]
    return [
        REFUSED_MESSAGE_COMMAND.format(command=command)
        for command in shell_command_rules.refused_message_commands(texts)
    ]


def folder_sources(files: ListedTextFiles, folder: str) -> list[tuple[str, ast.Module]]:
    return [
        (name, parse(files, os.path.join(folder, name)))
        for name in sorted(files.list_dir(folder))
        if name.endswith(workspace_names.PYTHON_SUFFIX)
    ]


def hook_sources(files: ListedTextFiles) -> list[tuple[str, ast.Module]]:
    return [(name, tree) for name, tree in folder_sources(files, HERE) if name not in TRANSCRIPT_LAYERS]


def layer_sources(files: ListedTextFiles) -> list[tuple[str, ast.Module]]:
    return [(name, tree) for name, tree in folder_sources(files, HERE) if name in TRANSCRIPT_LAYERS]


def opens(node: ast.AST) -> bool:
    return isinstance(node, ast.Call) and called_name(node) == OpenedFiles.opened.__name__


def layer_openers(layers: list[tuple[str, ast.Module]]) -> set[str]:
    return {
        READER.format(module=name, function=function.name)
        for name, tree in layers
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(opens(node) for node in ast.walk(function))
    }


def layer_open_problems(layers: list[tuple[str, ast.Module]]) -> list[str]:
    one = READER.format(module=ONE_OPEN_MODULE, function=transcript_index.opened_file.__name__)
    openers = layer_openers(layers)
    found = [SECOND_OPEN.format(opener=opener, one=one) for opener in sorted(openers - {one})]
    return found if one in openers else [*found, ONE_OPEN_GONE.format(one=one)]


def layer_readers(sources: list[tuple[str, ast.Module]]) -> set[str]:
    return {
        READER.format(module=name, function=function.name)
        for name, tree in sources
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(isinstance(node, ast.Call) and called_name(node) in LAYER_READS for node in ast.walk(function))
    }


def claims(function: ast.AST) -> bool:
    return any(
        isinstance(node, ast.Call) and called_name(node) == transcript_index.claim.__name__
        for node in ast.walk(function)
    )


def unclaimed_readers(sources: list[tuple[str, ast.Module]]) -> set[str]:
    return {
        READER.format(module=name, function=function.name)
        for name, tree in sources
        for function in ast.walk(tree)
        if isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef))
        and any(isinstance(node, ast.Call) and called_name(node) in LAYER_READS for node in ast.walk(function))
        and not claims(function)
    }


def layer_reader_problems(sources: list[tuple[str, ast.Module]], listed: frozenset[str] = LAYER_READERS) -> list[str]:
    readers = layer_readers(sources)
    found = [UNLISTED_READER.format(reader=reader) for reader in sorted(readers - listed)]
    found += [UNCLAIMED_READER.format(reader=reader) for reader in sorted(unclaimed_readers(sources))]
    return found + [LISTED_READER_GONE.format(reader=reader) for reader in sorted(listed - readers)]


def transcript_read_problems(sources: list[tuple[str, ast.Module]]) -> list[str]:
    readers = {reader for name, tree in sources for reader in raw_readers(tree, name)}
    found = [RAW_READ.format(reader=reader) for reader in sorted(readers)]
    found += [NEEDLELESS_FOLD.format(at=at) for name, tree in sources for at in sorted(needleless_folds(tree, name))]
    found += [UNCACHED_LATCH.format(at=at) for name, tree in sources for at in sorted(uncached_latch_calls(tree, name))]
    return found


def exit_problems(files: SourceFiles, root: str) -> list[str]:
    reached = hook_exit_reach.reached_modules(DISPATCHER_MODULE, root, files)
    if len(reached) < DISPATCHER_AND_A_HOOK:
        return [UNREACHED_EXIT_RULE]
    return [IN_PROCESS_EXIT.format(found) for found in hook_exit_reach.in_process_exits(reached, root, files)]


def swallow_problems(files: ListedTextFiles, folder: str) -> list[str]:
    names = sorted(name for name in files.list_dir(folder) if name.endswith(workspace_names.PYTHON_SUFFIX))
    if not names:
        return [NO_HOOK_MODULES.format(folder=folder)]
    return [
        SWALLOWED.format(at=AT.format(module=name, line=line))
        for name in names
        for line in hook_errors.unrecorded_handlers(files.read_text(os.path.join(folder, name)))
    ]


def hand_rolled_tokens(text: str, module: str) -> list[str]:
    return [
        AT.format(module=module, line=number)
        for number, line in enumerate(text.splitlines(), text_lines.FIRST_LINE)
        if RE_HAND_ROLLED_TOKEN.search(line)
    ]


def token_pattern_problems(files: ListedTextFiles, folder: str) -> list[str]:
    names = sorted(
        name for name in files.list_dir(folder) if name.endswith(workspace_names.PYTHON_SUFFIX) and name != TOKENS_OWNER
    )
    return [
        HAND_ROLLED_TOKEN.format(at=at)
        for name in names
        for at in hand_rolled_tokens(files.read_text(os.path.join(folder, name)), name)
    ]


def builder_called(value: ast.expr) -> str | None:
    if isinstance(value, ast.BoolOp) and isinstance(value.op, ast.Or):
        for part in value.values:
            found = builder_called(part)
            if found:
                return found
        return None
    if not isinstance(value, ast.Call) or not isinstance(value.func, ast.Name):
        return None
    if value.func.id.startswith(BUILDER_PREFIX):
        return value.func.id
    handed = (
        value.args[BUILT_BUILDER_INDEX]
        if value.func.id == adapter_set.built.__name__ and len(value.args) > BUILT_BUILDER_INDEX
        else None
    )
    return handed.id if isinstance(handed, ast.Name) and handed.id.startswith(BUILDER_PREFIX) else None


def top_level_imports(tree: ast.Module) -> set[str]:
    imports: list[ast.stmt] = [node for node in tree.body if isinstance(node, (ast.Import, ast.ImportFrom))]
    return imported_modules(ast.Module(body=imports, type_ignores=[]))


def can_fail(module: str) -> bool:
    adapter = module == ADAPTER_PACKAGE or module.startswith(ADAPTER_PACKAGE + DOT)
    return plain_words.before(module, DOT) not in sys.stdlib_module_names and not adapter


def builder_imports(function: ast.FunctionDef) -> set[str]:
    named = {alias.name for node in ast.walk(function) if isinstance(node, ast.Import) for alias in node.names}
    named |= {
        f"{node.module}{DOT}{alias.name}"
        for node in ast.walk(function)
        if isinstance(node, ast.ImportFrom) and node.module
        for alias in node.names
    }
    return {module for module in named if can_fail(module)}


def called_names(function: ast.FunctionDef) -> set[str]:
    return {
        node.func.id for node in ast.walk(function) if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }


def importing_builders(tree: ast.Module) -> set[str]:
    builders = {
        node.name: node
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith(BUILDER_PREFIX)
    }
    own = top_level_imports(tree)
    importing = {name for name, node in builders.items() if builder_imports(node) - own}
    reached = {name for name, node in builders.items() if called_names(node) & importing} - importing
    while reached:
        importing |= reached
        reached = {name for name, node in builders.items() if called_names(node) & importing} - importing
    return importing


def broad_try(statement: ast.stmt) -> bool:
    return isinstance(statement, ast.Try) and any(hook_errors.broad(handler) for handler in statement.handlers)


def unscoped_bundles(tree: ast.Module, module: str) -> list[str]:
    importing = importing_builders(tree)
    found = []
    for function in ast.walk(tree):
        if not isinstance(function, ast.FunctionDef) or function.name.startswith(BUILDER_PREFIX):
            continue
        for index, statement in enumerate(function.body):
            built = builder_called(statement.value) if isinstance(statement, ast.Assign) else None
            if built in importing and any(broad_try(later) for later in function.body[index + NEXT_STATEMENT :]):
                found.append(UNSCOPED_BUNDLE.format(at=AT.format(module=module, line=statement.lineno), builder=built))
    return found


def bundle_scope_problems(sources: list[tuple[str, ast.Module]]) -> list[str]:
    if not any(importing_builders(tree) for _, tree in sources):
        return [NO_IMPORTING_BUILDER]
    return [problem for name, tree in sources for problem in unscoped_bundles(tree, name)]


def expression_name(function: ast.expr) -> str | None:
    if isinstance(function, ast.Name):
        return function.id
    return function.attr if isinstance(function, ast.Attribute) else None


def registered_messages(tree: ast.Module) -> list[tuple[str, ast.Assign]]:
    return [
        (name, statement)
        for statement in tree.body
        if isinstance(statement, ast.Assign)
        and (name := single_target(statement)) is not None
        and isinstance(statement.value, ast.Call)
        and expression_name(statement.value.func) in MESSAGE_KINDS
    ]


def is_fixed(statement: ast.Assign) -> bool:
    return isinstance(statement.value, ast.Call) and expression_name(statement.value.func) == messages.Fixed.__name__


def read_back_in(text: str) -> list[str]:
    return [read for read in READ_BACK if read.lower() in text.lower()]


def prose_constants(tree: ast.Module) -> set[str]:
    return {
        name
        for statement in tree.body
        if isinstance(statement, ast.Assign)
        and (name := single_target(statement)) is not None
        and isinstance(statement.value, ast.Constant)
        and isinstance(statement.value.value, str)
        and any(character.isalpha() for character in statement.value.value)
    }


def messages_spellings(tree: ast.Module) -> tuple[set[str], set[str]]:
    imports = [node for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)]
    modules = {MESSAGES_MODULE} | {
        alias.asname or alias.name for node in imports for alias in node.names if alias.name == MESSAGES_MODULE
    }
    functions = {
        alias.asname or alias.name
        for node in imports
        if node.module is not None and plain_words.after_last(node.module, DOT) == MESSAGES_MODULE
        for alias in node.names
        if alias.name == messages.text.__name__
    }
    return modules, functions


def is_text_call(function: ast.expr, modules: set[str], functions: set[str]) -> bool:
    if isinstance(function, ast.Name):
        return function.id in functions
    return (
        isinstance(function, ast.Attribute)
        and function.attr == messages.text.__name__
        and isinstance(function.value, ast.Name)
        and function.value.id in modules
    )


def text_calls(tree: ast.Module) -> list[ast.Call]:
    modules, functions = messages_spellings(tree)
    return [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and node.args and is_text_call(node.func, modules, functions)
    ]


def slot_owner(
    value: ast.expr, module: str, aliases: dict[str, str], prose: dict[str, set[str]]
) -> tuple[str, str] | None:
    if isinstance(value, ast.Name):
        return (module, value.id) if value.id in prose.get(module, set()) else None
    if isinstance(value, ast.Attribute) and isinstance(value.value, ast.Name):
        owner = aliases.get(value.value.id)
        if owner is not None and value.attr in prose.get(owner, set()):
            return owner, value.attr
    return None


def unregistered_slots(sources: list[tuple[str, ast.Module]], registered: dict[str, set[str]]) -> list[str]:
    prose = {module.removesuffix(workspace_names.PYTHON_SUFFIX): prose_constants(tree) for module, tree in sources}
    found = []
    for module, tree in sources:
        name = module.removesuffix(workspace_names.PYTHON_SUFFIX)
        aliases = module_aliases(tree)
        for call in text_calls(tree):
            _, *slots = call.args
            for value in [*slots, *(keyword.value for keyword in call.keywords)]:
                owned = slot_owner(value, name, aliases, prose)
                if owned is None:
                    continue
                owner, slot = owned
                if slot not in registered.get(owner, set()):
                    found.append(UNREGISTERED_SLOT.format(at=AT.format(module=module, line=call.lineno), name=slot))
    return found


def literal_text(argument: ast.expr) -> str | None:
    return argument.value if isinstance(argument, ast.Constant) and isinstance(argument.value, str) else None


def message_arguments(statement: ast.Assign) -> tuple[str | None, str | None]:
    call = statement.value
    if not isinstance(call, ast.Call) or len(call.args) != MESSAGE_ARGUMENTS:
        return None, None
    key, text = call.args
    return literal_text(key), literal_text(text)


def loaded_names(tree: ast.Module) -> set[str]:
    return {node.id for node in ast.walk(tree) if isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load)}


def read_attributes(sources: list[tuple[str, ast.Module]]) -> set[str]:
    return {node.attr for _, tree in sources for node in ast.walk(tree) if isinstance(node, ast.Attribute)}


def message_problems(sources: list[tuple[str, ast.Module]]) -> list[str]:
    entries = [
        (module, tree, name, statement) for module, tree in sources for name, statement in registered_messages(tree)
    ]
    if not entries:
        return [NO_MESSAGES]
    attributes = read_attributes(sources)
    keys: dict[str, str] = {}
    found = []
    for module, tree, name, statement in entries:
        at = AT.format(module=module, line=statement.lineno)
        key, text = message_arguments(statement)
        if key is None or text is None:
            found.append(UNREAD_MESSAGE.format(at=at, name=name))
            continue
        expected = messages.module_key(module.removesuffix(workspace_names.PYTHON_SUFFIX), name)
        if key != expected:
            found.append(WRONG_MESSAGE_KEY.format(at=at, name=name, key=key, expected=expected))
        if key in keys:
            found.append(SHARED_MESSAGE_KEY.format(at=at, name=name, key=key, first=keys[key]))
        keys.setdefault(key, at)
        if name not in loaded_names(tree) and name not in attributes:
            found.append(UNUSED_MESSAGE.format(at=at, name=name))
        if not is_fixed(statement):
            found += [READ_BACK_MESSAGE.format(at=at, name=name, text=read) for read in read_back_in(text)]
    registered: dict[str, set[str]] = {}
    for module, _, name, _ in entries:
        registered.setdefault(module.removesuffix(workspace_names.PYTHON_SUFFIX), set()).add(name)
    found += [problem for module, tree in sources for problem in formatted_messages(module, tree, registered)]
    return found + unregistered_slots(sources, registered)


def module_aliases(tree: ast.Module) -> dict[str, str]:
    return {
        alias.asname or alias.name: alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom)
        for alias in node.names
    }


def formatted_name(
    receiver: ast.expr, own: set[str], aliases: dict[str, str], registered: dict[str, set[str]]
) -> str | None:
    if isinstance(receiver, ast.Name) and receiver.id in own:
        return receiver.id
    if isinstance(receiver, ast.Attribute) and isinstance(receiver.value, ast.Name):
        owner = aliases.get(receiver.value.id)
        if owner is not None and receiver.attr in registered.get(owner, set()):
            return receiver.attr
    return None


def formatted_messages(module: str, tree: ast.Module, registered: dict[str, set[str]]) -> list[str]:
    own = registered.get(module.removesuffix(workspace_names.PYTHON_SUFFIX), set())
    aliases = module_aliases(tree)
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        if node.func.attr != FORMAT_METHOD:
            continue
        name = formatted_name(node.func.value, own, aliases, registered)
        if name is not None:
            found.append(FORMATTED_MESSAGE.format(at=AT.format(module=module, line=node.lineno), name=name))
    return found


def problems(files: SourceFiles, imported: Callable[[str], types.ModuleType]) -> list[str]:
    found = [
        IMPORTS_THE_GATE.format(name=name, module=STOP_GATE_MODULE)
        for name in GATE_INDEPENDENT
        if STOP_GATE_MODULE in imported_modules(parse(files, os.path.join(HERE, name)))
    ]
    stop_gate = parse(files, stop_check.__file__)
    found += [BOUND_TWICE.format(name=name) for name in bound_twice(stop_gate)]
    assigned = phase_assigned_names(stop_gate)
    found += [UNASSIGNED_ROW.format(name=name) for name, _ in stop_check.REFUSALS if name not in assigned]
    sources = hook_sources(files)
    readers = sources + folder_sources(files, harness_root.SHARED)
    found += transcript_read_problems(readers)
    found += layer_reader_problems(readers)
    found += layer_open_problems(layer_sources(files))
    found += kind_problems(files, imported)
    found += message_command_problems(files, imported)
    found += exit_problems(files, harness_root.ROOT)
    found += swallow_problems(files, HERE)
    found += token_pattern_problems(files, HERE)
    found += bundle_scope_problems(sources)
    found += message_problems(sources)
    found += control_problems()
    return found


def control_problems() -> list[str]:
    return rule_controls() + source_controls() + layer_controls() + message_controls() + message_command_controls()


def rule_controls() -> list[str]:
    found = []
    planted_import = ast.Module(body=[ast.Import(names=[ast.alias(name=STOP_GATE_MODULE)])], type_ignores=[])
    if STOP_GATE_MODULE not in imported_modules(planted_import):
        found.append(IMPORT_CONTROL)
    if bound_twice(ast.parse(PLANTED_REBINDING)) != [PLANTED_REBOUND]:
        found.append(REBINDING_CONTROL)
    if PLANTED_UNASSIGNED in phase_assigned_names(stop_gate_tree_stub()):
        found.append(UNASSIGNED_CONTROL)
    through_constant = phase_assigned_names(ast.parse(PLANTED_KEYED_SOURCE))
    if PLANTED_KEYED not in through_constant:
        found.append(KEYED_CONTROL)
    if PLANTED_LOOSE in through_constant:
        found.append(LOOSE_CONTROL)
    return found


def source_controls() -> list[str]:
    found = []
    if hook_errors.unrecorded_handlers(PLANTED_SWALLOW) != [PLANTED_SWALLOW_LINE]:
        found.append(SWALLOW_CONTROL)
    if hand_rolled_tokens(PLANTED_TOKEN_PATTERN, PLANTED_MODULE) != [
        AT.format(module=PLANTED_MODULE, line=text_lines.FIRST_LINE)
    ]:
        found.append(TOKEN_CONTROL)
    planted_at = AT.format(module=PLANTED_MODULE, line=PLANTED_UNSCOPED_LINE)
    if unscoped_bundles(ast.parse(PLANTED_UNSCOPED), PLANTED_MODULE) != [
        UNSCOPED_BUNDLE.format(at=planted_at, builder=PLANTED_BUILDER)
    ]:
        found.append(UNSCOPED_CONTROL)
    planted_fold = AT.format(module=PLANTED_MODULE, line=text_lines.FIRST_LINE)
    if needleless_folds(ast.parse(PLANTED_EMPTY_FOLD), PLANTED_MODULE) != {planted_fold}:
        found.append(EMPTY_FOLD_CONTROL)
    if needleless_folds(ast.parse(PLANTED_BLANK_NEEDLE_FOLD), PLANTED_MODULE) != {planted_fold}:
        found.append(BLANK_NEEDLE_CONTROL)
    if needleless_folds(ast.parse(PLANTED_RESTARTED_FOLD), PLANTED_MODULE):
        found.append(RESTARTED_FOLD_CONTROL)
    if len(shared_kinds(module_kinds([planted_kind_module()]))) != ONE_BINDING:
        found.append(SHARED_KIND_CONTROL)
    return found


def layer_controls() -> list[str]:
    found = []
    planted_open = SECOND_OPEN.format(
        opener=READER.format(module=ONE_OPEN_MODULE, function=PLANTED_OPENER),
        one=READER.format(module=ONE_OPEN_MODULE, function=transcript_index.opened_file.__name__),
    )
    if layer_open_problems([(ONE_OPEN_MODULE, ast.parse(PLANTED_OPENS))]) != [planted_open]:
        found.append(SECOND_OPEN_CONTROL)
    planted_reader = READER.format(module=PLANTED_MODULE, function=PLANTED_LAYER_READER)
    if layer_reader_problems([(PLANTED_MODULE, ast.parse(PLANTED_LAYER_READ))], frozenset()) != [
        UNLISTED_READER.format(reader=planted_reader),
        UNCLAIMED_READER.format(reader=planted_reader),
    ]:
        found.append(LAYER_READER_CONTROL)
    if layer_reader_problems([(PLANTED_MODULE, ast.parse(PLANTED_CLAIMED_READ))], frozenset()) != [
        UNLISTED_READER.format(reader=planted_reader)
    ]:
        found.append(CLAIMED_READER_CONTROL)
    return found


def message_command_controls() -> list[str]:
    found = []
    refused = [PLANTED_REFUSED_COMMAND]
    commands = shell_command_rules.message_commands(refused)
    if not commands or shell_command_rules.refused_message_commands(refused) != commands:
        found.append(REFUSED_COMMAND_CONTROL)
    allowed = [PLANTED_ALLOWED_COMMAND]
    if not shell_command_rules.message_commands(allowed) or shell_command_rules.refused_message_commands(allowed):
        found.append(ALLOWED_COMMAND_CONTROL)
    return found


def planted_kind_module() -> tuple[types.ModuleType, ast.Module]:
    planted = types.ModuleType(PLANTED_KIND_MODULE)
    for name in PLANTED_KINDS:
        setattr(planted, name, PLANTED_KIND_VALUE)
    source = text_lines.LINE_END.join(
        PLANTED_KIND_LINE.format(name=name, value=PLANTED_KIND_VALUE) for name in PLANTED_KINDS
    )
    return planted, ast.parse(source)


def message_controls() -> list[str]:
    found = []
    planted_message = AT.format(module=PLANTED_MODULE, line=text_lines.FIRST_LINE)
    expected_message = messages.module_key(
        PLANTED_MODULE.removesuffix(workspace_names.PYTHON_SUFFIX), PLANTED_MESSAGE_NAME
    )
    if message_problems([(PLANTED_MODULE, ast.parse(PLANTED_MESSAGE))]) != [
        WRONG_MESSAGE_KEY.format(
            at=planted_message, name=PLANTED_MESSAGE_NAME, key=PLANTED_MESSAGE_KEY, expected=expected_message
        )
    ]:
        found.append(MESSAGE_CONTROL)
    formatted_at = AT.format(module=PLANTED_MODULE, line=PLANTED_FORMATTED_LINE)
    if message_problems([(PLANTED_MODULE, ast.parse(PLANTED_FORMATTED))]) != [
        FORMATTED_MESSAGE.format(at=formatted_at, name=PLANTED_MESSAGE_NAME)
    ]:
        found.append(FORMAT_CONTROL)
    slot_at = AT.format(module=PLANTED_MODULE, line=PLANTED_SLOT_LINE)
    if message_problems([(PLANTED_MODULE, ast.parse(PLANTED_SLOT))]) != [
        UNREGISTERED_SLOT.format(at=slot_at, name=PLANTED_FRAGMENT)
    ]:
        found.append(SLOT_CONTROL)
    head = next(iter(READ_BACK))
    plain, fixed = (
        ast.parse(PLANTED_READ_BACK.format(name=PLANTED_MESSAGE_NAME, kind=kind, text=head)) for kind in MESSAGE_KINDS
    )
    if message_problems([(PLANTED_MODULE, plain)]) != [
        READ_BACK_MESSAGE.format(at=planted_message, name=PLANTED_MESSAGE_NAME, text=head)
    ] or message_problems([(PLANTED_MODULE, fixed)]):
        found.append(READ_BACK_CONTROL)
    return found


def stop_gate_tree_stub() -> ast.Module:
    return ast.parse(PLANTED_STOP_GATE)
