import logging
import os
import shutil
from pathlib import Path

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

        self._transfer(source, dest, action)

        logger.debug("%s: %s -> %s", action.capitalize(), source, dest)
        return True

    def replace(self, source: Path, dest: Path, action: str, set_aside: Path | None) -> None:
        if set_aside is None:
            self._transfer(source, dest, action)
        else:
            set_aside.parent.mkdir(parents=True, exist_ok=True)
            os.replace(dest, set_aside)
            try:
                self._transfer(source, dest, action)
            except BaseException:
                if not dest.exists():
                    os.replace(set_aside, dest)
                raise

        logger.debug("Replaced corrupted %s with %s", dest, source)

    @staticmethod
    def _transfer(source: Path, dest: Path, action: str) -> None:
        """Put source at dest, so that dest never holds a partly written file.

        Copying straight to dest would leave an empty or cut-off photo there when the
        disk fills up or the source cannot be read.
        """
        if action == "move":
            try:
                os.replace(source, dest)
                return
            except OSError:
                pass  # another drive: copy, then delete the source

        partial = dest.with_name(dest.name + ".part")
        try:
            shutil.copy2(source, partial)
            os.replace(partial, dest)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise

        if action == "move":
            source.unlink()
