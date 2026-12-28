from abc import ABC, abstractmethod
from pathlib import Path


class BaseFileExecutor(ABC):
    @abstractmethod
    def execute(self, source: Path, dest: Path, action: str) -> bool:
        """Execute a file operation.

        Args:
            source: Source file path.
            dest: Destination file path.
            action: "move" or "copy".

        Returns:
            True if the operation was performed, False if skipped.
        """

    @abstractmethod
    def replace(self, source: Path, dest: Path, action: str, set_aside: Path | None) -> None:
        """Move or copy source over the file at dest.

        Args:
            source: Source file path.
            dest: Path of the existing file to replace.
            action: "move" or "copy".
            set_aside: Where to keep the replaced file, or None to discard it.
        """
