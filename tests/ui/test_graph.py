"""The graph in the real review window. Skipped where there is no display."""
import numpy as np
import pytest

pytest.importorskip("tkinter")

from src.models.review import Choice
from src.ui.graph_view import GROUPS, PHOTOS, chance_colors, link_quality, photo_sizes
from src.ui.large_preview import LargePreview
from src.ui.review_window import GRAPH, ONE_BY_ONE
from src.ui.gallery_view import GalleryView
from .test_gallery import wait_for, window  # noqa: F401 (window is a fixture)


def test_links_to_photos_that_will_be_kept_make_a_photo_larger():
    chances = np.array([0.5, 0.01, 0.01, 0.99, 0.99, 0.5])
    good, bad = np.array([[0, 1], [0, 2]]), np.array([[0, 3], [0, 4]])
    one_good = photo_sizes(chances, good[:1])[0]
    assert photo_sizes(chances, good)[0] > one_good > photo_sizes(chances, bad)[0]
    assert link_quality(chances, np.array([[1, 2]])) > link_quality(chances, np.array([[1, 3]]))


def test_colors_go_from_green_to_red_and_gray_is_unknown():
    green, red, gray = chance_colors(np.array([0, 1, np.nan]))
    assert green[1] > green[0] and red[0] > red[1]
    assert np.ptp(gray) < 20


def open_graph(window):  # noqa: F811
    window._mode.set(GRAPH)
    window._show_mode(GRAPH)
    graph = window._graph
    wait_for(window, lambda: len(graph._shown))
    return graph


def click(graph, node):
    x, y = (int(v) for v in graph._centers[node])
    graph._canvas.event_generate("<ButtonPress-1>", x=x, y=y)
    graph._canvas.event_generate("<ButtonRelease-1>", x=x, y=y)


def drag(graph, button, start, end):
    canvas = graph._canvas
    canvas.event_generate(f"<ButtonPress-{button}>", x=start[0], y=start[1])
    canvas.event_generate(f"<B{button}-Motion>", x=end[0], y=end[1])
    canvas.event_generate(f"<ButtonRelease-{button}>", x=end[0], y=end[1])


def open_preview(window, graph, node):  # noqa: F811
    click(graph, node)
    preview = next(child for child in window.winfo_children() if isinstance(child, LargePreview))
    wait_for(window, preview._loading.done)
    return preview


def test_colors_follow_choices_and_a_skip_is_unknown(window):  # noqa: F811
    photos = window._session.metadata()[0]
    for photo, choice in zip(photos, (Choice.reject, Choice.keep, Choice.skip)):
        window._session.mark(photo, choice)
    graph = open_graph(window)
    assert graph._chances[0] == 1 and graph._chances[1] == 0 and np.isnan(graph._chances[2])
    assert graph._chosen[:3].tolist() == [True, True, False]


def test_choose_in_the_photo_opened_from_the_graph(window):  # noqa: F811
    graph = open_graph(window)
    photo = graph._graph.photos[0]
    for key, chance, choice in (("<Left>", 1, Choice.reject), ("<Right>", 0, Choice.keep),
                                ("<Right>", None, None)):  # the same again takes it back
        preview = open_preview(window, graph, 0)
        preview.focus_force()
        window.update()
        preview.event_generate(key)
        assert not preview.winfo_exists()
        assert window._session.choice_of(photo) is choice
        assert graph._chances[0] == chance if chance is not None else np.isnan(graph._chances[0])


def test_a_dragged_area_opens_in_the_gallery(window):  # noqa: F811
    graph = open_graph(window)
    width, height = graph._canvas.winfo_width(), graph._canvas.winfo_height()
    drag(graph, 1, (0, 0), (width // 2, height))
    left = {graph._graph.photos[i] for i in np.flatnonzero(graph._centers[:, 0] <= width // 2)}
    assert 0 < len(left) < 40 and len(graph._picked) == len(left)

    graph._pick_button.invoke()
    gallery: GalleryView = window._gallery
    assert {photo for photo, _ in gallery._photos} == left
    gallery.toggle_selecting()
    gallery.select_all()
    gallery.mark_selected(Choice.reject)
    assert set(window._session.chosen(Choice.reject)) == left
    gallery.show_only(None)
    assert len(gallery._photos) == 40 - len(left)


def test_dragging_picks_whole_groups_and_the_other_button_moves(window):  # noqa: F811
    graph = open_graph(window)
    middle = graph._middle.copy()
    drag(graph, 3, (100, 100), (150, 120))
    assert (graph._middle < middle).all() and len(graph._picked) == 0
    graph._layout.set(GROUPS)
    graph._start_view()
    drag(graph, 1, (0, 0), (graph._canvas.winfo_width() - 1, graph._canvas.winfo_height() - 1))
    assert len(graph._picked) == 40


def test_many_photos_start_with_room_between_them(window, monkeypatch):  # noqa: F811
    monkeypatch.setattr("src.ui.graph_view.SPACING", 400)  # as if there were many
    graph = open_graph(window)
    assert graph._zoom > 1 and abs(graph._spacing() - 400) < 1
    graph._show_all()
    assert graph._zoom == 1


def test_click_opens_a_group(window):  # noqa: F811
    graph = open_graph(window)
    graph._layout.set(GROUPS)
    graph._show_all()
    click(graph, 0)
    assert graph._layout.get() == PHOTOS
    assert set(graph._graph.group_of[graph._shown]) == {0}
    assert len(graph._picked) == (graph._graph.group_of == 0).sum()
    graph._show_all()
    assert len(graph._shown) == 40


def test_arrow_keys_work_again_after_the_graph(window):  # noqa: F811
    open_graph(window)
    window._choose(Choice.reject)
    assert window._session.summary().reviewed == 0
    window._mode.set(ONE_BY_ONE)
    window._show_mode(ONE_BY_ONE)
    wait_for(window, window._picture_ready)
    window._choose(Choice.reject)
    assert window._session.summary().reviewed == 1


def test_graph_follows_a_removal(window):  # noqa: F811
    graph = open_graph(window)
    for photo in window._session.metadata()[0][:5]:
        window._session.mark(photo, Choice.reject)
    window._delete()
    wait_for(window, lambda: not window._busy and len(graph._shown) == 35)


def test_clicking_the_path_opens_the_folder_and_the_photo_still_closes(  # noqa: F811
        window, monkeypatch):
    opened = []
    monkeypatch.setattr("src.ui.large_preview.open_with_default_app", opened.append)
    wait_for(window, window._picture_ready)
    window._name_label._label.event_generate("<Button-1>")  # below a photo, one by one
    assert opened == [window._folder]

    preview = open_preview(window, open_graph(window), 0)
    wait_for(window, lambda: preview.bbox("path"))
    left, top, right, bottom = preview.bbox("path")
    preview.event_generate("<Button-1>", x=(left + right) // 2, y=(top + bottom) // 2)
    assert opened == [window._folder] * 2 and preview.winfo_exists()
    preview.event_generate("<Button-1>", x=preview.winfo_width() // 2, y=100)
    assert len(opened) == 2 and not preview.winfo_exists()
