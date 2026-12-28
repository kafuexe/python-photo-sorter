"""Reviewing photos in the running program, done only by clicking and typing."""
import threading

import numpy as np
import pytest
from PIL import Image

pytest.importorskip("tkinter")

from src.utils import transfer

COUNT = 6


@pytest.fixture
def library(tmp_path):
    folder = tmp_path / "sorted"
    (folder / "2024").mkdir(parents=True)
    rng = np.random.default_rng(0)
    for i in range(COUNT):
        pixels = rng.integers(0, 255, (60, 80, 3), dtype=np.uint8)
        Image.fromarray(pixels).save(folder / "2024" / f"{i}.jpg")
    return folder


@pytest.fixture
def review(person, library):
    """A person with Review Photos open, from the main window."""
    open_review(person, library)
    return person


def open_review(person, library):
    person.type_into(person.field_beside("Output:"), str(library))
    if not person.sees("Review Photos"):
        person.click("Advanced")
    person.click("Review Photos")
    person.go_to("Review Photos")
    person.wait_until(lambda: photo_ready(person))


def photo_ready(person):
    window = person.window
    return window._session and window._session.current and window._picture_ready()


def choose(person, button):
    """Click a choice below the photo, and return the photo's file."""
    person.wait_until(lambda: photo_ready(person))
    photo = person.window._session.current
    person.click(button)
    return photo.path


REJECT, SKIP, BACK, KEEP = "\u2190  Reject", "\u2191  Skip", "\u2193  Go back", "Keep  \u2192"


def photos_in(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*.jpg")}


def outcome(person):
    before = len(person.messages)
    person.wait_until(lambda: len(person.messages) > before)
    return person.last_message()


def test_nothing_can_be_removed_before_a_photo_is_rejected(review):
    assert not review.can_click("Move rejected...")
    assert not review.can_click("Delete rejected...")
    assert not review.can_click(BACK)
    choose(review, KEEP)
    assert not review.can_click("Delete rejected...")
    choose(review, REJECT)
    assert review.can_click("Move rejected...")
    assert review.sees("1 photo \u00b7")


def test_review_every_photo_then_move_the_rejected_ones(review, library, tmp_path):
    before = photos_in(library)
    rejected = [choose(review, REJECT) for _ in range(2)]
    choose(review, SKIP)
    for _ in range(COUNT - 3):
        choose(review, KEEP)
    assert review.sees(f"{COUNT} of {COUNT}")

    target = tmp_path / "rejects"
    target.mkdir()
    review.folders.append(target)
    review.click("Move rejected...")
    assert outcome(review) == ("showinfo", "Moved 2 photos.")
    keys = {p.relative_to(library).as_posix() for p in rejected}
    assert photos_in(target) == {key: before[key] for key in keys}
    assert photos_in(library) == {key: data for key, data in before.items() if key not in keys}


def test_go_back_and_change_a_choice(review):
    photo = choose(review, REJECT)
    review.click(BACK)
    assert choose(review, KEEP) == photo
    assert not review.can_click("Delete rejected...")


def test_delete_asks_first(review, library):
    photo = choose(review, REJECT)
    review.answer = False
    review.click("Delete rejected...")
    assert "Permanently delete 1 photo" in review.last_message()[1]
    assert photo.exists()

    review.answer = True
    review.click("Delete rejected...")
    assert outcome(review) == ("showinfo", "Deleted 1 photo.")
    assert not photo.exists()
    assert len(photos_in(library)) == COUNT - 1


def test_moving_into_the_reviewed_folder_is_refused(review, library):
    photo = choose(review, REJECT)
    review.folders.append(library)
    review.click("Move rejected...")
    assert review.last_message()[0] == "showerror"
    assert photo.exists()


def test_a_photo_that_fails_its_check_is_listed_and_kept(review, tmp_path, monkeypatch):
    photo = choose(review, REJECT)
    monkeypatch.setattr(transfer, "_size_and_checksum", lambda _: (0, 0))
    review.folders.append(tmp_path)
    review.click("Move rejected...")
    kind, text = outcome(review)
    assert kind == "showwarning"
    assert photo.name in text and "did not match" in text
    assert photo.exists()
    assert review.can_click("Move rejected...")


def test_the_views_can_be_switched_and_the_keys_work_after(review):
    for view in ("Gallery", "Graph", "One by one"):
        review.click(view)
    review.wait_until(lambda: photo_ready(review))
    first = review.window._session.current
    review.press("Right")
    assert review.window._session.current != first
    assert review.sees(f"1 of {COUNT}")


def test_choices_are_still_there_after_closing(review, library):
    choose(review, REJECT)
    review.close()
    review.go_back_to_app()
    open_review(review, library)
    assert review.sees(f"1 of {COUNT}")
    assert review.can_click("Delete rejected...")


def test_review_needs_an_output_folder(person):
    person.click("Advanced")
    person.click("Review Photos")
    assert person.messages == [("showerror", "Select an output directory that exists.")]


# ── Closing while photos are moved ─────────────────────────────


@pytest.fixture
def moving(review, tmp_path, monkeypatch):
    """A move of three photos that is held at the first one."""
    class Move:
        photos = [choose(review, REJECT) for _ in range(3)]
        target = tmp_path / "rejects"
        started, go_on = threading.Event(), threading.Event()
    Move.target.mkdir()
    write = transfer._write_copy

    def hold(*args):
        written = write(*args)
        Move.started.set()
        Move.go_on.wait(20)
        return written
    monkeypatch.setattr(transfer, "_write_copy", hold)
    review.folders.append(Move.target)
    review.click("Move rejected...")
    review.wait_until(Move.started.is_set)
    yield Move
    Move.go_on.set()


def check_one_moved(moving):
    assert len(photos_in(moving.target)) == 1
    assert sum(photo.exists() for photo in moving.photos) == 2


def test_close_the_review_while_photos_are_moved(review, moving):
    window = review.window
    review.close()
    assert "Close anyway?" in review.last_message()[1]
    assert review.is_open(window)
    moving.go_on.set()
    review.wait_until(lambda: not review.is_open(window))
    check_one_moved(moving)
    assert review.is_open(review.app)


def test_close_the_app_while_the_review_moves_photos(review, moving):
    review.go_back_to_app()
    review.close()
    moving.go_on.set()
    review.wait_until_closed()
    check_one_moved(moving)


def test_answering_no_goes_on_moving(review, moving):
    window = review.window
    review.answer = False
    review.close()
    moving.go_on.set()
    assert outcome(review) == ("showinfo", "Moved 3 photos.")
    assert review.is_open(window)
    assert len(photos_in(moving.target)) == 3
