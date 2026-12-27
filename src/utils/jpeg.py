"""Compare the picture inside JPEG files, apart from what is stored about it."""
import re
from pathlib import Path

SUFFIXES = {".jpg", ".jpeg"}

START, END, SCAN, COMMENT = 0xD8, 0xD9, 0xDA, 0xFE
APP_MARKERS = range(0xE0, 0xF0)  # EXIF, XMP, color profile, embedded previews
# In picture data, FF only starts a new part when none of these bytes follows.
NEXT_PART = re.compile(rb"\xff[^\x00\xd0-\xd7\xff]")


def same_picture(first: Path, second: Path) -> bool:
    """Whether two JPEGs hold exactly the same compressed picture.

    Their dates, place, rotation mark, comments and anything after the picture may
    differ. Files that are not complete JPEGs are never the same.
    """
    if not {first.suffix.lower(), second.suffix.lower()} <= SUFFIXES:
        return False
    picture = _picture(first.read_bytes())
    return picture is not None and picture == _picture(second.read_bytes())


def _picture(data: bytes) -> list[bytes] | None:
    """The parts that make up the picture, or None if it is not complete."""
    if data[:2] != bytes((0xFF, START)):
        return None
    parts = []
    position = 2
    while position + 4 <= len(data) or data[position:position + 2] == bytes((0xFF, END)):
        if data[position] != 0xFF:
            return None
        marker = data[position + 1]
        if marker == 0xFF:  # padding
            position += 1
            continue
        if marker == END:
            return parts
        end = position + 2 + int.from_bytes(data[position + 2:position + 4], "big")
        if marker == SCAN:
            following = NEXT_PART.search(data, end)
            if not following:
                return None
            end = following.start()
        if marker not in APP_MARKERS and marker != COMMENT:
            parts.append(data[position:end])
        position = end
    return None
