"""Tell whether a file shows a photo that another file already holds as well or better."""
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


def adds_nothing(new: Path, kept: Path) -> bool:
    """Whether two JPEGs show the same photo and the new one is not of higher quality.

    The same photo has equal width and height and looks the same all over. Metadata may
    differ. A file that cannot be decoded is never the same.
    """
    if not {new.suffix.lower(), kept.suffix.lower()} <= SUFFIXES:
        return False
    try:
        with Image.open(new) as a, Image.open(kept) as b:
            if a.size != b.size or _coarseness(a) < _coarseness(b):
                return False
            difference = ImageChops.difference(_small(a), _small(b))
    except Exception:  # Pillow's decoders raise many different types
        return False
    return (max(ImageStat.Stat(difference).mean) <= MAX_MEAN
            and max(high for _, high in difference.getextrema()) <= MAX_ANYWHERE)


def _coarseness(image: Image.Image) -> int:
    """How much detail the JPEG gave up in brightness, from the steps it was rounded to."""
    return sum(image.quantization[0])


def _small(image: Image.Image) -> Image.Image:
    image.draft("RGB", (OPENED_SIDE, OPENED_SIDE))
    return image.convert("RGB").reduce(max(1, math.ceil(max(image.size) / COMPARED_SIDE)))
