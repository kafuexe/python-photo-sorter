import shutil
from pathlib import Path

import pytest

from src.utils.corrupted import is_corrupted

SAMPLES = Path(__file__).parents[1] / "fixtures" / "samples"
FILES = sorted(p for p in SAMPLES.iterdir() if p.suffix != ".md")
JPEGS = [p for p in FILES if p.suffix == ".jpg"]


def names(path):
    return path.name


@pytest.mark.parametrize("sample", FILES, ids=names)
def test_real_files_are_not_corrupted(sample):
    assert not is_corrupted(sample)


@pytest.mark.parametrize("sample", JPEGS, ids=names)
@pytest.mark.parametrize("damage", [
    lambda data: data[:len(data) // 2],
    lambda data: data[:len(data) // 2].ljust(len(data), b"\0"),
    lambda data: bytes(len(data) // 2) + data[len(data) // 2:],
], ids=["cut off", "zeros at the end", "zeros at the start"])
def test_damaged_jpegs_are_corrupted(sample, damage, tmp_path):
    path = tmp_path / "photo.jpg"
    path.write_bytes(damage(sample.read_bytes()))
    assert is_corrupted(path)


def test_a_complete_jpeg_padded_with_zeros_is_not_corrupted(tmp_path):
    data = JPEGS[0].read_bytes()
    path = tmp_path / "photo.jpg"
    path.write_bytes(data[:data.rindex(b"\xff\xd9") + 2] + bytes(4096))
    assert not is_corrupted(path)


@pytest.mark.parametrize("name", ["a.jpg", "a.HEIC", "a.mp4", "a.nef"])
@pytest.mark.parametrize("content", [b"", bytes(3_000_000)], ids=["empty", "zeros"])
def test_blank_files_of_any_type_are_corrupted(name, content, tmp_path):
    (tmp_path / name).write_bytes(content)
    assert is_corrupted(tmp_path / name)


def test_a_file_that_cannot_be_read_is_not_called_corrupted(tmp_path):
    with pytest.raises(OSError):
        is_corrupted(tmp_path / "missing.jpg")


def test_the_check_does_not_change_the_file(tmp_path):
    path = shutil.copy2(JPEGS[0], tmp_path / "a.jpg")
    before = path.read_bytes()
    is_corrupted(path)
    assert path.read_bytes() == before
