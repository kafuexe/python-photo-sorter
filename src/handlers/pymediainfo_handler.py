import logging
from datetime import datetime, timezone
from pathlib import Path

from .base import BaseHandler
from .empty_date import is_empty_date

logger = logging.getLogger(__name__)

# pymediainfo's attribute names, which differ from the labels MediaInfo displays.
# Apple's creation date comes first: it is the time as filmed, with its offset.
# File times are not used: a video with no recording date gets no date.
_DATE_FIELDS = (
    "comapplequicktimecreationdate",
    "tagged_date",
    "encoded_date",
    "recorded_date",  # AVI, MKV; may be a date alone
    "mastered_date",  # AVI (Canon)
)
# MP4 and MOV timestamps count from 1904, so an empty (zero) one can read as this day.
_EMPTY_MP4_DATE = "1904-01-01"


class PyMediaInfoHandler(BaseHandler):
    def __init__(self):
        self._available = False
        try:
            from pymediainfo import MediaInfo

            if MediaInfo.can_parse():
                self._available = True
            else:
                logger.warning(
                    "pymediainfo native library not available; video metadata extraction disabled"
                )
        except ImportError:
            logger.warning(
                "pymediainfo not installed; video metadata extraction disabled"
            )
        except Exception as e:
            logger.warning(
                "pymediainfo initialization failed: %s; video metadata extraction disabled",
                e,
            )

    def supported_extensions(self) -> list[str]:
        return [
            "mp4", "m4v", "mov", "avi", "mkv", "wmv", "flv", "3gp", "3g2", "webm",
            "mts", "m2ts",
        ]

    def priority(self) -> int:
        return 50

    def extract_metadata(self, file_path: Path) -> dict:
        if not self._available:
            return {}

        try:
            from pymediainfo import MediaInfo

            # 0 reads only the headers, which hold the dates.
            media_info = MediaInfo.parse(str(file_path), parse_speed=0)

            for track in media_info.tracks:
                if track.track_type != "General":
                    continue

                for field in _DATE_FIELDS:
                    value = getattr(track, field, None)
                    if value:
                        parsed = self._parse_date(value)
                        if parsed:
                            return {"date": parsed}

            return {}

        except Exception as e:
            logger.debug("Failed to parse media info for %s: %s", file_path, e)
            return {}

    @staticmethod
    def _parse_date(date_str: str) -> datetime | None:
        """Parse a MediaInfo date into local time, or None if it is empty or unreadable.

        MediaInfo marks UTC dates with "UTC" before or after the value, or "Z".
        A date with an offset such as "+0900" (Apple) is already the local time
        where it was filmed, and is kept as it is.
        """
        text = date_str.strip()
        is_utc = text.startswith("UTC ") or text.endswith((" UTC", "Z"))
        text = text.removeprefix("UTC ").strip()[:19].replace("T", " ")
        if text.startswith(_EMPTY_MP4_DATE):
            return None

        for date_format in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                date = datetime.strptime(text, date_format)
                break
            except ValueError:
                continue
        else:
            return None

        if is_empty_date(date):
            return None

        if is_utc:
            try:
                date = date.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
            except (OSError, OverflowError):
                pass  # Windows cannot convert dates before 1970: keep the UTC date.
        return date
