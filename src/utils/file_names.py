import os
from itertools import count
from pathlib import Path
from typing import Iterator


COMPARE_SIZE = 4 * 1024 * 1024
EDGE_SIZE = 64 * 1024


def numbered_names(path: Path) -> Iterator[Path]:
    """Yield photo.jpg, photo (2).jpg, photo (3).jpg, and so on."""
    yield path
    for number in count(2):
        yield path.with_name(f"{path.stem} ({number}){path.suffix}")


def same_content(first: Path, second: Path) -> bool:
    """Whether two files hold the same bytes."""
    with open(first, "rb") as a, open(second, "rb") as b:
        if _size(a) != _size(b):
            return False
        # A hard disk has to move between the files for every part, so the parts are large.
        while part := a.read(COMPARE_SIZE):
            if part != b.read(COMPARE_SIZE):
                return False
        return True


def looks_same(first: Path, second: Path) -> bool:
    """Whether two files have the same size, beginning and end.

    Much faster than same_content for large files, and right in practice: photos and
    videos that differ do so there. Use it where a wrong answer does no harm.
    """
    with open(first, "rb") as a, open(second, "rb") as b:
        size = _size(a)
        if size != _size(b):
            return False
        for position in (max(0, size - EDGE_SIZE), 0):
            a.seek(position)
            b.seek(position)
            if a.read(EDGE_SIZE) != b.read(EDGE_SIZE):
                return False
        return True


def _size(file) -> int:
    return os.fstat(file.fileno()).st_size
