"""The gallery in the real review window. Skipped where there is no display."""
import gc
import time

import numpy as np
import pytest
from PIL import Image

tk = pytest.importorskip("tkinter")
import customtkinter as ctk

from src.models.review import Choice
from src.steps import FileFinder
from src.ui import review_window
from src.ui.gallery_view import MAX_SIZE, MIN_SIZE, SIMILAR
from src.ui.large_preview import LargePreview
from src.ui.review_window import GALLERY, ONE_BY_ONE, ReviewWindow


@pytest.fixture
def window(tmp_path, monkeypatch):
    gc.collect()  # for windows of earlier tests, see below
    try:
        root = ctk.CTk()
    except tk.TclError:
        pytest.skip("no display")
    rng = np.random.default_rng(0)
    for i in range(40):
        pixels = rng.integers(0, 8 if i % 2 else 255, (60, 80, 3), dtype=np.uint8)
        Image.fromarray(pixels).save(tmp_path / f"{i:02}.jpg")
    monkeypatch.setattr(review_window.messagebox, "showinfo", lambda *a, **k: None)
    monkeypatch.setattr(review_window.messagebox, "askyesno", lambda *a, **k: True)
    window = ReviewWindow(root, tmp_path, FileFinder())
    try:
        wait_for(window, lambda: window._session and window._session.summary().scanned == 40)
        yield window
    finally:
        window.close()
        root.destroy()
        # Tk objects must be freed on this thread. The next window's worker thread would
        # otherwise free them and wait for a main loop that tests do not run.
        del window, root
        gc.collect()


def wait_for(window, condition):
    deadline = time.time() + 10
    while not condition():
        assert time.time() < deadline, "timed out"
        window.update()
        time.sleep(0.005)


def open_gallery(window):
    window._mode.set(GALLERY)
    window._show_mode(GALLERY)
    gallery = window._gallery
    wait_for(window, lambda: gallery._visible() and all(
        gallery._photos[place][0] in gallery._images for place in gallery._visible()))
    return gallery


def click(gallery, place, button, state=0):
    x, y = gallery._corner(place)
    gallery._canvas.event_generate(f"<Button-{button}>", x=x + 20, y=y + 20, state=state)


def test_clicks_reject_keep_and_take_back(window):
    gallery = open_gallery(window)
    first, second, third = (photo for photo, _ in gallery._photos[:3])
    click(gallery, 0, 1)
    click(gallery, 1, 3)
    click(gallery, 2, 3, state=0x4)  # Ctrl
    assert window._session.choice_of(third) is Choice.skip
    assert window._session.choice_of(first) is Choice.reject
    assert window._session.choice_of(second) is Choice.keep
    click(gallery, 0, 1)
    assert window._session.choice_of(first) is None
    assert gallery._photos[0][0] == first  # nothing moved while choosing


def test_only_photos_in_view_are_loaded(window):
    gallery = open_gallery(window)
    assert len(gallery._thumbs) < 40


def test_arrow_keys_do_nothing_until_back_to_one_by_one(window):
    open_gallery(window)
    window._choose(Choice.reject)
    assert window._session.summary().reviewed == 0
    window._mode.set(ONE_BY_ONE)
    window._show_mode(ONE_BY_ONE)
    wait_for(window, window._picture_ready)
    window._choose(Choice.reject)
    assert window._session.summary().reviewed == 1


def test_deleted_photos_leave_the_gallery(window):
    gallery = open_gallery(window)
    photo = gallery._photos[0][0]
    click(gallery, 0, 1)
    window._delete()
    wait_for(window, lambda: not window._busy)
    assert not photo.path.exists()
    assert photo not in [p for p, _ in gallery._photos]


def test_select_several_then_reject_and_keep(window):
    gallery = open_gallery(window)
    photos = [photo for photo, _ in gallery._photos]
    session = window._session
    gallery.toggle_selecting()

    click(gallery, 0, 1)
    click(gallery, 2, 1)
    assert session.summary().reviewed == 0  # selecting is not choosing
    gallery.mark_selected(Choice.reject)
    assert set(session.rejected_photos()) == {photos[0], photos[2]}

    click(gallery, 1, 1)
    click(gallery, 4, 1, state=1)  # Shift
    click(gallery, 2, 1)  # a second click takes one out
    gallery.mark_selected(Choice.keep)
    kept = [p for p in photos if session.choice_of(p) is Choice.keep]
    assert kept == [photos[1], photos[3], photos[4]]
    assert session.choice_of(photos[2]) is Choice.reject


def test_leaving_select_mode_drops_the_selection(window):
    gallery = open_gallery(window)
    gallery.toggle_selecting()
    click(gallery, 0, 1)
    gallery.toggle_selecting()
    gallery.mark_selected(Choice.reject)
    assert window._session.summary().reviewed == 0
    click(gallery, 0, 1)
    assert window._session.summary().rejected == 1


def test_arrow_keys_reject_keep_skip_and_go_back(window):
    session = window._session
    window.focus_force()
    window.update()
    chosen = []
    for key, choice in (("Left", Choice.reject), ("Right", Choice.keep), ("Up", Choice.skip)):
        wait_for(window, window._picture_ready)
        chosen.append(session.current)
        window.event_generate(f"<{key}>")
        assert session.choice_of(chosen[-1]) is choice
    window.event_generate("<Down>")
    assert session.current == chosen[-1]


def open_preview(window):
    return next((w for w in window.winfo_children() if isinstance(w, LargePreview)), None)


@pytest.mark.parametrize("selecting", [False, True])
@pytest.mark.parametrize("button", [1, 2, 3])
def test_middle_click_enlarges_until_the_next_click(window, selecting, button):
    gallery = open_gallery(window)
    if selecting:
        gallery.toggle_selecting()
    click(gallery, 1, 2)
    preview = open_preview(window)
    wait_for(window, lambda: preview._loading.done() and preview.winfo_width() > 100)
    assert preview.winfo_width() == window.winfo_width()
    # The preview is on top of the gallery: Tk lists children from bottom to top. Asking what
    # is at a point on the screen would also find windows of other programs.
    assert window.winfo_children()[-1] is preview

    preview.event_generate(f"<Button-{button}>", x=200, y=300)
    window.update()
    assert open_preview(window) is None
    assert window._session.summary().reviewed == 0
    assert not gallery._selected


def test_filter_shows_rejected_and_kept_photos(window):
    gallery = open_gallery(window)
    first, second = gallery._photos[0][0], gallery._photos[1][0]
    click(gallery, 0, 1)
    click(gallery, 1, 3)

    def show(name):
        gallery._filter.set(name)
        gallery.reload()
        return [photo for photo, _ in gallery._photos]

    assert show("Rejected") == [first]
    assert show("Kept") == [second]
    assert show("Skipped") == []
    unchosen = show("Not chosen yet")
    assert len(unchosen) == 38 and first not in unchosen

    # A rejected photo can be turned into a kept one where it is shown.
    show("Rejected")
    click(gallery, 0, 3)
    assert window._session.choice_of(first) is Choice.keep
    assert show("Rejected") == []


def test_ctrl_scroll_and_slider_change_the_photo_size(window):
    gallery = open_gallery(window)
    start = gallery._size
    columns = gallery._columns()
    gallery._canvas.event_generate("<Control-Button-4>", x=100, y=100)
    assert gallery._size > start
    gallery._canvas.event_generate("<Control-Button-5>", x=100, y=100)
    gallery._canvas.event_generate("<Control-Button-5>", x=100, y=100)
    assert gallery._size < start
    assert gallery._canvas.canvasy(0) == 0  # plain scrolling did not happen

    gallery._slider._command(MAX_SIZE)
    assert gallery._size == MAX_SIZE
    assert gallery._columns() < columns
    wait_for(window, lambda: all(
        gallery._images[gallery._photos[place][0]][1] == MAX_SIZE for place in gallery._visible()))
    gallery._canvas.event_generate("<Control-Button-4>", x=100, y=100)
    assert gallery._size == MAX_SIZE


def test_photo_stays_in_view_when_the_size_changes(window):
    gallery = open_gallery(window)
    gallery._scroll("moveto", 0.5)
    place = gallery._visible()[0] + gallery._columns()
    for size in (MAX_SIZE, MIN_SIZE, 250):
        gallery.resize_photos(size, place)
        assert place in gallery._visible()


def open_similar(window, groups):
    """Show these photos as groups, whatever the app itself found."""
    wait_for(window, lambda: window._session._compared == 40)
    window._session._similar = [[photo.key for photo in group] for group in groups]
    gallery = open_gallery(window)
    gallery._filter.set(SIMILAR)
    gallery.reload()
    return gallery


def press_header_button(gallery):
    (left, top, right, bottom), _ = gallery._buttons[0]
    gallery._canvas.event_generate("<Button-1>", x=(left + right) // 2,
                                   y=(top + bottom) // 2 - int(gallery._canvas.canvasy(0)))


def test_similar_shots_are_rejected_only_with_the_button(window):
    photos = list(window._session._photos.values())
    gallery = open_similar(window, [photos[:3], photos[3:12]])
    assert window._session.summary().reviewed == 0
    # Every group starts a new row, and each photo is found where it is drawn.
    second = gallery._starts[1]
    assert gallery._corner(second)[0] == gallery._corner(0)[0]
    assert gallery._corner(second)[1] > gallery._corner(second - 1)[1]
    gallery._scroll("moveto", 1)
    assert gallery._visible()[-1] == 11
    gallery._scroll("moveto", 0)
    assert gallery._visible()[0] == 0

    group = gallery._groups[0]
    press_header_button(gallery)
    assert window._session.choice_of(group.photos[0]) is Choice.keep
    assert all(window._session.choice_of(p) is Choice.reject for p in group.photos[1:])
    assert not any(window._session._store.teaches(p.key) for p in group.photos[1:])
    assert window._session.summary().reviewed == len(group.photos)
    press_header_button(gallery)  # undo
    assert window._session.summary().reviewed == 0


def test_similar_shots_button_leaves_earlier_choices(window):
    photos = list(window._session._photos.values())[:4]
    gallery = open_similar(window, [photos])
    click(gallery, 1, 3)  # keep this one too
    kept = gallery._photos[1][0]
    press_header_button(gallery)
    assert window._session.choice_of(kept) is Choice.keep
    assert window._session.summary().rejected == 2
