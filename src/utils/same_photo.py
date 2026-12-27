"""Tell whether two files show the same photo, saved in another quality."""
import math
from pathlib import Path

from PIL import Image, ImageChops, ImageStat

SUFFIXES = {".jpg", ".jpeg"}

OPENED_SIDE = 1024  # JPEGs open much faster at a fraction of their size
COMPARED_SIDE = 256  # averages out the noise that compressing adds around edges
# Differences between two pixels, from 0 to 255. A real change, like a date printed on
# the photo, goes far above the largest one even when it is small.
MAX_MEAN = 3
MAX_ANYWHERE = 40


def same_photo(first: Path, second: Path) -> bool:
    """Whether two JPEGs have equal width and height and look the same all over.

    Metadata and compression may differ. A file that cannot be decoded is never the same.
    """
    if not {first.suffix.lower(), second.suffix.lower()} <= SUFFIXES:
        return False
    try:
        with Image.open(first) as a, Image.open(second) as b:
            if a.size != b.size:
                return False
            difference = ImageChops.difference(_small(a), _small(b))
    except Exception:  # Pillow's decoders raise many different types
        return False
    return (max(ImageStat.Stat(difference).mean) <= MAX_MEAN
            and max(high for _, high in difference.getextrema()) <= MAX_ANYWHERE)


def _small(image: Image.Image) -> Image.Image:
    image.draft("RGB", (OPENED_SIDE, OPENED_SIDE))
    return image.convert("RGB").reduce(max(1, math.ceil(max(image.size) / COMPARED_SIDE)))
