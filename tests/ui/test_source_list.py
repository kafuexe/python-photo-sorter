"""The source picker in the real window. Skipped where there is no display."""
import json
import time

import pytest

tk = pytest.importorskip("tkinter")

from src.handlers.registry import HandlerRegistry
from src.handlers.whatsapp_handler import WhatsAppHandler
from src.services.config_service import ConfigService
from src.services.processing_service import ProcessingService
from src.steps import DestinationResolver, FileExecutor, FileFinder, MetadataExtractor
from src.ui import processing_controller
from src.ui.app_window import AppWindow


@pytest.fixture
def open_app(tmp_path):
    try:
        tk.Tk().destroy()
    except tk.TclError:
        pytest.skip("no display")

    windows = []

    def open_window():
        registry = HandlerRegistry()
        registry.register(WhatsAppHandler())
        service = ProcessingService(FileFinder(), MetadataExtractor(registry),
                                    DestinationResolver(), FileExecutor())
        app = AppWindow(ConfigService(tmp_path / "config.json"), service, registry)
        windows.append(app)
        return app

    yield open_window
    for app in windows:
        if app.children:
            app.destroy()


def wait_for(app, condition):
    """Run the main loop, which background threads need, until condition() is true."""
    deadline = time.time() + 5

    def check():
        if condition() or time.time() > deadline:
            app.quit()
        else:
            app.after(10, check)

    app.after(0, check)
    app.mainloop()
    assert condition(), "timed out"


def test_starts_with_a_single_source(open_app):
    app = open_app()
    assert app._sources.mode == "single"
    assert app._sources.get_active() == []


def test_old_config_opens_its_source_in_single_mode(open_app, tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({"input_dir": "/photos"}))
    app = open_app()
    assert app._sources.mode == "single"
    assert app._sources.get_active() == ["/photos"]


def test_switching_modes_keeps_both_values(open_app):
    sources = open_app()._sources
    sources._single.set("/one")
    sources.set_mode("multiple")
    sources.add_folder("/a")
    sources.add_folder("/b")
    sources.set_mode("single")
    assert sources.get_active() == ["/one"]
    sources.set_mode("multiple")
    assert sources.get_active() == ["/a", "/b"]


@pytest.mark.parametrize("mode", ["single", "multiple"])
def test_list_and_mode_survive_a_restart(open_app, mode):
    app = open_app()
    app._sources.add_folder("/a")
    app._sources.add_folder("/b")
    app._sources.set_mode(mode)
    app._on_closing()

    sources = open_app()._sources
    assert sources.mode == mode
    assert sources.folders == ["/a", "/b"]


def test_add_ignores_repeats_and_remove_drops_one(open_app):
    sources = open_app()._sources
    for folder in ("/a", "/b", "/a"):
        sources.add_folder(folder)
    assert sources.folders == ["/a", "/b"]
    sources.remove_folder("/a")
    assert sources.folders == ["/b"]


def test_count_and_dry_run_cover_every_source(open_app, tmp_path):
    app = open_app()
    app._file_types.set_selected(["jpg"])
    app._output_dir.set(str(tmp_path / "out"))
    app._sources.set_mode("multiple")
    for i in (1, 2):
        folder = tmp_path / f"src{i}"
        folder.mkdir()
        (folder / f"IMG-2024061{i}-WA0001.jpg").write_bytes(b"x")
        app._sources.add_folder(str(folder))
    wait_for(app, lambda: app._file_count_var.get() == "Found 2 files")

    app._on_dry_run_click()
    wait_for(app, lambda: not app._processor.is_processing)
    assert app._tree_summary_label.cget("text").startswith("Would sort 2 files")


def test_missing_source_is_named_and_blocks_the_run(open_app, tmp_path, monkeypatch):
    errors = []
    monkeypatch.setattr(processing_controller.messagebox, "showerror",
                        lambda title, text: errors.append(text))
    app = open_app()
    app._file_types.set_selected(["jpg"])
    app._output_dir.set(str(tmp_path / "out"))
    app._sources.set_mode("multiple")
    app._sources.add_folder(str(tmp_path))
    app._sources.add_folder(str(tmp_path / "unplugged"))

    app._on_dry_run_click()

    assert not app._processor.is_processing
    assert str(tmp_path / "unplugged") in errors[0]
    wait_for(app, lambda: "1 source folder not found" in app._file_count_var.get())
