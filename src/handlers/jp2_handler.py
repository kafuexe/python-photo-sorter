import logging
import re
from datetime import datetime
from pathlib import Path

from .base import BaseHandler
from .empty_date import is_empty_date

logger = logging.getLogger(__name__)

# The time taken first, then the time the file was made.
_XMP_DATE_TAGS = (b"exif:DateTimeOriginal", b"photoshop:DateCreated", b"xmp:CreateDate")
_METADATA_BOXES = (b"xml ", b"uuid")


class Jp2Handler(BaseHandler):
    """JPEG 2000 dates, which are kept as XMP text."""

    def supported_extensions(self) -> list[str]:
        return ["jp2"]

    def priority(self) -> int:
        return 10

    def extract_metadata(self, file_path: Path) -> dict:
        try:
            xmp = self._metadata_text(file_path)
        except OSError:
            logger.debug("Failed to read %s", file_path.name)
            return {}

        for tag in _XMP_DATE_TAGS:
            match = re.search(tag + rb"\s*(?:>|=\s*[\"'])\s*([0-9T:-]{10,19})", xmp)
            if match:
                try:
                    # A date with an offset is kept as written, like Apple video dates.
                    date = datetime.fromisoformat(match[1].decode())
                except ValueError:
                    continue
                if not is_empty_date(date):
                    return {"date": date}
        return {}

    @staticmethod
    def _metadata_text(file_path: Path) -> bytes:
        """The file's metadata boxes, read by skipping its image data."""
        text = b""
        with open(file_path, "rb") as f:
            end = f.seek(0, 2)
            start = 0
            while start + 8 <= end:
                f.seek(start)
                size, kind = int.from_bytes(f.read(4), "big"), f.read(4)
                header = 8
                if size == 1:  # the real size follows as 8 bytes
                    size, header = int.from_bytes(f.read(8), "big"), 16
                elif size == 0:  # the box runs to the end of the file
                    size = end - start
                if size < header:
                    break
                if kind in _METADATA_BOXES:
                    text += f.read(size - header)
                start += size
        return text
