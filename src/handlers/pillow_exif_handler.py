import logging
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

from PIL import ExifTags, Image

from .base import BaseHandler

logger = logging.getLogger(__name__)


EXIF_DATE_FORMAT = "%Y:%m:%d %H:%M:%S"

EXIF_DATE_TAGS = [
    (36867, 37521),  # (DateTimeOriginal, SubsecTimeOriginal)
    (36868, 37522),  # (DateTimeDigitized, SubsecTimeDigitized)
    (306, 37520),    # (DateTime, SubsecTime)
]

# PNG text keys that hold when the image was made: ImageMagick's, then the PNG standard's.
PNG_DATE_KEYS = ("date:create", "Creation Time")


class PillowExifHandler(BaseHandler):
    def supported_extensions(self) -> list[str]:
        return ["jpg", "jpeg", "png", "webp"]

    def priority(self) -> int:
        return 10

    def extract_metadata(self, file_path: Path) -> dict:
        try:
            with Image.open(file_path) as img:
                metadata = self._exif_date(img.getexif())
                if not metadata and img.format == "PNG":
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
                    metadata = {"date": datetime.strptime(date_str, EXIF_DATE_FORMAT)}
                    if sub:
                        metadata["subsecond"] = str(sub)
                    return metadata
                except ValueError:
                    continue

        return {}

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
                    return {"date": parse(value).replace(tzinfo=None)}
                except (ValueError, TypeError, IndexError):
                    continue
        return {}
