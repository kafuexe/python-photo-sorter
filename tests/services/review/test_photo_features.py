from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from src.models.review import Photo
from src.services.review.photo_features import FEATURE_COUNT, describe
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
