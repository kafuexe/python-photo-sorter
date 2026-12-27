"""Opens pictures small and upright, for previews and for comparing them."""

from pathlib import Path

import pi_heif
from PIL import Image, ImageOps

pi_heif.register_heif_opener()

PICTURE_EXTENSIONS = [
    "jpg", "jpeg", "png", "webp", "heic", "heif", "hif", "avif",
    "tif", "tiff", "jp2", "bmp", "gif",
]


def open_picture(path: Path, max_side: int) -> tuple[Image.Image, Image.Exif, tuple[int, int]]:
    """Return (upright RGB picture that fits in max_side, its EXIF, its full size).

    JPEGs are decoded at reduced size, which is several times faster than decoding
    every pixel. Raises if the file is not a readable picture.
    """
    with Image.open(path) as img:
        full_size = img.size
        exif = img.getexif()
        img.draft("RGB", (max_side, max_side))
        img.thumbnail((max_side, max_side), Image.Resampling.BILINEAR, reducing_gap=2.0)
        upright = ImageOps.exif_transpose(img)
        if upright.has_transparency_data:
            # See-through areas would otherwise turn black and look like a dark photo.
            upright = upright.convert("RGBA")
            white = Image.new("RGBA", upright.size, "white")
            upright = Image.alpha_composite(white, upright)
        if upright.mode.startswith(("I", "F")):
            # 16-bit gray: converting straight to RGB would clip nearly everything to white.
            upright = upright.convert("F").point(lambda v: v / 256).convert("L")
        return upright.convert("RGB"), exif, full_size
