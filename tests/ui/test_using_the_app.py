"""Whole tasks in the running program, done only by clicking and typing."""
import io
import threading
from pathlib import Path

import pytest
from PIL import Image

pytest.importorskip("tkinter")

from src.steps import MetadataExtractor
from src.ui import processing_controller
from src.ui.theme import REPLACES
from src.utils import transfer


def jpeg(color):
    data = io.BytesIO()
    Image.new("RGB", (64, 48), color).save(data, "JPEG")
    return data.getvalue()


RED, BLUE, GREEN = jpeg("red"), jpeg("blue"), jpeg("green")
JUNE, JULY, UNDATED = "IMG-20240615-WA0001.jpg", "IMG-20240720-WA0002.jpg", "beach.jpg"


@pytest.fixture
def photos(tmp_path):
    folder = tmp_path / "photos"
    folder.mkdir()
    (folder / JUNE).write_bytes(RED)
    (folder / JULY).write_bytes(BLUE)
    (folder / UNDATED).write_bytes(GREEN)
    return folder


@pytest.fixture
def sorted_folder(tmp_path):
    folder = tmp_path / "sorted"
    folder.mkdir()
    return folder


def files(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


SORTED = {f"2024/06/15/{JUNE}": RED, f"2024/07/20/{JULY}": BLUE, f".unknown/{UNDATED}": GREEN}


def pick_folders(person, source, output):
    person.folders += [source, output]
    person.click("Browse...", beside="Source:")
    person.click("Browse...", beside="Output:")


def finish(person):
    """Wait for the message that ends a run, and return it."""
    before = len(person.messages)
    person.wait_until(lambda: len(person.messages) > before)
    return person.last_message()


def dry_run(person):
    person.click("Dry Run")
    person.wait_until(lambda: person.app._status_var.get().startswith("Dry run complete"))


def shown_in_preview(person):
    """The files listed in the dry run, by folder."""
    tree = person.app._tree_view

    def below(item, path):
        for child in tree.get_children(item):
            name = f"{path}{tree.item(child, 'text')}"
            if tree.get_children(child):
                yield from below(child, f"{name}/")
            else:
                yield name
    return set(below("", ""))


# ── Sorting ────────────────────────────────────────────────────


def test_pick_folders_preview_then_copy(person, photos, sorted_folder):
    before = files(photos)
    pick_folders(person, photos, sorted_folder)
    person.wait_until(lambda: person.sees("Found 3 files"))

    dry_run(person)
    assert shown_in_preview(person) == set(SORTED)
    assert person.sees("Would sort 2 files, 1 unknown, 0 skipped, 0 errors")
    assert files(sorted_folder) == {}

    person.click("Copy Files")
    assert person.messages == [("askyesno", "Are you sure you want to copy the selected files?")]
    kind, text = finish(person)
    assert kind == "showinfo"
    assert text.startswith("Done! 2 sorted, 1 unknown, 0 skipped, 0 errors.")
    assert Path(text.split("Log saved to:\n")[1]).is_file()
    assert files(sorted_folder) == SORTED
    assert files(photos) == before


def test_move(person, photos, sorted_folder):
    pick_folders(person, photos, sorted_folder)
    person.click("Move Files")
    assert "move" in person.last_message()[1]
    assert finish(person)[0] == "showinfo"
    assert files(sorted_folder) == SORTED
    assert files(photos) == {}


@pytest.mark.parametrize("button", ["Move Files", "Copy Files"])
def test_answering_no_does_nothing(person, photos, sorted_folder, button):
    before = files(photos)
    pick_folders(person, photos, sorted_folder)
    person.answer = False
    person.click(button)
    assert [kind for kind, _ in person.messages] == ["askyesno"]
    assert not person.app._processor.is_processing
    assert files(photos) == before and files(sorted_folder) == {}


@pytest.mark.parametrize("button", ["Dry Run", "Move Files", "Copy Files"])
def test_nothing_starts_without_folders(person, button):
    person.click(button)
    assert person.messages == [("showerror", "Select input and output directories.")]
    assert person.can_click(button)


def test_cancelling_the_folder_picker_keeps_the_folder(person, photos, sorted_folder):
    pick_folders(person, photos, sorted_folder)
    person.folders.append("")
    person.click("Browse...", beside="Source:")
    assert person.field_beside("Source:").get() == str(photos)


def test_typing_the_folders_and_the_date_format(person, photos, sorted_folder):
    person.type_into(person.field_beside("Source:"), str(photos))
    person.type_into(person.field_beside("Output:"), str(sorted_folder))
    person.click("Advanced")
    person.type_into(person.field_with("%Y/%m/%d"), "%Y-%m")
    person.click("Copy Files")
    finish(person)
    assert set(files(sorted_folder)) == {f"2024-06/{JUNE}", f"2024-07/{JULY}", f".unknown/{UNDATED}"}


def test_copying_twice_adds_nothing(person, photos, sorted_folder):
    pick_folders(person, photos, sorted_folder)
    for expected in ("2 sorted, 1 unknown, 0 skipped", "0 sorted, 0 unknown, 3 skipped"):
        person.click("Copy Files")
        assert expected in finish(person)[1]
        assert files(sorted_folder) == SORTED


def test_a_copy_that_goes_wrong_is_reported(person, photos, sorted_folder, monkeypatch):
    before = files(photos)
    write = transfer._write_copy

    def damage_june(source, partial, flush):
        written = write(source, partial, flush)
        if source.name == JUNE:
            partial.write_bytes(b"")
        return written
    monkeypatch.setattr(transfer, "_write_copy", damage_june)

    pick_folders(person, photos, sorted_folder)
    person.click("Move Files")
    kind, text = finish(person)
    assert kind == "showwarning"
    assert "1 errors" in text and str(photos / JUNE) in text and "did not match the original" in text
    assert files(photos) == {JUNE: before[JUNE]}
    assert JUNE not in {Path(name).name for name in files(sorted_folder)}


def test_stop_a_dry_run(person, photos, sorted_folder, monkeypatch):
    go_on = threading.Event()
    extract = MetadataExtractor.extract
    monkeypatch.setattr(MetadataExtractor, "extract",
                        lambda self, path: go_on.wait(10) and extract(self, path))
    pick_folders(person, photos, sorted_folder)
    try:
        person.click("Dry Run")
        assert not person.can_click("Move Files") and not person.can_click("Copy Files")
        person.click("Stop")
    finally:
        go_on.set()
    person.wait_until(lambda: person.app._status_var.get().startswith("Dry run stopped"))
    for button in ("Dry Run", "Move Files", "Copy Files"):
        assert person.can_click(button)


@pytest.fixture
def slow_copy(monkeypatch):
    """Holds the first copy, once it has begun, until go_on is set."""
    class Copy:
        started, go_on = threading.Event(), threading.Event()
    write = transfer._write_copy

    def hold(source, partial, flush):
        written = write(source, partial, flush)
        Copy.started.set()
        Copy.go_on.wait(20)
        return written
    monkeypatch.setattr(transfer, "_write_copy", hold)
    yield Copy
    Copy.go_on.set()


def start_moving(person, photos, sorted_folder, slow_copy):
    pick_folders(person, photos, sorted_folder)
    person.click("Move Files")
    person.wait_until(slow_copy.started.is_set)


def test_closing_during_a_move_can_be_called_off(person, photos, sorted_folder, slow_copy):
    start_moving(person, photos, sorted_folder, slow_copy)
    for button in ("Dry Run", "Move Files", "Copy Files"):
        assert not person.can_click(button)
    person.answer = False
    person.close()
    kind, text = person.last_message()
    assert kind == "askyesno" and "Close anyway?" in text
    slow_copy.go_on.set()
    assert finish(person)[0] == "showinfo"
    assert person.is_open(person.app)
    assert files(sorted_folder) == SORTED


def test_close_anyway_finishes_the_current_photo_and_leaves_the_rest(person, photos, sorted_folder, slow_copy):
    before = files(photos)
    start_moving(person, photos, sorted_folder, slow_copy)
    person.close()
    assert person.is_open(person.app)
    assert person.sees("Finishing the current file, then closing...")
    slow_copy.go_on.set()
    person.wait_until_closed()

    moved = names(sorted_folder)
    left = files(photos)
    assert len(moved) == 1  # whole, and under its own name
    assert {**moved, **left} == before
    assert not moved.keys() & left.keys()
    [log] = (sorted_folder.parent / "program" / "move-log").iterdir()
    assert "Total: 1 " in log.read_text(encoding="utf-8")


def test_closing_twice_does_not_wait_and_loses_nothing(person, photos, sorted_folder, slow_copy):
    before = files(photos)
    start_moving(person, photos, sorted_folder, slow_copy)
    person.close()
    person.close()
    assert "without waiting" in person.last_message()[1]
    assert not person.is_open(person.app)
    assert files(photos) == before
    assert all(name.endswith(transfer.PARTIAL_SUFFIX) for name in files(sorted_folder))


def test_close_anyway_during_a_dry_run(start, photos, sorted_folder, monkeypatch):
    person = start()
    go_on = threading.Event()
    extract = MetadataExtractor.extract
    monkeypatch.setattr(MetadataExtractor, "extract",
                        lambda self, path: go_on.wait(10) and extract(self, path))
    pick_folders(person, photos, sorted_folder)
    person.click("Dry Run")
    person.close()
    go_on.set()
    person.wait_until_closed()
    assert start().field_beside("Source:").get() == str(photos)  # the settings were saved


def test_double_click_a_photo_in_the_preview(person, photos, sorted_folder, monkeypatch):
    opened = []
    monkeypatch.setattr(processing_controller, "open_with_default_app", opened.append)
    pick_folders(person, photos, sorted_folder)
    dry_run(person)
    tree = person.app._tree_view

    item = ""
    for name in ("2024", "06", "15", JUNE):
        item = next(i for i in tree.get_children(item) if tree.item(i, "text") == name)
        tree.see(item)
        person.app.update()
        x, y, width, height = tree.bbox(item)
        if name != JUNE:
            tree.item(item, open=False)
        person.click_at(tree, x + 60, y + height // 2, times=2)
        person.app.update()
    assert opened == [photos / JUNE]


# ── Settings ───────────────────────────────────────────────────


def test_advanced_shows_the_settings_and_simple_hides_them(person):
    assert not person.sees("File Types")
    person.click("Advanced")
    for text in ("File Types", "Options", "Review Photos", "Multiple sources"):
        assert person.sees(text)
    person.click("Advanced")
    assert not person.sees("File Types")
    assert person.can_click("Copy Files")


def test_only_ticked_file_types_are_sorted(person, photos, sorted_folder):
    Image.new("RGB", (8, 8)).save(photos / "Screenshot_20240801-120000.png")
    pick_folders(person, photos, sorted_folder)
    person.wait_until(lambda: person.sees("Found 4 files"))
    person.click("Advanced")
    person.click(".jpg")
    person.wait_until(lambda: person.sees("Found 1 files") or person.sees("Found 1 file"))
    person.click("Copy Files")
    finish(person)
    assert {Path(name).suffix for name in files(sorted_folder)} == {".png"}


def test_the_all_box_and_the_tabs(person):
    person.click("Advanced")
    person.click("All")
    assert person.sees("Photos 11/11")
    person.click("Videos 12/12")
    person.click(".mp4")
    assert person.sees("Videos 11/12") and person.sees("Photos 11/11")
    person.click("RAW 0/14")
    person.click("All")
    assert person.sees("RAW 14/14")


def test_no_file_types_is_refused(person, photos, sorted_folder):
    pick_folders(person, photos, sorted_folder)
    person.click("Advanced")
    person.click("Photos 7/11")
    person.click("All")  # ticks all
    person.click("All")  # and then none
    person.click("Videos 12/12")
    person.click("All")  # all were ticked, so none
    person.click("Copy Files")
    assert person.messages == [("showerror", "Select at least one file type.")]


def test_undated_photos_can_stay_in_the_source(person, photos, sorted_folder):
    pick_folders(person, photos, sorted_folder)
    person.click("Advanced")
    person.click("Move unknown dates to separate folder")
    person.click("Move Files")
    finish(person)
    assert files(photos) == {UNDATED: GREEN}
    assert f".unknown/{UNDATED}" not in files(sorted_folder)


def test_date_format_help_opens_and_closes(person):
    person.click("Advanced")
    person.click("?")
    person.wait_until(lambda: person.open_window("Date Format"))


def test_settings_are_remembered(start, photos, sorted_folder):
    person = start()
    pick_folders(person, photos, sorted_folder)
    person.click("Advanced")
    person.click(".heic")
    person.click("Skip")
    person.click("Replace corrupted files with a good copy")
    person.click("Move unknown dates to separate folder")
    person.close()

    person = start()
    assert person.field_beside("Source:").get() == str(photos)
    assert person.field_beside("Output:").get() == str(sorted_folder)
    assert person.sees("Photos 6/11")
    assert person.app._same_name.get() == "Skip"
    assert person.find("Replace corrupted files with a good copy").get()
    assert not person.find("Move unknown dates to separate folder").get()


# ── Corrupted files ────────────────────────────────────────────


@pytest.fixture
def corrupted(sorted_folder):
    path = sorted_folder / "2024/06/15" / JUNE
    path.parent.mkdir(parents=True)
    path.write_bytes(b"")
    return sorted_folder


def test_replace_corrupted_files(person, photos, corrupted):
    pick_folders(person, photos, corrupted)
    person.click("Advanced")
    person.click("Replace corrupted files with a good copy")

    dry_run(person)
    assert f"2024/06/15/{JUNE}  (replaces a corrupted file)" in shown_in_preview(person)
    assert person.sees("1 replacing corrupted files")
    tree = person.app._tree_view
    assert str(tree.tag_configure("replaces", "foreground")) == REPLACES
    assert all(tree.tag_configure(tag, "image") for tag in ("photo", "video"))
    assert files(corrupted) == {f"2024/06/15/{JUNE}": b""}

    person.click("Copy Files")
    assert "Replaced 1 corrupted files." in finish(person)[1]
    assert files(corrupted) == SORTED


def test_corrupted_files_are_left_alone_unless_ticked(person, photos, corrupted):
    pick_folders(person, photos, corrupted)
    person.click("Copy Files")
    assert "Replaced" not in finish(person)[1]
    result = files(corrupted)
    assert result[f"2024/06/15/{JUNE}"] == b""
    assert result[f"2024/06/15/{Path(JUNE).stem} (2).jpg"] == RED


# ── Several sources and equal names ────────────────────────────


@pytest.fixture
def two_sources(tmp_path):
    folders = []
    for name, content in (("phone", RED), ("camera", BLUE)):
        folder = tmp_path / name
        folder.mkdir()
        (folder / JUNE).write_bytes(content)
        folders.append(folder)
    return folders


def pick_sources(person, folders, output):
    person.click("Advanced")
    person.click("Multiple sources")
    person.folders += [*folders, output]
    for _ in folders:
        person.click("Add...")
    person.click("Browse...")


SECOND = f"{Path(JUNE).stem} (2).jpg"


def names(folder):
    return {Path(name).name: data for name, data in files(folder).items()}


def test_the_higher_source_keeps_the_name(person, two_sources, sorted_folder):
    pick_sources(person, two_sources, sorted_folder)
    person.click("Copy Files")
    finish(person)
    assert names(sorted_folder) == {JUNE: RED, SECOND: BLUE}


def test_move_up_changes_who_keeps_the_name(person, two_sources, sorted_folder):
    pick_sources(person, two_sources, sorted_folder)
    person.click("Move up")
    person.click("Copy Files")
    finish(person)
    assert names(sorted_folder) == {JUNE: BLUE, SECOND: RED}


def test_a_removed_source_is_not_sorted(person, two_sources, sorted_folder):
    pick_sources(person, two_sources, sorted_folder)
    person.click("Remove", beside=str(two_sources[0]))
    person.click("Copy Files")
    finish(person)
    assert names(sorted_folder) == {JUNE: BLUE}


def test_skip_leaves_the_second_photo(person, two_sources, sorted_folder):
    pick_sources(person, two_sources, sorted_folder)
    person.click("Skip")
    person.click("Move Files")
    finish(person)
    assert names(sorted_folder) == {JUNE: RED}
    assert files(two_sources[1]) == {JUNE: BLUE}


def ask_about_the_second_photo(person, two_sources, sorted_folder):
    pick_sources(person, two_sources, sorted_folder)
    person.click("Ask me")
    person.click("Move Files")
    person.go_to("Same name")
    assert person.sees(str(two_sources[1] / JUNE))


def test_ask_me_and_type_a_new_name(person, two_sources, sorted_folder):
    ask_about_the_second_photo(person, two_sources, sorted_folder)
    person.click("Rename")
    assert person.sees("That name is taken too")
    [field] = person.fields()
    person.type_into(field, "beach day")
    person.click("Rename")
    finish(person)
    assert names(sorted_folder) == {JUNE: RED, "beach day.jpg": BLUE}
    assert files(two_sources[1]) == {}


def test_ask_me_and_add_a_number(person, two_sources, sorted_folder):
    ask_about_the_second_photo(person, two_sources, sorted_folder)
    person.click("Add (2)")
    finish(person)
    assert names(sorted_folder) == {JUNE: RED, SECOND: BLUE}


def test_ask_me_and_close_the_question(person, two_sources, sorted_folder):
    ask_about_the_second_photo(person, two_sources, sorted_folder)
    person.close()
    assert "1 skipped" in finish(person)[1]
    assert names(sorted_folder) == {JUNE: RED}
    assert files(two_sources[1]) == {JUNE: BLUE}


# ── Ignoring files ─────────────────────────────────────────────


def test_ignore_files_by_typing_patterns(person, photos, sorted_folder):
    pick_folders(person, photos, sorted_folder)
    person.click("Advanced")
    person.click("Ignore Files...")
    person.go_to("Ignore Files")
    person.type_into(person.fields()[0], "^beach")
    person.click("+ Add pattern")
    person.type_into(person.fields()[1], "WA0002")
    person.click("Done")

    person.go_back_to_app()
    assert person.sees("2 patterns")
    person.wait_until(lambda: person.sees("(2 ignored)"))
    person.click("Move Files")
    finish(person)
    assert set(names(sorted_folder)) == {JUNE}
    assert set(files(photos)) == {JULY, UNDATED}


def test_a_wrong_pattern_blocks_sorting_until_it_is_removed(person, photos, sorted_folder):
    pick_folders(person, photos, sorted_folder)
    person.click("Advanced")
    person.click("Ignore Files...")
    person.go_to("Ignore Files")
    person.type_into(person.fields()[0], "(")
    assert person.sees("Not a valid regex")
    person.click("Done")
    person.go_back_to_app()
    person.click("Copy Files")
    assert person.last_message()[0] == "showerror"
    assert files(sorted_folder) == {}

    person.click("Ignore Files...")
    person.go_to("Ignore Files")
    person.click("\u2715")
    person.click("Done")
    person.go_back_to_app()
    person.click("Copy Files")
    finish(person)
    assert files(sorted_folder) == SORTED


def test_empty_files_without_a_good_copy_are_shown(person, photos, corrupted):
    lost = "2019/09/06/IMG-20190906-WA0000.jpg"
    (corrupted / lost).parent.mkdir(parents=True)
    (corrupted / lost).write_bytes(b"")
    pick_folders(person, photos, corrupted)
    person.click("Advanced")
    person.click("Replace corrupted files with a good copy")

    dry_run(person)
    assert f"{lost}  (empty, no good copy found)" in shown_in_preview(person)
    assert person.sees("1 empty files without a good copy")

    person.click("Copy Files")
    assert "1 empty files have no good copy in the sources." in finish(person)[1]
