from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.models.file_result import FileResult, FileStatus
from src.ui import processing_controller
from src.ui.processing_controller import ProcessingController

WIDGETS = (
    "btn_move", "btn_copy", "btn_dry_run", "progress_frame", "progress_bar",
    "progress_label", "timing_label", "breakdown_label", "current_file_label",
    "tree_frame", "tree_view", "tree_summary_label", "status_var",
)


class FakeWindow:
    """Holds after() callbacks until the test runs them."""

    def __init__(self):
        self.pending = {}
        self._next_id = 0

    def after(self, _ms, callback, *args):
        self._next_id += 1
        self.pending[self._next_id] = (callback, args)
        return self._next_id

    def fit_height(self):
        pass

    def after_cancel(self, after_id):
        del self.pending[after_id]

    def run_pending(self):
        pending, self.pending = self.pending, {}
        for callback, args in pending.values():
            callback(*args)


@pytest.fixture
def window():
    return FakeWindow()


@pytest.fixture
def controller(window):
    return ProcessingController(
        window=window,
        processing_service=MagicMock(),
        log_service=MagicMock(),
        get_input_dirs=lambda: ["in"],
        get_output_dir=lambda: "out",
        get_extensions=lambda: ["jpg"],
        get_format=lambda: "%Y",
        get_unknown=lambda: True,
        get_same_name=lambda: "skip",
        get_ignore_patterns=lambda: [], get_replace_corrupted=lambda: False,
        on_start=lambda: None, on_finish=lambda: None,
        **{name: MagicMock() for name in WIDGETS},
    )


def sorted_file(i):
    name = f"{i}.jpg"
    return FileResult(Path("in") / name, Path("out") / "2024" / name, FileStatus.success)


def label_text(label):
    return label.configure.call_args.kwargs["text"]


def test_many_files_are_drawn_once_with_the_latest_state(controller, window):
    controller._on_total(500)
    controller._progress_label.reset_mock()
    controller._progress_bar.reset_mock()

    for i in range(500):
        controller._on_progress_dry(sorted_file(i))
    window.run_pending()

    controller._progress_bar.set.assert_called_once_with(1.0)
    controller._progress_label.configure.assert_called_once_with(text="500/500")
    assert "500 sorted" in label_text(controller._breakdown_label)
    assert "499.jpg" in label_text(controller._current_file_label)


def test_files_after_a_redraw_are_drawn_too(controller, window):
    controller._on_total(2)
    controller._progress_bar.reset_mock()
    for i in range(2):
        controller._on_progress(sorted_file(i))
        window.run_pending()

    assert controller._progress_bar.set.call_count == 2
    assert label_text(controller._progress_label) == "2/2"


def test_every_file_is_added_to_the_preview(controller):
    for i in range(50):
        controller._on_progress_dry(sorted_file(i))

    assert controller._tree_view.insert.call_count == 51  # the 2024 folder and its files


def test_a_waiting_redraw_does_not_replace_the_final_status(controller, window):
    controller._on_progress_dry(sorted_file(0))
    controller._on_complete_dry([sorted_file(0)], stats=MagicMock(folder_counts={}, still_empty=[]))
    window.run_pending()

    controller._status_var.set.assert_called_once()
    assert "Dry run complete" in controller._status_var.set.call_args.args[0]


def test_the_summary_counts_replaced_files_only_when_there_are_some(controller):
    replaced = sorted_file(0)
    replaced.replaced_corrupted = True
    controller._on_complete_dry([sorted_file(1)], stats=MagicMock(folder_counts={}, still_empty=[]))
    assert "corrupted" not in label_text(controller._tree_summary_label)
    controller._on_complete_dry([replaced, sorted_file(1)], stats=MagicMock(folder_counts={}, still_empty=[]))
    assert "1 replacing corrupted files" in label_text(controller._tree_summary_label)


def test_a_run_replaces_corrupted_files_only_when_turned_on(controller):
    assert controller._build_config("copy").replace_corrupted is False
    controller._get_replace_corrupted = lambda: True
    assert controller._build_config("copy").replace_corrupted is True


@pytest.fixture
def box(monkeypatch):
    box = MagicMock()
    monkeypatch.setattr(processing_controller, "messagebox", box)
    return box


def failed_file(i):
    return FileResult(Path("in") / f"{i}.jpg", status=FileStatus.error, error=f"reason {i}")


def test_a_run_without_failures_ends_with_a_plain_message(controller, box):
    controller._on_complete([sorted_file(0)], MagicMock(total=1.0, folder_counts={}), None)
    box.showwarning.assert_not_called()
    box.showinfo.assert_called_once()


def test_failures_are_named_with_their_reasons_at_the_end(controller, box):
    controller._on_complete([sorted_file(0), failed_file(1)], MagicMock(total=1.0, folder_counts={}), None)
    box.showinfo.assert_not_called()
    text = box.showwarning.call_args.args[1]
    assert str(Path("in") / "1.jpg") in text and "reason 1" in text
    assert "0.jpg" not in text and "more" not in text


def test_a_long_list_of_failures_is_cut_short(controller, box):
    controller._on_complete([failed_file(i) for i in range(12)], MagicMock(total=1.0, folder_counts={}), None)
    text = box.showwarning.call_args.args[1]
    assert "reason 4" in text and "reason 5" not in text
    assert "7 more" in text


def test_long_times_are_shown_in_minutes_and_hours(controller, window):
    controller._on_total(1001)
    controller._on_progress_dry(sorted_file(0))
    controller._start_time = processing_controller.time.perf_counter() - 4
    window.run_pending()
    assert "1 h 7 min remaining" in label_text(controller._timing_label)
