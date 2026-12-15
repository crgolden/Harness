import os
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Protocol

from harness.ports import ErrorRecorder, LogAppends

HOOK_ERRORS_LOG = "hook-errors-{}.log"
ENTRY_HEAD = "{at} pid {pid} caught at {caught}: {summary}\n"
ENTRY = ENTRY_HEAD + "{trace}\n\n"
NOT_LOGGED = "{summary} (not logged to {path}: {why})"
SUMMARY = "{kind}: {message}"
CAUGHT_AT = "{file}:{line} in {name}"

Y_M_D = "%Y-%m-%d"

if TYPE_CHECKING:
    import ast

FOLDER = "hook-errors"
CALLER_DEPTH = 1
HANDLER_DEPTH = 2
BROAD = ("Exception", "BaseException")
ROOT_VARIABLE = "HARNESS_HOOK_ERRORS_ROOT"


def log_root_in(environ: Mapping[str, str], account_root: str) -> str:
    return environ.get(ROOT_VARIABLE) or account_root


def log_path(now: datetime | None, root: str) -> str:
    moment = now or datetime.now(UTC)
    return os.path.join(root, FOLDER, HOOK_ERRORS_LOG.format(moment.strftime(Y_M_D)))


def summary(error: BaseException) -> str:
    message = str(error)
    return SUMMARY.format(kind=type(error).__name__, message=message) if message else type(error).__name__


def caught_at(error: BaseException, depth: int = HANDLER_DEPTH) -> str:
    import traceback

    frames = traceback.extract_tb(error.__traceback__) if error.__traceback__ else []
    if frames:
        frame = next(iter(frames))
    else:
        caller = sys._getframe(depth)
        frame = traceback.FrameSummary(caller.f_code.co_filename, caller.f_lineno, caller.f_code.co_name)
    return CAUGHT_AT.format(file=os.path.basename(frame.filename), line=frame.lineno, name=frame.name)


@dataclass(frozen=True)
class Occasion:
    moment: datetime
    pid: int
    caught: str


def entry(error: BaseException, occasion: Occasion) -> str:
    import traceback

    return ENTRY.format(
        at=occasion.moment.isoformat(),
        pid=occasion.pid,
        caught=occasion.caught,
        summary=summary(error),
        trace="".join(traceback.format_exception(type(error), error, error.__traceback__)).rstrip(),
    )


def record_with(error: BaseException, files: LogAppends, root: str, occasion: Occasion) -> str:
    path = log_path(occasion.moment, root)
    try:
        files.make_dirs(os.path.dirname(path))
        files.append_text(path, entry(error, occasion))
    except OSError as failure:
        return NOT_LOGGED.format(summary=summary(error), path=path, why=summary(failure))
    return summary(error)


class Recording(Protocol):
    @property
    def record(self) -> ErrorRecorder: ...


def record_through(bundle: Recording, error: Exception) -> None:
    bundle.record(error)


def broad(handler: ast.ExceptHandler) -> bool:
    import ast

    if handler.type is None:
        return True
    names = handler.type.elts if isinstance(handler.type, ast.Tuple) else [handler.type]
    return any(isinstance(name, ast.Name) and name.id in BROAD for name in names)


def surfaces(handler: ast.ExceptHandler) -> bool:
    import ast

    return bool(handler.name) and any(
        isinstance(node, ast.Name) and node.id == handler.name
        for node in ast.walk(ast.Module(body=handler.body, type_ignores=[]))
    )


def reraises(handler: ast.ExceptHandler) -> bool:
    import ast

    return any(isinstance(node, ast.Raise) for node in ast.walk(ast.Module(body=handler.body, type_ignores=[])))


def unrecorded_handlers(text: str) -> list[int]:
    import ast

    return sorted(
        node.lineno
        for node in ast.walk(ast.parse(text))
        if isinstance(node, ast.ExceptHandler) and broad(node) and not surfaces(node) and not reraises(node)
    )
