import threading
import tkinter as tk
from pathlib import Path

from ..utils.ignore_rules import IgnoreRules
from ..utils.list_files import list_files
from ..utils.paths import distinct_folders


class FileCounter:
    """Debounced, background-threaded file counter for a tkinter app."""

    _FILE_COUNT_LIMIT = 25_000

    def __init__(self, window: tk.Misc, file_count_var: tk.StringVar,
                 status_var: tk.StringVar,
                 get_input_dirs, get_extensions, get_ignore_patterns, is_processing):
        self._window = window
        self._file_count_var = file_count_var
        self._status_var = status_var
        self._get_input_dirs = get_input_dirs
        self._get_extensions = get_extensions
        self._get_ignore_patterns = get_ignore_patterns
        self._is_processing = is_processing
        self._after_id = None
        self._generation = 0
        self._counting = False
        self._interrupted = False
        self._keep_status = False

    def schedule(self) -> None:
        if self._is_processing():
            return
        if self._after_id is not None:
            self._window.after_cancel(self._after_id)
        self._after_id = self._window.after(300, self._run)

    def pause(self) -> None:
        """Stop counting, so that a run does not share the drive with a count."""
        self._interrupted = self._counting or self._after_id is not None
        if self._after_id is not None:
            self._window.after_cancel(self._after_id)
            self._after_id = None
        self._generation += 1
        self._counting = False
        if self._interrupted:
            self._file_count_var.set("Not counted yet")

    def resume(self) -> None:
        """Start again a count that was stopped for a run."""
        if self._interrupted:
            self._interrupted = False
            self._keep_status = True  # it says how the run went
            self.schedule()

    def _run(self) -> None:
        self._after_id = None
        self._counting = False
        self._generation += 1  # a count still running is out of date

        input_dirs = [Path(d) for d in self._get_input_dirs()]
        found_dirs = [d for d in input_dirs if d.is_dir()]
        missing = len(input_dirs) - len(found_dirs)
        extensions = self._get_extensions()

        if not found_dirs or not extensions:
            self._file_count_var.set("Select a source directory and file types")
            self._status_var.set("Ready")
            return

        try:
            rules = IgnoreRules(self._get_ignore_patterns())
        except ValueError:
            self._file_count_var.set("Fix the invalid ignore pattern")
            return

        ext_set = {f".{e.lower().lstrip('.')}" for e in extensions}
        gen = self._generation
        self._file_count_var.set("Scanning...")
        self._counting = True
        threading.Thread(target=self._count, args=(found_dirs, ext_set, rules, gen, missing),
                         daemon=True).start()

    def _count(self, input_dirs: list[Path], ext_set: set, rules: IgnoreRules,
               generation: int, missing: int) -> None:
        count = ignored = 0
        folders = distinct_folders(input_dirs)

        def is_outdated() -> bool:
            return generation != self._generation

        for root, f in ((folder, f) for folder in folders
                        for f in list_files(folder, ext_set, is_outdated)):
            if rules.matches(f, root):
                ignored += 1
                continue
            count += 1
            if count >= self._FILE_COUNT_LIMIT:
                break
        if is_outdated():
            return
        self._window.after(0, self._done, count, ignored, generation, missing)

    def _done(self, count: int, ignored: int, generation: int, missing: int) -> None:
        if generation != self._generation:
            return
        self._counting = False
        more = "+" if count >= self._FILE_COUNT_LIMIT else ""
        text = f"Found {count:,}{more} file{'s' if count != 1 else ''}"
        if ignored:
            text += f" ({ignored:,}{more} ignored)"
        if missing:
            text += f" ({missing} source folder{'s' if missing != 1 else ''} not found)"
        self._file_count_var.set(text)
        if not self._keep_status:
            self._status_var.set("Ready")
        self._keep_status = False
