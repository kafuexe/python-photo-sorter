import threading
import tkinter as tk
from itertools import chain
from pathlib import Path

from ..utils.paths import distinct_folders


class FileCounter:
    """Debounced, background-threaded file counter for a tkinter app."""

    _FILE_COUNT_LIMIT = 25_000

    def __init__(self, window: tk.Misc, file_count_var: tk.StringVar,
                 status_var: tk.StringVar,
                 get_input_dirs, get_extensions, is_processing):
        self._window = window
        self._file_count_var = file_count_var
        self._status_var = status_var
        self._get_input_dirs = get_input_dirs
        self._get_extensions = get_extensions
        self._is_processing = is_processing
        self._after_id = None
        self._generation = 0

    def schedule(self) -> None:
        if self._is_processing():
            return
        if self._after_id is not None:
            self._window.after_cancel(self._after_id)
        self._after_id = self._window.after(300, self._run)

    def _run(self) -> None:
        self._after_id = None

        input_dirs = [Path(d) for d in self._get_input_dirs()]
        found_dirs = [d for d in input_dirs if d.is_dir()]
        missing = len(input_dirs) - len(found_dirs)
        extensions = self._get_extensions()

        if not found_dirs or not extensions:
            self._file_count_var.set("Select a source directory and file types")
            self._status_var.set("Ready")
            return

        ext_set = {f".{e.lower().lstrip('.')}" for e in extensions}
        self._generation += 1
        gen = self._generation
        self._file_count_var.set("Scanning...")
        threading.Thread(target=self._count, args=(found_dirs, ext_set, gen, missing), daemon=True).start()

    def _count(self, input_dirs: list[Path], ext_set: set, generation: int, missing: int) -> None:
        count = 0
        folders = distinct_folders(input_dirs)
        for f in chain.from_iterable(folder.rglob("*") for folder in folders):
            if generation != self._generation:
                return
            if f.is_file() and f.suffix.lower() in ext_set:
                count += 1
                if count >= self._FILE_COUNT_LIMIT:
                    self._window.after(0, self._done, count, generation, missing)
                    return
        self._window.after(0, self._done, count, generation, missing)

    def _done(self, count: int, generation: int, missing: int) -> None:
        if generation != self._generation:
            return
        if count >= self._FILE_COUNT_LIMIT:
            text = f"Found {count:,}+ files"
        else:
            text = f"Found {count} file{'s' if count != 1 else ''}"
        if missing:
            text += f" ({missing} source folder{'s' if missing != 1 else ''} not found)"
        self._file_count_var.set(text)
        self._status_var.set("Ready")
