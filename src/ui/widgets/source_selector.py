import tkinter as tk
from pathlib import Path
from tkinter import filedialog

import customtkinter as ctk

from ..theme import ACCENT, ACCENT_HOVER, BG_INPUT, BG_SURFACE, BORDER, FG, FG_DIM
from .directory_entry import DirectoryEntry

SINGLE = "single"
MULTIPLE = "multiple"

_MODE_LABELS = {SINGLE: "Single source", MULTIPLE: "Multiple sources"}
_EMPTY_TEXT = "No sources yet. Add a folder to start the list."


class SourceSelector(ctk.CTkFrame):
    """Source folder picker with two modes: one folder, or a list of folders.

    Each mode keeps its own value, so switching modes never clears the other.
    """

    def __init__(self, parent, on_change=None, on_mode_change=None, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)
        self._on_change = on_change
        self._on_mode_change = on_mode_change
        self._mode = SINGLE
        self._folders: list[str] = []

        self.grid_columnconfigure(0, weight=1)

        self._mode_switch = ctk.CTkSegmentedButton(
            self, values=list(_MODE_LABELS.values()), command=self._on_mode_clicked,
            fg_color=BG_INPUT, unselected_color=BG_INPUT, unselected_hover_color=BORDER,
            selected_color=ACCENT, selected_hover_color=ACCENT_HOVER, text_color=FG)
        self._mode_switch.grid(row=0, column=0, sticky=tk.W, padx=(68, 0), pady=(0, 6))

        self._single = DirectoryEntry(self, "Source:", on_change=self._notify)
        self._single.grid(row=1, column=0, sticky=tk.EW)

        self._multiple = ctk.CTkFrame(self, fg_color="transparent")
        self._multiple.grid(row=1, column=0, sticky=tk.EW)
        self._multiple.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(self._multiple, text="Sources:", width=60, anchor=tk.E,
                     font=ctk.CTkFont(size=13)).grid(row=0, column=0, padx=(0, 8), sticky=tk.NE)

        self._list_frame = ctk.CTkScrollableFrame(self._multiple, height=96, fg_color=BG_INPUT,
                                                  border_width=1, border_color=BORDER)
        # The scrollbar asks for 200px by default, which would override the height above.
        self._list_frame._scrollbar.configure(height=0)
        self._list_frame.grid(row=0, column=1, sticky=tk.EW, padx=(0, 8))
        self._list_frame.grid_columnconfigure(0, weight=1)

        ctk.CTkButton(self._multiple, text="Add...", command=self._browse, width=90,
                      fg_color=BG_INPUT, hover_color=BORDER, text_color=FG,
                      border_width=1, border_color=BORDER).grid(row=0, column=2, sticky=tk.N)

        self._render_folders()
        self._show_mode()

    # ── Values ─────────────────────────────────────────────────

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def single_folder(self) -> str:
        return self._single.get()

    @property
    def folders(self) -> list[str]:
        """The saved list, whichever mode is showing."""
        return list(self._folders)

    def get_active(self) -> list[str]:
        """The folders to sort from in the current mode."""
        if self._mode == MULTIPLE:
            return self.folders
        single = self._single.get()
        return [single] if single else []

    def load(self, mode: str, single_folder: str, folders: list[str]) -> None:
        self._mode = mode if mode in _MODE_LABELS else SINGLE
        self._folders = list(folders)
        self._single.set(single_folder)
        self._render_folders()
        self._show_mode()
        self._notify()

    # ── Changes ────────────────────────────────────────────────

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self._show_mode()
        if self._on_mode_change:
            self._on_mode_change()
        self._notify()

    def add_folder(self, folder: str) -> None:
        if Path(folder) in map(Path, self._folders):
            return
        self._folders.append(folder)
        self._render_folders()
        self._notify()

    def remove_folder(self, folder: str) -> None:
        self._folders.remove(folder)
        self._render_folders()
        self._notify()

    def move_up(self, folder: str) -> None:
        """Move a folder one place up. Higher folders keep their photos' names."""
        index = self._folders.index(folder)
        if index > 0:
            self._folders[index - 1:index + 1] = [folder, self._folders[index - 1]]
            self._render_folders()
            self._notify()

    # ── Internal ───────────────────────────────────────────────

    def _notify(self) -> None:
        if self._on_change:
            self._on_change()

    def _on_mode_clicked(self, label: str) -> None:
        self.set_mode(next(mode for mode, text in _MODE_LABELS.items() if text == label))

    def _browse(self) -> None:
        start = str(Path(self._folders[-1]).parent) if self._folders else "/"
        folder = filedialog.askdirectory(initialdir=start, title="Add a source folder")
        if folder:
            self.add_folder(folder)

    def _show_mode(self) -> None:
        self._mode_switch.set(_MODE_LABELS[self._mode])
        shown, hidden = self._single, self._multiple
        if self._mode == MULTIPLE:
            shown, hidden = hidden, shown
        hidden.grid_remove()
        shown.grid()

    def _render_folders(self) -> None:
        for child in self._list_frame.winfo_children():
            child.destroy()

        if not self._folders:
            ctk.CTkLabel(self._list_frame, text=_EMPTY_TEXT, text_color=FG_DIM,
                         font=ctk.CTkFont(size=13)).grid(row=0, column=0, sticky=tk.W, padx=4)
            return

        for row, folder in enumerate(self._folders):
            ctk.CTkLabel(self._list_frame, text=folder, text_color=FG, anchor=tk.W,
                         font=ctk.CTkFont(size=13)).grid(row=row, column=0, sticky=tk.EW, padx=4)
            if row > 0:
                self._row_button("Move up", self.move_up, folder).grid(row=row, column=1, pady=2)
            self._row_button("Remove", self.remove_folder, folder).grid(row=row, column=2,
                                                                        padx=4, pady=2)

    def _row_button(self, text: str, action, folder: str) -> ctk.CTkButton:
        return ctk.CTkButton(self._list_frame, text=text, width=64, height=22,
                             command=lambda: action(folder),
                             fg_color=BG_SURFACE, hover_color=BORDER, text_color=FG_DIM,
                             font=ctk.CTkFont(size=12))
