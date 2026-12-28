import io
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from src.utils.same_photo import adds_nothing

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
    def run(new, kept, suffix=".jpg"):
        (tmp_path / "a.jpg").write_bytes(new)
        (tmp_path / f"b{suffix}").write_bytes(kept)
        return adds_nothing(tmp_path / "a.jpg", tmp_path / f"b{suffix}")
    return run


def test_only_a_copy_of_higher_quality_adds_something(compare, sample):
    with Image.open(sample) as image:
        low, high = jpeg(image, 50), jpeg(image, 99)
    assert compare(low, sample.read_bytes())
    assert not compare(sample.read_bytes(), low)
    assert not compare(high, low)


def test_other_metadata_adds_nothing(compare, sample):
    data = sample.read_bytes()
    tagged = data[:2] + b"\xff\xfe\x00\x09comment" + data[2:]
    assert compare(tagged, data)
    assert compare(data, tagged)


def test_a_small_change_in_one_place_is_another_photo(compare, sample):
    with Image.open(sample) as image:
        changed = image.convert("RGB")
    side = max(changed.size) // 40
    box = (side, side, 3 * side, 2 * side)
    color = "black" if changed.crop(box).convert("L").getextrema()[1] > 127 else "white"
    ImageDraw.Draw(changed).rectangle(box, fill=color)
    assert compare(jpeg(image, 60), jpeg(image, 60))
    assert not compare(jpeg(changed, 60), jpeg(image, 60))


def test_another_size_is_not_the_same(compare, sample):
    with Image.open(sample) as image:
        smaller = image.convert("RGB").resize((image.width // 2, image.height // 2))
    assert not compare(jpeg(smaller, 60), jpeg(image, 60))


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
