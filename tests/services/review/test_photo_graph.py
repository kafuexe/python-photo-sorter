import numpy as np

from src.models.review import Photo, PictureType
from src.services.review.photo_graph import build_graph, link_similar, place, spread_out


def two_kinds(count):
    rng = np.random.default_rng(0)
    return np.repeat([[0.0] * 4, [9.0] * 4], count // 2, axis=0) + rng.normal(0, 0.1, (count, 4))


def test_only_similar_photos_are_linked():
    links = link_similar(two_kinds(60))
    assert len(links) and ((links[:, 0] < 30) == (links[:, 1] < 30)).all()
    assert (links[:, 0] < links[:, 1]).all()  # no photo to itself, and no link twice


def test_linked_photos_are_placed_together():
    spots = place(np.random.default_rng(1).random((60, 2)), link_similar(two_kinds(60)))
    first, second = spots[:30], spots[30:]
    inside = np.linalg.norm(first - first.mean(axis=0), axis=1).mean()
    assert np.linalg.norm(first.mean(axis=0) - second.mean(axis=0)) > 1.5 * inside
    assert spots.min() >= 0 and spots.max() <= 1


def test_groups_are_a_picture_type_in_a_top_folder():
    names = ["2023/01/a.jpg", "2023/02/b.jpg", "2024/c.jpg", "d.jpg"]
    photos = [Photo(name, None, 1, 1) for name in names]
    types = [PictureType.camera] * 3 + [PictureType.other]
    graph = build_graph(photos, types, np.arange(8.0).reshape(4, 2))
    assert graph.groups == [(PictureType.camera, "2023"), (PictureType.camera, "2024"),
                            (PictureType.other, "")]
    assert graph.group_of.tolist() == [0, 0, 1, 2]
    assert (graph.group_nodes.links[:, 0] < graph.group_nodes.links[:, 1]).all()


def test_one_and_two_photos_and_identical_ones():
    for count in (1, 2, 50):
        photos = [Photo(f"{i}.jpg", None, 1, 1) for i in range(count)]
        graph = build_graph(photos, [PictureType.other] * count, np.ones((count, 3)))
        assert np.isfinite(graph.nodes.spots).all() and len(graph.nodes.spots) == count
        assert len(graph.group_nodes.links) == 0


def test_circles_move_apart_and_stay_inside():
    radii = np.full(6, 20.0)
    spots = spread_out(np.random.default_rng(0).random((6, 2)) * 20, radii, np.array([300, 200]))
    distance = np.linalg.norm(spots[:, None] - spots, axis=2) + 1000 * np.eye(6)
    assert distance.min() > 35
    assert (spots >= 20).all() and (spots <= [280, 180]).all()
