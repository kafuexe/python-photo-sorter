import logging
import queue
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox
from tkinter import ttk

import customtkinter as ctk

from ..models.file_result import FileResult, FileStatus
from ..models.processing_config import ProcessingConfig
from ..models.same_name import NameConflict
from ..models.scan_progress import ScanProgress
from ..services.log_service import LogService
from ..services.processing_service import ProcessingService
from ..utils.format_utils import format_duration
from ..utils.ignore_rules import IgnoreRules
from ..utils.open_file import open_with_default_app
from .name_conflict_window import NameConflictWindow
from .widgets.file_type_selector import VIDEO_EXTENSIONS

logger = logging.getLogger(__name__)

# Drawing the progress takes longer than reading a photo, so it is not done per file.
REDRAW_INTERVAL_MS = 100

MAX_FAILURES_SHOWN = 5

# How a row in the dry run list looks. The window gives each its icon or color.
PHOTO_TAG = "photo"
VIDEO_TAG = "video"
REPLACES_TAG = "replaces"
STILL_EMPTY_TAG = "still empty"

NOTES = {REPLACES_TAG: "replaces a corrupted file", STILL_EMPTY_TAG: "empty, no good copy found"}


class ProcessingController:
    """Handles validation, threaded processing, progress updates, and completion."""

    def __init__(self, window: tk.Misc,
                 processing_service: ProcessingService,
                 log_service: LogService,
                 get_input_dirs, get_output_dir, get_extensions,
                 get_format, get_unknown, get_same_name, get_ignore_patterns,
                 get_replace_corrupted, on_start, on_finish,
                 btn_move: ctk.CTkButton, btn_copy: ctk.CTkButton,
                 btn_dry_run: ctk.CTkButton,
                 progress_frame: ctk.CTkFrame, progress_bar: ctk.CTkProgressBar,
                 progress_label: ctk.CTkLabel, timing_label: ctk.CTkLabel,
                 breakdown_label: ctk.CTkLabel, current_file_label: ctk.CTkLabel,
                 tree_frame: ctk.CTkFrame, tree_view: ttk.Treeview,
                 tree_summary_label: ctk.CTkLabel,
                 status_var: tk.StringVar):
        self._window = window
        self._processing_service = processing_service
        self._log_service = log_service
        self._get_input_dirs = get_input_dirs
        self._get_output_dir = get_output_dir
        self._get_extensions = get_extensions
        self._get_format = get_format
        self._get_unknown = get_unknown
        self._get_same_name = get_same_name
        self._get_ignore_patterns = get_ignore_patterns
        self._get_replace_corrupted = get_replace_corrupted
        self._on_start = on_start
        self._on_finish = on_finish
        self._btn_move = btn_move
        self._btn_copy = btn_copy
        self._btn_dry_run = btn_dry_run
        self._progress_frame = progress_frame
        self._progress_bar = progress_bar
        self._progress_label = progress_label
        self._timing_label = timing_label
        self._breakdown_label = breakdown_label
        self._current_file_label = current_file_label
        self._tree_frame = tree_frame
        self._tree_view = tree_view
        self._tree_summary_label = tree_summary_label
        self._status_var = status_var
        self._processing = False
        self._dry_run_active = False
        self._cancel_event = threading.Event()
        self._on_stopped = None  # what to do instead of showing the results
        self._processed_count = 0
        self._total_count = 0
        self.folder_counts: dict[str, int] = {}  # in each source, to estimate the next scan
        self._scan = ScanProgress()
        self._scan_id: str | None = None
        self._start_time: float = 0.0
        self._success_count = 0
        self._unknown_count = 0
        self._skipped_count = 0
        self._error_count = 0
        self._latest_result: FileResult | None = None
        self._redraw_id: str | None = None
        self._number_the_rest = False
        self._tree_nodes: dict[str, str] = {}  # path -> tree node id
        self._tree_sources: dict[str, Path] = {}  # file node id -> source file
        self._tree_view.bind("<Double-1>", self._on_tree_double_click)

    @property
    def is_processing(self) -> bool:
        return self._processing

    def start_dry_run(self) -> None:
        """Start a dry run preview."""
        if self._processing:
            return
        if not self._validate():
            return

        self._processing = True
        self._dry_run_active = True
        self._cancel_event.clear()
        self._btn_move.configure(state=tk.DISABLED)
        self._btn_copy.configure(state=tk.DISABLED)
        self._btn_dry_run.configure(text="Stop")
        self._status_var.set("Dry run in progress...")

        self._processed_count = 0
        self._total_count = 0
        self._success_count = 0
        self._unknown_count = 0
        self._skipped_count = 0
        self._error_count = 0
        self._start_time = time.perf_counter()
        self._progress_bar.set(0)
        self._breakdown_label.configure(text="\u2713 0 sorted  \u2b21 0 unknown  \u2298 0 skipped  \u2717 0 errors")
        self._current_file_label.configure(text="")
        self._progress_frame.grid()

        # Setup tree view
        self._tree_nodes.clear()
        self._tree_sources.clear()
        for item in self._tree_view.get_children():
            self._tree_view.delete(item)
        self._tree_summary_label.configure(text="")
        self._tree_frame.grid()
        self._window.fit_height()

        logger.info("Starting dry run")

        config = self._build_config("copy")
        config.dry_run = True
        self._start_scan(config)
        threading.Thread(
            target=self._run_dry,
            args=(config,),
            daemon=True,
        ).start()

    def stop_dry_run(self) -> None:
        """Stop the current dry run."""
        if self._dry_run_active:
            self._cancel_event.set()

    def stop(self, then) -> None:
        """End the run after the file it is on, then call then() instead of showing results."""
        self._on_stopped = then
        self._cancel_event.set()
        self._status_var.set("Finishing the current file, then closing...")

    @property
    def is_stopping(self) -> bool:
        return self._on_stopped is not None

    def start(self, action: str) -> None:
        if self._processing:
            return
        if not self._validate():
            return

        ok = messagebox.askyesno(
            "Confirm",
            f"Are you sure you want to {action} the selected files?",
            default="no",
        )
        if not ok:
            return

        self._processing = True
        self._cancel_event.clear()
        self._btn_move.configure(state=tk.DISABLED)
        self._btn_copy.configure(state=tk.DISABLED)
        self._btn_dry_run.configure(state=tk.DISABLED)
        self._status_var.set("Processing...")

        self._processed_count = 0
        self._total_count = 0
        self._success_count = 0
        self._unknown_count = 0
        self._skipped_count = 0
        self._error_count = 0
        self._start_time = time.perf_counter()
        self._progress_bar.set(0)
        self._breakdown_label.configure(text="\u2713 0 sorted  \u2b21 0 unknown  \u2298 0 skipped  \u2717 0 errors")
        self._current_file_label.configure(text="")
        self._progress_frame.grid()
        self._window.fit_height()
        self._number_the_rest = False
        logger.info("Starting %s operation", action)

        self._current_config = self._build_config(action)
        self._start_scan(self._current_config)
        threading.Thread(
            target=self._run,
            args=(self._current_config,),
            daemon=True,
        ).start()

    def _validate(self) -> bool:
        input_dirs = self._get_input_dirs()
        output_dir = self._get_output_dir()

        if not input_dirs or not output_dir:
            messagebox.showerror("Error", "Select input and output directories.")
            return False
        missing = [d for d in input_dirs if not Path(d).is_dir()]
        if missing:
            messagebox.showerror("Error", "Input directory does not exist:\n" + "\n".join(missing))
            return False
        if not self._get_extensions():
            messagebox.showerror("Error", "Select at least one file type.")
            return False
        try:
            IgnoreRules(self._get_ignore_patterns())
        except ValueError as e:
            messagebox.showerror("Error", f"Fix or remove this ignore pattern first, under Ignore Files in the Advanced view.\n\n{e}")
            return False
        return True

    def _build_config(self, action: str) -> ProcessingConfig:
        input_dirs = self._get_input_dirs()
        return ProcessingConfig(
            input_dir=input_dirs[0],
            input_dirs=input_dirs,
            output_dir=Path(self._get_output_dir()),
            date_format=self._get_format(),
            action=action,
            selected_extensions=self._get_extensions(),
            handle_unknown=self._get_unknown(),
            same_name=self._get_same_name(),
            ignore_patterns=self._get_ignore_patterns(),
            replace_corrupted=self._get_replace_corrupted(),
            folder_counts=self.folder_counts,
        )

    def _start_scan(self, config: ProcessingConfig) -> None:
        self._on_start()
        self._scan = ScanProgress()
        self._source_count = len(config.input_dirs)
        self._draw_scan()

    def _draw_scan(self) -> None:
        """Show how the search for files is going, until the total is known."""
        scan = self._scan
        self._progress_bar.set(scan.fraction)
        text = f"Scanning: {scan.files:,} files found in {scan.folders:,} folders"
        if self._source_count > 1:
            text += f" (source {scan.source} of {self._source_count})"
        self._progress_label.configure(text=text)

        elapsed = time.perf_counter() - self._start_time
        text = f"{format_duration(elapsed)} elapsed"
        left = scan.seconds_left(elapsed)
        if left is not None and elapsed >= 1:  # the first moments say little
            text += f" \u2014 about {format_duration(left)} left to scan"
        self._timing_label.configure(text=text)
        self._scan_id = self._window.after(REDRAW_INTERVAL_MS, self._draw_scan)

    def _stop_drawing_scan(self) -> None:
        if self._scan_id is not None:
            self._window.after_cancel(self._scan_id)
            self._scan_id = None

    def _on_scan(self, progress: ScanProgress) -> None:
        """Called from the background thread, after every folder. _draw_scan shows it."""
        self._scan = progress

    def _run(self, config: ProcessingConfig) -> None:
        try:
            self._run_files(config)
        except Exception as e:
            logger.exception("The run stopped")
            self._window.after(0, self._on_failed, str(e))

    def _run_files(self, config: ProcessingConfig) -> None:
        try:
            log_path = self._log_service.begin(config)
        except Exception as e:
            logger.error("Failed to open log file: %s", e)
            log_path = None

        def on_progress(result: FileResult) -> None:
            if log_path is not None:
                try:
                    self._log_service.log_result(result)
                except Exception as e:
                    logger.error("Failed to write log entry: %s", e)
            self._window.after(0, self._on_progress, result)

        def on_total(total: int) -> None:
            self._window.after(0, self._on_total, total)

        results, stats = self._processing_service.process(
            config,
            on_progress=on_progress,
            on_total=on_total,
            on_conflict=self._ask_name,
            cancel_event=self._cancel_event,
            on_scan=self._on_scan,
        )

        if log_path is not None:
            try:
                self._log_service.finish(results, stats)
            except Exception as e:
                logger.error("Failed to finalize log: %s", e)

        self._window.after(0, self._on_complete, results, stats, log_path)

    def _ask_name(self, conflict: NameConflict) -> Path | None:
        """Ask the user from the background thread, which waits for the answer."""
        if self._number_the_rest:
            return conflict.numbered

        answers: queue.Queue[Path | None] = queue.Queue()

        def on_answer(path: Path | None, number_the_rest: bool) -> None:
            self._number_the_rest = number_the_rest
            answers.put(path)

        def show() -> None:
            try:
                NameConflictWindow(self._window, conflict, on_answer)
            except Exception:
                logger.exception("Could not ask about %s, leaving it in place", conflict.source)
                answers.put(None)

        self._window.after(0, show)
        return answers.get()

    def _run_dry(self, config: ProcessingConfig) -> None:
        """Run dry run processing in background thread."""
        try:
            self._preview_files(config)
        except Exception as e:
            logger.exception("The dry run stopped")
            self._window.after(0, self._on_failed, str(e))

    def _preview_files(self, config: ProcessingConfig) -> None:
        def on_progress(result: FileResult) -> None:
            self._window.after(0, self._on_progress_dry, result)

        def on_total(total: int) -> None:
            self._window.after(0, self._on_total, total)

        results, stats = self._processing_service.process(
            config,
            on_progress=on_progress,
            on_total=on_total,
            cancel_event=self._cancel_event,
            on_scan=self._on_scan,
        )

        self._window.after(0, self._on_complete_dry, results, stats)

    def _on_total(self, total: int) -> None:
        self._stop_drawing_scan()
        self._progress_bar.set(0)
        self._total_count = total
        self._progress_label.configure(text=f"0/{total}")

    def _on_progress(self, result: FileResult) -> None:
        self._processed_count += 1

        # Update status counters
        if result.status == FileStatus.success:
            self._success_count += 1
        elif result.status == FileStatus.unknown:
            self._unknown_count += 1
        elif result.status == FileStatus.skipped:
            self._skipped_count += 1
        elif result.status == FileStatus.error:
            self._error_count += 1

        self._latest_result = result
        if self._redraw_id is None:
            self._redraw_id = self._window.after(REDRAW_INTERVAL_MS, self._draw_progress)

    def _cancel_redraw(self) -> None:
        if self._redraw_id is not None:
            self._window.after_cancel(self._redraw_id)
            self._redraw_id = None

    def _draw_progress(self) -> None:
        """Show the counts so far and the latest file."""
        self._redraw_id = None
        result = self._latest_result

        # Progress bar and count
        if self._total_count > 0:
            self._progress_bar.set(self._processed_count / self._total_count)
        self._progress_label.configure(text=f"{self._processed_count}/{self._total_count}")

        # Timing calculations
        elapsed = time.perf_counter() - self._start_time
        throughput = self._processed_count / elapsed if elapsed > 0 else 0.0
        remaining = self._total_count - self._processed_count
        eta = (elapsed / self._processed_count) * remaining if self._processed_count > 0 else 0.0
        self._timing_label.configure(
            text=f"{format_duration(elapsed)} elapsed \u2014 about {format_duration(eta)} remaining \u2014 {throughput:.1f} files/sec"
        )

        # Status breakdown
        self._breakdown_label.configure(
            text=f"\u2713 {self._success_count} sorted  \u2b21 {self._unknown_count} unknown  \u2298 {self._skipped_count} skipped  \u2717 {self._error_count} errors"
        )

        # Current file line
        if result.destination:
            dest_display = str(result.destination)
        else:
            dest_display = result.status
        self._current_file_label.configure(
            text=f"Processing: {result.source.name} \u2192 {dest_display}"
        )

        self._status_var.set(f"Processing: {result.source.name} \u2014 {result.status}")

    def _on_progress_dry(self, result: FileResult) -> None:
        """Handle progress update during dry run - update counters and tree."""
        self._on_progress(result)

        # Add to tree view if there's a destination
        if result.destination:
            self._add_to_tree(result.destination, result.source,
                              REPLACES_TAG if result.replaced_corrupted else None)

    def _add_to_tree(self, dest: Path, source: Path, mark: str | None = None) -> None:
        """Add a destination path to the tree view, remembering its source file.

        mark is one of NOTES. The folders get its color too, as they start collapsed.
        """
        output_dir = Path(self._get_output_dir())
        try:
            rel_path = dest.relative_to(output_dir)
        except ValueError:
            # Destination is not under output_dir, skip
            return

        parts = rel_path.parts
        current_path = ""
        parent_id = ""

        for i, part in enumerate(parts):
            current_path = "/".join(parts[: i + 1])
            if current_path not in self._tree_nodes:
                is_file = i == len(parts) - 1
                tags = []
                if is_file:
                    is_video = dest.suffix[1:].lower() in VIDEO_EXTENSIONS
                    tags.append(VIDEO_TAG if is_video else PHOTO_TAG)
                node_id = self._tree_view.insert(
                    parent_id,
                    "end",
                    text=f"{part}  ({NOTES[mark]})" if is_file and mark else part,
                    open=False,  # Start collapsed
                    tags=tags,
                )
                self._tree_nodes[current_path] = node_id
                if is_file:
                    self._tree_sources[node_id] = source
            parent_id = self._tree_nodes[current_path]
            if mark:
                self._mark(parent_id, mark, is_folder=i < len(parts) - 1)

    def _mark(self, row: str, mark: str, is_folder: bool) -> None:
        tags = self._tree_view.item(row, "tags")
        if is_folder and any(tag in NOTES for tag in tags):
            return  # the first mark stays: a replacement shows over an empty file
        self._tree_view.item(row, tags=(*tags, mark))

    def _on_tree_double_click(self, event: tk.Event) -> None:
        """Open the double-clicked picture; folders keep their expand/collapse."""
        source = self._tree_sources.get(self._tree_view.identify_row(event.y))
        if source is None:
            return
        try:
            open_with_default_app(source)
        except OSError as e:
            logger.error("Could not open %s: %s", source, e)
            messagebox.showerror("Error", f"Could not open {source.name}.\n\n{e}")

    def _finish(self) -> None:
        """Bring the window back to how it was before the run."""
        self._cancel_redraw()
        self._stop_drawing_scan()
        self._processing = False
        self._dry_run_active = False
        self._btn_move.configure(state=tk.NORMAL)
        self._btn_copy.configure(state=tk.NORMAL)
        self._btn_dry_run.configure(text="Dry Run", state=tk.NORMAL)
        self._progress_frame.grid_remove()
        self._window.fit_height()
        self._on_finish()

    def _on_failed(self, reason: str) -> None:
        """Say why a run stopped before its end, instead of seeming to go on forever."""
        self._finish()
        if self.is_stopping:
            self._on_stopped()
            return
        self._status_var.set(f"Stopped by a problem: {reason}")
        messagebox.showerror("Error", f"The run stopped before the end.\n\n{reason}")

    def _on_complete_dry(self, results: list[FileResult], stats) -> None:
        """Handle dry run completion."""
        self._finish()
        self.folder_counts = {**self.folder_counts, **stats.folder_counts}
        if self.is_stopping:
            self._on_stopped()
            return

        success = sum(1 for r in results if r.status == FileStatus.success)
        unknown = sum(1 for r in results if r.status == FileStatus.unknown)
        skipped = sum(1 for r in results if r.status == FileStatus.skipped)
        errors = sum(1 for r in results if r.status == FileStatus.error)

        summary = f"Would sort {success} files, {unknown} unknown, {skipped} skipped, {errors} errors"
        replaced = sum(1 for r in results if r.replaced_corrupted)
        if replaced:
            summary += f", {replaced} replacing corrupted files"
        if stats.still_empty:
            summary += f", {len(stats.still_empty)} empty files without a good copy"
            for path in stats.still_empty:
                self._add_to_tree(path, path, STILL_EMPTY_TAG)
        self._tree_summary_label.configure(text=summary)

        if self._cancel_event.is_set():
            self._status_var.set(f"Dry run stopped. {summary}")
        else:
            self._status_var.set(f"Dry run complete. {summary}")

        logger.info("Dry run complete: %s", summary)

    def _on_complete(self, results: list[FileResult], stats, log_path) -> None:
        self._finish()
        self.folder_counts = {**self.folder_counts, **stats.folder_counts}
        if self.is_stopping:
            self._on_stopped()
            return

        success = sum(1 for r in results if r.status == FileStatus.success)
        unknown = sum(1 for r in results if r.status == FileStatus.unknown)
        skipped = sum(1 for r in results if r.status == FileStatus.skipped)
        errors = sum(1 for r in results if r.status == FileStatus.error)

        summary = f"Done! {success} sorted, {unknown} unknown, {skipped} skipped, {errors} errors. ({format_duration(stats.total)})"
        replaced = sum(1 for r in results if r.replaced_corrupted)
        if replaced:
            summary += f" Replaced {replaced} corrupted files."
        if stats.still_empty:
            summary += f" {len(stats.still_empty)} empty files have no good copy in the sources."
        self._status_var.set(summary)
        logger.info(summary)

        if log_path is not None:
            summary += f"\n\nLog saved to:\n{log_path}"

        failures = [r for r in results if r.status == FileStatus.error]
        if failures:
            messagebox.showwarning("Some files failed", f"{summary}\n\n{self._describe_failures(failures)}")
        else:
            messagebox.showinfo("Complete", summary)

    @staticmethod
    def _describe_failures(failures: list[FileResult]) -> str:
        lines = [f"{r.source}\n    {r.error}" for r in failures[:MAX_FAILURES_SHOWN]]
        if len(failures) > MAX_FAILURES_SHOWN:
            lines.append(f"...and {len(failures) - MAX_FAILURES_SHOWN} more, listed in the log.")
        return "These files were not sorted correctly:\n" + "\n".join(lines)
