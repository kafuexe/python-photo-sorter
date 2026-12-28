"""Copies are checked, and a move removes the original only after its copy passed."""
import errno
import os
import re
import stat
import sys
import threading
from pathlib import Path

import pytest

from src.utils import transfer
from src.utils.list_files import list_files
from src.utils.transfer import CHUNK_SIZE, CopyCheckError, copy_file, move_file, move_over

SAMPLES = Path(__file__).parents[1] / "fixtures" / "samples"
TRANSFERS = [copy_file, move_file, move_over]
CONTENT = bytes(range(256)) * 100

# Ways a copy can go wrong without the system reporting an error.
SILENT_DAMAGE = {
    "one bit flipped": lambda data: data[:500] + bytes([data[500] ^ 1]) + data[501:],
    "emptied": lambda data: b"",
    "last byte lost": lambda data: data[:-1],
    "cut in half": lambda data: data[:len(data) // 2],
    "turned to zeros": lambda data: bytes(len(data)),
    "end turned to zeros": lambda data: data[:500] + bytes(len(data) - 500),
    "two parts swapped": lambda data: data[1:2] + data[:1] + data[2:],
    "extra byte": lambda data: data + b"\0",
}


@pytest.fixture
def source(tmp_path):
    path = tmp_path / "in" / "photo.jpg"
    path.parent.mkdir()
    path.write_bytes(CONTENT)
    return path


@pytest.fixture
def dest(tmp_path):
    path = tmp_path / "out" / "photo.jpg"
    path.parent.mkdir()
    return path


@pytest.fixture
def damage_copies(monkeypatch):
    """Damage every copy after it is written and before it is checked."""
    def use(damage):
        write = transfer._write_copy

        def write_then_damage(source, partial, flush):
            written = write(source, partial, flush)
            partial.write_bytes(damage(partial.read_bytes()))
            return written
        monkeypatch.setattr(transfer, "_write_copy", write_then_damage)
    return use


def files(folder):
    return {p.name: p.read_bytes() for p in folder.iterdir()}


# ── When all goes well ─────────────────────────────────────────


@pytest.mark.parametrize("transfer_file", TRANSFERS)
@pytest.mark.parametrize("size", [0, 1, CHUNK_SIZE - 1, CHUNK_SIZE, CHUNK_SIZE + 1, 3 * CHUNK_SIZE + 7])
def test_every_size_arrives_whole(source, dest, transfer_file, size):
    content = os.urandom(size)
    source.write_bytes(content)
    transfer_file(source, dest)
    assert files(dest.parent) == {"photo.jpg": content}
    assert source.exists() == (transfer_file is copy_file)


@pytest.mark.parametrize("transfer_file", TRANSFERS)
@pytest.mark.parametrize("sample", sorted(p.name for p in SAMPLES.iterdir()))
def test_real_files_arrive_whole(tmp_path, transfer_file, sample):
    content = (SAMPLES / sample).read_bytes()
    source, out = tmp_path / sample, tmp_path / "out"
    source.write_bytes(content)
    out.mkdir()
    transfer_file(source, out / sample)
    assert files(out) == {sample: content}


@pytest.mark.parametrize("transfer_file", TRANSFERS)
@pytest.mark.parametrize("name", ["תמונה.jpg", "写真 (2).jpg", "no extension", "a.b.c.jpg", "é" * 60 + ".jpg"])
def test_any_name_works(source, dest, transfer_file, name):
    transfer_file(source, dest.with_name(name))
    assert files(dest.parent) == {name: CONTENT}


@pytest.mark.parametrize("transfer_file", TRANSFERS)
def test_the_modified_time_is_kept(source, dest, transfer_file):
    os.utime(source, (1_500_000_000, 1_500_000_000))
    transfer_file(source, dest)
    assert dest.stat().st_mtime == 1_500_000_000


@pytest.mark.parametrize("transfer_file", TRANSFERS)
def test_a_read_only_file_keeps_its_mode(source, dest, transfer_file):
    source.chmod(stat.S_IREAD)
    transfer_file(source, dest)
    assert not dest.stat().st_mode & stat.S_IWRITE
    assert dest.read_bytes() == CONTENT


@pytest.mark.parametrize("transfer_file", [copy_file, move_over])
def test_an_existing_file_is_replaced(source, dest, transfer_file):
    dest.write_bytes(b"old")
    transfer_file(source, dest)
    assert files(dest.parent) == {"photo.jpg": CONTENT}


# ── When the copy is bad ───────────────────────────────────────


@pytest.mark.parametrize("transfer_file", TRANSFERS)
@pytest.mark.parametrize("damage", SILENT_DAMAGE.values(), ids=SILENT_DAMAGE)
def test_a_damaged_copy_is_reported_and_removed(source, dest, damage_copies, transfer_file, damage):
    damage_copies(damage)
    with pytest.raises(CopyCheckError, match="photo.jpg did not match"):
        transfer_file(source, dest)
    assert files(source.parent) == {"photo.jpg": CONTENT}
    assert files(dest.parent) == {}


@pytest.mark.parametrize("where", [0, CHUNK_SIZE - 1, CHUNK_SIZE, 2 * CHUNK_SIZE + 99])
def test_one_wrong_bit_is_found_anywhere_in_a_large_file(source, dest, damage_copies, where):
    source.write_bytes(os.urandom(2 * CHUNK_SIZE + 100))
    damage_copies(lambda data: data[:where] + bytes([data[where] ^ 128]) + data[where + 1:])
    with pytest.raises(CopyCheckError):
        move_file(source, dest)
    assert source.exists() and not dest.exists()


@pytest.mark.parametrize("transfer_file", [copy_file, move_over])
def test_a_damaged_copy_does_not_touch_the_file_it_would_replace(source, dest, damage_copies, transfer_file):
    dest.write_bytes(b"old")
    damage_copies(SILENT_DAMAGE["emptied"])
    with pytest.raises(CopyCheckError):
        transfer_file(source, dest)
    assert files(dest.parent) == {"photo.jpg": b"old"}
    assert source.read_bytes() == CONTENT


@pytest.mark.parametrize("transfer_file", TRANSFERS)
def test_a_source_that_stops_early_is_reported(source, dest, monkeypatch, transfer_file):
    """Such as a phone or network drive that says it is done before the end."""
    class ShortStat:
        st_size = len(CONTENT) + 1
    monkeypatch.setattr(os, "fstat", lambda _: ShortStat)
    with pytest.raises(CopyCheckError, match="could be read"):
        transfer_file(source, dest)
    monkeypatch.undo()
    assert source.read_bytes() == CONTENT
    assert files(dest.parent) == {}


# ── When a step fails ──────────────────────────────────────────


@pytest.mark.parametrize("transfer_file", TRANSFERS)
@pytest.mark.parametrize("owner, step", [
    (transfer, "_write_copy"), (transfer, "_size_and_checksum"),
    (transfer.shutil, "copystat"), (transfer.os, "replace"),
], ids=["writing", "checking", "times", "naming"])
@pytest.mark.parametrize("error", [OSError(errno.EIO, "I/O error"), KeyboardInterrupt()], ids=["error", "stopped"])
def test_nothing_is_lost_when_a_step_fails(source, dest, monkeypatch, transfer_file, owner, step, error):
    def fail(*_args, **_kwargs):
        raise error
    monkeypatch.setattr(owner, step, fail)
    with pytest.raises(type(error)):
        transfer_file(source, dest)
    assert files(source.parent) == {"photo.jpg": CONTENT}
    assert files(dest.parent) == {}


@pytest.mark.parametrize("transfer_file", TRANSFERS)
def test_a_real_write_failure_leaves_nothing_behind(source, dest, transfer_file):
    """The system refuses to write past a size limit, as it does on a full disk."""
    resource = pytest.importorskip("resource")  # not on Windows
    source.write_bytes(bytes(3 * CHUNK_SIZE))
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    resource.setrlimit(resource.RLIMIT_FSIZE, (CHUNK_SIZE, limits[1]))
    try:
        with pytest.raises(OSError) as raised:
            transfer_file(source, dest)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    assert raised.value.errno == errno.EFBIG
    assert source.stat().st_size == 3 * CHUNK_SIZE
    assert files(dest.parent) == {}


@pytest.mark.parametrize("transfer_file", TRANSFERS)
def test_a_missing_source_leaves_nothing_behind(source, dest, transfer_file):
    source.unlink()
    with pytest.raises(FileNotFoundError):
        transfer_file(source, dest)
    assert files(dest.parent) == {}


def test_a_leftover_from_a_crash_does_not_get_in_the_way(source, dest):
    dest.with_name(dest.name + transfer.PARTIAL_SUFFIX).write_bytes(b"half a photo" * 10_000)
    move_file(source, dest)
    assert files(dest.parent) == {"photo.jpg": CONTENT}


# ── Removing the original ──────────────────────────────────────


@pytest.mark.parametrize("transfer_file", [move_file, move_over])
def test_a_move_copies_checks_and_only_then_removes(source, dest, monkeypatch, transfer_file):
    steps = []

    def record(owner, name):
        real = getattr(owner, name)

        def wrapper(*args, **kwargs):
            steps.append(name)
            return real(*args, **kwargs)
        monkeypatch.setattr(owner, name, wrapper)

    record(transfer, "_write_copy")
    record(os, "fsync")
    record(transfer, "_size_and_checksum")
    record(os, "replace")
    record(transfer, "_remove")
    transfer_file(source, dest)
    assert steps == ["_write_copy", "fsync", "_size_and_checksum", "replace", "_remove"]


def refuse_to_remove(monkeypatch, path):
    """As Windows does while another program has the file open."""
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError(errno.EACCES, "The file is in use")
        real(self, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", unlink)


def test_a_source_that_cannot_be_removed_is_not_duplicated(source, dest, monkeypatch):
    refuse_to_remove(monkeypatch, source)
    with pytest.raises(PermissionError, match="in use"):
        move_file(source, dest)
    assert files(source.parent) == {"photo.jpg": CONTENT}
    assert files(dest.parent) == {}


def test_a_good_copy_that_replaced_a_file_stays_when_its_source_does(source, dest, monkeypatch):
    dest.write_bytes(b"")
    refuse_to_remove(monkeypatch, source)
    with pytest.raises(PermissionError, match="in use"):
        move_over(source, dest)
    assert source.read_bytes() == dest.read_bytes() == CONTENT


def test_the_copy_stays_when_removing_failed_but_the_source_is_gone(source, dest, monkeypatch):
    """A network drive can report an error for something that worked."""
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        real(self, *args, **kwargs)
        raise OSError(errno.EIO, "Network error")
    monkeypatch.setattr(Path, "unlink", unlink)
    with pytest.raises(OSError, match="Network error"):
        move_file(source, dest)
    assert dest.read_bytes() == CONTENT


def windows_unlink(monkeypatch, in_use=()):
    """Windows refuses to delete a read-only file."""
    real = Path.unlink

    def unlink(self, *args, **kwargs):
        if self in in_use or not self.stat().st_mode & stat.S_IWRITE:
            raise PermissionError(errno.EACCES, "Access is denied")
        real(self, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", unlink)


def test_a_read_only_file_can_be_moved_on_windows(source, dest, monkeypatch):
    windows_unlink(monkeypatch)
    source.chmod(stat.S_IREAD)
    move_file(source, dest)
    assert not source.exists()
    assert not dest.stat().st_mode & stat.S_IWRITE


def test_a_read_only_file_in_use_stays_read_only(source, dest, monkeypatch):
    windows_unlink(monkeypatch, in_use=[source])
    source.chmod(stat.S_IREAD)
    with pytest.raises(PermissionError):
        move_file(source, dest)
    assert not source.stat().st_mode & stat.S_IWRITE
    assert files(dest.parent) == {}


def test_a_copy_never_removes_its_source(source, dest, monkeypatch):
    monkeypatch.setattr(transfer, "_remove", lambda path: pytest.fail(f"removed {path}"))
    copy_file(source, dest)
    assert source.read_bytes() == CONTENT


# ── Files that another program has open ────────────────────────


@pytest.fixture
def waits(monkeypatch):
    """Do not really wait, but collect how long it would have been."""
    seconds = []
    monkeypatch.setattr(transfer.time, "sleep", seconds.append)
    return seconds


def hold(monkeypatch, owner, name, times, code=32, only=lambda path: True):
    """Make a step fail the first times, as Windows does while another program has the file."""
    real = getattr(owner, name)
    failures = []

    def step(path, *args, **kwargs):
        if only(Path(path)) and len(failures) < times:
            error = PermissionError(errno.EACCES, "The file is in use")
            error.winerror = code
            failures.append(error)
            raise error
        return real(path, *args, **kwargs)
    monkeypatch.setattr(owner, name, step)


STEPS = [(os, "replace"), (transfer, "_size_and_checksum"), (transfer.shutil, "copystat")]


@pytest.mark.parametrize("transfer_file", TRANSFERS)
@pytest.mark.parametrize("owner, step", STEPS, ids=[name for _, name in STEPS])
@pytest.mark.parametrize("code", [5, 32, 33])
def test_a_copy_in_use_for_a_moment_still_arrives(source, dest, monkeypatch, waits,
                                                  transfer_file, owner, step, code):
    hold(monkeypatch, owner, step, times=3, code=code)
    transfer_file(source, dest)
    assert files(dest.parent) == {"photo.jpg": CONTENT}
    assert len(waits) == 3


def test_a_source_in_use_for_a_moment_is_still_removed(source, dest, monkeypatch, waits):
    hold(monkeypatch, Path, "unlink", times=2, only=lambda path: path == source)
    move_file(source, dest)
    assert files(source.parent) == {}
    assert files(dest.parent) == {"photo.jpg": CONTENT}


@pytest.mark.parametrize("transfer_file", TRANSFERS)
def test_a_copy_that_stays_in_use_is_reported_and_removed(source, dest, monkeypatch, waits,
                                                          transfer_file):
    dest.write_bytes(b"old")
    hold(monkeypatch, os, "replace", times=1000)
    hold(monkeypatch, Path, "unlink", times=2)  # free again a little later
    with pytest.raises(PermissionError, match="in use"):
        transfer_file(source, dest)
    assert source.read_bytes() == CONTENT
    assert files(dest.parent) == {"photo.jpg": b"old"}
    assert sum(waits) < 5


def test_the_reason_is_not_hidden_when_cleaning_up_fails_too(source, dest, monkeypatch, waits):
    hold(monkeypatch, Path, "unlink", times=1000)
    monkeypatch.setattr(os, "replace", lambda *_: (_ for _ in ()).throw(OSError("disk trouble")))
    with pytest.raises(OSError, match="disk trouble"):
        copy_file(source, dest)
    assert source.read_bytes() == CONTENT


def test_other_errors_are_not_tried_again(source, dest, monkeypatch, waits):
    hold(monkeypatch, os, "replace", times=1, code=112)  # the disk is full
    with pytest.raises(PermissionError):
        copy_file(source, dest)
    assert waits == []


@pytest.mark.skipif(sys.platform != "win32", reason="only Windows locks open files")
def test_a_file_that_is_really_open_elsewhere(source, dest, monkeypatch):
    real = transfer._write_copy

    def write_and_hold(original, partial, flush):
        written = real(original, partial, flush)
        reader = open(partial, "rb")
        threading.Timer(0.5, reader.close).start()
        return written
    monkeypatch.setattr(transfer, "_write_copy", write_and_hold)
    copy_file(source, dest)
    assert files(dest.parent) == {"photo.jpg": CONTENT}


def test_leftovers_are_never_listed(dest):
    """Sorting, counting, reviewing and looking for empty files all use list_files."""
    for name in ("photo.jpg", "clip.mp4"):
        (dest.parent / (name + transfer.PARTIAL_SUFFIX)).write_bytes(b"")
    assert list(list_files(dest.parent, {".jpg", ".mp4"})) == []
    assert list(list_files(dest.parent, {".jpg", ".mp4"}, only_empty=True)) == []


def test_no_other_code_moves_or_copies_files():
    src = Path(transfer.__file__).parents[1]
    calls = re.compile(r"shutil\.(move|copy\w*)|os\.rename\b")
    users = {p.name for p in src.rglob("*.py") if calls.search(p.read_text(encoding="utf-8"))}
    assert users == {"transfer.py"}  # only for copystat
