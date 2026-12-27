from abc import ABC, abstractmethod
from pathlib import Path
from typing import Callable


class BaseFileFinder(ABC):
    @abstractmethod
    def find(self, directory: Path, extensions: list[str],
             ignore_patterns: list[str] = (),
             on_folder: Callable[[int, float], None] = lambda _files, _done: None,
             is_cancelled: Callable[[], bool] = lambda: False) -> list[Path]:
        """Find files to process.

        Args:
            directory: Root directory to search.
            extensions: File extensions to match (without dot).
            ignore_patterns: Regular expressions for files to leave out (see IgnoreRules).
            on_folder: Called after each folder with the number of files found so far
                and the fraction of the search that is done.
            is_cancelled: Checked during the search, which stops when it is true.

        Returns:
            List of matching file paths.
        """
