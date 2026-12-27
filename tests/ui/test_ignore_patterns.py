import time
import tkinter as tk
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.ui import processing_controller
from src.ui.file_counter import FileCounter
from src.ui.ignore_window import IgnoreWindow
from tests.ui.test_processing_controller import WIDGETS, FakeWindow


def make_controller(tmp_path, patterns):
    return processing_controller.ProcessingController(
        window=FakeWindow(), processing_service=MagicMock(), log_service=MagicMock(),
        get_input_dirs=lambda: [str(tmp_path)], get_output_dir=lambda: "out",
        get_extensions=lambda: ["jpg"], get_format=lambda: "%Y", get_unknown=lambda: True,
        get_same_name=lambda: "skip", get_ignore_patterns=lambda: patterns, get_replace_corrupted=lambda: False,
        on_start=lambda: None, on_finish=lambda: None,
        **{name: MagicMock() for name in WIDGETS},
    )


def test_a_run_gets_the_patterns(tmp_path):
    assert make_controller(tmp_path, ["^a"])._build_config("move").ignore_patterns == ["^a"]


def test_nothing_starts_while_a_pattern_is_invalid(tmp_path, monkeypatch):
    box = MagicMock()
    monkeypatch.setattr(processing_controller, "messagebox", box)
    controller = make_controller(tmp_path, ["^a", "("])
    controller.start("move")
    controller.start_dry_run()
    assert not controller.is_processing
    assert box.showerror.call_count == 2
    box.askyesno.assert_not_called()


def count_text(tmp_path, patterns):
    for name in ["a.jpg", "b.jpg", "c.jpg", "b.txt"]:
        (tmp_path / name).write_bytes(b"")
    window, text = FakeWindow(), MagicMock()
    counter = FileCounter(window, text, MagicMock(), lambda: [str(tmp_path)], lambda: ["jpg"],
                          lambda: patterns, lambda: False)
    counter._run()
    deadline = time.monotonic() + 5
    while text.set.call_args.args[0] == "Scanning..." and not window.pending:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    window.run_pending()
    return text.set.call_args.args[0]


@pytest.mark.parametrize("patterns, expected", [
    ([], "Found 3 files"),
    (["^b"], "Found 2 files (1 ignored)"),
    (["("], "Fix the invalid ignore pattern"),
])
def test_the_count_says_how_many_are_ignored(tmp_path, patterns, expected):
    assert count_text(tmp_path, patterns) == expected


@pytest.fixture
def open_window():
    import customtkinter as ctk

    try:
        root = ctk.CTk()
    except tk.TclError:
        pytest.skip("no display")
    changes = []
    yield lambda patterns: (IgnoreWindow(root, patterns, changes.append), changes)
    root.destroy()


def test_each_pattern_has_its_own_row(open_window):
    window, changes = open_window(["^a", "^b"])
    assert window.patterns == ["^a", "^b"]
    window.add_row("^c")
    assert changes[-1] == ["^a", "^b", "^c"]
    window.remove_row(window.rows[0])
    assert changes[-1] == ["^b", "^c"]


def test_the_window_starts_with_an_empty_row_that_is_not_a_pattern(open_window):
    window, _ = open_window([])
    assert len(window.rows) == 1
    assert window.patterns == []


def test_removing_the_last_row_leaves_an_empty_one(open_window):
    window, changes = open_window(["^a"])
    window.remove_row(window.rows[0])
    assert len(window.rows) == 1
    assert changes[-1] == []


def test_a_row_says_what_is_wrong_with_its_pattern(open_window):
    window, _ = open_window(["^a", "("])
    good, bad = window.rows
    assert good.problem.cget("text") == ""
    assert bad.problem.cget("text")
    bad.text.set("b")
    assert bad.problem.cget("text") == ""
