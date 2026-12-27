"""Double-clicking in the dry run tree, using a real Treeview (skipped without a display)."""
from unittest.mock import MagicMock

import pytest

tk = pytest.importorskip("tkinter")
from tkinter import ttk

from src.models.file_result import FileResult, FileStatus
from src.ui import processing_controller
from src.ui.processing_controller import REPLACES_TAG, STILL_EMPTY_TAG, ProcessingController

WIDGETS = ("btn_move", "btn_copy", "btn_dry_run", "progress_frame", "progress_bar",
           "progress_label", "timing_label", "breakdown_label", "current_file_label",
           "tree_frame", "tree_summary_label", "status_var")


@pytest.fixture
def root():
    try:
        root = tk.Tk()
    except tk.TclError:
        pytest.skip("no display")
    yield root
    root.destroy()


@pytest.fixture
def tree(root):
    tree = ttk.Treeview(root, show="tree", selectmode="none")
    tree.pack()
    return tree


@pytest.fixture
def source(tmp_path):
    return tmp_path / "in" / "a.jpg"


@pytest.fixture
def controller(root, tree, source, tmp_path):
    out = tmp_path / "out"
    controller = ProcessingController(
        window=root, processing_service=MagicMock(), log_service=MagicMock(),
        get_input_dirs=lambda: [str(source.parent)], get_output_dir=lambda: str(out),
        get_extensions=lambda: [".jpg"], get_format=lambda: "%Y", get_unknown=lambda: True,
        get_same_name=lambda: "skip",
        get_ignore_patterns=lambda: [], get_replace_corrupted=lambda: False,
        on_start=lambda: None, on_finish=lambda: None,
        tree_view=tree, **{name: MagicMock() for name in WIDGETS},
    )
    controller._on_progress_dry(
        FileResult(source=source, destination=out / "2024" / "a.jpg", status=FileStatus.success))
    return controller


@pytest.fixture
def opened(monkeypatch):
    paths = []
    monkeypatch.setattr(processing_controller, "open_with_default_app", paths.append, raising=False)
    return paths


def double_click(tree, item):
    tree.see(item)
    tree.update()
    x, y, _, height = tree.bbox(item)
    for _ in range(2):
        tree.event_generate("<ButtonPress-1>", x=x + 40, y=y + height // 2)
        tree.event_generate("<ButtonRelease-1>", x=x + 40, y=y + height // 2)
    tree.update()


def test_double_click_on_picture_opens_the_source_file(controller, tree, source, opened):
    folder = tree.get_children()[0]

    double_click(tree, tree.get_children(folder)[0])

    assert opened == [source]


def test_double_click_on_folder_expands_it_and_opens_nothing(controller, tree, opened):
    folder = tree.get_children()[0]

    double_click(tree, folder)

    assert opened == []
    assert tree.item(folder, "open")


def test_failure_to_open_is_shown(controller, tree, source, monkeypatch):
    shown = []

    def fail(path):
        raise OSError("no app for this format")

    monkeypatch.setattr(processing_controller, "open_with_default_app", fail, raising=False)
    monkeypatch.setattr(processing_controller.messagebox, "showerror",
                        lambda title, message: shown.append(message))

    double_click(tree, tree.get_children(tree.get_children()[0])[0])

    assert len(shown) == 1
    assert source.name in shown[0]
    assert "no app for this format" in shown[0]


def rows(tree, parent=""):
    """Every row with its tags, by name."""
    found = {}
    for item in tree.get_children(parent):
        found[tree.item(item, "text")] = set(tree.item(item, "tags"))
        found.update(rows(tree, item))
    return found


def test_photos_and_videos_are_told_apart(controller, tree, tmp_path):
    for name in ("b.MP4", "c.heic", "d.mov"):
        controller._add_to_tree(tmp_path / "out" / "2024" / name, tmp_path / name)

    assert rows(tree) == {"2024": set(), "a.jpg": {"photo"}, "b.MP4": {"video"},
                          "c.heic": {"photo"}, "d.mov": {"video"}}


def test_a_replacement_and_its_folders_are_marked(controller, tree, tmp_path):
    controller._add_to_tree(tmp_path / "out" / "2024" / "b.jpg", tmp_path / "b.jpg", REPLACES_TAG)
    controller._add_to_tree(tmp_path / "out" / "2025" / "c.jpg", tmp_path / "c.jpg")

    marked = {name for name, tags in rows(tree).items() if "replaces" in tags}
    assert marked == {"2024", "b.jpg  (replaces a corrupted file)"}


def test_empty_files_without_a_good_copy_are_listed(controller, tree, tmp_path):
    controller._add_to_tree(tmp_path / "out" / "2024" / "b.jpg", tmp_path / "b.jpg", REPLACES_TAG)
    for folder in ("2024", "2025"):
        path = tmp_path / "out" / folder / "c.jpg"
        controller._add_to_tree(path, path, STILL_EMPTY_TAG)

    found = rows(tree)
    assert found["c.jpg  (empty, no good copy found)"] == {"photo", STILL_EMPTY_TAG}
    assert found["2024"] == {REPLACES_TAG}  # a replacement shows over an empty file
    assert found["2025"] == {STILL_EMPTY_TAG}
