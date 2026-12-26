"""Find the EXIF block in files that ExifRead does not recognise as a whole."""
import io
from pathlib import Path
from typing import BinaryIO

# Camera files keep their EXIF near the start, before the image data.
HEAD_SIZE = 1024 * 1024

RAF_MAGIC = b"FUJIFILMCCD-RAW"
RAF_PREVIEW_OFFSET = 84  # position of the preview's offset and length, 4 bytes each


def open_exif_source(file_path: Path) -> BinaryIO:
    """Open the file, or the part of it that ExifRead can read. The caller closes it."""
    find = _FINDERS.get(file_path.suffix.lower())
    f = open(file_path, "rb")
    try:
        part = find(f) if find else None
        f.seek(0)
    except BaseException:
        f.close()
        raise
    if part is None:
        return f
    f.close()
    return io.BytesIO(part)


def _heif(f: BinaryIO) -> bytes | None:
    """The file labelled "heic": ExifRead refuses the other HEIF labels cameras write."""
    head = f.read(12)
    if head[4:8] != b"ftyp" or head[8:12] == b"heic":
        return None
    return head[:8] + b"heic" + f.read()


def _cr3(f: BinaryIO) -> bytes | None:
    """Canon's CMT2 box, which holds the Exif tags as a small TIFF file."""
    head = f.read(HEAD_SIZE)
    name = head.find(b"CMT2")
    if name < 4:
        return None
    size = int.from_bytes(head[name - 4:name], "big")
    return head[name + 4:name - 4 + size]


def _raf(f: BinaryIO) -> bytes | None:
    """The JPEG preview in a Fujifilm RAW file."""
    head = f.read(RAF_PREVIEW_OFFSET + 8)
    if not head.startswith(RAF_MAGIC):
        return None
    offset = int.from_bytes(head[RAF_PREVIEW_OFFSET:RAF_PREVIEW_OFFSET + 4], "big")
    size = int.from_bytes(head[RAF_PREVIEW_OFFSET + 4:RAF_PREVIEW_OFFSET + 8], "big")
    f.seek(offset)
    return f.read(size)


def _x3f(f: BinaryIO) -> bytes | None:
    """The JPEG preview in a Sigma RAW file. The oldest models have none with EXIF."""
    head = f.read(HEAD_SIZE)
    exif = head.find(b"Exif\0\0")
    start = head.rfind(b"\xff\xd8\xff", 0, exif) if exif > 0 else -1
    return head[start:] if start >= 0 else None


_FINDERS = {
    ".heic": _heif,
    ".heif": _heif,
    ".hif": _heif,
    ".cr3": _cr3,
    ".raf": _raf,
    ".x3f": _x3f,
}
