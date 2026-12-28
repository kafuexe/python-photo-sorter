"""Sorting from several source folders in one run."""
import threading

import pytest

from src.handlers.registry import HandlerRegistry
from src.handlers.whatsapp_handler import WhatsAppHandler
from src.models.file_result import FileStatus
from src.models.processing_config import ProcessingConfig
from src.services.log_service import LogService
from src.services.processing_service import ProcessingService
from src.steps import DestinationResolver, FileExecutor, FileFinder, MetadataExtractor


@pytest.fixture
def service():
    registry = HandlerRegistry()
    registry.register(WhatsAppHandler())
    return ProcessingService(FileFinder(), MetadataExtractor(registry),
                             DestinationResolver(), FileExecutor())


@pytest.fixture
def sources(tmp_path):
    phone, camera = tmp_path / "phone", tmp_path / "camera"
    (camera / "trip").mkdir(parents=True)
    phone.mkdir()
    (phone / "IMG-20240615-WA0001.jpg").write_bytes(b"phone")
    (camera / "trip" / "IMG-20230102-WA0002.jpg").write_bytes(b"camera")
    return phone, camera


def config_for(tmp_path, folders, **overrides):
    return ProcessingConfig(input_dir=folders[0], input_dirs=folders, output_dir=tmp_path / "out",
                            selected_extensions=["jpg"], **overrides)


def test_moves_files_from_every_source(service, sources, tmp_path):
    totals = []
    results, _ = service.process(config_for(tmp_path, sources, action="move"), on_total=totals.append)

    assert totals == [2]
    assert [r.status for r in results] == [FileStatus.success] * 2
    assert (tmp_path / "out/2024/06/15/IMG-20240615-WA0001.jpg").read_bytes() == b"phone"
    assert (tmp_path / "out/2023/01/02/IMG-20230102-WA0002.jpg").read_bytes() == b"camera"


def test_overlapping_sources_handle_each_file_once(service, sources, tmp_path):
    _, camera = sources
    results, _ = service.process(
        config_for(tmp_path, [camera / "trip", camera, camera], action="move"))
    assert [r.status for r in results] == [FileStatus.success]


def test_same_name_in_two_sources_keeps_the_second_file(service, sources, tmp_path):
    phone, camera = sources
    duplicate = camera / "IMG-20240615-WA0001.jpg"
    duplicate.write_bytes(b"different photo")

    results, _ = service.process(config_for(tmp_path, [phone, camera], action="move"))

    assert sorted(r.status.value for r in results) == ["skipped", "success", "success"]
    assert duplicate.read_bytes() == b"different photo"


def test_config_defaults_to_the_single_input_dir(tmp_path):
    config = ProcessingConfig(input_dir=tmp_path, output_dir="out")
    assert config.input_dirs == [tmp_path]


def test_config_roundtrip_keeps_every_source(sources, tmp_path):
    config = config_for(tmp_path, sources)
    assert ProcessingConfig.from_dict(config.to_dict()).input_dirs == list(sources)


def test_log_lists_every_source(sources, tmp_path):
    log = LogService(log_dir=tmp_path / "logs")
    path = log.begin(config_for(tmp_path, sources))
    log.finish([])
    text = path.read_text(encoding="utf-8")
    assert all(f"Source:      {folder}\n" in text for folder in sources)


def test_the_scan_reports_its_progress_and_its_folder_counts(service, sources, tmp_path):
    steps = []
    _, stats = service.process(config_for(tmp_path, sources), on_scan=steps.append)
    assert [(s.source, s.folders, s.files) for s in steps] == [(1, 1, 1), (2, 2, 1), (2, 3, 2)]
    assert steps[-1].fraction == 1
    assert stats.folder_counts == {str(sources[0]): 1, str(sources[1]): 2}


def test_a_stopped_scan_does_not_count_the_source_it_was_in(service, sources, tmp_path):
    stop = threading.Event()

    def on_scan(progress):
        if progress.source == 2:
            stop.set()
    results, stats = service.process(config_for(tmp_path, sources), on_scan=on_scan, cancel_event=stop)
    assert results == []
    assert stats.folder_counts == {str(sources[0]): 1}
