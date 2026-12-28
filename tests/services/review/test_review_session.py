import os
import threading

import pytest

from src.models.review import Choice
from src.services.review.review_session import ReviewSession
from src.steps import FileFinder
from src.utils import transfer


def open_session(folder):
    return ReviewSession(folder, FileFinder())


def scanned(folder):
    session = open_session(folder)
    session.scan(threading.Event())
    return session


def choose_by_name(session, count):
    """Reject the black photos and keep the others. Returns the photos shown."""
    shown = []
    for _ in range(count):
        photo = session.current
        shown.append(photo)
        session.choose(Choice.reject if "black" in photo.key else Choice.keep)
        session.learn()
    return shown


def files(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*.jpg")}


def test_choosing_leaves_every_file_in_place(library):
    before = files(library)
    session = scanned(library)
    choose_by_name(session, 60)
    assert session.current is None
    assert files(library) == before


def test_photos_like_the_rejected_ones_come_first(library):
    session = scanned(library)
    choose_by_name(session, 12)
    next_ones = choose_by_name(session, 12)
    # 24 of 60 are black, so a random order would show about 5.
    assert sum("black" in p.key for p in next_ones) >= 8


def test_estimate_appears_and_is_close(library):
    session = scanned(library)
    choose_by_name(session, 3)
    assert session.summary().estimated is None
    choose_by_name(session, 17)
    summary = session.summary()
    assert 22 <= summary.estimated <= 26
    assert summary.estimated_bytes > summary.rejected_bytes


def test_back_shows_the_earlier_photo_and_changes_its_choice(library):
    session = open_session(library)
    first, second = session.current, None
    session.choose(Choice.reject)
    second = session.current
    session.choose(Choice.reject)
    third = session.current

    session.back()
    session.back()
    assert session.current == first
    assert session.choice_of(first) is Choice.reject
    assert not session.can_go_back

    session.choose(Choice.keep)
    assert session.current == second
    session.choose(Choice.reject)
    assert session.current == third
    assert [p.key for p in session.rejected_photos()] == [second.key]


def test_reopening_continues_and_reads_nothing_again(library):
    session = scanned(library)
    shown = choose_by_name(session, 15)
    again = open_session(library)
    assert again.summary().reviewed == 15
    assert again.summary().scanned == 60
    assert again.current not in shown
    again.back()
    assert again.current == shown[-1]


def test_summary_counts_only_current_rejects(library):
    session = open_session(library)
    photo = session.current
    session.choose(Choice.reject)
    assert (session.summary().rejected, session.summary().rejected_bytes) == (1, photo.size)
    session.back()
    session.choose(Choice.keep)
    assert (session.summary().rejected, session.summary().rejected_bytes) == (0, 0)


def test_delete_removes_only_rejected_photos(library):
    session = scanned(library)
    shown = choose_by_name(session, 20)
    rejected = {p.key for p in shown if "black" in p.key}
    before = files(library)

    done, problems = session.delete_rejected()

    assert (done, problems) == (len(rejected), [])
    assert files(library) == before - rejected
    assert session.summary().rejected == 0


def test_deleted_photos_still_teach_after_reopening(library):
    session = scanned(library)
    choose_by_name(session, 20)
    session.delete_rejected()
    again = open_session(library)
    again.learn()
    assert again.summary().estimated > 0


def test_move_keeps_subfolders_and_does_not_show_the_photos_again(library):
    session = open_session(library)
    choose_by_name(session, 60)
    target = library / "rejects"

    done, problems = session.move_rejected(target)

    assert (done, problems) == (24, [])
    assert (target / "2024" / "black_00.jpg").exists()
    assert open_session(library).summary().total == 36


def test_move_never_overwrites(library, tmp_path_factory):
    target = tmp_path_factory.mktemp("target")
    session = open_session(library)
    photo = session.current
    session.choose(Choice.reject)
    existing = target / photo.key
    existing.parent.mkdir(exist_ok=True)
    existing.write_text("mine")

    session.move_rejected(target)

    assert existing.read_text() == "mine"
    assert existing.with_stem(f"{existing.stem} (1)").exists()


def test_moved_photos_are_unchanged(library, tmp_path_factory):
    target = tmp_path_factory.mktemp("target")
    session = open_session(library)
    choose_by_name(session, 60)
    rejected = {photo.key: photo.path.read_bytes() for photo in session.rejected_photos()}

    session.move_rejected(target)

    moved = {p.relative_to(target).as_posix(): p.read_bytes() for p in target.rglob("*.*")}
    assert moved == rejected
    assert not any((library / key).exists() for key in rejected)


@pytest.mark.parametrize("inside", [True, False], ids=["inside the folder", "elsewhere"])
def test_a_photo_whose_copy_is_bad_stays_rejected_and_in_place(library, tmp_path_factory, monkeypatch, inside):
    target = library / "rejects" if inside else tmp_path_factory.mktemp("target")
    session = open_session(library)
    choose_by_name(session, 60)
    bad = session.rejected_photos()[3]
    content = bad.path.read_bytes()
    write = transfer._write_copy

    def damage_one(source, partial, flush):
        written = write(source, partial, flush)
        if source == bad.path:
            partial.write_bytes(b"")
        return written

    with monkeypatch.context() as patch:
        patch.setattr(transfer, "_write_copy", damage_one)
        done, problems = session.move_rejected(target)

    assert done == 23
    assert len(problems) == 1
    assert problems[0].startswith(bad.key) and "did not match" in problems[0]
    assert bad.path.read_bytes() == content
    assert len(list(target.rglob("*.*"))) == 23
    assert [photo.key for photo in session.rejected_photos()] == [bad.key]

    assert session.move_rejected(target) == (1, [])
    assert (target / bad.key).read_bytes() == content
    assert not bad.path.exists()


def test_a_photo_that_cannot_be_removed_is_not_left_in_both_places(library, tmp_path_factory, monkeypatch):
    target = tmp_path_factory.mktemp("target")
    session = open_session(library)
    photo = session.current
    session.choose(Choice.reject)
    remove = transfer._remove

    def in_use(path):
        if path == photo.path:
            raise PermissionError("in use")
        remove(path)
    monkeypatch.setattr(transfer, "_remove", in_use)

    done, problems = session.move_rejected(target)

    assert done == 0 and "in use" in problems[0]
    assert photo.path.exists()
    assert list(target.rglob("*.*")) == []


def test_moving_into_the_reviewed_folder_itself_is_refused(library):
    session = open_session(library)
    session.choose(Choice.reject)
    with pytest.raises(ValueError):
        session.move_rejected(library)


def test_photo_replaced_since_its_choice_is_not_deleted(library):
    session = open_session(library)
    photo = session.current
    session.choose(Choice.reject)
    photo.path.write_bytes(b"a different photo")

    done, problems = session.delete_rejected()

    assert done == 0 and len(problems) == 1
    assert photo.path.exists()


def test_missing_photo_is_reported_and_the_rest_are_deleted(library):
    session = open_session(library)
    first = session.current
    session.choose(Choice.reject)
    second = session.current
    session.choose(Choice.reject)
    os.remove(first.path)

    done, problems = session.delete_rejected()

    assert done == 1 and len(problems) == 1
    assert not second.path.exists()


def test_photo_on_screen_stays_after_deleting(library):
    session = open_session(library)
    session.choose(Choice.reject)
    waiting = session.current
    session.back()
    session.choose(Choice.reject)
    session.delete_rejected()
    assert session.current == waiting


def test_empty_folder_and_cancelled_scan(tmp_path, library):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert scanned(empty).current is None

    cancel = threading.Event()
    cancel.set()
    session = open_session(library)
    session.scan(cancel)
    assert session.summary().scanned < 60


def test_damaged_cache_is_rebuilt(library):
    scanned(library)
    (library / ".photo_sorter" / "photo_features.npz").write_bytes(b"broken")
    assert open_session(library).summary().scanned == 0
    assert scanned(library).summary().scanned == 60


def test_skipped_photo_teaches_nothing_and_is_not_shown_again(library):
    session = scanned(library)
    skipped = []
    for _ in range(12):
        skipped.append(session.current)
        session.choose(Choice.skip)
    session.learn()
    summary = session.summary()
    assert (summary.reviewed, summary.skipped, summary.rejected) == (12, 12, 0)
    assert summary.estimated is None

    shown = choose_by_name(session, 48)
    assert session.current is None
    assert not set(shown) & set(skipped)


def test_skips_do_not_change_the_suggestions(library):
    session = scanned(library)
    choose_by_name(session, 20)
    before = dict(session._chances)
    session.choose(Choice.skip)
    session.learn()
    assert session._chances == before


def test_skipped_photo_stays_when_rejects_are_deleted_and_after_reopening(library):
    session = open_session(library)
    photo = session.current
    session.choose(Choice.skip)
    session.choose(Choice.reject)
    session.delete_rejected()
    assert photo.path.exists()
    assert open_session(library).choice_of(photo) is Choice.skip


def test_skip_can_be_changed_by_going_back(library):
    session = open_session(library)
    photo = session.current
    session.choose(Choice.skip)
    session.back()
    session.choose(Choice.reject)
    assert session.summary().skipped == 0
    assert session.rejected_photos() == [photo]


def test_unlikely_rejects_are_mixed_in(library):
    session = scanned(library)
    choose_by_name(session, 12)
    unlikely = 0
    for _ in range(12):
        chance = session._chances.get(session.current.key, 1)
        unlikely += chance < 0.5 and any(c >= 0.5 for p, c in session.ranked())
        choose_by_name(session, 1)
    assert 2 <= unlikely <= 4


def test_ranked_puts_likely_rejects_first_and_unread_photos_last(library):
    session = scanned(library)
    choose_by_name(session, 20)
    unread = next(p for p, _ in session.ranked() if "color" in p.key)
    del session._rows[unread.key]
    session.learn()

    ranked = session.ranked()
    assert len(ranked) == 40
    assert ranked[-1] == (unread, None)
    left = sum("black" in p.key for p, _ in ranked)
    assert all("black" in p.key for p, _ in ranked[:left])


def test_marking_from_the_gallery_keeps_the_photo_on_screen(library):
    session = open_session(library)
    session.choose(Choice.keep)
    shown = session.current
    other = session.ranked()[-1][0]
    session.mark(other, Choice.reject)
    assert session.current == shown
    assert session.rejected_photos() == [other]
    session.back()
    assert session.current == other


def test_marking_the_photo_on_screen_moves_on(library):
    session = open_session(library)
    shown = session.current
    session.mark(shown, Choice.reject)
    assert session.current not in (shown, None)


def test_a_choice_taken_back_is_gone_after_reopening(library):
    session = open_session(library)
    photo = session.current
    session.choose(Choice.reject)
    session.mark(photo, None)
    for s in (session, open_session(library)):
        assert s.choice_of(photo) is None
        assert s.summary().reviewed == 0
        assert not s.can_go_back
        assert photo in [p for p, _ in s.ranked()]


def test_taking_back_the_choice_of_a_photo_reached_by_going_back(library):
    session = open_session(library)
    first = session.current
    session.choose(Choice.keep)
    second = session.current
    session.choose(Choice.keep)
    session.back()
    session.back()
    session.mark(first, None)
    assert session.current == second


def test_chosen_lists_photos_by_choice_newest_first(library):
    session = open_session(library)
    first = session.current
    session.choose(Choice.reject)
    second = session.current
    session.choose(Choice.keep)
    third = session.current
    session.choose(Choice.reject)
    assert session.chosen(Choice.reject) == [third, first]
    assert session.chosen(Choice.keep) == [second]
    assert session.chosen(Choice.skip) == []


def test_accuracy_appears_with_enough_choices(library):
    session = scanned(library)
    choose_by_name(session, 19)
    assert session.summary().accuracy is None
    choose_by_name(session, 20)
    accuracy = session.summary().accuracy
    assert accuracy.right > 0.9 and accuracy.rejects_found > 0.9


def test_accuracy_is_low_when_choices_follow_no_pattern(library):
    session = scanned(library)
    colors = [p for p in session._photos.values() if "color" in p.key]
    for i, photo in enumerate(colors):
        session.mark(photo, Choice.reject if i % 2 else Choice.keep)
    session.learn()
    assert session.summary().accuracy.right < 0.75


def test_marking_many_at_once_is_saved_and_moves_on_to_a_photo_without_a_choice(library):
    session = ReviewSession(library, FileFinder())
    many = [photo for photo, _ in session.ranked()][:30]
    assert session.current in many
    session.mark_all(many, Choice.reject)
    assert session.choice_of(session.current) is None
    again = ReviewSession(library, FileFinder())
    assert set(again.chosen(Choice.reject)) == set(many)
    again.mark_all(many[:10], None)
    assert set(again.chosen(Choice.reject)) == set(many[10:])
