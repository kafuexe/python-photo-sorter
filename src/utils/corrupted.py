"""Tell whether a photo or video is corrupted."""
import io
from pathlib import Path

from PIL import Image

# Formats Pillow can decode in full. Others only count as corrupted when they are blank.
DECODED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".avif", ".tif", ".tiff"}

CHUNK_SIZE = 1024 * 1024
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
    """Whether the file is blank or, for the formats above, cannot be decoded.

    Raises OSError when the file cannot be read, which says nothing about its content.
    """
    if is_blank(path):
        return True
    if path.suffix.lower() not in DECODED_EXTENSIONS:
        return False
    data = path.read_bytes()
    return _ends_in_zeros(data) or not _decodes(data)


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
