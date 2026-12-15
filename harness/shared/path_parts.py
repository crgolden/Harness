import os


def stem(path: str) -> str:
    name, _ = os.path.splitext(os.path.basename(path))
    return name


def extension(path: str) -> str:
    _, found = os.path.splitext(path)
    return found


def without_extension(path: str) -> str:
    kept, _ = os.path.splitext(path)
    return kept
