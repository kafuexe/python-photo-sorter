from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image
from PIL.ExifTags import Base as ExifBase
from PIL.PngImagePlugin import PngImageFile, PngInfo

from src.handlers.pillow_exif_handler import PillowExifHandler


@pytest.fixture
def handler():
    return PillowExifHandler()


@pytest.fixture
def image_with_exif(tmp_path):
    """Create a JPEG with a given EXIF DateTimeOriginal."""
    def _create(filename="photo.jpg", date_str="2024:06:15 14:30:00"):
        path = tmp_path / filename
        img = Image.new("RGB", (10, 10))
        exif = img.getexif()
        exif[ExifBase.DateTimeOriginal] = date_str
        img.save(path, exif=exif)
        return path
    return _create


@pytest.fixture
def image_without_exif(tmp_path):
    def _create(filename="noexif.jpg"):
        path = tmp_path / filename
        Image.new("RGB", (10, 10)).save(path)
        return path
    return _create


class TestPillowExifHandlerConfig:
    def test_supports_common_image_formats(self, handler):
        exts = handler.supported_extensions()
        assert set(exts) >= {"jpg", "jpeg", "png", "webp"}

    def test_priority_is_fast_native(self, handler):
        assert handler.priority() == 10


class TestPillowExifExtraction:
    @pytest.mark.parametrize("date_str, expected", [
        ("2024:06:15 14:30:00", datetime(2024, 6, 15, 14, 30, 0)),
        ("2020:01:01 00:00:00", datetime(2020, 1, 1, 0, 0, 0)),
        ("2019:12:31 23:59:59", datetime(2019, 12, 31, 23, 59, 59)),
    ])
    def test_extracts_date_from_exif(self, handler, image_with_exif, date_str, expected):
        path = image_with_exif(date_str=date_str)
        result = handler.extract_metadata(path)
        assert result["date"] == expected


class TestPillowExifFailures:
    @pytest.mark.parametrize("scenario, setup", [
        ("no_exif", "no_exif"),
        ("corrupt_file", "corrupt"),
        ("nonexistent_file", "missing"),
    ])
    def test_returns_empty_on_failure(self, handler, tmp_path, scenario, setup):
        if setup == "no_exif":
            path = tmp_path / "noexif.jpg"
            Image.new("RGB", (10, 10)).save(path)
        elif setup == "corrupt":
            path = tmp_path / "corrupt.jpg"
            path.write_bytes(b"not an image")
        else:
            path = tmp_path / "missing.jpg"

        assert handler.extract_metadata(path) == {}


class TestPillowExifTagFallback:
    def test_falls_back_to_DateTime_when_original_missing(self, handler, tmp_path):
        """When DateTimeOriginal is absent, handler should try DateTime (tag 306)."""
        img = Image.new("RGB", (10, 10))
        exif = img.getexif()
        # Tag 306 = DateTime (third fallback)
        exif[306] = "2022:07:04 12:00:00"
        path = tmp_path / "fallback.jpg"
        img.save(path, exif=exif)

        result = handler.extract_metadata(path)
        assert result["date"] == datetime(2022, 7, 4, 12, 0, 0)

    def test_subsecond_extracted_alongside_date(self, handler, tmp_path):
        img = Image.new("RGB", (10, 10))
        exif = img.getexif()
        exif[ExifBase.DateTimeOriginal] = "2024:06:15 14:30:00"
        exif[37521] = "456"  # SubsecTimeOriginal
        path = tmp_path / "subsec.jpg"
        img.save(path, exif=exif)

        result = handler.extract_metadata(path)
        assert result["date"] == datetime(2024, 6, 15, 14, 30, 0)
        assert result["subsecond"] == "456"

    def test_empty_date_string_skipped(self, handler, tmp_path):
        img = Image.new("RGB", (10, 10))
        exif = img.getexif()
        exif[ExifBase.DateTimeOriginal] = "   "
        path = tmp_path / "empty_date.jpg"
        img.save(path, exif=exif)

        result = handler.extract_metadata(path)
        assert result == {}


class TestPngWithoutDecoding:
    """Dates are found without decoding the pixels, which is slow for large images."""

    @pytest.fixture(autouse=True)
    def count_decoded_pixels(self, monkeypatch):
        self.decoded = 0
        load = PngImageFile.load

        def counting_load(img):
            self.decoded = max(self.decoded, img.width * img.height)
            return load(img)

        monkeypatch.setattr(PngImageFile, "load", counting_load)

    @staticmethod
    def _save(path, **options):
        Image.new("RGB", (400, 300), "red").save(path, **options)
        return path

    @staticmethod
    def _move_chunk_to_end(path, kind):
        """Put a chunk after the image data, where some programs write it."""
        data = path.read_bytes()
        start = data.index(kind) - 4
        end = start + 12 + int.from_bytes(data[start:start + 4], "big")
        iend = data.index(b"IEND") - 4
        path.write_bytes(data[:start] + data[end:iend] + data[start:end] + data[iend:])

    def test_png_without_date(self, handler, tmp_path):
        path = self._save(tmp_path / "shot.png")
        assert handler.extract_metadata(path) == {}
        assert self.decoded <= 1

    @pytest.mark.parametrize("after_pixels", [False, True])
    @pytest.mark.parametrize("compressed", [False, True])
    def test_text_date(self, handler, tmp_path, after_pixels, compressed):
        info = PngInfo()
        info.add_text("Creation Time", "2021-03-04T05:06:07", zip=compressed)
        path = self._save(tmp_path / "text.png", pnginfo=info)
        if after_pixels:
            self._move_chunk_to_end(path, b"zTXt" if compressed else b"tEXt")

        assert handler.extract_metadata(path) == {"date": datetime(2021, 3, 4, 5, 6, 7)}
        assert self.decoded <= 1

    @pytest.mark.parametrize("after_pixels", [False, True])
    def test_exif_date(self, handler, tmp_path, after_pixels):
        exif = Image.Exif()
        exif[306] = "2020:01:02 03:04:05"
        path = self._save(tmp_path / "exif.png", exif=exif)
        if after_pixels:
            self._move_chunk_to_end(path, b"eXIf")

        assert handler.extract_metadata(path) == {"date": datetime(2020, 1, 2, 3, 4, 5)}
        assert self.decoded <= 1

    def test_file_missing_only_its_last_bytes_keeps_its_date(self, handler, tmp_path):
        info = PngInfo()
        info.add_text("Creation Time", "2021-03-04T05:06:07")
        path = self._save(tmp_path / "cut.png", pnginfo=info)
        path.write_bytes(path.read_bytes()[:-14])

        assert handler.extract_metadata(path) == {"date": datetime(2021, 3, 4, 5, 6, 7)}

    def test_cut_off_file_gets_no_date(self, handler, tmp_path):
        info = PngInfo()
        info.add_text("Creation Time", "2021-03-04T05:06:07")
        path = self._save(tmp_path / "cut.png", pnginfo=info)
        path.write_bytes(path.read_bytes()[:-60])

        assert handler.extract_metadata(path) == {}

    def test_cut_off_file_keeps_an_exif_date_before_the_pixels(self, handler, tmp_path):
        exif = Image.Exif()
        exif[306] = "2020:01:02 03:04:05"
        path = self._save(tmp_path / "cut.png", exif=exif)
        path.write_bytes(path.read_bytes()[:-60])

        assert handler.extract_metadata(path) == {"date": datetime(2020, 1, 2, 3, 4, 5)}
