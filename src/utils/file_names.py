import filecmp
from itertools import count
from pathlib import Path
from typing import Iterator


def numbered_names(path: Path) -> Iterator[Path]:
    """Yield photo.jpg, photo (2).jpg, photo (3).jpg, and so on."""
    yield path
    for number in count(2):
        yield path.with_name(f"{path.stem} ({number}){path.suffix}")


def same_content(first: Path, second: Path) -> bool:
    return filecmp.cmp(first, second, shallow=False)
