import os

import pytest

from src.utils import file_names
from src.utils.file_names import EDGE_SIZE, looks_same, same_content

DATA = os.urandom(5 * EDGE_SIZE + 123)


@pytest.fixture(params=[same_content, looks_same])
def compare(request, tmp_path):
    def run(first, second):
        (tmp_path / "a").write_bytes(first)
        (tmp_path / "b").write_bytes(second)
        return request.param(tmp_path / "a", tmp_path / "b")
    return run


@pytest.mark.parametrize("size", [0, 1, EDGE_SIZE, EDGE_SIZE + 1, len(DATA)])
def test_equal_files(compare, size):
    assert compare(DATA[:size], DATA[:size])


@pytest.mark.parametrize("other", [
    b"", DATA[:-1], DATA + b"x", bytes([DATA[0] ^ 1]) + DATA[1:], DATA[:-1] + bytes([DATA[-1] ^ 1]),
    DATA[:-1000] + bytes(1000), bytes(len(DATA)),
], ids=["empty", "shorter", "longer", "start", "end", "zeros at the end", "all zeros"])
def test_different_files(compare, other):
    assert not compare(DATA, other)
    assert not compare(other, DATA)


def test_only_same_content_reads_the_middle(tmp_path, monkeypatch):
    monkeypatch.setattr(file_names, "COMPARE_SIZE", 1000)  # more than one part
    middle = len(DATA) // 2
    changed = DATA[:middle] + bytes([DATA[middle] ^ 1]) + DATA[middle + 1:]
    (tmp_path / "a").write_bytes(DATA)
    (tmp_path / "b").write_bytes(changed)
    assert not same_content(tmp_path / "a", tmp_path / "b")
    assert looks_same(tmp_path / "a", tmp_path / "b")
