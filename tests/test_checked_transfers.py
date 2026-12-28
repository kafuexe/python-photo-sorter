"""A whole sort in which some copies go wrong."""
import pytest

from src.handlers.registry import HandlerRegistry
from src.handlers.whatsapp_handler import WhatsAppHandler
from src.models.file_result import FileStatus
from src.models.processing_config import ProcessingConfig
from src.services.log_service import LogService
from src.services.processing_service import ProcessingService
from src.steps import DestinationResolver, FileExecutor, FileFinder, MetadataExtractor
from src.utils import transfer

NAMES = [f"IMG-20240615-WA000{i}.jpg" for i in range(5)]
BAD = NAMES[2]


@pytest.fixture
def source(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    for name in NAMES:
        (folder / name).write_bytes(name.encode() * 1000)
    return folder


@pytest.fixture
def sort(tmp_path, source):
    def run(action, same_name="number"):
        registry = HandlerRegistry()
        registry.register(WhatsAppHandler())
        service = ProcessingService(FileFinder(), MetadataExtractor(registry),
                                    DestinationResolver(), FileExecutor())
        config = ProcessingConfig(source, tmp_path / "out", "%Y", action, ["jpg"], same_name=same_name)
        log = LogService(tmp_path / "log")
        path = log.begin(config)
        results, stats = service.process(config, on_progress=log.log_result)
        log.finish(results, stats)
        return results, path.read_text(encoding="utf-8")
    return run


@pytest.fixture
def damage_one(monkeypatch):
    real = transfer._write_copy

    def write(source, partial, flush):
        written = real(source, partial, flush)
        if source.name == BAD:
            partial.write_bytes(b"")
        return written
    monkeypatch.setattr(transfer, "_write_copy", write)


def contents(folder):
    return {p.name: p.read_bytes() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("same_name", ["number", "skip"])
@pytest.mark.parametrize("action", ["copy", "move"])
def test_a_bad_copy_is_reported_and_the_rest_are_sorted(sort, source, tmp_path, damage_one, action, same_name):
    before = contents(source)
    results, log = sort(action, same_name)

    [failed] = [r for r in results if r.status == FileStatus.error]
    assert failed.source.name == BAD
    assert "did not match the original" in failed.error
    assert sum(BAD in line and "ERROR" in line and "did not match" in line
               for line in log.splitlines()) == 1
    assert "Errors: 1" in log

    good = {name: data for name, data in before.items() if name != BAD}
    assert contents(tmp_path / "out") == good
    assert contents(source) == (before if action == "copy" else {BAD: before[BAD]})


@pytest.mark.parametrize("action", ["copy", "move"])
def test_sorting_again_finishes_what_failed(sort, source, tmp_path, monkeypatch, action):
    before = contents(source)
    with monkeypatch.context() as patch:
        patch.setattr(transfer, "_size_and_checksum", lambda _: (0, 0))
        results, _ = sort(action)
        assert {r.status for r in results} == {FileStatus.error}
        assert contents(source) == before
        assert contents(tmp_path / "out") == {}
    sort(action)
    assert contents(tmp_path / "out") == before
    assert contents(source) == (before if action == "copy" else {})
