import logging
from pathlib import Path

from ...utils.file_names import same_content
from ...utils.transfer import copy_file, move_file, move_over
from .base import BaseFileExecutor

logger = logging.getLogger(__name__)


class FileExecutor(BaseFileExecutor):
    def execute(self, source: Path, dest: Path, action: str) -> bool:
        """Move or copy file. Creates parent directories as needed.
        Returns False if destination already exists (skip)."""
        if dest.exists():
            logger.debug("Skipped (exists): %s", dest)
            return False

        dest.parent.mkdir(parents=True, exist_ok=True)

        if action == "move":
            move_file(source, dest)
        else:
            copy_file(source, dest)

        logger.debug("%s: %s -> %s", action.capitalize(), source, dest)
        return True

    def replace(self, source: Path, dest: Path, action: str, set_aside: Path | None) -> None:
        if set_aside is not None:
            set_aside.parent.mkdir(parents=True, exist_ok=True)
            copy_file(dest, set_aside)

        try:
            if action == "move":
                move_over(source, dest)
            else:
                copy_file(source, dest)
        except BaseException:
            # dest still holds the damaged file unless the good copy got there.
            if set_aside is not None and same_content(dest, set_aside):
                set_aside.unlink()
            raise

        logger.debug("Replaced corrupted %s with %s", dest, source)
