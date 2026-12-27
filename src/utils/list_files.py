"""List the files below a folder quickly, also on slow drives."""
import logging
import os
from pathlib import Path
from typing import Callable, Iterator

logger = logging.getLogger(__name__)


def list_files(root: Path, suffixes: set[str],
               is_cancelled: Callable[[], bool] = lambda: False) -> Iterator[Path]:
    """Yield the files at any depth whose suffix, in lower case, is in suffixes.

    The system reports a file's type along with its name. Using that saves a request to
    the drive for every file, which rglob() with is_file() does make.
    A folder that cannot be read is logged and left out.
    """
    folders = [str(root)]
    while folders:
        folder = folders.pop()
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if is_cancelled():
                        return
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if not _leads_back(entry):
                                folders.append(entry.path)
                        elif os.path.splitext(entry.name)[1].lower() in suffixes and entry.is_file():
                            yield Path(entry.path)
                    except OSError as e:
                        logger.warning("Left out %s: %s", entry.path, e)
        except OSError as e:
            logger.warning("Could not list %s: %s", folder, e)


def _leads_back(entry: os.DirEntry) -> bool:
    """Whether this is a Windows junction to a folder it is in, which would never end."""
    if not entry.is_junction():
        return False
    return Path(os.path.realpath(entry.path)) in Path(os.path.realpath(os.path.dirname(entry.path)),
                                                      entry.name).parents
