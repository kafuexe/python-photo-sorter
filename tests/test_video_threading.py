"""Threaded reading with real video files and the real pymediainfo library."""
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.handlers.pymediainfo_handler import PyMediaInfoHandler
from src.handlers.registry import HandlerRegistry
from src.models.processing_config import ProcessingConfig
from src.services.processing_service import ProcessingService
from src.steps import DestinationResolver, FileExecutor, FileFinder, MetadataExtractor
from tests.test_real_samples import EXPECTED

# Tiny clips made with ffmpeg, each with creation_time=2021-03-04T12:00:00Z.
CLIPS = sorted((Path(__file__).parent / "fixtures" / "videos").glob("clip.*"))
EXTENSIONS = [clip.suffix[1:] for clip in CLIPS]
FILE_TIME = datetime(2001, 2, 3, 12).timestamp()
COPIES = 10


def make_library(folder: Path) -> Path:
    folder.mkdir()
    for i in range(COPIES):
        for clip in CLIPS:
            shutil.copyfile(clip, folder / f"{i:02d}_{clip.suffix[1:]}{clip.suffix}")
    (folder / "broken_empty.mp4").write_bytes(b"")
    (folder / "broken_cut.mp4").write_bytes(CLIPS[0].read_bytes()[:40])
    (folder / "broken_text.mkv").write_text("not a video")
    for path in folder.iterdir():
        os.utime(path, (FILE_TIME, FILE_TIME))
    return folder


def sort(source: Path, output: Path, workers: int, **options):
    video = PyMediaInfoHandler()
    assert video._available, "pymediainfo must be installed for these tests"
    registry = HandlerRegistry()
    registry.register(video)
    service = ProcessingService(
        FileFinder(), MetadataExtractor(registry), DestinationResolver(), FileExecutor(),
        read_workers=workers,
    )
    config = ProcessingConfig(source, output, selected_extensions=EXTENSIONS, **options)
    results, _ = service.process(config)
    return [
        (r.source.name, r.status, r.metadata, r.destination and r.destination.relative_to(output), r.error)
        for r in results
    ]


def tree(folder: Path) -> list:
    return sorted(
        (p.relative_to(folder).as_posix(), p.read_bytes()) for p in folder.rglob("*") if p.is_file()
    )


def test_every_supported_video_format_has_a_clip():
    samples = {name.rsplit(".", 1)[1].lower() for name in EXPECTED}
    assert set(EXTENSIONS) | (samples & {"3g2", "m4v", "mts", "m2ts"}) == set(PyMediaInfoHandler().supported_extensions())


@pytest.mark.parametrize("workers", [2, 8])
def test_dry_run_matches_one_thread(tmp_path, workers):
    source = make_library(tmp_path / "in")
    expected = sort(source, tmp_path / "out", 1, dry_run=True)
    assert len(expected) == COPIES * len(CLIPS) + 3
    for _ in range(5):
        assert sort(source, tmp_path / "out", workers, dry_run=True) == expected


@pytest.mark.parametrize("action", ["copy", "move"])
def test_copy_and_move_match_one_thread(tmp_path, action):
    outcomes = []
    for workers in (1, 8):
        source = make_library(tmp_path / f"in{workers}")
        output = tmp_path / f"out{workers}"
        results = sort(source, output, workers, action=action)
        assert not [r for r in results if r[4]]
        outcomes.append((results, tree(output), tree(source)))
    assert outcomes[0] == outcomes[1]


# ffmpeg stores no recording date in its AVI output.
@pytest.mark.parametrize("clip", [c for c in CLIPS if c.suffix != ".avi"], ids=lambda c: c.suffix)
def test_recording_date_is_read_from_a_real_video(clip, tmp_path):
    copy = Path(shutil.copyfile(clip, tmp_path / clip.name))
    os.utime(copy, (FILE_TIME, FILE_TIME))
    recorded = datetime(2021, 3, 4, 12, tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
    assert PyMediaInfoHandler().extract_metadata(copy) == {"date": recorded}


def test_apple_creation_date_is_read_from_a_real_video(tmp_path):
    # Filmed at 01:30 on 4 March in UTC+9; that is still 3 March in UTC and in Europe.
    clip = Path(__file__).parent / "fixtures" / "videos" / "apple.mov"
    assert PyMediaInfoHandler().extract_metadata(clip) == {"date": datetime(2021, 3, 4, 1, 30)}


def test_video_without_a_recording_date_has_no_date(tmp_path):
    clip = next(c for c in CLIPS if c.suffix == ".avi")
    copy = Path(shutil.copyfile(clip, tmp_path / clip.name))
    os.utime(copy, (FILE_TIME, FILE_TIME))
    assert PyMediaInfoHandler().extract_metadata(copy) == {}


def test_video_without_a_recording_date_goes_to_the_unknown_folder(tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    shutil.copyfile(next(c for c in CLIPS if c.suffix == ".avi"), source / "clip.avi")
    [(name, status, metadata, destination, error)] = sort(source, tmp_path / "out", 1)
    assert "date" not in metadata
    assert destination == Path(".unknown") / "clip.avi"
    assert (tmp_path / "out" / ".unknown" / "clip.avi").is_file()
