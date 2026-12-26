import pytest

from src.handlers.exifread_handler import ExifReadHandler
from src.handlers.jp2_handler import Jp2Handler


@pytest.mark.parametrize("ext", ["cr3", "raf", "x3f", "hif", "heif", "heic"])
@pytest.mark.parametrize("content", [
    b"", b"CMT2", b"FUJIFILMCCD-RAW", b"Exif\0\0", b"\0\0\0\x18ftypheix", b"not a photo" * 50,
])
def test_broken_photo_gives_no_date(tmp_path, ext, content):
    path = tmp_path / f"broken.{ext}"
    path.write_bytes(content)
    assert ExifReadHandler().extract_metadata(path) == {}


@pytest.mark.parametrize("content", [
    b"", b"\0\0\0\0", b"\0\0\0\0uuid", b"\0\0\0\x04xml ", b"\0\0\0\x01xml \0\0",
    b"\0\0\0\x40xml <xmp:CreateDate>2008-99-99T00:00:00</xmp:CreateDate>",
])
def test_broken_jp2_gives_no_date(tmp_path, content):
    path = tmp_path / "broken.jp2"
    path.write_bytes(content)
    assert Jp2Handler().extract_metadata(path) == {}


def test_jp2_prefers_the_time_taken(tmp_path):
    xmp = (b'<x xmp:CreateDate="2020-01-02T03:04:05" '
           b'exif:DateTimeOriginal="2019-05-06T07:08:09+02:00"/>')
    path = tmp_path / "photo.jp2"
    path.write_bytes((len(xmp) + 8).to_bytes(4, "big") + b"xml " + xmp)
    assert str(Jp2Handler().extract_metadata(path)["date"]) == "2019-05-06 07:08:09"
