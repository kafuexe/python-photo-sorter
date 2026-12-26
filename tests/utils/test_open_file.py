from pathlib import Path

import pytest

from src.utils import open_file
from src.utils.open_file import open_with_default_app


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "my photo.jpg"
    path.write_bytes(b"x")
    return path


@pytest.fixture
def launched(monkeypatch):
    commands = []
    monkeypatch.setattr(open_file.subprocess, "Popen", lambda cmd, **kw: commands.append(cmd))
    return commands


def test_windows_uses_the_file_association(photo, launched, monkeypatch):
    opened = []
    monkeypatch.setattr(open_file.sys, "platform", "win32")
    monkeypatch.setattr(open_file.os, "startfile", opened.append, raising=False)

    open_with_default_app(photo)

    assert opened == [str(photo)]
    assert launched == []


@pytest.mark.parametrize("platform, command", [("darwin", "open"), ("linux", "xdg-open")])
def test_other_systems_use_their_open_command(photo, launched, monkeypatch, platform, command):
    monkeypatch.setattr(open_file.sys, "platform", platform)

    open_with_default_app(photo)

    assert launched == [[command, str(photo)]]


def test_missing_file_raises_instead_of_launching(launched):
    with pytest.raises(FileNotFoundError):
        open_with_default_app(Path("/no/such/photo.jpg"))

    assert launched == []
