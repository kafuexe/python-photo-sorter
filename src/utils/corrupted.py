"""Tell whether a photo or video is corrupted."""
import io
from pathlib import Path

from PIL import Image

# Formats Pillow can decode in full. Others, except those
# below, only count as corrupted when they are blank.
DECODED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".tif", ".tiff"}

CHUNK_SIZE = 1024 * 1024
# Built from boxes that each start with their length, so a cut-off file shows without
# decoding it. The value is the box that such a file cannot be opened without.
BOXED_EXTENSIONS = {
    **dict.fromkeys((".mp4", ".m4v", ".mov", ".3gp", ".3g2"), b"moov"),
    **dict.fromkeys((".heic", ".heif", ".hif"), b"meta"),
}
FIRST_BOXES = {b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip"}

JPEG_START = b"\xff\xd8"
JPEG_END = b"\xff\xd9"
MIN_ZERO_RUN = 512  # a disk sector


def is_blank(path: Path) -> bool:
    """Whether the file is empty or holds nothing but zero bytes."""
    with open(path, "rb") as f:
        while chunk := f.read(CHUNK_SIZE):
            if chunk.strip(b"\0"):
                return False
    return True


def is_corrupted(path: Path) -> bool:
    """Whether the file is blank or, for the formats above, cut off or impossible to decode.

    Raises OSError when the file cannot be read, which says nothing about its content.
    """
    if is_blank(path):
        return True
    if needed := BOXED_EXTENSIONS.get(path.suffix.lower()):
        return _misses_boxes(path, needed)
    if path.suffix.lower() not in DECODED_EXTENSIONS:
        return False
    data = path.read_bytes()
    return _ends_in_zeros(data) or not _decodes(data)


def _misses_boxes(path: Path, needed: bytes) -> bool:
    """Whether the needed box is absent, or it or the content runs past the end."""
    size = path.stat().st_size
    position, found = 0, False
    with open(path, "rb") as f:
        while position + 8 <= size:
            f.seek(position)
            header = f.read(16)
            length, kind = int.from_bytes(header[:4], "big"), header[4:8]
            if position == 0 and kind not in FIRST_BOXES:
                return False  # another format under this name, which says nothing
            if length == 1:
                length = int.from_bytes(header[8:16], "big")
            elif length == 0:
                length = size - position  # up to the end of the file
            if kind in (needed, b"mdat") and position + length > size:
                return True
            found = found or kind == needed
            if length < 8:
                break
            position += length
    return not found


def _ends_in_zeros(data: bytes) -> bool:
    """Whether the rest of a JPEG was never written. Pillow can decode that as grey.

    Some cameras pad a complete JPEG with zeros, after its end marker.
    """
    if not data.startswith(JPEG_START):
        return False
    written = data.rstrip(b"\0")
    return len(data) - len(written) >= MIN_ZERO_RUN and not written.endswith(JPEG_END)


def _decodes(data: bytes) -> bool:
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.load()
    except (MemoryError, Image.DecompressionBombError):
        return True  # too big to check, not broken
    except Exception:  # Pillow's decoders raise many different types
        return False
    return True
