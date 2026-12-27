from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch, MagicMock
import struct
import sys

import pytest

from src.handlers.filename_date_handler import FilenameDateHandler
from src.handlers.pymediainfo_handler import PyMediaInfoHandler
from src.handlers.registry import HandlerRegistry
from src.steps.metadata_extractor import MetadataExtractor

SAMPLES = Path(__file__).parents[1] / "fixtures" / "samples"


def local(*parts):
    """The local wall-clock time of a UTC moment, whatever zone the tests run in."""
    return datetime(*parts, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


class MockTrack:
    """Mock MediaInfo track with configurable attributes."""

    def __init__(self, track_type: str, **kwargs):
        self.track_type = track_type
        for key, value in kwargs.items():
            setattr(self, key, value)


class MockMediaInfo:
    """Mock MediaInfo.parse() result."""

    def __init__(self, tracks: list):
        self.tracks = tracks


@pytest.fixture
def mock_pymediainfo():
    """Create a mock pymediainfo module."""
    mock_module = MagicMock()
    mock_module.MediaInfo.can_parse.return_value = True
    return mock_module


@pytest.fixture
def handler(mock_pymediainfo):
    """Create handler with mocked pymediainfo module."""
    with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
        return PyMediaInfoHandler()


class TestPyMediaInfoHandlerConfig:
    def test_supported_extensions_include_common_video_types(self, handler):
        exts = handler.supported_extensions()
        assert set(exts) >= {"mp4", "mov", "avi", "mkv", "wmv", "flv", "3gp", "webm"}

    def test_priority_is_external_tool_tier(self, handler):
        assert handler.priority() == 50


class TestPyMediaInfoAvailability:
    def test_available_when_can_parse_returns_true(self):
        mock_module = MagicMock()
        mock_module.MediaInfo.can_parse.return_value = True
        with patch.dict(sys.modules, {"pymediainfo": mock_module}):
            handler = PyMediaInfoHandler()
            assert handler._available is True

    def test_unavailable_when_can_parse_returns_false(self):
        mock_module = MagicMock()
        mock_module.MediaInfo.can_parse.return_value = False
        with patch.dict(sys.modules, {"pymediainfo": mock_module}):
            handler = PyMediaInfoHandler()
            assert handler._available is False

    def test_unavailable_when_import_fails(self):
        # Remove pymediainfo from modules to simulate ImportError
        with patch.dict(sys.modules, {"pymediainfo": None}):
            handler = PyMediaInfoHandler()
            assert handler._available is False

    def test_unavailable_when_can_parse_raises(self):
        mock_module = MagicMock()
        mock_module.MediaInfo.can_parse.side_effect = RuntimeError("Native lib failed")
        with patch.dict(sys.modules, {"pymediainfo": mock_module}):
            handler = PyMediaInfoHandler()
            assert handler._available is False

    def test_unavailable_handler_returns_empty(self, handler):
        handler._available = False
        result = handler.extract_metadata(Path("video.mp4"))
        assert result == {}


class TestPyMediaInfoDateExtraction:
    def test_extracts_date_from_tagged_date(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", tagged_date="2024-06-15 14:30:00")]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result["date"] == datetime(2024, 6, 15, 14, 30, 0)

    def test_extracts_date_from_encoded_date(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", encoded_date="2023-03-10 08:00:00")]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result["date"] == datetime(2023, 3, 10, 8, 0, 0)

    def test_file_modification_date_is_not_used(self, mock_pymediainfo, handler):
        # No recording date: no date, so the file goes to the unknown folder.
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", file_last_modification_date="2020-01-01 00:00:00")]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result == {}

    def test_tag_priority_tagged_date_wins(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [
                MockTrack(
                    "General",
                    tagged_date="2024-01-01 00:00:00",
                    encoded_date="2025-01-01 00:00:00",
                    file_last_modification_date="2026-01-01 00:00:00",
                )
            ]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result["date"] == datetime(2024, 1, 1)

    def test_apple_creation_date_wins(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [
                MockTrack(
                    "General",
                    comapplequicktimecreationdate="2021-03-04T01:30:00+0900",
                    tagged_date="2021-03-03 16:30:00 UTC",
                    encoded_date="2021-03-03 16:30:00 UTC",
                )
            ]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mov"))
        assert result["date"] == datetime(2021, 3, 4, 1, 30)

    def test_tag_priority_encoded_date_second(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [
                MockTrack(
                    "General",
                    encoded_date="2025-01-01 00:00:00",
                    file_last_modification_date="2026-01-01 00:00:00",
                )
            ]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result["date"] == datetime(2025, 1, 1)


class TestPyMediaInfoUTC:
    def test_converts_utc_tagged_date_to_local(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", tagged_date="UTC 2024-06-15 14:30:00")]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result["date"] == local(2024, 6, 15, 14, 30)

    def test_converts_utc_encoded_date_to_local(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", encoded_date="UTC 2023-12-25 10:00:00")]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result["date"] == local(2023, 12, 25, 10)


class TestPyMediaInfoFailures:
    def test_empty_tracks_returns_empty(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo([])

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result == {}

    def test_no_general_track_returns_empty(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("Video", tagged_date="2024-06-15 14:30:00")]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result == {}

    def test_general_track_without_date_fields_returns_empty(
        self, mock_pymediainfo, handler
    ):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", Format="MPEG-4", Duration=120000)]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result == {}

    def test_invalid_date_string_returns_empty(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", tagged_date="not a date")]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result == {}

    def test_parse_exception_returns_empty(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.side_effect = RuntimeError("Native lib error")

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result == {}


class TestPyMediaInfoParseDate:
    @pytest.mark.parametrize(
        "date_str, expected",
        [
            ("2024-06-15 14:30:00", datetime(2024, 6, 15, 14, 30, 0)),
            ("2020-01-01 00:00:00", datetime(2020, 1, 1)),
            ("2019-12-31 23:59:59", datetime(2019, 12, 31, 23, 59, 59)),
            ("UTC 2024-06-15 14:30:00", local(2024, 6, 15, 14, 30)),
            ("2024-06-15 23:30:00 UTC", local(2024, 6, 15, 23, 30)),  # current format
            ("2021-03-04T12:00:00.000000Z UTC", local(2021, 3, 4, 12)),  # FLV
            ("2021-03-04T12:00:00Z", local(2021, 3, 4, 12)),
            ("1970-01-02 00:00:00", datetime(1970, 1, 2)),
            # Apple: the time as filmed, with its offset, is kept as filmed.
            ("2021-03-04T01:30:00+0900", datetime(2021, 3, 4, 1, 30)),
            ("2021-03-04T01:30:00-05:00", datetime(2021, 3, 4, 1, 30)),
        ],
    )
    def test_valid_date_strings(self, date_str, expected):
        assert PyMediaInfoHandler._parse_date(date_str) == expected

    @pytest.mark.parametrize(
        "date_str",
        [
            "not a date",
            "",
            "2024:06:15 14:30:00",  # wrong separator (EXIF style)
            "2024-13-01 00:00:00",  # month 13
            "UTC",
            "UTC ",
            # an empty timestamp, counted from 1970 or, in MP4 and MOV, from 1904
            "1970-01-01 00:00:00",
            "1970-01-01 00:00:00 UTC",
            "UTC 1970-01-01 00:00:00",
            "1904-01-01 00:00:00 UTC",
        ],
    )
    def test_invalid_date_strings_return_none(self, date_str):
        assert PyMediaInfoHandler._parse_date(date_str) is None

    def test_dates_before_1970_are_kept(self):
        # Converting these to local time fails on Windows; the date must not be lost.
        result = PyMediaInfoHandler._parse_date("1955-06-15 12:00:00 UTC")
        assert result is not None and result.year == 1955

    def test_truncates_to_19_chars(self):
        # Extra trailing data after 19 chars should be ignored
        result = PyMediaInfoHandler._parse_date("2024-06-15 14:30:00.123456")
        assert result == datetime(2024, 6, 15, 14, 30, 0)

    def test_strips_whitespace(self):
        result = PyMediaInfoHandler._parse_date("  2024-06-15 14:30:00  ")
        assert result == datetime(2024, 6, 15, 14, 30, 0)

    def test_strips_whitespace_with_utc(self):
        result = PyMediaInfoHandler._parse_date("  UTC 2024-06-15 14:30:00  ")
        assert result == local(2024, 6, 15, 14, 30)


class TestEmptyTimestamps:
    def test_next_date_field_is_used(self, mock_pymediainfo, handler):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack(
                "General",
                tagged_date="1970-01-01 00:00:00 UTC",
                encoded_date="2021-05-06 07:08:09",
            )]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.mp4"))
        assert result == {"date": datetime(2021, 5, 6, 7, 8, 9)}

    @pytest.mark.parametrize("seconds_since_1904", [0, 2082844800], ids=["1904", "1970"])
    def test_real_video_falls_back_to_the_date_in_its_name(self, tmp_path, seconds_since_1904):
        data = bytearray((SAMPLES / "with-gps.mp4").read_bytes())
        for box in (b"mvhd", b"tkhd", b"mdhd"):
            start = data.find(box)
            while start != -1:
                assert data[start + 4] == 0  # version 0: two 4-byte times follow
                struct.pack_into(">II", data, start + 8, seconds_since_1904, seconds_since_1904)
                start = data.find(box, start + 4)
        video = tmp_path / "lv_0_20220108141933.mp4"
        video.write_bytes(data)
        registry = HandlerRegistry()
        registry.register(PyMediaInfoHandler())
        registry.register(FilenameDateHandler())

        date = MetadataExtractor(registry).extract(video).get("date")

        assert date == datetime(2022, 1, 8, 14, 19, 33)


class TestPyMediaInfoAviDates:
    @pytest.mark.parametrize("field, value, expected", [
        ("mastered_date", "2012-09-10 20:52:00", datetime(2012, 9, 10, 20, 52)),  # Canon
        ("recorded_date", "2020-08-28", datetime(2020, 8, 28)),  # date only
    ])
    def test_reads_avi_date_fields(self, mock_pymediainfo, handler, field, value, expected):
        mock_pymediainfo.MediaInfo.parse.return_value = MockMediaInfo(
            [MockTrack("General", **{field: value})]
        )

        with patch.dict(sys.modules, {"pymediainfo": mock_pymediainfo}):
            result = handler.extract_metadata(Path("video.avi"))
        assert result == {"date": expected}
