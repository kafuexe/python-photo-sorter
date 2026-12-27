import os
from pathlib import Path

import pytest

from src.utils.list_files import list_files


@pytest.fixture
def tree(tmp_path):
    for name in ("a.jpg", "B.JPG", "note.txt", "sub/c.jpg", "sub/deep/er/d.jpeg", ".hidden/e.jpg",
                 "folder.jpg/f.jpg", "תמונה.jpg", "no_suffix", ".jpg"):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return tmp_path


def old_way(root, suffixes):
    return {p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in suffixes}


@pytest.mark.parametrize("suffixes", [{".jpg"}, {".jpg", ".jpeg"}, {".txt"}, set()])
def test_finds_the_same_files_as_rglob(tree, suffixes):
    found = list(list_files(tree, suffixes))
    assert set(found) == old_way(tree, suffixes)
    assert len(found) == len(set(found))


def test_links(tree, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside")
    (outside / "x.jpg").touch()
    try:
        (tree / "link.jpg").symlink_to(outside / "x.jpg")
        (tree / "broken.jpg").symlink_to(outside / "missing.jpg")
        (tree / "loop").symlink_to(tree, target_is_directory=True)
        (tree / "elsewhere").symlink_to(outside, target_is_directory=True)
    except OSError:
        pytest.skip("links are not allowed here")
    assert set(list_files(tree, {".jpg"})) == old_way(tree, {".jpg"})


def test_no_request_to_the_drive_per_file(tmp_path, monkeypatch):
    """Each one takes long on a hard disk or network drive."""
    for i in range(50):
        (tmp_path / f"{i}.jpg").touch()

    def asked(self, *args, **kwargs):
        pytest.fail(f"asked the drive about {self}")
    for name in ("stat", "is_file", "is_dir", "exists"):
        monkeypatch.setattr(Path, name, asked)
    assert len(list(list_files(tmp_path, {".jpg"}))) == 50


def test_stops_when_cancelled(tree):
    found = []
    for path in list_files(tree, {".jpg", ".jpeg"}, lambda: len(found) >= 2):
        found.append(path)
    assert len(found) == 2


def test_a_folder_that_cannot_be_read_is_left_out(tree, monkeypatch):
    scandir = os.scandir

    def refuse_sub(path):
        if Path(path).name == "sub":
            raise PermissionError("denied")
        return scandir(path)
    monkeypatch.setattr(os, "scandir", refuse_sub)
    names = {p.name for p in list_files(tree, {".jpg", ".jpeg"})}
    assert "a.jpg" in names and "e.jpg" in names
    assert not names & {"c.jpg", "d.jpeg"}


def test_a_missing_folder_has_no_files(tmp_path):
    assert list(list_files(tmp_path / "gone", {".jpg"})) == []


class Entry:
    """A folder as Windows lists it, which may be a junction."""

    def __init__(self, path, junction):
        self.path, self.name, self._junction = str(path), Path(path).name, junction

    def is_junction(self):
        return self._junction


def test_only_junctions_that_lead_back_are_left_out(tmp_path, monkeypatch):
    from src.utils.list_files import _leads_back
    inner = tmp_path / "a" / "b"
    inner.mkdir(parents=True)
    targets = {str(inner / "up"): str(tmp_path / "a"), str(inner / "other"): str(tmp_path / "c")}
    monkeypatch.setattr(os.path, "realpath", lambda p: targets.get(str(p), str(p)))
    assert _leads_back(Entry(inner / "up", True))
    assert not _leads_back(Entry(inner / "other", True))
    assert not _leads_back(Entry(inner, False))


def test_progress_only_grows_and_ends_at_one(tree):
    done = []
    list(list_files(tree, {".jpg"}, on_folder=done.append))
    assert len(done) == 1 + sum(p.is_dir() for p in tree.rglob("*"))
    assert done == sorted(done)
    assert done[0] < 1 and done[-1] == 1
