"""List the files below a folder quickly, also on slow drives."""
import logging
import os
from pathlib import Path
from typing import Callable, Iterator

logger = logging.getLogger(__name__)


def list_files(root: Path, suffixes: set[str],
               is_cancelled: Callable[[], bool] = lambda: False,
               on_folder: Callable[[float], None] = lambda _: None,
               only_empty: bool = False) -> Iterator[Path]:
    """Yield the files at any depth whose suffix, in lower case, is in suffixes.

    The system reports a file's type along with its name. Using that saves a request to
    the drive for every file, which rglob() with is_file() does make.
    A folder that cannot be read is logged and left out. With only_empty, files that hold
    any data are left out too; on Windows their size comes with their name.

    on_folder is called after each folder with the fraction that is done, from 0 to 1.
    The number of folders is not known ahead, so each folder counts for an equal part of
    the one it is in.
    """
    folders = [(str(root), 1.0)]  # with the part of the whole that each stands for
    done = 0.0
    while folders:
        folder, part = folders.pop()
        subfolders = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if is_cancelled():
                        return
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not _leads_back(entry):
                                subfolders.append(entry.path)
                        elif os.path.splitext(entry.name)[1].lower() in suffixes and entry.is_file():
                            if not only_empty or _is_empty(entry):
                                yield Path(entry.path)
                    except OSError as e:
                        logger.warning("Left out %s: %s", entry.path, e)
        except OSError as e:
            logger.warning("Could not list %s: %s", folder, e)
        part /= len(subfolders) + 1
        folders += [(subfolder, part) for subfolder in subfolders]
        done += part
        on_folder(done if folders else 1.0)


def _is_empty(entry: os.DirEntry) -> bool:
    # The size in a Windows folder listing can be out of date, so ask the file itself.
    return entry.stat().st_size == 0 and os.stat(entry.path).st_size == 0


def _leads_back(entry: os.DirEntry) -> bool:
    """Whether this is a Windows junction to a folder it is in, which would never end."""
    if not entry.is_junction():
        return False
    return Path(os.path.realpath(entry.path)) in Path(os.path.realpath(os.path.dirname(entry.path)),
                                                      entry.name).parents
