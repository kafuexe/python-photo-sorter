from pathlib import Path

from src.utils.paths import distinct_folders


def test_keeps_separate_folders_in_order(tmp_path):
    folders = [tmp_path / "b", tmp_path / "a", tmp_path / "ab"]
    assert distinct_folders(folders) == folders


def test_drops_repeated_folder(tmp_path):
    assert distinct_folders([tmp_path / "a", tmp_path / "x" / ".." / "a"]) == [tmp_path / "a"]


def test_drops_nested_folder_listed_before_or_after_its_parent(tmp_path):
    parent, child = tmp_path / "a", tmp_path / "a" / "trip" / "day1"
    assert distinct_folders([parent, child]) == [parent]
    assert distinct_folders([child, parent]) == [parent]


def test_empty():
    assert distinct_folders([]) == []
