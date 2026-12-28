"""Copy and move files so that a photo is never lost or left half written."""
import logging
import os
import shutil
import stat
import time
import zlib
from pathlib import Path

logger = logging.getLogger(__name__)

CHUNK_SIZE = 1024 * 1024
PARTIAL_SUFFIX = ".photosorter-part"

# On Windows an antivirus or a search indexer often opens a new file for a moment, and
# then nobody can rename or remove it: access denied, sharing violation, lock violation.
IN_USE_ERRORS = {5, 32, 33}
RETRY_DELAYS = (0.05, 0.1, 0.2, 0.4, 0.8, 1.5)  # seconds, about 3 in all


class CopyCheckError(OSError):
    """The copy does not hold the same bytes as the original."""


def copy_file(source: Path, dest: Path) -> None:
    """Copy source to dest, check the copy, and only then give it its name.

    When anything fails, dest is left as it was.
    """
    _checked_copy(source, dest, flush=False)


def move_file(source: Path, dest: Path) -> None:
    """Copy source to dest, check the copy, and only then remove source.

    When anything fails, source stays where it is and there is no file at dest.
    """
    _checked_copy(source, dest, flush=True)
    try:
        _remove(source)
    except OSError:
        if source.exists():
            _remove(dest)
        raise


def move_over(source: Path, dest: Path) -> None:
    """Like move_file, but dest holds a file to replace.

    If source cannot be removed, the checked copy stays at dest, because the file that
    was there is gone.
    """
    _checked_copy(source, dest, flush=True)
    _remove(source)


def _checked_copy(source: Path, dest: Path, flush: bool) -> None:
    partial = dest.with_name(dest.name + PARTIAL_SUFFIX)
    try:
        written = _write_copy(source, partial, flush)
        if _when_free(_size_and_checksum, partial) != written:
            raise CopyCheckError(f"The copy of {source.name} did not match the original")
        _when_free(shutil.copystat, source, partial)
        _when_free(os.replace, partial, dest)
    except BaseException:
        try:
            if partial.exists():
                _remove(partial)
        except OSError as e:  # must not hide why the copy failed
            logger.warning("Could not remove the unfinished copy %s: %s", partial, e)
        raise


def _write_copy(source: Path, partial: Path, flush: bool) -> tuple[int, int]:
    """Returns the size and checksum of what was read, so source is read only once.

    flush waits until the drive has the data. A move needs that before it removes the
    source, or a power cut could lose both.
    """
    size = checksum = 0
    with open(source, "rb") as original, open(partial, "wb") as copy:
        while chunk := original.read(CHUNK_SIZE):
            copy.write(chunk)
            size += len(chunk)
            checksum = zlib.crc32(chunk, checksum)
        if flush:
            copy.flush()
            os.fsync(copy.fileno())
        expected = os.fstat(original.fileno()).st_size
    if size != expected:
        raise CopyCheckError(f"Only {size} of {expected} bytes of {source.name} could be read")
    return size, checksum


def _size_and_checksum(path: Path) -> tuple[int, int]:
    size = checksum = 0
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            size += len(chunk)
            checksum = zlib.crc32(chunk, checksum)
    return size, checksum


def _when_free(action, *args):
    """Do something with a file, trying again for a moment while another program has it open."""
    for delay in RETRY_DELAYS:
        try:
            return action(*args)
        except OSError as e:
            if getattr(e, "winerror", None) not in IN_USE_ERRORS:
                raise
            time.sleep(delay)
    return action(*args)


def _remove(path: Path) -> None:
    _when_free(_remove_once, path)


def _remove_once(path: Path) -> None:
    try:
        path.unlink()
    except PermissionError:
        # Windows can move a read-only file but does not delete one.
        mode = path.stat().st_mode
        if mode & stat.S_IWRITE:
            raise
        path.chmod(mode | stat.S_IWRITE)
        try:
            path.unlink()
        except OSError:
            path.chmod(mode)
            raise
