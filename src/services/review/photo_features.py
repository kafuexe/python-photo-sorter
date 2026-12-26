"""Describes a photo as a row of numbers, so that similar photos get similar rows."""

import logging
import math
import re
import zlib
from pathlib import Path

import numpy as np
from PIL import ExifTags, Image

from ...models.review import Photo, PictureType
from ...utils.image_loader import PICTURE_EXTENSIONS, open_picture

logger = logging.getLogger(__name__)

# Raise this when the numbers below change meaning, so saved ones are read again.
FEATURES_VERSION = 2

SIDE = 128
CAMERA_BUCKETS = 8

SCREENSHOT_NAME = re.compile(r"screen[ _-]?(shot|cap|record)", re.I)
MESSAGE_NAME = re.compile(r"-WA\d+|whatsapp|telegram|signal-|^photo_\d{4}-\d\d-\d\d_", re.I)
NAME_KINDS = [
    SCREENSHOT_NAME,
    MESSAGE_NAME,
    re.compile(r"scan|document|receipt|invoice", re.I),
    re.compile(r"^(IMG|DSC|DSCN|DSCF|PXL|P)[_\d]", re.I),
    re.compile(r"^(photo|image|download|fb_img|signal)", re.I),
]


def _picture_numbers(img: Image.Image) -> list[float]:
    """What the photo looks like: light, color, detail, and where in the frame they are."""
    rgb = np.asarray(img.resize((SIDE, SIDE), Image.Resampling.BILINEAR), dtype=np.float32) / 255
    gray = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    high, low = rgb.max(axis=2), rgb.min(axis=2)
    spread = high - low
    saturation = spread / np.maximum(high, 1e-3) * (high > 0.1)

    edges = np.abs(np.diff(gray, axis=0))[:, :-1] + np.abs(np.diff(gray, axis=1))[:-1, :]
    edges = np.pad(edges, ((0, 1), (0, 1)))

    tones = np.histogram(gray, bins=8, range=(0, 1))[0] / gray.size
    used = tones[tones > 0]

    red, green, blue = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    hue = np.arctan2(math.sqrt(3) * (green - blue), 2 * red - green - blue)
    hues = np.histogram(hue, bins=6, range=(-math.pi, math.pi), weights=spread)[0] / gray.size

    def grid(channel):  # average over a 4 by 4 grid
        step = SIDE // 4
        return channel.reshape(4, step, 4, step).mean(axis=(1, 3)).ravel()

    return [
        gray.mean(), gray.std(), *np.percentile(gray, [5, 50, 95]),
        (gray < 0.1).mean(), (gray > 0.85).mean(),
        saturation.mean(), saturation.std(), (saturation < 0.15).mean(),
        edges.mean(), (edges > 0.15).mean(), (edges > 0.4).mean(),
        math.log1p(1000 * edges.var()),
        -(used * np.log(used)).sum(),
        *tones, *hues, *grid(gray), *np.sqrt(grid(edges)),
    ]


def _page_numbers(img: Image.Image) -> list[float]:
    """How much looks like paper, how much of that is ink, and how much is empty."""
    img = img.resize((256, 256), Image.Resampling.BILINEAR)
    rgb = np.asarray(img, dtype=np.float32) / 255
    gray = np.asarray(img.convert("L"), dtype=np.float32) / 255
    # The light around each point: what the page would look like without its text.
    # The brightest spot of each 8 by 8 block, blended smoothly between blocks.
    brightest = gray.reshape(32, 8, 32, 8).max(axis=(1, 3))
    around = np.asarray(Image.fromarray(brightest).resize((256, 256), Image.Resampling.BILINEAR))

    colorless = rgb.max(axis=2) - rgb.min(axis=2) < 0.15
    paper = colorless & (around > 0.35) & (around > 0.75 * np.percentile(brightest, 95))
    area = max(paper.sum(), 1)
    return [paper.mean(), (paper & (gray < 0.7 * around)).sum() / area,
            (paper & (gray > 0.9 * around)).sum() / area]


def _type_of(photo: Photo, img: Image.Image, page: list[float], exif,
             full_size: tuple[int, int]) -> PictureType:
    """The first type that fits. A rule of thumb: it adds to the score, it does not decide."""
    name = photo.path.name
    gray = np.asarray(img.convert("L"))
    has_camera = bool(exif.get(ExifTags.Base.Model))
    short, long = sorted(full_size)
    paper, ink, empty = page

    if np.percentile(gray, 95) < 40 or gray.std() < 4:
        return PictureType.dark
    if SCREENSHOT_NAME.search(name):
        return PictureType.screenshot
    if paper > 0.45 and 0.03 < ink < 0.3 and empty > 0.6:
        return PictureType.document
    if MESSAGE_NAME.search(name):
        return PictureType.message
    if has_camera:
        return PictureType.camera
    if photo.path.suffix.lower() == ".png" and short >= 600 and 0.4 < short / long < 0.6:
        return PictureType.screenshot  # the shape of a phone or computer screen
    return PictureType.other


def _number(value) -> float:
    try:
        value = float(value[0] if isinstance(value, tuple) else value)
        return value if math.isfinite(value) and value > 0 else 0.0
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return 0.0


def _metadata_numbers(photo: Photo, exif, full_size: tuple[int, int]) -> list[float]:
    """What the file and its EXIF data say about the photo."""
    tags = ExifTags.Base
    try:
        shot = exif.get_ifd(ExifTags.IFD.Exif)
        gps = exif.get_ifd(ExifTags.IFD.GPSInfo)
    except Exception:  # damaged EXIF data must not hide the rest of the photo
        shot, gps = {}, {}

    width, height = full_size
    pixels = width * height
    iso = _number(shot.get(tags.ISOSpeedRatings))
    exposure = _number(shot.get(tags.ExposureTime))
    aperture = _number(shot.get(tags.FNumber))
    flash = shot.get(tags.Flash)
    camera = f"{exif.get(tags.Make, '')} {exif.get(tags.Model, '')}".strip()

    cameras = [0.0] * CAMERA_BUCKETS
    if camera:
        cameras[zlib.crc32(camera.encode("utf-8", "replace")) % CAMERA_BUCKETS] = 1.0

    name = photo.path.name
    extension = photo.path.suffix.lower().lstrip(".")
    return [
        math.log(photo.size + 1),
        math.log(pixels + 1),
        math.log((photo.size + 1) / (pixels + 1)),
        min(width, height) / max(width, height, 1),
        float(height > width),
        float(bool(camera)),
        float(bool(shot.get(tags.DateTimeOriginal))),
        float(bool(gps)),
        float(isinstance(flash, int) and flash & 1),
        math.log(iso) if iso else 5.0,
        math.log(exposure) if exposure else -5.0,
        aperture or 2.8,
        *cameras,
        *(float(bool(kind.search(name))) for kind in NAME_KINDS),
        *(float(extension == known) for known in PICTURE_EXTENSIONS),
    ]


PICTURE_COUNT = 3 + len(_picture_numbers(Image.new("RGB", (8, 8))))
METADATA_COUNT = len(_metadata_numbers(Photo("", Path("x.jpg"), 0, 0), Image.Exif(), (1, 1)))

# Where each kind of number is in a row. The first number says whether the file opened.
LOOKS = slice(0, 1 + PICTURE_COUNT)
METADATA = slice(LOOKS.stop, LOOKS.stop + METADATA_COUNT)
TYPE = slice(METADATA.stop, METADATA.stop + len(PictureType))
FEATURE_COUNT = TYPE.stop


def describe(photo: Photo) -> np.ndarray:
    """The photo's row of numbers. A file that will not open still gets one."""
    try:
        img, exif, full_size = open_picture(photo.path, 2 * SIDE)
        page = _page_numbers(img)
        opened, picture = 1.0, [*page, *_picture_numbers(img)]
        kind = _type_of(photo, img, page, exif, full_size)
    except Exception as e:
        logger.debug("Cannot open %s: %s", photo.path.name, e)
        opened, picture, exif, full_size = 0.0, [0.0] * PICTURE_COUNT, Image.Exif(), (1, 1)
        kind = PictureType.other
    return np.array([opened, *picture, *_metadata_numbers(photo, exif, full_size),
                     *(float(kind is each) for each in PictureType)], dtype=np.float32)


def picture_type(row: np.ndarray) -> PictureType:
    """The type of picture that a row describes."""
    return list(PictureType)[int(np.argmax(row[TYPE]))]
