from dataclasses import replace

import pytest

from src.models.review import Choice, Photo
from src.services.review.selection_store import REVIEW_DIR, SELECTIONS_FILE, SelectionStore


@pytest.fixture
def photo(tmp_path):
    return Photo("2024/חוף.jpg", tmp_path / "2024" / "חוף.jpg", 100, 5000)


def test_nothing_is_written_before_the_first_choice(tmp_path, photo):
    assert SelectionStore(tmp_path).choice_for(photo) is None
    assert not (tmp_path / REVIEW_DIR).exists()


def test_last_choice_is_there_after_reopening(tmp_path, photo):
    store = SelectionStore(tmp_path)
    store.set_choice(photo, Choice.reject)
    store.set_choice(photo, Choice.keep)
    assert SelectionStore(tmp_path).choice_for(photo) is Choice.keep


def test_choice_does_not_apply_to_a_different_file_at_the_same_path(tmp_path, photo):
    store = SelectionStore(tmp_path)
    store.set_choice(photo, Choice.reject)
    assert store.choice_for(replace(photo, size=101)) is None
    assert store.choice_for(replace(photo, mtime=5010)) is None
    assert store.choice_for(replace(photo, mtime=5001)) is Choice.reject


def test_half_written_line_loses_only_itself(tmp_path, photo):
    other = replace(photo, key="other.jpg")
    SelectionStore(tmp_path).set_choice(photo, Choice.reject)
    with open(tmp_path / REVIEW_DIR / SELECTIONS_FILE, "a") as f:
        f.write('{"path": "x.jpg", "cho')
    SelectionStore(tmp_path).set_choice(other, Choice.keep)

    store = SelectionStore(tmp_path)
    assert store.choice_for(photo) is Choice.reject
    assert store.choice_for(other) is Choice.keep


def test_moved_photo_is_remembered_after_a_new_one_takes_its_path(tmp_path, photo):
    store = SelectionStore(tmp_path)
    store.set_removed(photo, "moved", "rejects/a.jpg")
    assert store.choice_for(photo) is None
    assert store.removed_choices() == {photo.key: Choice.reject}
    store.set_choice(photo, Choice.keep)
    assert SelectionStore(tmp_path).moved_to() == {"rejects/a.jpg"}
