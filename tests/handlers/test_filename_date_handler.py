import shutil
from datetime import datetime
from pathlib import Path

import pytest

from src.handlers.filename_date_handler import FilenameDateHandler
from src.handlers.pillow_exif_handler import PillowExifHandler
from src.handlers.pymediainfo_handler import PyMediaInfoHandler
from src.handlers.registry import HandlerRegistry
from src.steps.metadata_extractor import MetadataExtractor

SAMPLES = Path(__file__).parents[1] / "fixtures" / "samples"


@pytest.fixture
def handler():
    return FilenameDateHandler()


@pytest.mark.parametrize(
    "filename, expected_date",
    [
        # dashes, with milliseconds
        ("2020-01-24-114834968.mp4", datetime(2020, 1, 24, 11, 48, 34)),
        # Instagram, with milliseconds
        ("IMG_20230214_102801_362.jpg", datetime(2023, 2, 14, 10, 28, 1)),
        ("IMG_20200809_091334.jpg", datetime(2020, 8, 9, 9, 13, 34)),
        ("Screenshot_20170125_205312.png", datetime(2017, 1, 25, 20, 53, 12)),
        # 14 digits, alone or inside a longer name
        ("20171001081216.jpg", datetime(2017, 10, 1, 8, 12, 16)),
        ("lv_0_20220108141933.mp4", datetime(2022, 1, 8, 14, 19, 33)),
        # text after the time
        ("20170506_124402A.jpg", datetime(2017, 5, 6, 12, 44, 2)),
        ("20170506_124402 (2).jpg", datetime(2017, 5, 6, 12, 44, 2)),
        # WhatsApp on a computer, 12-hour and 24-hour
        ("WhatsApp Image 2024-06-03 at 1.58.39 PM.jpeg", datetime(2024, 6, 3, 13, 58, 39)),
        ("WhatsApp Image 2024-06-03 at 12.05.00 AM.jpeg", datetime(2024, 6, 3, 0, 5)),
        ("WhatsApp Image 2024-06-03 at 12.05.00 PM.jpeg", datetime(2024, 6, 3, 12, 5)),
        ("WhatsApp Image 2024-06-03 at 13.58.39 (1).jpeg", datetime(2024, 6, 3, 13, 58, 39)),
        ("WhatsApp Video 2024-06-03 at 13.58.39.mp4", datetime(2024, 6, 3, 13, 58, 39)),
        # Unix milliseconds, in local time
        ("1485522944263.jpg", datetime.fromtimestamp(1485522944)),
    ],
    ids=lambda v: v if isinstance(v, str) else "",
)
def test_reads_date_from_name(handler, filename, expected_date):
    assert handler.extract_metadata(Path(filename)) == {"date": expected_date}


@pytest.mark.parametrize(
    "filename",
    [
        "holiday_photo.jpg",
        "1000007705.jpg",  # thumbnail number
        "IME_ONLINE_BALLOON_GAME_20170626.png",  # date only, often an app graphic
        "S70508-204901.jpg",  # year has one digit
        "20171301081216.jpg",  # month 13
        "20170631_124402A.jpg",  # june 31
        "20170506_250000A.jpg",  # hour 25
        "18990506_124402A.jpg",  # before digital photos
        "920171001081216.jpg",  # part of a longer number
        "201710010812161.jpg",  # part of a longer number
        "20171001081216123456.jpg",
        "WhatsApp Image 2024-06-03 at 13.58.39 PM.jpeg",  # hour 13 PM
        "WhatsApp Image 2024-13-03 at 1.58.39 PM.jpeg",  # month 13
        "1.jpg",
        "0485522944263.jpg",  # 1985
        "9485522944263.jpg",  # year 2270
        "photo_1485522944263.jpg",  # number inside a longer name
    ],
)
def test_other_names_give_no_date(handler, filename):
    assert handler.extract_metadata(Path(filename)) == {}


@pytest.mark.parametrize(
    "sample, expected_date",
    [
        ("Sony ILCE-7M3 (A7M3).mts", datetime(2019, 4, 24, 22, 24)),
        ("apple-livephoto-quicktime.mov", datetime(2023, 8, 30, 9, 56, 22)),
    ],
)
def test_date_inside_the_file_wins_over_the_name(tmp_path, sample, expected_date):
    registry = HandlerRegistry()
    for handler in (FilenameDateHandler(), PillowExifHandler(), PyMediaInfoHandler()):
        registry.register(handler)
    copy = tmp_path / f"20170506_124402A{Path(sample).suffix}"
    shutil.copyfile(SAMPLES / sample, copy)

    assert MetadataExtractor(registry).extract(copy)["date"] == expected_date


def test_adds_no_file_types_to_the_registry(handler):
    registry = HandlerRegistry()
    registry.register(handler)
    assert registry.get_all_extensions() == set()
