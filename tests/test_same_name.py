"""Different photos that share a name and date."""
import io

import pytest
from PIL import Image

from src.handlers.registry import HandlerRegistry
from src.handlers.whatsapp_handler import WhatsAppHandler
from src.models.processing_config import ProcessingConfig
from src.services.processing_service import ProcessingService
from src.steps import DestinationResolver, FileExecutor, FileFinder, MetadataExtractor

NAME = "IMG-20240615-WA0001"


@pytest.fixture
def service():
    registry = HandlerRegistry()
    registry.register(WhatsAppHandler())
    return ProcessingService(FileFinder(), MetadataExtractor(registry),
                             DestinationResolver(), FileExecutor())


@pytest.fixture
def add(tmp_path):
    def add_photo(folder, content):
        path = tmp_path / folder / f"{NAME}.jpg"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path.parent
    return add_photo


@pytest.fixture
def run(service, tmp_path):
    def run_sort(*folders, on_conflict=None, **overrides):
        settings = {"same_name": "number", "date_format": "%Y", **overrides}
        config = ProcessingConfig(input_dir=folders[0], input_dirs=list(folders),
                                  output_dir=tmp_path / "out", selected_extensions=["jpg"], **settings)
        return service.process(config, on_conflict=on_conflict)[0]
    return run_sort


def sorted_photos(tmp_path):
    return {p.name: p.read_bytes() for p in (tmp_path / "out").rglob("*.jpg")}


@pytest.mark.parametrize("action", ["copy", "move"])
def test_higher_source_keeps_the_name(add, run, tmp_path, action):
    # Named so that alphabetical order would give the opposite result.
    first, second, third = add("z", b"first"), add("m", b"second"), add("a", b"third")
    run(first, second, third, action=action)
    assert sorted_photos(tmp_path) == {
        f"{NAME}.jpg": b"first", f"{NAME} (2).jpg": b"second", f"{NAME} (3).jpg": b"third"}


def test_folder_listed_above_its_parent_keeps_the_name(add, run, tmp_path):
    parent = add("photos", b"parent")
    child = add("photos/z", b"child")
    results = run(child, parent)
    assert len(results) == 2
    assert sorted_photos(tmp_path) == {f"{NAME}.jpg": b"child", f"{NAME} (2).jpg": b"parent"}


def test_copying_again_adds_nothing(add, run, tmp_path):
    folders = add("a", b"one"), add("b", b"two")
    run(*folders)
    before = sorted_photos(tmp_path)
    results = run(*folders)
    assert {r.status.value for r in results} == {"skipped"}
    assert sorted_photos(tmp_path) == before


def test_identical_photo_is_left_in_its_source(add, run, tmp_path):
    first, second = add("a", b"same"), add("b", b"same")
    run(first, second, action="move")
    assert sorted_photos(tmp_path) == {f"{NAME}.jpg": b"same"}
    assert (second / f"{NAME}.jpg").exists()


def test_sorting_the_output_folder_again_renames_nothing(add, run, tmp_path):
    run(add("a", b"one"), add("b", b"two"))
    before = sorted_photos(tmp_path)
    run(tmp_path / "out", action="move")
    assert sorted_photos(tmp_path) == before


@pytest.mark.parametrize("same_name", ["number", "ask"])
def test_dry_run_previews_the_number_without_asking(add, run, same_name):
    results = run(add("a", b"one"), add("b", b"two"), add("c", b"one"), same_name=same_name,
                  dry_run=True, on_conflict=lambda _: pytest.fail("asked in a dry run"))
    names = [r.destination.name if r.destination else None for r in results]
    assert names == [f"{NAME}.jpg", f"{NAME} (2).jpg", None]


def test_ask_uses_the_answer(add, run, tmp_path):
    asked = []

    def answer(conflict):
        asked.append(conflict)
        return conflict.destination.with_name("beach.jpg")

    first, second = add("a", b"one"), add("b", b"two")
    run(first, second, same_name="ask", on_conflict=answer)

    assert [(c.source, c.numbered.name) for c in asked] == [(second / f"{NAME}.jpg", f"{NAME} (2).jpg")]
    assert sorted_photos(tmp_path) == {f"{NAME}.jpg": b"one", "beach.jpg": b"two"}


def test_ask_answered_with_nothing_leaves_the_photo(add, run, tmp_path):
    first, second = add("a", b"one"), add("b", b"two")
    run(first, second, same_name="ask", action="move", on_conflict=lambda _: None)
    assert sorted_photos(tmp_path) == {f"{NAME}.jpg": b"one"}
    assert (second / f"{NAME}.jpg").read_bytes() == b"two"


@pytest.mark.parametrize("dry_run", [True, False])
def test_a_difference_in_the_middle_is_never_lost_in_a_real_run(add, run, tmp_path, dry_run):
    content = bytes(range(256)) * 2000
    middle = len(content) // 2
    changed = content[:middle] + b"changed" + content[middle + 7:]
    results = run(add("a", content), add("b", changed), dry_run=dry_run)
    if not dry_run:
        assert sorted_photos(tmp_path) == {f"{NAME}.jpg": content, f"{NAME} (2).jpg": changed}
    assert len(results) == 2


@pytest.fixture
def two_qualities():
    """One photo as the camera saved it, and more compressed."""
    picture = Image.linear_gradient("L").resize((640, 480))
    saved = []
    for quality in (96, 60):
        data = io.BytesIO()
        picture.convert("RGB").save(data, "JPEG", quality=quality)
        saved.append(data.getvalue())
    return saved


@pytest.mark.parametrize("dry_run", [True, False])
@pytest.mark.parametrize("action", ["copy", "move"])
@pytest.mark.parametrize("same_name", ["number", "ask"])
def test_the_same_photo_in_lower_quality_is_skipped(add, run, tmp_path, two_qualities, action,
                                                    same_name, dry_run):
    sorted_one, worse = two_qualities
    out = tmp_path / "out" / "2024" / f"{NAME}.jpg"
    out.parent.mkdir(parents=True)
    out.write_bytes(sorted_one)
    source = add("a", worse)

    [result] = run(source, action=action, same_name=same_name, dry_run=dry_run,
                   on_conflict=lambda _: pytest.fail("asked"))
    assert result.status.value == "skipped"
    assert sorted_photos(tmp_path) == {f"{NAME}.jpg": sorted_one}
    assert (source / f"{NAME}.jpg").read_bytes() == worse  # nothing is lost


def test_the_same_photo_in_higher_quality_is_added_once(add, run, tmp_path, two_qualities):
    better, sorted_one = two_qualities
    run(add("a", sorted_one))
    source = add("b", better)
    [preview] = run(source, dry_run=True)
    assert preview.destination.name == f"{NAME} (2).jpg"
    for _ in range(2):
        run(source)
        assert sorted_photos(tmp_path) == {f"{NAME}.jpg": sorted_one, f"{NAME} (2).jpg": better}
