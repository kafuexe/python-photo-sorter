import tkinter as tk

import pytest

from src.services.config_service import DEFAULTS
from src.ui.widgets.file_type_selector import FileTypeSelector, group_extensions
from tests.test_real_samples import registry


def test_every_supported_type_is_under_its_kind():
    groups = group_extensions(registry().get_all_extensions())
    assert groups == {
        "Photos": ["avif", "heic", "heif", "hif", "jp2", "jpeg", "jpg", "png", "tif", "tiff", "webp"],
        "RAW": ["arw", "cr2", "cr3", "dcr", "dng", "kdc", "nef", "orf", "pef", "raf", "rw2", "rwl",
                "srw", "x3f"],
        "Videos": ["3g2", "3gp", "avi", "flv", "m2ts", "m4v", "mkv", "mov", "mp4", "mts", "webm",
                   "wmv"],
    }


def test_a_new_install_ticks_common_photos_and_every_video():
    assert group_extensions(set(DEFAULTS["selected_extensions"])) == {
        "Photos": ["heic", "jpeg", "jpg", "png", "tif", "tiff", "webp"],
        "Videos": group_extensions(registry().get_all_extensions())["Videos"],
    }


def test_a_kind_without_types_is_left_out():
    assert group_extensions({"jpg", "mp4"}) == {"Photos": ["jpg"], "Videos": ["mp4"]}


@pytest.fixture
def selector():
    import customtkinter as ctk

    try:
        window = ctk.CTk()
    except tk.TclError:
        pytest.skip("no display")
    window.changes = 0

    def changed():
        window.changes += 1

    selector = FileTypeSelector(window, {"jpg", "png", "nef", "mp4"}, on_change=changed)
    yield selector
    window.destroy()


def tab_texts(selector):
    return [tab.cget("text") for tab in selector._tabs.values()]


def test_tabs_count_the_saved_types(selector):
    selector.set_selected(["JPG", "mp4", "gone"])
    assert sorted(selector.get_selected()) == ["jpg", "mp4"]
    assert tab_texts(selector) == ["Photos 1/2", "RAW 0/1", "Videos 1/1"]
    assert selector.master.changes == 0


def test_all_box_ticks_only_its_own_kind(selector):
    selector._group_vars["Photos"].set(True)
    selector._on_group_toggled("Photos")
    assert sorted(selector.get_selected()) == ["jpg", "png"]
    assert selector.master.changes == 1


def test_all_box_follows_single_types(selector):
    selector.set_selected(["jpg", "png"])
    assert selector._group_vars["Photos"].get()
    selector._vars["png"].set(False)
    selector._changed()
    assert not selector._group_vars["Photos"].get()
    assert tab_texts(selector)[0] == "Photos 1/2"
