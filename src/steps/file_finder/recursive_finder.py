import logging
from pathlib import Path

from ...utils.ignore_rules import IgnoreRules
from .base import BaseFileFinder

logger = logging.getLogger(__name__)


class FileFinder(BaseFileFinder):
    def find(self, directory: Path, extensions: list[str],
             ignore_patterns: list[str] = ()) -> list[Path]:
        """Recursively find files matching given extensions, except the ignored ones."""
        rules = IgnoreRules(ignore_patterns)
        if not directory.is_dir():
            logger.warning("Directory does not exist: %s", directory)
            return []

        ext_set = {f".{e.lower().lstrip('.')}" for e in extensions}
        results = []
        ignored = 0

        for file_path in directory.rglob("*"):
            if file_path.is_file() and file_path.suffix.lower() in ext_set:
                if rules.matches(file_path, directory):
                    ignored += 1
                else:
                    results.append(file_path)

        results = sorted(results)
        logger.info("Found %d files in %s, ignored %d", len(results), directory, ignored)
        return results
