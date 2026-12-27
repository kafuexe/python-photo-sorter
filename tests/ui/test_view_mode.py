"""The simple and advanced views in the real window. Skipped where there is no display."""
import json

import pytest

from src.ui.view_mode import ViewMode
from tests.ui.test_source_list import open_app, tk  # noqa: F401 (open_app is a fixture)


def switch(app, advanced):
    app._advanced_var.set(advanced)
    app._on_view_switched()
    app.update()


def shown(widget):
    return bool(widget.winfo_ismapped())


def test_starts_simple_with_the_main_buttons(open_app):
    app = open_app()
    app.update()
    assert not shown(app._file_types)
    assert not shown(app._sources.mode_switch)
    assert not shown(app._btn_review)
    assert shown(app._summary_label)
    for button in (app._btn_dry_run, app._btn_move, app._btn_copy):
        assert shown(button)


def test_switching_shows_and_hides_the_settings(open_app):
    app = open_app()
    simple_height = app.fit_height()

    switch(app, True)
    assert shown(app._file_types)
    assert shown(app._sources.mode_switch)
    assert shown(app._btn_review)
    assert not shown(app._summary_label)
    assert app.fit_height() > simple_height

    switch(app, False)
    assert not shown(app._file_types)
    assert app.fit_height() == simple_height


def test_window_keeps_height_added_by_the_user(open_app):
    app = open_app()
    app.update()
    added = 40
    app.geometry(f"{app.winfo_width()}x{app.winfo_height() + added}")
    app.update()

    switch(app, True)
    assert app.winfo_height() == app.fit_height() + added
    switch(app, False)
    assert app.winfo_height() == app.fit_height() + added


def test_view_is_remembered(open_app):
    app = open_app()
    switch(app, True)
    app._on_closing()

    app = open_app()
    app.update()
    assert app._advanced_var.get()
    assert shown(app._file_types)


def test_simple_view_keeps_and_describes_the_advanced_settings(open_app, tmp_path):
    (tmp_path / "config.json").write_text(json.dumps({
        "date_format": "%Y-%m", "selected_extensions": ["jpg"], "handle_unknown": False,
        "same_name": "skip", "source_mode": "multiple", "source_list": ["/a", "/b"],
        "ignore_patterns": ["^IMG", "tmp"],
    }))
    app = open_app()
    app.update()

    summary = app._summary_label.cget("text")
    assert "Folders: 2024-01" in summary
    assert "File types: 1 of" in summary
    assert "Files without a date: stay in the source" in summary
    assert "Same name, different photo: Skip" in summary
    assert "Ignore files: 2 patterns" in summary
    assert shown(app._sources._multiple)
    assert app._get_same_name() == "skip"
    assert app._sources.get_active() == ["/a", "/b"]


def test_summary_follows_changes_made_in_the_advanced_view(open_app):
    app = open_app()
    switch(app, True)
    app._format_var.set("%Y")
    switch(app, False)
    assert "Folders: 2024\n" in app._summary_label.cget("text")


@pytest.mark.parametrize("place", [
    lambda widget: widget.pack(side=tk.LEFT, padx=7),
    lambda widget: widget.grid(row=2, column=3, padx=7),
])
def test_registered_widget_returns_where_it_was(open_app, place):
    frame = tk.Frame(open_app())
    widget = tk.Label(frame)
    place(widget)
    info = widget.pack_info if widget.winfo_manager() == "pack" else widget.grid_info
    before = info()

    view = ViewMode()
    view.advanced_only(widget)
    assert not widget.winfo_manager()
    view.set_advanced(True)
    assert info() == before


def test_simple_view_says_when_corrupted_files_are_replaced(open_app):
    app = open_app()
    app.update()
    assert "Corrupted" not in app._summary_label.cget("text")
    height = app.fit_height()

    switch(app, True)
    app._replace_corrupted_var.set(True)
    switch(app, False)
    assert "Corrupted files: replaced" in app._summary_label.cget("text")
    assert app._processor._get_replace_corrupted()
    assert app.fit_height() > height


def test_replacing_corrupted_files_is_off_at_first_and_remembered(open_app):
    app = open_app()
    assert app._get_current_config()["replace_corrupted"] is False
    app._replace_corrupted_var.set(True)
    app._on_closing()
    assert open_app()._replace_corrupted_var.get()
