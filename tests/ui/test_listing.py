"""What the window shows while a run is looking for files."""
import json
import threading

import pytest

pytest.importorskip("tkinter")

from src.steps import FileFinder
from src.steps.file_finder import recursive_finder
from src.ui import file_counter, processing_controller
from tests.ui.test_source_list import open_app, wait_for  # noqa: F401 (open_app is a fixture)


@pytest.fixture
def app(open_app, tmp_path):  # noqa: F811
    """Two sources, with one and two photos."""
    folders = []
    for name, count in (("a", 1), ("b", 2)):
        folder = tmp_path / name
        folder.mkdir()
        for i in range(count):
            (folder / f"IMG-20240615-WA000{count}{i}.jpg").write_bytes(b"x")
        folders.append(str(folder))
    (tmp_path / "out").mkdir()
    (tmp_path / "config.json").write_text(json.dumps({
        "source_mode": "multiple", "source_list": folders, "output_dir": str(tmp_path / "out"),
        "selected_extensions": ["jpg"], "replace_corrupted": True}))
    app = open_app()
    app._processor._log_service._log_dir = tmp_path / "logs"
    return app


@pytest.fixture
def slow_drive(monkeypatch):
    """Holds the listing before the last photo of the second source until it is set."""
    go_on = threading.Event()
    real = recursive_finder.list_files

    def slow(root, suffixes, is_cancelled=lambda: False):
        for path in real(root, suffixes, is_cancelled):
            yield path
            if root.name == "b":
                while not go_on.wait(0.01):
                    if is_cancelled():
                        return
    monkeypatch.setattr(recursive_finder, "list_files", slow)
    yield go_on
    go_on.set()


def progress(app):
    return app._progress_label.cget("text")


def test_a_slow_listing_shows_how_far_it_is(app, slow_drive):
    app._on_dry_run_click()
    wait_for(app, lambda: progress(app) == "Listing files: 2 found (source 2 of 2)")
    slow_drive.set()
    wait_for(app, lambda: not app._processor.is_processing)
    assert app._status_var.get().startswith("Dry run complete")
    assert app._tree_summary_label.cget("text").startswith("Would sort 3 files")


def test_stop_works_while_files_are_listed(app, slow_drive):
    app._on_dry_run_click()
    wait_for(app, lambda: "source 2 of 2" in progress(app))
    app._on_dry_run_click()
    wait_for(app, lambda: not app._processor.is_processing)
    assert app._status_var.get().startswith("Dry run stopped")


def test_one_source_is_not_numbered(app, slow_drive, tmp_path):
    app._sources.set_mode("single")
    app._sources._single.set(str(tmp_path / "b"))
    app._on_dry_run_click()
    wait_for(app, lambda: progress(app) == "Listing files: 1 found")
    slow_drive.set()
    wait_for(app, lambda: not app._processor.is_processing)


def test_the_count_waits_for_the_run(app, slow_drive, monkeypatch):
    """Two searches at once slow each other down, most of all on a hard disk."""
    counting = threading.Event()
    stopped = threading.Event()
    real = file_counter.list_files

    def endless(root, suffixes, is_cancelled):
        counting.set()
        while not is_cancelled():
            pass
        stopped.set()
        yield from ()
    monkeypatch.setattr(file_counter, "list_files", endless)
    app._counter.schedule()
    wait_for(app, counting.is_set)
    assert app._file_count_var.get() == "Scanning..."

    app._on_dry_run_click()
    assert stopped.wait(5)
    assert app._file_count_var.get() == "Not counted yet"

    monkeypatch.setattr(file_counter, "list_files", real)
    slow_drive.set()
    wait_for(app, lambda: app._file_count_var.get() == "Found 3 files")
    assert app._status_var.get().startswith("Dry run complete")


@pytest.mark.parametrize("start", ["dry run", "copy"])
def test_a_run_that_breaks_says_so(app, monkeypatch, start):
    def broken(*_args, **_kwargs):
        raise OSError("The drive was removed")
    monkeypatch.setattr(FileFinder, "find", broken)
    shown = []
    monkeypatch.setattr(processing_controller.messagebox, "askyesno", lambda *a, **k: True)
    monkeypatch.setattr(processing_controller.messagebox, "showerror", lambda title, text: shown.append(text))
    if start == "dry run":
        app._on_dry_run_click()
    else:
        app._processor.start(start)
    wait_for(app, lambda: shown)
    assert "The drive was removed" in shown[0]
    assert not app._processor.is_processing
    for button in (app._btn_dry_run, app._btn_move, app._btn_copy):
        assert button.cget("state") == "normal"
    assert app._btn_dry_run.cget("text") == "Dry Run"
