"""Putting a good copy in place of a corrupted file that is already sorted."""
import io
from unittest.mock import patch

import pytest
from PIL import Image

from src.handlers.registry import HandlerRegistry
from src.handlers.whatsapp_handler import WhatsAppHandler
from src.models.processing_config import ProcessingConfig
from src.services.processing_service import ProcessingService
from src.steps import DestinationResolver, FileExecutor, FileFinder, MetadataExtractor

NAME = "IMG-20190930-WA0009"


def photo(color, size=(400, 300)):
    data = io.BytesIO()
    noise = Image.effect_noise(size, 60).convert("RGB")
    Image.blend(noise, Image.new("RGB", size, color), 0.5).save(data, "JPEG")
    return data.getvalue()


GOOD = photo("red")
OTHER = photo("blue")
CUT_OFF = OTHER[:len(OTHER) // 2]


@pytest.fixture
def library(tmp_path):
    """Write files to the sorted folder, or read back everything in it."""
    class Library:
        root = tmp_path / "out"

        def add(self, content, name=f"{NAME}.jpg"):
            path = self.root / "2019" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

        def files(self):
            return {p.relative_to(self.root).as_posix(): p.read_bytes()
                    for p in self.root.rglob("*") if p.is_file()}
    return Library()


@pytest.fixture
def service():
    registry = HandlerRegistry()
    registry.register(WhatsAppHandler())
    return ProcessingService(FileFinder(), MetadataExtractor(registry),
                             DestinationResolver(), FileExecutor())


@pytest.fixture
def config(tmp_path, library):
    """Settings with one source folder for each dict of files."""
    def make(*sources, **overrides):
        folders = []
        for i, files in enumerate(sources):
            folder = tmp_path / f"source{i}"
            folder.mkdir(exist_ok=True)
            for name, content in files.items():
                (folder / name).write_bytes(content)
            folders.append(folder)
        settings = {"same_name": "number", "replace_corrupted": True, **overrides}
        return ProcessingConfig(input_dir=folders[0], input_dirs=folders, output_dir=library.root,
                                date_format="%Y", selected_extensions=["jpg", "mp4"], **settings)
    return make


@pytest.fixture
def sort(service, config):
    def run(*copies, name=f"{NAME}.jpg", **overrides):
        settings = config(*({name: content} for content in copies), **overrides)
        return service.process(settings, on_conflict=lambda _: pytest.fail("asked"))[0]
    return run


@pytest.mark.parametrize("same_name", ["number", "ask", "skip"])
@pytest.mark.parametrize("action", ["copy", "move"])
@pytest.mark.parametrize("blank", [b"", bytes(5000)], ids=["empty", "zeros"])
def test_a_good_copy_replaces_a_blank_file(library, sort, tmp_path, same_name, action, blank):
    library.add(blank)
    [result] = sort(GOOD, same_name=same_name, action=action)
    assert result.replaced_corrupted
    assert library.files() == {f"2019/{NAME}.jpg": GOOD}
    assert (tmp_path / "source0" / f"{NAME}.jpg").exists() == (action == "copy")


@pytest.mark.parametrize("same_name, expected", [
    ("number", {f"2019/{NAME}.jpg": b"", f"2019/{NAME} (2).jpg": GOOD}),
    ("skip", {f"2019/{NAME}.jpg": b""}),
])
def test_nothing_is_replaced_unless_turned_on(library, sort, same_name, expected):
    library.add(b"")
    [result] = sort(GOOD, same_name=same_name, replace_corrupted=False)
    assert not result.replaced_corrupted
    assert library.files() == expected


def test_it_is_off_by_default(tmp_path):
    assert ProcessingConfig(tmp_path, tmp_path).replace_corrupted is False
    assert ProcessingConfig.from_dict({}).replace_corrupted is False


def test_a_damaged_file_that_still_has_data_is_kept_aside(library, sort):
    library.add(CUT_OFF)
    sort(GOOD)
    assert library.files() == {f"2019/{NAME}.jpg": GOOD, f".corrupted/2019/{NAME}.jpg": CUT_OFF}


def test_files_kept_aside_do_not_overwrite_each_other(library, sort):
    for cut_off in (CUT_OFF, CUT_OFF[:-100]):
        library.add(cut_off)
        sort(GOOD)
    assert library.files()[f".corrupted/2019/{NAME}.jpg"] == CUT_OFF
    assert library.files()[f".corrupted/2019/{NAME} (2).jpg"] == CUT_OFF[:-100]


def test_a_good_photo_with_the_same_name_is_not_replaced(library, sort):
    library.add(OTHER)
    [result] = sort(GOOD)
    assert not result.replaced_corrupted
    assert library.files() == {f"2019/{NAME}.jpg": OTHER, f"2019/{NAME} (2).jpg": GOOD}


@pytest.mark.parametrize("bad", [b"", bytes(5000), CUT_OFF], ids=["empty", "zeros", "cut off"])
def test_a_corrupted_copy_never_replaces_anything(library, sort, bad):
    library.add(b"\0")
    sort(bad, same_name="skip")
    assert library.files() == {f"2019/{NAME}.jpg": b"\0"}


def test_a_corrupted_numbered_file_is_replaced(library, sort):
    library.add(OTHER)
    library.add(b"", f"{NAME} (2).jpg")
    sort(GOOD)
    assert library.files() == {f"2019/{NAME}.jpg": OTHER, f"2019/{NAME} (2).jpg": GOOD}


def test_an_empty_video_is_replaced(library, sort):
    name = "VID-20190930-WA0001.mp4"
    library.add(b"", name)
    sort(b"video data", name=name)
    assert library.files() == {f"2019/{name}": b"video data"}


@pytest.mark.parametrize("same_name", ["number", "skip"])
def test_a_dry_run_shows_what_a_real_run_does(library, sort, same_name):
    library.add(b"")
    preview = sort(GOOD, OTHER, GOOD, same_name=same_name, dry_run=True)
    assert library.files() == {f"2019/{NAME}.jpg": b""}
    real = sort(GOOD, OTHER, GOOD, same_name=same_name)

    def outcome(results):
        return [(r.status, r.destination, r.replaced_corrupted) for r in results]
    assert outcome(preview) == outcome(real)
    assert [r.replaced_corrupted for r in real] == [True, False, False]


def test_a_failed_copy_leaves_the_damaged_file(library, sort):
    library.add(CUT_OFF)
    with patch("src.utils.transfer._write_copy", side_effect=OSError("disk full")):
        [result] = sort(GOOD)
    assert result.status.value == "error"
    assert not result.replaced_corrupted
    assert library.files() == {f"2019/{NAME}.jpg": CUT_OFF}


@pytest.mark.parametrize("dry_run", [True, False])
def test_empty_files_without_a_good_copy_are_reported(library, service, config, dry_run):
    library.add(b"")
    library.add(b"", "IMG-20190906-WA0000.jpg")  # only an empty copy in the source
    library.add(b"", "notes.txt")
    library.add(CUT_OFF, "IMG-20190906-WA0001.jpg")
    settings = config({f"{NAME}.jpg": GOOD, "IMG-20190906-WA0000.jpg": b""}, dry_run=dry_run)

    _, stats = service.process(settings)
    assert stats.still_empty == [library.root / "2019" / "IMG-20190906-WA0000.jpg"]

    settings.replace_corrupted = False
    assert service.process(settings)[1].still_empty == []


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("bad", [b"", bytes(5000), CUT_OFF], ids=["empty", "zeros", "cut off"])
@pytest.mark.parametrize("good_first", [True, False])
def test_a_corrupted_twin_in_another_source_does_not_matter(library, sort, bad, good_first, dry_run):
    library.add(b"")
    copies = [GOOD, bad] if good_first else [bad, GOOD]
    results = sort(*copies, dry_run=dry_run)
    good, twin = results if good_first else reversed(results)
    assert good.replaced_corrupted
    assert good.destination == library.root / "2019" / f"{NAME}.jpg"
    assert twin.status.value == "skipped"
    if not dry_run:
        assert library.files() == {f"2019/{NAME}.jpg": GOOD}


def test_an_empty_photo_is_not_sorted_to_a_new_place(library, sort):
    [result] = sort(b"")
    assert result.status.value == "skipped"
    assert library.files() == {}


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("already_empty_in_output", [True, False])
@pytest.mark.parametrize("good_first", [True, False])
def test_a_photo_that_is_good_in_one_backup_and_empty_in_another(
        library, service, config, good_first, already_empty_in_output, dry_run):
    if already_empty_in_output:
        library.add(b"")
    backups = [{f"{NAME}.jpg": GOOD}, {f"{NAME}.jpg": b""}]
    results, stats = service.process(
        config(*(backups if good_first else reversed(backups)), dry_run=dry_run))

    good, empty = results if good_first else reversed(results)
    assert good.destination == library.root / "2019" / f"{NAME}.jpg"
    assert good.replaced_corrupted == already_empty_in_output
    assert (empty.status.value, empty.destination) == ("skipped", None)
    assert stats.still_empty == []  # so nothing is marked as having no good copy
    if not dry_run:
        assert library.files() == {f"2019/{NAME}.jpg": GOOD}
