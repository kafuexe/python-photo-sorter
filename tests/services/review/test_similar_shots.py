"""Which photos count as shots of the same thing, and what choosing among them does."""
import threading

import numpy as np
import pytest
from PIL import Image, ImageEnhance, ImageFilter

from src.models.review import Choice
from src.services.review.review_session import ReviewSession
from src.steps import FileFinder


def scene(seed):
    """Unlike any scene with another seed, and detailed enough to be blurred."""
    rng = np.random.default_rng(seed)
    large = Image.fromarray(rng.integers(0, 255, (4, 6, 3), dtype=np.uint8))
    fine = rng.integers(0, 60, (400, 600, 1), dtype=np.uint8)
    return Image.fromarray(np.asarray(large.resize((600, 400)), dtype=np.uint8) // 2 + fine)


def save(image, path, taken=None):
    exif = Image.Exif()
    if taken:
        exif.get_ifd(0x8769)[0x9003] = f"2024:06:15 {taken}"
    image.save(path, quality=90, exif=exif)


@pytest.fixture
def shots(tmp_path):
    """Three shots of one scene, of which b is the sharpest, and five other scenes."""
    save(scene(0).filter(ImageFilter.GaussianBlur(2)), tmp_path / "a.jpg")
    save(ImageEnhance.Brightness(scene(0)).enhance(0.9), tmp_path / "b.jpg")
    save(scene(0).filter(ImageFilter.GaussianBlur(4)), tmp_path / "c.jpg")
    for seed in range(1, 6):
        save(scene(seed), tmp_path / f"other_{seed}.jpg")
    return tmp_path


def opened(folder):
    session = ReviewSession(folder, FileFinder())
    session.scan(threading.Event())
    session.find_similar()
    return session


def names(photos):
    return [photo.key for photo in photos]


def by_name(session, name):
    return next(photo for photo in session._photos.values() if photo.key == name)


def test_sharpest_comes_first_and_nothing_is_chosen(shots):
    session = opened(shots)
    [group] = session.similar_shots()
    assert group.photos[0].key == "b.jpg"
    assert sorted(names(group.spare)) == ["a.jpg", "c.jpg"]
    assert group.spare_bytes == sum(p.size for p in group.spare)
    assert session.summary().reviewed == 0


def test_a_kept_photo_is_the_one_to_keep(shots):
    session = opened(shots)
    session.mark(by_name(session, "c.jpg"), Choice.keep)
    [group] = session.similar_shots()
    assert group.photos[0].key == "c.jpg"
    assert sorted(names(group.spare)) == ["a.jpg", "b.jpg"]


def test_a_rejected_photo_is_never_the_one_to_keep(shots):
    session = opened(shots)
    session.mark(by_name(session, "b.jpg"), Choice.reject)
    [group] = session.similar_shots()
    assert group.photos[0].key == "a.jpg"
    assert names(group.spare) == ["c.jpg"]


@pytest.mark.parametrize("choices", [
    {"a.jpg": Choice.reject, "b.jpg": Choice.reject},  # one left
    {"a.jpg": Choice.reject, "b.jpg": Choice.keep, "c.jpg": Choice.keep},  # all chosen
])
def test_group_with_nothing_left_to_choose_is_left_out(shots, choices):
    session = opened(shots)
    for name, choice in choices.items():
        session.mark(by_name(session, name), choice)
    assert session.similar_shots() == []


def test_a_larger_copy_beats_a_smaller_one(tmp_path):
    save(scene(0).resize((300, 200)), tmp_path / "small.jpg")
    save(scene(0).filter(ImageFilter.GaussianBlur(1)), tmp_path / "large.jpg")
    [group] = opened(tmp_path).similar_shots()
    assert group.photos[0].key == "large.jpg"


@pytest.mark.parametrize("second, together", [("10:00:04", True), ("10:05:00", False)])
def test_moved_view_counts_only_within_a_burst(tmp_path, second, together):
    save(scene(0), tmp_path / "a.jpg", "10:00:00")
    save(scene(0).crop((50, 20, 600, 400)), tmp_path / "b.jpg", second)
    assert bool(opened(tmp_path).similar_shots()) is together


def test_black_photos_are_not_similar(library):
    session = opened(library)
    assert not [p for group in session.similar_shots() for p in group.photos if "black" in p.key]


def test_deleted_photos_leave_their_group(shots):
    session = opened(shots)
    session.mark(by_name(session, "b.jpg"), Choice.reject)
    session.delete_rejected()
    [group] = session.similar_shots()
    assert sorted(names(group.photos)) == ["a.jpg", "c.jpg"]


def test_rejecting_a_similar_shot_teaches_nothing(library):
    session = opened(library)
    colors = [p for p in session._photos.values() if "color" in p.key]
    for photo in session._photos.values():
        if "black" in photo.key:
            session.mark(photo, Choice.reject)
    for photo in colors[:10]:
        session.mark(photo, Choice.keep)
    for photo in colors[10:30]:
        session.mark(photo, Choice.reject, teaches=False)
    session.learn()
    assert not any(session.looks_rejected(photo) for photo in colors[30:])
    session.delete_rejected()

    again = opened(library)  # still so after deleting them and opening the folder again
    again.learn()
    assert not any(again.looks_rejected(photo) for photo in colors[30:])


def test_metadata_has_a_row_for_each_photo_read(shots):
    session = ReviewSession(shots, FileFinder())
    assert session.metadata()[1].shape[0] == 0
    session.scan(threading.Event())
    photos, rows = session.metadata()
    assert photos == list(session._photos.values()) and rows.shape[0] == len(photos)
