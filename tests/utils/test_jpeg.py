import io
from pathlib import Path

import pytest
from PIL import Image

from src.utils.jpeg import same_picture

SAMPLES = sorted((Path(__file__).parents[1] / "fixtures" / "samples").glob("*.jpg"))


def jpeg(seed=60, **options):
    data = io.BytesIO()
    Image.effect_noise((300, 200), seed).convert("RGB").save(data, "JPEG", **options)
    return data.getvalue()


@pytest.fixture
def compare(tmp_path):
    def run(first, second, suffix=".jpg"):
        (tmp_path / "a.jpg").write_bytes(first)
        (tmp_path / f"b{suffix}").write_bytes(second)
        return same_picture(tmp_path / "a.jpg", tmp_path / f"b{suffix}")
    return run


def with_part(data, marker, content):
    return (data[:2] + bytes((0xFF, marker)) + (len(content) + 2).to_bytes(2, "big")
            + content + data[2:])


@pytest.mark.parametrize("sample", SAMPLES, ids=lambda p: p.name)
def test_real_photos_with_other_metadata(compare, sample):
    data = sample.read_bytes()
    assert compare(data, with_part(data, 0xE1, b"Exif\0\0 other date"))
    assert compare(with_part(data, 0xFE, b"a comment"), data + b"extra data at the end")


def test_several_scans(compare):
    data = jpeg(progressive=True)
    assert compare(data, with_part(data, 0xE1, b"Exif"))


def test_other_pictures_differ(compare):
    data = jpeg()
    assert not compare(data, jpeg())  # other noise
    assert not compare(data, data[:-3000] + b"\x12" + data[-2999:])  # one byte of the picture


def test_another_quality_differs(compare):
    picture = Image.effect_noise((300, 200), 60).convert("RGB")
    saved = []
    for quality in (80, 90):
        data = io.BytesIO()
        picture.save(data, "JPEG", quality=quality)
        saved.append(data.getvalue())
    assert not compare(*saved)


@pytest.mark.parametrize("damage", [
    lambda d: d[:len(d) // 2], lambda d: d[:-2], lambda d: b"", lambda d: bytes(len(d)),
    lambda d: d[:len(d) // 2] + bytes(len(d) // 2), lambda d: d[:3],
], ids=["half", "no end", "empty", "zeros", "zeros at the end", "start only"])
def test_damaged_files_are_never_the_same(compare, damage):
    data = damage(jpeg())
    assert not compare(data, data)


def test_only_jpegs(compare):
    assert not compare(jpeg(), jpeg(), suffix=".mp4")
