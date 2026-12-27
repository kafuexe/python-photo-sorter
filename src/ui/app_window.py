import logging
import math
import sys
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk
import customtkinter as ctk
from pathlib import Path

from ..models.same_name import ASK, NUMBER, SKIP
from ..services.config_service import ConfigService
from ..services.log_service import LogService
from ..services.processing_service import ProcessingService
from ..handlers.registry import HandlerRegistry
from ..steps.file_finder import BaseFileFinder
from ..utils.transfer import PARTIAL_SUFFIX
from .theme import (BG, BG_SURFACE, BG_INPUT, FG, FG_DIM, FG_HEADING,
                    ACCENT, ACCENT_HOVER, SUCCESS, BORDER, REPLACES, STILL_EMPTY)
from .file_icons import photo_icon, video_icon
from .format_help_window import show_format_help
from .ignore_window import show_ignore_window
from .widgets.directory_entry import DirectoryEntry
from .widgets.file_type_selector import FileTypeSelector
from .widgets.source_selector import SourceSelector
from .file_counter import FileCounter
from .processing_controller import (PHOTO_TAG, REPLACES_TAG, STILL_EMPTY_TAG, VIDEO_TAG,
                                    ProcessingController)
from .review_window import ReviewWindow
from .view_mode import ViewMode

logger = logging.getLogger(__name__)

FORMAT_HINT = "e.g. %Y/%m/%d \u2192 2024/01/15"

WINDOW_WIDTH = 850
SCREEN_MARGIN = 80  # title bar and taskbar

SAME_NAME_LABELS = {NUMBER: "Add (2)", ASK: "Ask me", SKIP: "Skip"}

ctk.set_appearance_mode("dark")


class AppWindow(ctk.CTk):
    def __init__(self,
                 config_service: ConfigService,
                 processing_service: ProcessingService,
                 registry: HandlerRegistry,
                 file_finder: BaseFileFinder):
        super().__init__(fg_color=BG)

        self._config_service = config_service
        self._processing_service = processing_service
        self._log_service = LogService()
        self._registry = registry
        self._smallest_height: int | None = None  # as of the last fit_height()
        self._file_finder = file_finder
        self._review: ReviewWindow | None = None

        self.title("Photo Sorter")
        self.protocol("WM_DELETE_WINDOW", self._on_closing)

        # Window icon — support both normal and PyInstaller-bundled paths
        base = Path(getattr(sys, '_MEIPASS', Path(__file__).parent))
        icon_path = base / "assets" / "logo.png"
        if icon_path.exists():
            self.iconbitmap()  # only tells customtkinter not to set its own icon
            icon = tk.PhotoImage(file=str(icon_path))
            self.iconphoto(True, icon)
            self._icon = icon  # prevent garbage collection

        self._build_ui()
        self._init_controllers()
        self._load_config()
        self._last_saved_config: dict = {}
        self._start_autosave()

        # Center on screen
        w, h = WINDOW_WIDTH, self.fit_height()
        sw = self.winfo_screenwidth()
        sh = self.winfo_screenheight()
        self.geometry(f"{w}x{h}+{(sw - w) // 2}+{(sh - h) // 2}")

    # ── UI Construction ────────────────────────────────────────

    def _build_ui(self) -> None:
        pad = {"padx": 20, "pady": (0, 4)}
        self.grid_columnconfigure(0, weight=1)
        self._view = ViewMode()

        # ── Directories ──
        dir_section = self._section(self, "Directories")
        dir_section.grid(row=0, column=0, sticky=tk.EW, **pad)

        dir_inner = ctk.CTkFrame(dir_section, fg_color=BG_SURFACE, corner_radius=8)
        dir_inner.pack(fill=tk.X, pady=(4, 0))
        dir_inner.grid_columnconfigure(0, weight=1)

        self._sources = SourceSelector(dir_inner, on_change=self._on_input_changed,
                                       on_mode_change=self.fit_height)
        self._sources.grid(row=0, column=0, sticky=tk.EW, padx=12, pady=(10, 4))
        self._view.advanced_only(self._sources.mode_switch)

        self._output_dir = DirectoryEntry(dir_inner, "Output:")
        self._output_dir.grid(row=1, column=0, sticky=tk.EW, padx=12, pady=(4, 10))

        # ── Simple / advanced switch, on the same line as the first header ──
        self._advanced_var = tk.BooleanVar(value=False)
        ctk.CTkSwitch(self, text="Advanced", variable=self._advanced_var,
                      command=self._on_view_switched,
                      switch_width=32, switch_height=16,
                      font=ctk.CTkFont(size=12), progress_color=ACCENT, text_color=FG,
                      ).grid(row=0, column=0, sticky=tk.NE, padx=20, pady=(2, 0))

        # ── File count indicator ──
        count_frame = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=8)
        count_frame.grid(row=1, column=0, sticky=tk.EW, padx=20, pady=(4, 8))

        self._file_count_var = tk.StringVar(value="Select a source directory and file types")
        self._file_count_label = ctk.CTkLabel(count_frame, textvariable=self._file_count_var,
                                              font=ctk.CTkFont(size=13, weight="bold"),
                                              text_color=ACCENT)
        self._file_count_label.pack(anchor=tk.W, padx=12, pady=8)

        # ── Settings row: format (60%) + file types (40%) ──
        settings_frame = ctk.CTkFrame(self, fg_color="transparent")
        settings_frame.grid(row=2, column=0, sticky=tk.EW, padx=20, pady=(0, 4))
        self._view.advanced_only(settings_frame)
        settings_frame.grid_columnconfigure(0, weight=60, uniform="settings")
        settings_frame.grid_columnconfigure(1, weight=40, uniform="settings")

        # Left column: date format + options
        left_col = ctk.CTkFrame(settings_frame, fg_color="transparent")
        left_col.grid(row=0, column=0, sticky=tk.NSEW, padx=(0, 6))

        # Date format
        fmt_section = self._section(left_col, "Date Format")
        fmt_section.pack(fill=tk.X)

        fmt_inner = ctk.CTkFrame(fmt_section, fg_color=BG_SURFACE, corner_radius=8)
        fmt_inner.pack(fill=tk.X, pady=(4, 0))

        fmt_row = ctk.CTkFrame(fmt_inner, fg_color="transparent")
        fmt_row.pack(fill=tk.X, padx=12, pady=(10, 4))
        fmt_row.grid_columnconfigure(0, weight=1)

        self._format_var = tk.StringVar(value="%Y/%m/%d")
        fmt_entry = ctk.CTkEntry(fmt_row, textvariable=self._format_var,
                                 font=ctk.CTkFont(family="Consolas", size=14),
                                 fg_color=BG_INPUT, border_color=BORDER,
                                 text_color=FG)
        fmt_entry.grid(row=0, column=0, sticky=tk.EW, padx=(0, 6))

        help_btn = ctk.CTkButton(fmt_row, text="?", width=32,
                                 command=lambda: show_format_help(self),
                                 fg_color=BG_INPUT, hover_color=BORDER,
                                 text_color=FG_DIM, border_width=1, border_color=BORDER)
        help_btn.grid(row=0, column=1)

        ctk.CTkLabel(fmt_inner, text=FORMAT_HINT,
                     font=ctk.CTkFont(family="Consolas", size=11),
                     text_color=FG_DIM).pack(anchor=tk.W, padx=12, pady=(0, 10))

        # Options
        opts_section = self._section(left_col, "Options")
        opts_section.pack(fill=tk.X, pady=(8, 0))

        opts_inner = ctk.CTkFrame(opts_section, fg_color=BG_SURFACE, corner_radius=8)
        opts_inner.pack(fill=tk.X, pady=(4, 0))

        self._unknown_var = tk.BooleanVar(value=True)
        ctk.CTkCheckBox(opts_inner, text="Move unknown dates to separate folder",
                        variable=self._unknown_var,
                        fg_color=ACCENT, hover_color=ACCENT,
                        text_color=FG).pack(anchor=tk.W, padx=12, pady=(10, 6))

        same_name_row = ctk.CTkFrame(opts_inner, fg_color="transparent")
        same_name_row.pack(fill=tk.X, padx=12, pady=(0, 6))
        ctk.CTkLabel(same_name_row, text="Same name, different photo:",
                     text_color=FG).pack(side=tk.LEFT, padx=(0, 8))
        self._same_name = ctk.CTkSegmentedButton(
            same_name_row, values=list(SAME_NAME_LABELS.values()),
            fg_color=BG_INPUT, unselected_color=BG_INPUT, unselected_hover_color=BORDER,
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER, text_color=FG)
        self._same_name.pack(side=tk.LEFT)

        self._replace_corrupted_var = tk.BooleanVar(value=False)
        ctk.CTkCheckBox(opts_inner, text="Replace corrupted files with a good copy",
                        variable=self._replace_corrupted_var,
                        fg_color=ACCENT, hover_color=ACCENT,
                        text_color=FG).pack(anchor=tk.W, padx=12, pady=(0, 6))

        ignore_row = ctk.CTkFrame(opts_inner, fg_color="transparent")
        ignore_row.pack(fill=tk.X, padx=12, pady=(0, 10))
        ctk.CTkButton(ignore_row, text="Ignore Files...", width=110,
                      command=lambda: show_ignore_window(self, self._ignore_patterns,
                                                         self._set_ignore_patterns),
                      fg_color=BG_INPUT, hover_color=BORDER, text_color=FG,
                      border_width=1, border_color=BORDER).pack(side=tk.LEFT, padx=(0, 8))
        self._ignore_label = ctk.CTkLabel(ignore_row, text="", text_color=FG_DIM)
        self._ignore_label.pack(side=tk.LEFT)

        # File types (right column)
        types_section = self._section(settings_frame, "File Types")
        types_section.grid(row=0, column=1, sticky=tk.NSEW, padx=(6, 0))

        types_inner = ctk.CTkFrame(types_section, fg_color=BG_SURFACE, corner_radius=8)
        types_inner.pack(fill=tk.BOTH, expand=True, pady=(4, 0))

        self._file_types = FileTypeSelector(types_inner, self._registry.get_all_extensions(),
                                            on_change=self._on_input_changed)
        self._file_types.pack(fill=tk.BOTH, expand=True, padx=12, pady=10)

        # The simple view hides the settings but they still apply, so it says what they are.
        summary_frame = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=8)
        summary_frame.grid(row=2, column=0, sticky=tk.EW, padx=20, pady=(0, 4))
        self._view.simple_only(summary_frame)
        self._summary_label = ctk.CTkLabel(summary_frame, text="", justify=tk.LEFT,
                                           font=ctk.CTkFont(size=12), text_color=FG_DIM)
        self._summary_label.pack(anchor=tk.W, padx=12, pady=8)

        # ── Progress ──
        self._progress_frame = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=8, height=36)
        self._progress_frame.grid(row=3, column=0, sticky=tk.EW, padx=20, pady=(12, 0))
        self._progress_frame.grid_remove()
        self._progress_frame.grid_columnconfigure(0, weight=1)

        self._progress_bar = ctk.CTkProgressBar(self._progress_frame,
                                                progress_color=SUCCESS,
                                                fg_color=BG_INPUT, height=16,
                                                corner_radius=4)
        self._progress_bar.grid(row=0, column=0, sticky=tk.EW, padx=12, pady=(8, 2))
        self._progress_bar.set(0)

        self._progress_label = ctk.CTkLabel(self._progress_frame, text="0/0",
                                            font=ctk.CTkFont(size=11, weight="bold"),
                                            text_color=FG_DIM)
        self._progress_label.grid(row=1, column=0, pady=(0, 2))

        # Timing line: elapsed, ETA, throughput
        self._timing_label = ctk.CTkLabel(self._progress_frame, text="",
                                          font=ctk.CTkFont(size=11),
                                          text_color=FG_DIM)
        self._timing_label.grid(row=2, column=0, pady=(0, 2))

        # Status breakdown: success/unknown/skipped/error counters
        self._breakdown_label = ctk.CTkLabel(self._progress_frame, text="",
                                             font=ctk.CTkFont(size=11),
                                             text_color=FG_DIM)
        self._breakdown_label.grid(row=3, column=0, pady=(0, 2))

        # Current file line: source -> destination
        self._current_file_label = ctk.CTkLabel(self._progress_frame, text="",
                                                font=ctk.CTkFont(size=11),
                                                text_color=FG_DIM)
        self._current_file_label.grid(row=4, column=0, pady=(0, 6))

        # ── Tree Preview Panel (hidden by default) ──
        self._tree_frame = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=8)
        self._tree_frame.grid(row=4, column=0, sticky=tk.NSEW, padx=20, pady=(12, 0))
        self._tree_frame.grid_remove()
        self._tree_frame.grid_columnconfigure(0, weight=1)
        self._tree_frame.grid_rowconfigure(0, weight=1)

        # Configure ttk style for treeview to match dark theme
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Treeview",
                        background=BG_INPUT,
                        foreground=FG,
                        fieldbackground=BG_INPUT,
                        borderwidth=0)
        style.configure("Treeview.Heading",
                        background=BG_SURFACE,
                        foreground=FG_HEADING)
        style.map("Treeview", background=[("selected", ACCENT)])

        self._tree_view = ttk.Treeview(self._tree_frame, show="tree", selectmode="none")
        self._tree_view.grid(row=0, column=0, sticky=tk.NSEW, padx=12, pady=(8, 4))
        self._file_icons = {PHOTO_TAG: photo_icon(self), VIDEO_TAG: video_icon(self)}
        for tag, icon in self._file_icons.items():
            self._tree_view.tag_configure(tag, image=icon)
        self._tree_view.tag_configure(REPLACES_TAG, foreground=REPLACES)
        self._tree_view.tag_configure(STILL_EMPTY_TAG, foreground=STILL_EMPTY)

        tree_scroll = ttk.Scrollbar(self._tree_frame, orient=tk.VERTICAL, command=self._tree_view.yview)
        tree_scroll.grid(row=0, column=1, sticky=tk.NS, pady=(8, 4))
        self._tree_view.configure(yscrollcommand=tree_scroll.set)

        self._tree_summary_label = ctk.CTkLabel(self._tree_frame, text="",
                                                 font=ctk.CTkFont(size=12, weight="bold"),
                                                 text_color=FG_DIM)
        self._tree_summary_label.grid(row=1, column=0, columnspan=2, pady=(4, 8))

        # ── Actions ──
        action_frame = ctk.CTkFrame(self, fg_color="transparent")
        action_frame.grid(row=5, column=0, sticky=tk.EW, padx=20, pady=(12, 0))

        self._btn_copy = ctk.CTkButton(action_frame, text="Copy Files",
                                       command=lambda: self._processor.start("copy"),
                                       fg_color=BG_SURFACE, hover_color=BORDER,
                                       text_color=FG, border_width=1, border_color=BORDER,
                                       width=110)
        self._btn_copy.pack(side=tk.RIGHT, padx=(8, 0))

        self._btn_move = ctk.CTkButton(action_frame, text="Move Files",
                                       command=lambda: self._processor.start("move"),
                                       fg_color=ACCENT, hover_color=ACCENT_HOVER,
                                       text_color="#11111b",
                                       font=ctk.CTkFont(size=13, weight="bold"),
                                       width=120)
        self._btn_move.pack(side=tk.RIGHT)

        self._btn_dry_run = ctk.CTkButton(action_frame, text="Dry Run",
                                          command=self._on_dry_run_click,
                                          fg_color=BG_SURFACE, hover_color=BORDER,
                                          text_color=FG, border_width=1, border_color=BORDER,
                                          width=100)
        self._btn_dry_run.pack(side=tk.RIGHT, padx=(0, 8))

        self._btn_review = ctk.CTkButton(action_frame, text="Review Photos",
                                         command=self._open_review,
                                         fg_color=BG_SURFACE, hover_color=BORDER,
                                         text_color=FG, border_width=1, border_color=BORDER,
                                         width=120)
        self._btn_review.pack(side=tk.LEFT)
        self._view.advanced_only(self._btn_review)

        # ── Status bar ──
        status_frame = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=0)
        status_frame.grid(row=6, column=0, sticky=tk.EW + tk.S, padx=0, pady=(12, 0))
        self.grid_rowconfigure(4, weight=1)

        self._status_var = tk.StringVar(value="Ready")
        ctk.CTkLabel(status_frame, textvariable=self._status_var,
                     font=ctk.CTkFont(size=11),
                     text_color=FG_DIM).pack(anchor=tk.W, padx=16, pady=6)

    def _section(self, parent, title: str) -> ctk.CTkFrame:
        """Create a section frame with a label header."""
        frame = ctk.CTkFrame(parent, fg_color="transparent")
        ctk.CTkLabel(frame, text=title,
                     font=ctk.CTkFont(size=12, weight="bold"),
                     text_color=FG_HEADING).pack(anchor=tk.W)
        return frame

    # ── Controllers ─────────────────────────────────────────────

    def _init_controllers(self) -> None:
        self._processor = ProcessingController(
            window=self,
            processing_service=self._processing_service,
            log_service=self._log_service,
            get_input_dirs=self._sources.get_active,
            get_output_dir=self._output_dir.get,
            get_extensions=self._file_types.get_selected,
            get_format=self._format_var.get,
            get_unknown=self._unknown_var.get,
            get_same_name=self._get_same_name,
            get_ignore_patterns=lambda: self._ignore_patterns,
            get_replace_corrupted=self._replace_corrupted_var.get,
            on_start=lambda: self._counter.pause(),
            on_finish=lambda: self._counter.resume(),
            btn_move=self._btn_move,
            btn_copy=self._btn_copy,
            btn_dry_run=self._btn_dry_run,
            progress_frame=self._progress_frame,
            progress_bar=self._progress_bar,
            progress_label=self._progress_label,
            timing_label=self._timing_label,
            breakdown_label=self._breakdown_label,
            current_file_label=self._current_file_label,
            tree_frame=self._tree_frame,
            tree_view=self._tree_view,
            tree_summary_label=self._tree_summary_label,
            status_var=self._status_var,
        )

        self._counter = FileCounter(
            window=self,
            file_count_var=self._file_count_var,
            status_var=self._status_var,
            get_input_dirs=self._sources.get_active,
            get_extensions=self._file_types.get_selected,
            get_ignore_patterns=lambda: self._ignore_patterns,
            is_processing=lambda: self._processor.is_processing,
        )

    def _get_same_name(self) -> str:
        label = self._same_name.get()
        return next(value for value, text in SAME_NAME_LABELS.items() if text == label)

    def _set_ignore_patterns(self, patterns: list[str]) -> None:
        self._ignore_patterns = patterns
        count = len(patterns)
        self._ignore_label.configure(
            text=f"{count} pattern{'s' if count != 1 else ''}" if count else "No patterns")
        self._counter.schedule()

    def _on_input_changed(self) -> None:
        self._counter.schedule()

    # ── Simple / advanced view ─────────────────────────────────

    def _on_view_switched(self) -> None:
        self._show_view()
        self.fit_height()

    def _show_view(self) -> None:
        self._view.set_advanced(self._advanced_var.get())
        self._summary_label.configure(text="\n".join(self._describe_settings()))

    def _describe_settings(self) -> list[str]:
        """Say what each setting hidden by the simple view will do, one line per setting."""
        try:
            example = datetime(2024, 1, 15).strftime(self._format_var.get())
        except ValueError:
            example = self._format_var.get()
        selected = len(self._file_types.get_selected())
        total = len(self._registry.get_all_extensions())
        unknown = "go to a separate folder" if self._unknown_var.get() else "stay in the source"
        lines = [
            f"Folders: {example}",
            f"File types: {selected} of {total}",
            f"Files without a date: {unknown}",
            f"Same name, different photo: {self._same_name.get()}",
            f"Ignore files: {self._ignore_label.cget('text')}",
        ]
        if self._replace_corrupted_var.get():
            lines.append("Corrupted files: replaced with a good copy")
        return lines

    def fit_height(self) -> int:
        """Fit the window to the sections showing now, and return its smallest height."""
        self.update_idletasks()
        scaling = self._get_window_scaling()
        # On small or scaled-up screens the preview shrinks instead of the window overflowing.
        screen = int(self.winfo_screenheight() / scaling) - SCREEN_MARGIN
        smallest = min(math.ceil(self.winfo_reqheight() / scaling), screen)

        previous, self._smallest_height = self._smallest_height, smallest
        current = self.winfo_height() / scaling
        self.minsize(WINDOW_WIDTH, smallest)
        if previous is not None and previous != smallest and self.state() == "normal":
            # Height the user added by dragging the window is kept.
            height = max(smallest, min(round(current + smallest - previous), screen))
            self.geometry(f"{round(self.winfo_width() / scaling)}x{height}")
            lowest = int((screen - height) * scaling)
            if lowest < self.winfo_y() < self.winfo_screenheight():
                self.geometry(f"+{self.winfo_x()}+{lowest}")
        return smallest

    def _on_dry_run_click(self) -> None:
        """Handle dry run button click - start or stop dry run."""
        if self._processor._dry_run_active:
            self._processor.stop_dry_run()
        else:
            self._processor.start_dry_run()

    def _open_review(self) -> None:
        """Review the photos in the output folder, in a window of their own."""
        if self._review and self._review.winfo_exists():
            self._review.lift()
            self._review.focus_force()
            return
        folder = self._output_dir.get()
        if not folder or not Path(folder).is_dir():
            messagebox.showerror("Error", "Select an output directory that exists.")
            return
        if self._processor.is_processing:
            messagebox.showwarning("Warning", "Processing is still running.")
            return
        self._review = ReviewWindow(self, Path(folder), self._file_finder)

    # ── Config persistence ─────────────────────────────────────

    def _load_config(self) -> None:
        config = self._config_service.load()
        self._sources.load(
            mode=config.get("source_mode", "single"),
            single_folder=config.get("input_dir", ""),
            folders=config.get("source_list", []),
        )
        self._output_dir.set(config.get("output_dir", ""))
        self._format_var.set(config.get("date_format", "%Y/%m/%d"))
        self._file_types.set_selected(config.get("selected_extensions", []))
        self._unknown_var.set(config.get("handle_unknown", True))
        same_name = config.get("same_name")
        self._same_name.set(SAME_NAME_LABELS.get(same_name, SAME_NAME_LABELS[NUMBER]))
        self._set_ignore_patterns(config.get("ignore_patterns", []))
        self._replace_corrupted_var.set(config.get("replace_corrupted", False))
        self._processor.folder_counts = config.get("folder_counts", {})
        self._advanced_var.set(config.get("advanced_view", False))
        self._show_view()

    def _get_current_config(self) -> dict:
        return {
            "input_dir": self._sources.single_folder,
            "source_mode": self._sources.mode,
            "source_list": self._sources.folders,
            "output_dir": self._output_dir.get(),
            "date_format": self._format_var.get(),
            "selected_extensions": self._file_types.get_selected(),
            "handle_unknown": self._unknown_var.get(),
            "same_name": self._get_same_name(),
            "ignore_patterns": self._ignore_patterns,
            "replace_corrupted": self._replace_corrupted_var.get(),
            "folder_counts": self._processor.folder_counts,
            "advanced_view": self._advanced_var.get(),
        }

    def _save_config(self) -> None:
        config = self._get_current_config()
        self._config_service.save(config)
        self._last_saved_config = config

    def _start_autosave(self) -> None:
        self._last_saved_config = self._get_current_config()
        self._autosave_tick()

    def _autosave_tick(self) -> None:
        current = self._get_current_config()
        if current != self._last_saved_config:
            self._save_config()
            logger.debug("Config auto-saved")
        self.after(10_000, self._autosave_tick)

    # ── Lifecycle ──────────────────────────────────────────────

    def _on_closing(self) -> None:
        if self._processor.is_stopping:
            if messagebox.askyesno(
                    "Close now?",
                    "Still finishing the current file. Close without waiting for it?\n\n"
                    "Its original is safe, but an unfinished copy whose name ends in "
                    f"{PARTIAL_SUFFIX} may stay in the output folder.",
                    icon="warning", default="no"):
                self._save_and_close()
            return
        if self._processor.is_processing:
            if not messagebox.askyesno(
                    "Close anyway?",
                    "Photos are still being processed. Close anyway?\n\n"
                    "The current file is finished first, so nothing is lost or cut off. "
                    "The other files stay where they are.",
                    icon="warning", default="no"):
                return
            if self._processor.is_processing:  # it may have ended during the question
                self._processor.stop(then=self._save_and_close)
                return
        if self._review and self._review.winfo_exists() \
                and not self._review.close(then=self._on_closing):
            return
        self._save_and_close()

    def _save_and_close(self) -> None:
        self._save_config()
        self.destroy()
