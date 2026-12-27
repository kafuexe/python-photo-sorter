"""Real photos and videos from many cameras; see tests/fixtures/samples/README.md.

Expected dates come from the samples' source collection (read by metadata-extractor)
and ffprobe, not from this app.
"""
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.handlers.datestamp_handler import DatestampHandler
from src.handlers.exifread_handler import ExifReadHandler
from src.handlers.filename_date_handler import FilenameDateHandler
from src.handlers.jp2_handler import Jp2Handler
from src.handlers.pillow_exif_handler import PillowExifHandler
from src.handlers.pixel_handler import PixelHandler
from src.handlers.pymediainfo_handler import PyMediaInfoHandler
from src.handlers.registry import HandlerRegistry
from src.handlers.samsung_handler import SamsungHandler
from src.handlers.screenshot_handler import ScreenshotHandler
from src.handlers.telegram_handler import TelegramHandler
from src.handlers.whatsapp_handler import WhatsAppHandler
from src.models.processing_config import ProcessingConfig
from src.services.processing_service import ProcessingService
from src.steps import DestinationResolver, FileExecutor, FileFinder, MetadataExtractor

SAMPLES = Path(__file__).parent / "fixtures" / "samples"
FILE_TIME = datetime(2001, 2, 3, 4, 5, 6).timestamp()


def utc(*parts):
    """A UTC recording time as the local wall-clock time the app files it under."""
    return datetime(*parts, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)


EXPECTED = {
    # Photos: the time taken (DateTimeOriginal), not the time last edited.
    "Apple iPhone 4.jpg": datetime(2011, 1, 13, 14, 33, 39),
    "Samsung GT-I9000 (Galaxy S).jpg": datetime(2011, 4, 2, 18, 30, 10),
    "Canon EOS 7D.jpg": datetime(2010, 12, 12, 12, 41, 35),
    "Nikon D5000.jpg": datetime(2011, 3, 12, 15, 36, 11),
    "Sony DSC-HX5V (2).jpg": datetime(2010, 5, 15, 17, 12, 5),
    "Olympus PEN E-P3.jpg": datetime(2013, 8, 27, 19, 45, 23),
    "IMG_2927.HEIC": datetime(2020, 5, 4, 18, 39, 11),
    "Nikon Coolpix P7000.webp": datetime(2010, 10, 21, 11, 22, 48),
    "HTC Desire.webp": datetime(2011, 5, 6, 9, 59, 48),
    "sampleWithExifData.png": datetime(2020, 5, 20, 19, 37, 26),  # PNG text chunk
    "Issue 649.avif": datetime(2015, 10, 11, 14, 41, 44),
    "balloon.jp2": datetime(2008, 7, 19, 16, 14, 14),
    "Sony ILCE-7M4 (A7M4).HIF": datetime(2022, 6, 10, 18, 17, 40),
    "Sony ILCE-7M4 (A7M4).heif": datetime(2022, 6, 10, 18, 17, 40),
    # Camera RAW files, cut to their first 128 KB.
    "Sony ILCE-7M3 (A7M3).arw": datetime(2019, 4, 24, 22, 14, 20),
    "Canon EOS 70D.cr2": datetime(2014, 4, 29, 17, 7, 52),
    "Canon EOS R3.cr3": datetime(2023, 2, 9, 10, 10, 27),  # its video-style date is 10 h off
    "Kodak DCS Pro SLRn.dcr": datetime(2003, 12, 30, 16, 32, 59),
    "Ricoh GR.dng": datetime(2015, 3, 14, 20, 9, 43),
    "Kodak DC50.kdc": datetime(1997, 4, 23, 8, 0, 47),
    "Nikon D70.nef": datetime(2007, 1, 13, 10, 30, 55),  # edited four days later
    "Olympus E-M10.orf": datetime(2015, 7, 23, 14, 16, 32),
    "Pentax K-x.pef": datetime(2010, 11, 12, 21, 28, 26),
    "Fujifilm X-E1.raf": datetime(2012, 11, 8, 14, 57, 15),
    "Panasonic DMC-GF7.rw2": datetime(2015, 1, 18, 15, 41, 7),
    "Leica D-LUX (Typ 109).rwl": datetime(2015, 1, 8, 14, 27, 54),
    "Samsung NX500.srw": datetime(2015, 7, 26, 16, 37, 14),
    "Sigma DP1 Quattro.x3f": datetime(2014, 11, 10, 15, 36, 56),
    # Videos. Apple's creation date is kept as filmed; UTC dates become local time.
    "apple-livephoto-quicktime.mov": datetime(2023, 8, 30, 9, 56, 22),
    "with-gps.mov": datetime(2019, 7, 24, 11, 25, 40),
    "with-gps.mp4": utc(2017, 2, 22, 8, 20, 28),
    "Nokia 6.1.mp4": utc(2019, 3, 27, 12, 15, 58),
    "Sony ILCE-7M3 (A7M3).mp4": utc(2019, 4, 24, 20, 23, 16),
    "sample.3gp": utc(2005, 10, 28, 17, 36, 40),
    "sample_3GPP2.3g2": utc(2005, 10, 28, 17, 49, 35),
    "sample_iPod.m4v": utc(2005, 12, 20, 20, 20, 15),
    "Sony ILCE-7M3 (A7M3).mts": datetime(2019, 4, 24, 22, 24),
    "20190706142908.m2ts": datetime(2019, 7, 6, 14, 29, 8),
    "MVI_4823.AVI": datetime(2012, 9, 10, 20, 52),  # Canon AVI
    "100_0306.AVI": datetime(2020, 8, 28),  # Kodak AVI, date only
    # Demo files named as the apps name them, with all metadata removed.
    "IMG-20240615-WA0003.jpg": datetime(2024, 6, 15),
    "VID-20230102-WA0011.mp4": datetime(2023, 1, 2),
    "photo_2023-11-05_21-14-07.jpg": datetime(2023, 11, 5, 21, 14, 7),
    "video_2022-08-19_10-30-45.mp4": datetime(2022, 8, 19, 10, 30, 45),
}
EXTENSIONS = sorted({name.rsplit(".", 1)[1].lower() for name in EXPECTED})


def registry():
    """The handlers src/__main__.py registers."""
    registry = HandlerRegistry()
    for handler in (
        PillowExifHandler, ExifReadHandler, WhatsAppHandler, SamsungHandler,
        PixelHandler, TelegramHandler, ScreenshotHandler, DatestampHandler,
        PyMediaInfoHandler, Jp2Handler, FilenameDateHandler,
    ):
        registry.register(handler())
    return registry


def library(folder: Path) -> Path:
    """Copies of every sample with file times that match none of the expected dates."""
    folder.mkdir()
    for name in EXPECTED:
        copy = folder / name
        shutil.copyfile(SAMPLES / name, copy)
        os.utime(copy, (FILE_TIME, FILE_TIME))
    return folder


def test_every_sample_is_listed():
    assert {p.name for p in SAMPLES.iterdir() if p.suffix != ".md"} == set(EXPECTED)


@pytest.mark.parametrize("name", EXPECTED)
def test_date_is_read(name, tmp_path):
    (copy,) = library(tmp_path / "in").glob(name.replace("[", "[[]"))
    assert MetadataExtractor(registry()).extract(copy).get("date") == EXPECTED[name]


@pytest.mark.parametrize("workers", [1, 8])
def test_copy_sorts_every_sample_into_its_date_folder(tmp_path, workers):
    output = tmp_path / "out"
    service = ProcessingService(
        FileFinder(), MetadataExtractor(registry()), DestinationResolver(), FileExecutor(),
        read_workers=workers,
    )
    config = ProcessingConfig(library(tmp_path / "in"), output, selected_extensions=EXTENSIONS)
    results, _ = service.process(config)

    assert {r.source.name: r.destination.relative_to(output) for r in results} == {
        name: Path(date.strftime("%Y/%m/%d")) / name for name, date in EXPECTED.items()
    }
