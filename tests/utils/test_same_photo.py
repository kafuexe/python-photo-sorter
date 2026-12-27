import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from src.utils.same_photo import same_photo

SAMPLES = sorted((Path(__file__).parents[1] / "fixtures" / "samples").glob("*.jpg"))

COPIES = ("IMG-20240615-WA0003.jpg", "photo_2023-11-05_21-14-07.jpg")  # of other samples


def jpeg(image, quality=87):
    data = io.BytesIO()
    image.convert("RGB").save(data, "JPEG", quality=quality)
    return data.getvalue()


@pytest.fixture(params=SAMPLES, ids=lambda p: p.name)
def sample(request):
    return request.param


@pytest.fixture
def compare(tmp_path):
    def run(first, second, suffix=".jpg"):
        (tmp_path / "a.jpg").write_bytes(first)
        (tmp_path / f"b{suffix}").write_bytes(second)
        return same_photo(tmp_path / "a.jpg", tmp_path / f"b{suffix}")
    return run


@pytest.mark.parametrize("quality", [60, 87])
def test_a_more_compressed_copy_without_metadata_is_the_same(compare, sample, quality):
    with Image.open(sample) as image:
        assert compare(sample.read_bytes(), jpeg(image, quality))


def test_a_small_change_in_one_place_is_another_photo(compare, sample):
    with Image.open(sample) as image:
        changed = image.convert("RGB")
    side = max(changed.size) // 40
    box = (side, side, 3 * side, 2 * side)
    color = "black" if changed.crop(box).convert("L").getextrema()[1] > 127 else "white"
    ImageDraw.Draw(changed).rectangle(box, fill=color)
    assert not compare(sample.read_bytes(), jpeg(changed))


def test_another_size_is_not_the_same(compare, sample):
    with Image.open(sample) as image:
        smaller = image.convert("RGB").resize((image.width // 2, image.height // 2))
    assert not compare(sample.read_bytes(), jpeg(smaller))


def test_real_photos_differ_from_each_other(compare):
    pictures = []
    originals = [p for p in SAMPLES if p.name not in COPIES]
    for path in originals:
        with Image.open(path) as image:
            pictures.append(jpeg(image.convert("RGB").resize((800, 600))))
    for i, first in enumerate(pictures):
        assert [compare(first, second) for second in pictures].count(True) == 1, originals[i]


@pytest.mark.parametrize("damage", [
    lambda d: d[:len(d) // 2], lambda d: b"", lambda d: bytes(len(d)),
    lambda d: d[:len(d) // 2] + bytes(len(d) // 2),
], ids=["cut off", "empty", "zeros", "zeros at the end"])
def test_a_damaged_file_is_not_the_same(compare, sample, damage):
    data = sample.read_bytes()
    assert not compare(data, damage(data))


def test_only_jpegs(compare, sample):
    assert not compare(sample.read_bytes(), sample.read_bytes(), suffix=".mp4")
