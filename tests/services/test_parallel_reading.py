import threading
import time
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.services.processing_service import ProcessingService, default_read_workers
from tests.services.test_processing_service import make_config

FILES = [Path(f"/in/photo{i:02d}.jpg") for i in range(40)]


def make_service(extract, workers):
    finder, extractor, resolver, executor = (MagicMock() for _ in range(4))
    finder.find.return_value = FILES
    extractor.extract.side_effect = extract
    resolver.resolve.side_effect = lambda path, metadata, config: Path("/out") / path.name
    service = ProcessingService(finder, extractor, resolver, executor, read_workers=workers)
    return service, executor


@pytest.mark.parametrize("cores, expected", [
    (None, 1), (1, 1), (2, 2), (4, 2), (6, 3), (8, 4), (12, 6), (16, 8), (64, 8),
])
def test_default_workers_scale_with_cores(monkeypatch, cores, expected):
    monkeypatch.setattr("os.cpu_count", lambda: cores)
    assert default_read_workers() == expected


def test_reads_overlap(tmp_path):
    barrier = threading.Barrier(4, timeout=5)

    def extract(path):
        barrier.wait()  # breaks unless 4 reads are in flight together
        return {"date": datetime(2024, 1, 1)}

    service, _ = make_service(extract, workers=4)
    results, _ = service.process(make_config(tmp_path))
    assert [r.error for r in results] == [None] * len(FILES)


def test_order_is_kept_and_files_are_executed_on_the_calling_thread(tmp_path):
    def extract(path):
        time.sleep(0.01 if int(path.stem[-2:]) % 4 == 0 else 0)
        return {"date": datetime(2024, 1, 1), "name": path.name}

    service, executor = make_service(extract, workers=4)
    threads = set()
    executor.execute.side_effect = lambda *a: threads.add(threading.current_thread()) or True

    results, _ = service.process(make_config(tmp_path))

    assert [r.source for r in results] == FILES
    assert [r.metadata["name"] for r in results] == [f.name for f in FILES]
    assert [c.args[0] for c in executor.execute.call_args_list] == FILES
    assert threads == {threading.current_thread()}


def test_a_failed_read_only_fails_its_own_file(tmp_path):
    def extract(path):
        if path == FILES[5]:
            raise RuntimeError("corrupt file")
        return {}

    service, _ = make_service(extract, workers=4)
    results, _ = service.process(make_config(tmp_path))

    assert [r.source for r in results if r.error] == [FILES[5]]
    assert len(results) == len(FILES)


def test_cancel_stops_reading_ahead(tmp_path):
    read = []
    service, _ = make_service(lambda path: read.append(path) or {}, workers=4)
    cancel = threading.Event()

    results, _ = service.process(
        make_config(tmp_path), on_progress=lambda r: cancel.set(), cancel_event=cancel
    )

    assert len(results) == 1
    assert len(read) <= 9  # the consumed file plus a window of 2 per worker


def test_one_worker_reads_on_the_calling_thread(tmp_path):
    threads = set()
    service, _ = make_service(
        lambda path: threads.add(threading.current_thread()) or {}, workers=1
    )
    service.process(make_config(tmp_path))
    assert threads == {threading.current_thread()}
