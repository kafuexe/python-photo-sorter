import io
import logging
import struct
import zlib
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from PIL import ExifTags, Image

from .base import BaseHandler
from .empty_date import is_empty_date

logger = logging.getLogger(__name__)


EXIF_DATE_FORMAT = "%Y:%m:%d %H:%M:%S"

EXIF_DATE_TAGS = [
    (36867, 37521),  # (DateTimeOriginal, SubsecTimeOriginal)
    (36868, 37522),  # (DateTimeDigitized, SubsecTimeDigitized)
    (306, 37520),    # (DateTime, SubsecTime)
]

# PNG text keys that hold when the image was made: ImageMagick's, then the PNG standard's.
PNG_DATE_KEYS = ("date:create", "Creation Time")

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_METADATA_CHUNKS = {b"tEXt", b"zTXt", b"iTXt", b"eXIf"}


class PillowExifHandler(BaseHandler):
    def supported_extensions(self) -> list[str]:
        return ["jpg", "jpeg", "png", "webp", "avif"]

    def priority(self) -> int:
        return 10

    def extract_metadata(self, file_path: Path) -> dict:
        try:
            with Image.open(file_path) as img:
                is_png = img.format == "PNG"
                if not is_png or "exif" in img.info:
                    metadata = self._exif_date(img.getexif())
                    if metadata or not is_png:
                        return metadata
            # Pillow decodes a whole PNG to look for metadata after the pixels.
            with Image.open(self._png_without_pixels(file_path)) as img:
                metadata = self._exif_date(img.getexif())
                if not metadata:
                    metadata = self._png_text_date(img)
        except Exception:
            logger.debug("Failed to read EXIF from %s", file_path.name)
            return {}

        return metadata

    @staticmethod
    def _exif_date(exif) -> dict:
        # Cameras keep the time taken in the Exif sub-IFD; IFD0 holds the time last edited.
        sub_ifd = exif.get_ifd(ExifTags.IFD.Exif)

        for date_tag, subsec_tag in EXIF_DATE_TAGS:
            dat = sub_ifd.get(date_tag, exif.get(date_tag))
            sub = sub_ifd.get(subsec_tag, exif.get(subsec_tag, 0))

            dat = dat[0] if isinstance(dat, tuple) else dat
            sub = sub[0] if isinstance(sub, tuple) else sub

            if dat and str(dat).strip():
                try:
                    date_str = str(dat).strip()[:19]
                    date = datetime.strptime(date_str, EXIF_DATE_FORMAT)
                except ValueError:
                    continue
                if is_empty_date(date):
                    continue
                metadata = {"date": date}
                if sub:
                    metadata["subsecond"] = str(sub)
                return metadata

        return {}

    @staticmethod
    def _png_without_pixels(file_path: Path) -> io.BytesIO | Path:
        """A one-pixel PNG with the file's metadata, read by skipping its image data."""
        def chunk(kind: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))

        png = io.BytesIO()
        png.write(PNG_SIGNATURE)
        png.write(chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)))

        with open(file_path, "rb") as f:
            size = f.seek(0, io.SEEK_END)
            f.seek(len(PNG_SIGNATURE))
            while len(header := f.read(8)) == 8:
                length, kind = struct.unpack(">I4s", header)
                end = f.tell() + length + 4  # the data, then its checksum
                if end > size:
                    return file_path  # Cut off: only decoding tells if it can be read.
                if kind == b"IEND":
                    break
                if kind in PNG_METADATA_CHUNKS:
                    png.write(header + f.read(length + 4))
                f.seek(end)

        png.write(chunk(b"IDAT", zlib.compress(b"\0\0")))
        png.write(chunk(b"IEND", b""))
        png.seek(0)
        return png

    @staticmethod
    def _png_text_date(img) -> dict:
        img.load()  # text chunks after the image data are only read with it
        for key in PNG_DATE_KEYS:
            value = img.info.get(key)
            if not isinstance(value, str):
                continue
            value = value.strip()
            for parse in (datetime.fromisoformat, parsedate_to_datetime):
                try:
                    # A date with an offset is kept as written, like Apple video dates.
                    date = parse(value).replace(tzinfo=None)
                except (ValueError, TypeError, IndexError):
                    continue
                if not is_empty_date(date):
                    return {"date": date}
        return {}
