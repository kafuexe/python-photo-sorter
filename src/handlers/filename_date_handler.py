import logging
import re
from datetime import datetime
from pathlib import Path

from .base import BaseHandler

logger = logging.getLogger(__name__)

# A full date and time anywhere in the name, with or without milliseconds:
# 2020-01-24-114834968, IMG_20230214_102801_362, Screenshot_20170125_205312,
# lv_0_20220108141933, 20170506_124402A
_DATE_TIME_RE = re.compile(
    r"(?<!\d)(20\d{2})(-?)(\d{2})\2(\d{2})[-_ ]?(\d{2})(\d{2})(\d{2})(?:\d{3})?(?!\d)",
    re.ASCII,
)
# WhatsApp on a computer: WhatsApp Image 2024-06-03 at 1.58.39 PM
_WHATSAPP_RE = re.compile(
    r"^WhatsApp \w+ (\d{4})-(\d{2})-(\d{2}) at (\d{1,2})\.(\d{2})\.(\d{2})(?:\s([AP]M))?",
    re.IGNORECASE,
)
# Unix time in milliseconds: 1485522944263
_UNIX_MS_RE = re.compile(r"^\d{13}$", re.ASCII)
_FIRST_UNIX_YEAR = 2005


class FilenameDateHandler(BaseHandler):
    """Reads common date formats from the name of a file that has no other date."""

    def supported_extensions(self) -> list[str]:
        return ["*"]

    def priority(self) -> int:
        return 60  # after every handler that reads the file itself

    def extract_metadata(self, file_path: Path) -> dict:
        try:
            date = _read_date(file_path.stem)
        except (ValueError, OSError, OverflowError):
            logger.debug("Invalid date in filename: %s", file_path.name)
            return {}
        return {"date": date} if date else {}


def _read_date(name: str) -> datetime | None:
    if match := _WHATSAPP_RE.match(name):
        *numbers, half = match.groups()
        year, month, day, hour, minute, second = map(int, numbers)
        if half:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if half.upper() == "PM" else 0)
        return datetime(year, month, day, hour, minute, second)

    if match := _DATE_TIME_RE.search(name):
        year, _, *rest = match.groups()
        return datetime(int(year), *map(int, rest))

    if _UNIX_MS_RE.match(name):
        date = datetime.fromtimestamp(int(name) // 1000)
        if _FIRST_UNIX_YEAR <= date.year and date <= datetime.now():
            return date

    return None
