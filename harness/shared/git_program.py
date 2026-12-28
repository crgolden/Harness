import os
from collections.abc import Callable, Iterable

from harness.shared import git_args, os_names

PROGRAM_FILE = "git.exe"
WRAPPER_FOLDERS = ("cmd", "bin")
PROGRAM_ROOTS = ("ucrt64", "mingw64", "clangarm64")
BIN = "bin"


def behind_wrapper(folders: Iterable[str], is_file: Callable[[str], bool]) -> str | None:
    found = next((folder for folder in folders if folder and is_file(os.path.join(folder, PROGRAM_FILE))), None)
    if found is None:
        return None
    root, name = os.path.split(os.path.normpath(found))
    if name.lower() not in WRAPPER_FOLDERS:
        return None
    programs = [os.path.join(root, each, BIN, PROGRAM_FILE) for each in PROGRAM_ROOTS]
    return next((program for program in programs if is_file(program)), None)


def resolved(search_path: str, is_file: Callable[[str], bool], platform: str = os.name) -> str:
    if platform != os_names.WINDOWS:
        return git_args.GIT
    return behind_wrapper(search_path.split(os.pathsep), is_file) or git_args.GIT


def search_path_for(program: str, search_path: str) -> str:
    folder = os.path.dirname(program)
    if not folder:
        return search_path
    return os.pathsep.join((folder, os.path.join(os.path.dirname(os.path.dirname(folder)), BIN), search_path))
