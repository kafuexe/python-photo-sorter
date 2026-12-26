"""The graph in the real review window. Skipped where there is no display."""
import numpy as np
import pytest

pytest.importorskip("tkinter")

from src.models.review import Choice
from src.ui.graph_view import GROUPS, PHOTOS, chance_colors, link_quality, photo_sizes
from src.ui.large_preview import LargePreview
from src.ui.review_window import GRAPH, ONE_BY_ONE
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


def test_colors_follow_choices_and_a_skip_is_unknown(window):  # noqa: F811
    photos = window._session.metadata()[0]
    for photo, choice in zip(photos, (Choice.reject, Choice.keep, Choice.skip)):
        window._session.mark(photo, choice)
    graph = open_graph(window)
    assert graph._chances[0] == 1 and graph._chances[1] == 0 and np.isnan(graph._chances[2])
    assert graph._chosen[:3].tolist() == [True, True, False]


def test_click_enlarges_a_photo_and_opens_a_group(window):  # noqa: F811
    graph = open_graph(window)
    click(graph, 0)
    preview = next(child for child in window.winfo_children() if isinstance(child, LargePreview))
    wait_for(window, preview._loading.done)
    preview.close()

    graph._layout.set(GROUPS)
    graph._show_all()
    click(graph, 0)
    assert graph._layout.get() == PHOTOS
    assert set(graph._graph.group_of[graph._shown]) == {0}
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
