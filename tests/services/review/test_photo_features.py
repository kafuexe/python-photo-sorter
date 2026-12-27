from pathlib import Path

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFilter

from src.models.review import Photo, PictureType
from src.services.review.photo_features import (BLUR, FEATURE_COUNT, HUES, TAKEN, describe,
                                                picture_type)
from src.utils.image_loader import PICTURE_EXTENSIONS, open_picture

SAMPLES = Path(__file__).parents[2] / "fixtures" / "samples"
# Only the first 128 KB of these are in the repository (see the samples README), so the
# picture itself is missing.
CUT_SHORT = {"Sony ILCE-7M4 (A7M4).HIF", "Sony ILCE-7M4 (A7M4).heif"}
PICTURES = [p for p in SAMPLES.iterdir()
            if p.suffix.lower().lstrip(".") in PICTURE_EXTENSIONS and p.name not in CUT_SHORT]


@pytest.mark.parametrize("path", PICTURES, ids=lambda p: p.name)
def test_real_camera_files_are_described(path):
    row = describe(Photo(path.name, path, path.stat().st_size, 0))
    assert row.shape == (FEATURE_COUNT,)
    assert row[0] == 1
    assert np.isfinite(row).all()


@pytest.mark.parametrize("name", sorted(CUT_SHORT))
def test_file_cut_short_still_gets_a_row(name):
    path = SAMPLES / name
    row = describe(Photo(name, path, path.stat().st_size, 0))
    assert row[0] == 0
    assert np.isfinite(row).all()


def test_damaged_file_still_gets_a_row(tmp_path):
    path = tmp_path / "bad.jpg"
    path.write_bytes(b"not a picture")
    row = describe(Photo("bad.jpg", path, 13, 0))
    assert row.shape == (FEATURE_COUNT,)
    assert row[0] == 0
    assert np.isfinite(row).all()


def test_picture_is_turned_upright(tmp_path):
    exif = Image.Exif()
    exif[274] = 6  # camera held on its side
    Image.new("RGB", (400, 200)).save(tmp_path / "a.jpg", exif=exif)
    picture, _, full_size = open_picture(tmp_path / "a.jpg", 100)
    assert picture.size == (50, 100)
    assert full_size == (400, 200)


def test_see_through_png_is_shown_on_white(tmp_path):
    Image.new("RGBA", (10, 10), (0, 0, 0, 0)).save(tmp_path / "a.png")
    assert open_picture(tmp_path / "a.png", 10)[0].getpixel((5, 5)) == (255, 255, 255)


def test_16_bit_gray_keeps_its_brightness(tmp_path):
    Image.fromarray(np.full((10, 10), 32768, dtype=np.uint16)).save(tmp_path / "a.png")
    assert open_picture(tmp_path / "a.png", 10)[0].getpixel((5, 5)) == (128, 128, 128)


def noise(low, high, size=(400, 600)):
    return Image.fromarray(np.random.default_rng(0).integers(low, high, (*size, 3), dtype=np.uint8))


def page():
    image = Image.new("RGB", (600, 800), (225, 222, 215))
    draw = ImageDraw.Draw(image)
    for y in range(40, 760, 24):
        draw.text((40, y), "The quick brown fox jumps over the lazy dog " * 2, fill=(30, 30, 30),
                  font_size=18)
    return image


@pytest.mark.parametrize("name, image, camera, expected", [
    ("IMG_1.jpg", noise(0, 8), "Pixel", PictureType.dark),
    ("IMG_2.jpg", page(), "Pixel", PictureType.document),
    ("IMG_3.jpg", noise(40, 255), "Pixel", PictureType.camera),
    ("IMG-20240615-WA0003.jpg", noise(40, 255), None, PictureType.message),
    ("Screenshot_20240101.png", noise(40, 255), None, PictureType.screenshot),
    ("a.png", noise(40, 255, (1200, 600)), None, PictureType.screenshot),
    ("a.jpg", noise(40, 255), None, PictureType.other),
])
def test_picture_type(tmp_path, name, image, camera, expected):
    exif = Image.Exif()
    if camera:
        exif[272] = camera
    path = tmp_path / name
    image.save(path, exif=exif)
    assert picture_type(describe(Photo(name, path, path.stat().st_size, 0))) is expected


def described(tmp_path, image, name="a.png", **options):
    path = tmp_path / name
    image.save(path, **options)
    return describe(Photo(path.name, path, path.stat().st_size, 0))


def lamp():
    """A mostly dark photo with something bright in one corner."""
    image = Image.new("RGB", (600, 400))
    image.paste(page().resize((300, 200)), (300, 200))
    return image


def test_dark_and_blurry_is_told_apart_from_a_sharp_night_photo(tmp_path):
    blurred = lamp().filter(ImageFilter.GaussianBlur(12))
    assert picture_type(described(tmp_path, blurred)) is PictureType.pocket
    assert picture_type(described(tmp_path, lamp())) is not PictureType.pocket


def test_blur_numbers_rise_with_blur(tmp_path):
    numbers = [described(tmp_path, page().filter(ImageFilter.GaussianBlur(radius)))[BLUR]
               for radius in (0, 0.7, 1.5)]
    assert (np.diff(numbers, axis=0) > 0).all()


def test_hues_are_where_similar_shots_looks_for_them(tmp_path):
    hues = described(tmp_path, Image.new("RGB", (50, 50), (200, 0, 0)))[HUES]
    assert np.count_nonzero(hues) == 1 and hues.sum() == pytest.approx(200 / 255)


def test_time_taken(tmp_path):
    exif = Image.Exif()
    exif.get_ifd(0x8769)[0x9003] = "2024:06:15 10:00:07"
    assert described(tmp_path, page(), "a.jpg", exif=exif)[TAKEN].tolist() == [739052, 36007]
    assert described(tmp_path, page())[TAKEN].tolist() == [0, 0]
