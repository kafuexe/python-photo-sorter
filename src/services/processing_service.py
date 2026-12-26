import logging
import os
import threading
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path
from typing import Callable, Iterator

from ..models.file_result import FileResult, FileStatus
from ..models.processing_config import ProcessingConfig
from ..models.same_name import ASK, SKIP, NameConflict
from ..steps.file_finder import BaseFileFinder
from ..steps.metadata_extractor import BaseMetadataExtractor
from ..steps.destination_resolver import BaseDestinationResolver
from ..steps.file_executor import BaseFileExecutor
from ..utils.file_names import numbered_names, same_content
from ..utils.timing import timed, TimingStats

logger = logging.getLogger(__name__)


def default_read_workers() -> int:
    """Metadata reader threads: half the logical cores, kept between 2 and 8.

    A single-core or unknown CPU gets 1, which uses no extra threads.
    """
    cores = os.cpu_count() or 1
    return 1 if cores == 1 else max(2, min(8, cores // 2))

class ProcessingService:
    def __init__(
        self,
        file_finder: BaseFileFinder,
        metadata_extractor: BaseMetadataExtractor,
        destination_resolver: BaseDestinationResolver,
        file_executor: BaseFileExecutor,
        read_workers: int | None = None,
    ):
        """read_workers: None picks by core count, 1 reads one file at a time."""
        self._finder = file_finder
        self._extractor = metadata_extractor
        self._resolver = destination_resolver
        self._executor = file_executor
        self._read_workers = default_read_workers() if read_workers is None else max(1, read_workers)

    # ---------------------
    # Public API
    # ---------------------

    def process(
        self,
        config: ProcessingConfig,
        on_progress: Callable[[FileResult], None] | None = None,
        on_total: Callable[[int], None] | None = None,
        cancel_event: threading.Event | None = None,
        on_conflict: Callable[[NameConflict], Path | None] | None = None,
    ) -> tuple[list[FileResult], TimingStats]:
        """on_conflict is called when config.same_name is ASK. It returns where the
        photo should go, or None to leave it. A dry run never asks: it shows the
        numbered name instead.
        """

        stats = TimingStats()
        results: list[FileResult] = []
        claimed_dests: dict[str, Path] = {}  # dry run: destination -> its photo

        def run_pipeline():
            file_paths, stats.find = timed(
                lambda: self._find(config)
            )

            if on_total:
                on_total(len(file_paths))

            pool = None
            if self._read_workers > 1:
                pool = ThreadPoolExecutor(self._read_workers, thread_name_prefix="metadata")

            try:
                for file_path, read in self._reads(file_paths, pool):
                    if cancel_event and cancel_event.is_set():
                        break

                    result = self._process_file(file_path, read, config, stats, claimed_dests,
                                                on_conflict)
                    results.append(result)

                    if on_progress:
                        on_progress(result)
            finally:
                if pool:
                    pool.shutdown(cancel_futures=True)

        _, stats.total = timed(run_pipeline)
        stats.file_count = len(results)

        logger.info("Timing:\n%s", stats.summary())
        return results, stats

    # ---------------------
    # Internal
    # ---------------------

    def _find(self, config: ProcessingConfig) -> list[Path]:
        """Every matching file once, in the order the folders are listed.

        The order decides who keeps a name, so a folder listed above the one that
        contains it still goes first.
        """
        files = []
        searched: list[Path] = []
        for folder in config.input_dirs:
            root = folder.resolve()
            if any(root.is_relative_to(earlier) for earlier in searched):
                continue
            nested = [earlier for earlier in searched if earlier.is_relative_to(root)]
            for path in self._finder.find(folder, config.selected_extensions,
                                          config.ignore_patterns):
                if nested:
                    location = root / path.relative_to(folder)
                    if any(location.is_relative_to(earlier) for earlier in nested):
                        continue
                files.append(path)
            searched.append(root)
        return files

    def _reads(self, file_paths, pool) -> Iterator[tuple]:
        """Yield (path, read) in order; read() returns (metadata, seconds spent reading).

        With a pool, only two reads per worker are queued ahead, so memory stays
        flat on large libraries and cancelling has little left to wait for.
        """
        def extract(path):
            return timed(lambda: self._extractor.extract(path))

        if pool is None:
            for path in file_paths:
                yield path, lambda path=path: extract(path)
            return

        paths = iter(file_paths)
        queued = deque(
            (path, pool.submit(extract, path))
            for path in islice(paths, self._read_workers * 2)
        )
        while queued:
            path, future = queued.popleft()
            yield path, future.result
            for next_path in islice(paths, 1):
                queued.append((next_path, pool.submit(extract, next_path)))

    def _process_file(
        self,
        file_path,
        read,
        config: ProcessingConfig,
        stats: TimingStats,
        claimed_dests: dict[str, Path],
        on_conflict,
    ) -> FileResult:

        result = FileResult(source=file_path)

        try:
            # t_wait is what reading added to the run; t_extract is the read itself,
            # which overlaps other work when reads run on threads.
            (metadata, t_extract), t_wait = timed(read)

            destination, t_resolve = timed(
                lambda: self._resolver.resolve(file_path, metadata, config)
            )

            (status, final_dest), t_execute = timed(
                lambda: self._execute(file_path, destination, metadata, config, claimed_dests,
                                      on_conflict)
            )

            result.metadata = metadata
            result.destination = final_dest
            result.status = status

            stats.extract += t_wait
            stats.resolve += t_resolve
            stats.execute += t_execute
            stats.record(file_path.name, t_extract, t_resolve, t_execute)

        except Exception as e:
            result.status = FileStatus.error
            result.error = str(e)
            logger.exception("Error processing %s", file_path)

        return result

    def _execute(self, file_path, destination, metadata, config, claimed_dests, on_conflict):
        if destination is not None and config.same_name != SKIP:
            destination = self._settle_name(file_path, destination, config, claimed_dests,
                                            on_conflict)
        if destination is None:
            return FileStatus.skipped, None

        if config.dry_run:
            key = os.path.normcase(destination)
            if destination.exists() or key in claimed_dests:
                return FileStatus.skipped, None

            claimed_dests[key] = file_path
            status = FileStatus.unknown if (not metadata.get("date") and config.handle_unknown) else FileStatus.success
            return status, destination

        if not self._executor.execute(file_path, destination, config.action):
            return FileStatus.skipped, None

        if not metadata.get("date") and config.handle_unknown:
            return FileStatus.unknown, destination

        return FileStatus.success, destination

    def _settle_name(self, file_path, destination, config, claimed_dests, on_conflict) -> Path | None:
        """Pick a free destination, or None when the same photo is already there."""
        for candidate in numbered_names(destination):
            holder = candidate if candidate.exists() else claimed_dests.get(os.path.normcase(candidate))
            if holder is None:
                break
            if same_content(file_path, holder):
                return None

        if candidate == destination or config.same_name != ASK or config.dry_run or not on_conflict:
            return candidate
        return on_conflict(NameConflict(file_path, destination, candidate))
