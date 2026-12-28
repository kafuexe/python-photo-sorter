"""Headless workload: sort a generated photo library through the real pipeline.

    python bench/sort_photos.py --generate   # create the library once
    python bench/sort_photos.py              # copy-sort it (the timed workload)
"""
import argparse
import shutil
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image
from PIL.ExifTags import Base as ExifBase

from src.handlers.datestamp_handler import DatestampHandler
from src.handlers.exifread_handler import ExifReadHandler
from src.handlers.filename_date_handler import FilenameDateHandler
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

ROOT = Path(tempfile.gettempdir()) / "photo-sorter-bench"
LIBRARY = ROOT / "library"
OUTPUT = ROOT / "sorted"


def generate(count: int) -> None:
    """A mix of EXIF-dated, filename-dated and undated files."""
    shutil.rmtree(LIBRARY, ignore_errors=True)
    LIBRARY.mkdir(parents=True)
    # Noise does not compress, so each file has a realistic-ish size on disk.
    img = Image.effect_noise((640, 480), 64).convert("RGB")
    for i in range(count):
        y, m, d = 2020 + i % 5, i % 12 + 1, i % 28 + 1
        hh, mm, ss = i % 24, i % 60, (i * 7) % 60
        kind = i % 5
        if kind in (0, 1):
            exif = img.getexif()
            exif[ExifBase.DateTimeOriginal] = f"{y}:{m:02d}:{d:02d} {hh:02d}:{mm:02d}:{ss:02d}"
            img.save(LIBRARY / f"DSC_{i:05d}.jpg", exif=exif)
        elif kind == 2:
            img.save(LIBRARY / f"IMG-{y}{m:02d}{d:02d}-WA{i:05d}.jpg")
        elif kind == 3:
            img.save(LIBRARY / f"PXL_{y}{m:02d}{d:02d}_{hh:02d}{mm:02d}{ss:02d}{i:05d}.jpg")
        else:
            img.save(LIBRARY / f"untitled_{i:05d}.jpg")
    print(f"generated {count} files in {LIBRARY}")


def build_service() -> ProcessingService:
    """The same wiring as src/__main__.py, without the UI."""
    registry = HandlerRegistry()
    for handler in (
        PillowExifHandler, ExifReadHandler, WhatsAppHandler, SamsungHandler,
        PixelHandler, TelegramHandler, ScreenshotHandler, DatestampHandler,
        PyMediaInfoHandler, FilenameDateHandler,
    ):
        registry.register(handler())
    return ProcessingService(
        FileFinder(), MetadataExtractor(registry), DestinationResolver(), FileExecutor()
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate", action="store_true")
    parser.add_argument("--count", type=int, default=3000)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.generate or not LIBRARY.is_dir():
        generate(args.count)
        if args.generate:
            return

    shutil.rmtree(OUTPUT, ignore_errors=True)
    config = ProcessingConfig(
        input_dir=LIBRARY,
        output_dir=OUTPUT,
        selected_extensions=["jpg", "jpeg", "png"],
        dry_run=args.dry_run,
    )
    start = time.perf_counter()
    results, stats = build_service().process(config)
    elapsed = time.perf_counter() - start
    errors = sum(1 for r in results if r.error)
    print(stats.summary())
    print(f"{len(results)} files, {errors} errors, {elapsed:.2f}s")


if __name__ == "__main__":
    main()
