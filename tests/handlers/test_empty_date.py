"""1 January 1970 is what an empty timestamp reads as: any other date wins over it."""
import struct
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import pytest
from PIL import Image
from PIL.ExifTags import Base as ExifBase
from PIL.PngImagePlugin import PngInfo

from src.handlers.base import BaseHandler
from src.handlers.empty_date import is_empty_date
from src.handlers.exifread_handler import ExifReadHandler
from src.handlers.filename_date_handler import FilenameDateHandler
from src.handlers.jp2_handler import Jp2Handler
from src.handlers.pillow_exif_handler import PillowExifHandler
from src.handlers.registry import HandlerRegistry
from src.handlers.samsung_handler import SamsungHandler
from src.steps.metadata_extractor import MetadataExtractor

REAL = datetime(2021, 5, 6, 7, 8, 9)


@pytest.mark.parametrize("date, empty", [
    (datetime(1970, 1, 1), True),
    (datetime(1970, 1, 1, 2, 0), True),  # zero, read east of UTC
    (datetime(1969, 12, 31, 19, 0), True),  # zero, read west of UTC
    (datetime(1970, 1, 2), False),
    (datetime(1969, 12, 30, 23, 59), False),
    (REAL, False),
])
def test_is_empty_date(date, empty):
    assert is_empty_date(date) is empty


def jpeg(path, taken, edited):
    img = Image.new("RGB", (10, 10))
    exif = img.getexif()
    exif[ExifBase.DateTimeOriginal] = taken
    exif[ExifBase.DateTime] = edited
    img.save(path, exif=exif)
    return path


def extractor(*handlers):
    registry = HandlerRegistry()
    for handler in handlers:
        registry.register(handler)
    return MetadataExtractor(registry)


def test_photo_uses_its_next_date_field(tmp_path):
    photo = jpeg(tmp_path / "a.jpg", "1970:01:01 02:00:00", "2021:05:06 07:08:09")
    assert PillowExifHandler().extract_metadata(photo)["date"] == REAL


def test_png_uses_its_next_text_date(tmp_path):
    info = PngInfo()
    info.add_text("date:create", "1970-01-01T00:00:00+00:00")
    info.add_text("Creation Time", "2021-05-06T07:08:09")
    Image.new("RGB", (10, 10)).save(tmp_path / "a.png", pnginfo=info)
    assert PillowExifHandler().extract_metadata(tmp_path / "a.png")["date"] == REAL


@patch("src.handlers.exifread_handler.exifread.process_file")
def test_raw_photo_uses_its_next_date_field(process_file, tmp_path):
    (tmp_path / "a.tif").write_bytes(b"x")
    process_file.return_value = {
        "EXIF DateTimeOriginal": "1970:01:01 00:00:00",
        "Image DateTime": "2021:05:06 07:08:09",
    }
    assert ExifReadHandler().extract_metadata(tmp_path / "a.tif")["date"] == REAL


def test_jp2_uses_its_next_date_field(tmp_path):
    xmp = (b"<exif:DateTimeOriginal>1970-01-01T00:00:00</exif:DateTimeOriginal>"
           b"<xmp:CreateDate>2021-05-06T07:08:09</xmp:CreateDate>")
    (tmp_path / "a.jp2").write_bytes(struct.pack(">I4s", len(xmp) + 8, b"xml ") + xmp)
    assert Jp2Handler().extract_metadata(tmp_path / "a.jp2")["date"] == REAL


def test_date_in_the_name_wins_over_an_empty_date_in_the_photo(tmp_path):
    photo = jpeg(tmp_path / "IMG_20210506_070809_123.jpg",
                 "1970:01:01 00:00:00", "1970:01:01 00:00:00")
    assert extractor(PillowExifHandler(), FilenameDateHandler()).extract(photo)["date"] == REAL


@pytest.mark.parametrize("name", ["19700101_000000.jpg", "19700101_020000.jpg"])
def test_file_with_only_an_empty_date_has_no_date(name):
    assert "date" not in extractor(SamsungHandler(), FilenameDateHandler()).extract(Path(name))


def test_nothing_else_is_kept_from_a_handler_that_found_an_empty_date():
    class Broken(BaseHandler):
        def supported_extensions(self):
            return ["jpg"]

        def priority(self):
            return 1

        def extract_metadata(self, file_path):
            return {"date": datetime(1970, 1, 1), "subsecond": "77"}

    assert extractor(Broken(), SamsungHandler()).extract(Path("20210506_070809.jpg")) == {"date": REAL}
