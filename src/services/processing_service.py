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
from ..models.scan_progress import ScanEstimate, ScanProgress
from ..models.same_name import ASK, SKIP, NameConflict
from ..steps.file_finder import BaseFileFinder
from ..steps.metadata_extractor import BaseMetadataExtractor
from ..steps.destination_resolver import BaseDestinationResolver
from ..steps.file_executor import BaseFileExecutor
from ..utils.corrupted import is_blank, is_corrupted
from ..utils.file_names import looks_same, numbered_names, same_content
from ..utils.list_files import list_files
from ..utils.same_photo import adds_nothing
from ..utils.timing import timed, TimingStats

logger = logging.getLogger(__name__)

CORRUPTED_FOLDER_NAME = ".corrupted"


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
        on_scan: Callable[[ScanProgress], None] = lambda _: None,
    ) -> tuple[list[FileResult], TimingStats]:
        """on_conflict is called when config.same_name is ASK. It returns where the
        photo should go, or None to leave it. A dry run never asks: it shows the
        numbered name instead.

        on_scan is called after each folder while the files are being found.
        """

        stats = TimingStats()
        results: list[FileResult] = []
        claimed_dests: dict[str, Path] = {}  # dry run: destination -> its photo

        def run_pipeline():
            file_paths, stats.find = timed(
                lambda: self._find(config, stats, on_scan, cancel_event)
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

            if config.replace_corrupted:
                stats.still_empty = self._still_empty(config, results, cancel_event)

        _, stats.total = timed(run_pipeline)
        stats.file_count = len(results)

        logger.info("Timing:\n%s", stats.summary())
        return results, stats

    # ---------------------
    # Internal
    # ---------------------

    def _find(self, config: ProcessingConfig, stats: TimingStats, on_scan,
              cancel_event) -> list[Path]:
        """Every matching file once, in the order the folders are listed.

        The order decides who keeps a name, so a folder listed above the one that
        contains it still goes first.
        """
        def is_cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()

        sources = [str(folder) for folder in config.input_dirs]
        estimate = ScanEstimate(sources, config.folder_counts)
        folders_before = 0
        files = []
        searched: list[Path] = []
        for number, folder in enumerate(config.input_dirs, 1):
            if is_cancelled():
                break
            root = folder.resolve()
            if any(root.is_relative_to(earlier) for earlier in searched):
                continue
            nested = [earlier for earlier in searched if earlier.is_relative_to(root)]
            files_before, folders = len(files), 0

            def on_folder(found: int, fraction: float) -> None:
                nonlocal folders
                folders += 1
                on_scan(ScanProgress(
                    files_before + found, folders_before + folders,
                    estimate.total(number, folders_before, folders, fraction), number))

            found = self._finder.find(
                folder, config.selected_extensions, config.ignore_patterns,
                on_folder=on_folder, is_cancelled=is_cancelled)
            if not is_cancelled():
                stats.folder_counts[sources[number - 1]] = folders
            folders_before += folders
            for path in found:
                if nested:
                    location = root / path.relative_to(folder)
                    if any(location.is_relative_to(earlier) for earlier in nested):
                        continue
                files.append(path)
            searched.append(root)
        return files

    @staticmethod
    def _still_empty(config: ProcessingConfig, results: list[FileResult],
                     cancel_event) -> list[Path]:
        """The empty files in the output folder that no good copy was found for."""
        def is_cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()

        suffixes = {f".{extension.lower().lstrip('.')}" for extension in config.selected_extensions}
        empty = list(list_files(config.output_dir, suffixes, is_cancelled, only_empty=True))
        if is_cancelled():
            return []  # the good copies may be among the files that were not reached
        filled = {os.path.normcase(r.destination) for r in results if r.replaced_corrupted}
        return sorted(path for path in empty if os.path.normcase(path) not in filled)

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

            (status, final_dest, replaced), t_execute = timed(
                lambda: self._execute(file_path, destination, metadata, config, claimed_dests,
                                      on_conflict)
            )

            result.metadata = metadata
            result.destination = final_dest
            result.status = status
            result.replaced_corrupted = replaced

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
        """Returns the status, the destination and whether a corrupted file was replaced."""
        replaces = False
        if destination is not None and (config.same_name != SKIP or config.replace_corrupted):
            destination, replaces = self._settle_name(file_path, destination, config, claimed_dests,
                                                      on_conflict)
        if destination is None:
            return FileStatus.skipped, None, False

        if config.dry_run:
            key = os.path.normcase(destination)
            if not replaces and (destination.exists() or key in claimed_dests):
                return FileStatus.skipped, None, False
            claimed_dests[key] = file_path
        elif replaces:
            self._executor.replace(file_path, destination, config.action,
                                   self._set_aside_path(destination, config))
        elif not self._executor.execute(file_path, destination, config.action):
            return FileStatus.skipped, None, False

        if not metadata.get("date") and config.handle_unknown:
            return FileStatus.unknown, destination, replaces

        return FileStatus.success, destination, replaces

    def _settle_name(self, file_path, destination, config, claimed_dests,
                     on_conflict) -> tuple[Path | None, bool]:
        """Pick a destination, and say whether it holds a corrupted file to replace.

        The destination is None when the photo should stay in its source folder.
        """
        # A dry run changes nothing, so it may go by a quick look.
        if config.replace_corrupted and file_path.stat().st_size == 0:
            return None, False  # would only add another file to replace
        same = looks_same if config.dry_run else same_content
        for candidate in numbered_names(destination):
            claimed_by = claimed_dests.get(os.path.normcase(candidate))
            holder = claimed_by or (candidate if candidate.exists() else None)
            if holder is None:
                break
            if same(file_path, holder):
                return None, False
            if (config.replace_corrupted and not claimed_by and candidate.is_file()
                    and is_corrupted(candidate) and not is_corrupted(file_path)):
                return candidate, True
            if config.same_name == SKIP or adds_nothing(file_path, holder):
                return None, False
            if config.replace_corrupted and is_corrupted(file_path):
                return None, False  # not worth a number next to another file

        if candidate == destination or config.same_name != ASK or config.dry_run or not on_conflict:
            return candidate, False
        return on_conflict(NameConflict(file_path, destination, candidate)), False

    @staticmethod
    def _set_aside_path(corrupted: Path, config) -> Path | None:
        """Where to keep a corrupted file, or None if there is nothing in it to keep.

        One that still holds some data may be a different photo with the same name.
        """
        if is_blank(corrupted):
            return None
        kept = config.output_dir / CORRUPTED_FOLDER_NAME / corrupted.relative_to(config.output_dir)
        return next(path for path in numbered_names(kept) if not path.exists())
