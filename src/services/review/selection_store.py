"""Keeps the review choices in a file inside the reviewed folder."""

import json
import logging
from pathlib import Path

from ...models.review import Choice, Photo

logger = logging.getLogger(__name__)

REVIEW_DIR = ".photo_sorter"
SELECTIONS_FILE = "selections.jsonl"
CLEARED = "cleared"  # written when a choice is taken back


class SelectionStore:
    """One JSON line per choice; the last line about a photo wins.

    Adding a line is quick however many photos were reviewed, and a crash can
    damage no more than the line being written.
    """

    def __init__(self, folder: Path):
        self._path = folder / REVIEW_DIR / SELECTIONS_FILE
        self._entries: dict[str, dict] = {}
        self._moved_to: set[str] = set()
        self._load()

    def _load(self) -> None:
        if not self._path.exists():
            return
        text = self._path.read_text(encoding="utf-8", errors="replace")
        for line in text.splitlines():
            try:
                entry = json.loads(line)
                if entry["choice"] != CLEARED:
                    Choice(entry["choice"])
                entry["path"], entry["size"], entry["mtime"]
            except (ValueError, KeyError, TypeError):
                logger.warning("Skipping unreadable line in %s", self._path)
                continue
            self._remember(entry)

    def _remember(self, entry: dict) -> None:
        if entry["choice"] == CLEARED:
            self._entries.pop(entry["path"], None)
        else:
            self._entries[entry["path"]] = entry
        if entry.get("moved_to"):
            # Kept apart: a new photo at the old path must not make this one forgotten.
            self._moved_to.add(entry["moved_to"])

    def keys(self) -> list[str]:
        """Every photo with a choice, in the order they were first chosen."""
        return list(self._entries)

    def choice_for(self, photo: Photo) -> Choice | None:
        """The choice for this photo, or None if the file there is a different one now."""
        entry = self._entries.get(photo.key)
        if entry is None or "removed" in entry:
            return None
        # File systems such as exFAT keep times only to 2 seconds.
        if entry["size"] != photo.size or abs(entry["mtime"] - photo.mtime) > 2:
            return None
        return Choice(entry["choice"])

    def teaches(self, key: str) -> bool:
        """Whether the choice says something about photos like this one."""
        return self._entries.get(key, {}).get("teaches", True)

    def removed_choices(self) -> dict[str, Choice]:
        """Choices for photos that were since moved or deleted; they still teach."""
        return {key: Choice(entry["choice"]) for key, entry in self._entries.items()
                if "removed" in entry}

    def moved_to(self) -> set[str]:
        """Where rejected photos were moved, for those still inside the reviewed folder."""
        return set(self._moved_to)

    def set_choice(self, photo: Photo, choice: Choice | None, teaches: bool = True) -> None:
        self.set_choices([photo], choice, teaches)

    def set_choices(self, photos: list[Photo], choice: Choice | None,
                    teaches: bool = True) -> None:
        """Save one choice for all, or take back the earlier ones when choice is None."""
        entries = [{"path": photo.key, "choice": choice.value if choice else CLEARED,
                    "size": photo.size, "mtime": photo.mtime} for photo in photos]
        if not teaches:
            for entry in entries:
                entry["teaches"] = False
        self._write(*entries)

    def set_removed(self, photo: Photo, how: str, moved_to: str | None = None) -> None:
        entry = {"path": photo.key, "choice": Choice.reject.value,
                 "size": photo.size, "mtime": photo.mtime, "removed": how}
        if not self.teaches(photo.key):
            entry["teaches"] = False
        if moved_to:
            entry["moved_to"] = moved_to
        self._write(entry)

    def _write(self, *entries: dict) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        with open(self._path, "a+b") as f:
            # A crash may have left half a line; do not let it swallow this one.
            if f.seek(0, 2) > 0:
                f.seek(-1, 2)
                if f.read(1) != b"\n":
                    f.write(b"\n")
            for entry in entries:
                f.write(json.dumps(entry, ensure_ascii=False).encode("utf-8", "surrogatepass")
                        + b"\n")
        for entry in entries:
            self._remember(entry)
