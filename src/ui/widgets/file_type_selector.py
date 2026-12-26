import tkinter as tk
import customtkinter as ctk

from ...handlers.exifread_handler import RAW_EXTENSIONS
from ..theme import ACCENT, ACCENT_HOVER, BG_INPUT, BORDER, FG

VIDEO_EXTENSIONS = [
    "3g2", "3gp", "avi", "flv", "m2ts", "m4v", "mkv", "mov", "mp4", "mts", "webm", "wmv",
]
COLUMNS = 4


def group_extensions(extensions: set[str]) -> dict[str, list[str]]:
    """Sort extensions into the kinds shown as tabs. Kinds with none are left out."""
    raw = extensions & set(RAW_EXTENSIONS)
    videos = extensions & set(VIDEO_EXTENSIONS)
    groups = {"Photos": extensions - raw - videos, "RAW": raw, "Videos": videos}
    return {name: sorted(exts) for name, exts in groups.items() if exts}


class FileTypeSelector(ctk.CTkFrame):
    """File type checkboxes on one tab per kind, each tab showing how many are ticked."""

    def __init__(self, parent, extensions: set[str], on_change=None, **kwargs):
        super().__init__(parent, fg_color="transparent", **kwargs)

        self._on_change = on_change
        self._groups = group_extensions(extensions)
        self._vars = {ext: tk.BooleanVar(self, value=False)
                      for exts in self._groups.values() for ext in exts}
        self._group_vars: dict[str, tk.BooleanVar] = {}
        self._tabs: dict[str, ctk.CTkButton] = {}
        self._pages: dict[str, ctk.CTkFrame] = {}

        tab_row = ctk.CTkFrame(self, fg_color="transparent")
        tab_row.grid(row=0, column=0, sticky=tk.EW)
        self.grid_columnconfigure(0, weight=1)
        # Every page keeps the height of the tallest, so the window does not jump.
        self.grid_rowconfigure(1, weight=1)

        for column, (name, exts) in enumerate(self._groups.items()):
            tab_row.grid_columnconfigure(column, weight=1, uniform="tabs")
            tab = ctk.CTkButton(tab_row, height=28, width=60, text_color=FG,
                                command=lambda name=name: self.show(name))
            tab.grid(row=0, column=column, sticky=tk.EW, padx=(0 if column == 0 else 6, 0))
            self._tabs[name] = tab
            self._pages[name] = self._build_page(name, exts)
            self._pages[name].grid(row=1, column=0, sticky=tk.NSEW, pady=(8, 0))

        self._refresh()
        self.show(next(iter(self._groups)))

    def _build_page(self, name: str, exts: list[str]) -> ctk.CTkFrame:
        page = ctk.CTkFrame(self, fg_color=self.master.cget("fg_color"), corner_radius=0)
        self._group_vars[name] = tk.BooleanVar(self, value=False)
        boxes = [self._checkbox(page, "All", self._group_vars[name],
                                lambda: self._on_group_toggled(name))]
        boxes += [self._checkbox(page, f".{ext}", self._vars[ext], self._changed) for ext in exts]
        for i, box in enumerate(boxes):
            box.grid(row=i // COLUMNS, column=i % COLUMNS, pady=2, sticky=tk.W)
        for column in range(COLUMNS):
            page.grid_columnconfigure(column, weight=1, uniform="types")
        return page

    @staticmethod
    def _checkbox(parent, text, variable, command) -> ctk.CTkCheckBox:
        return ctk.CTkCheckBox(parent, text=text, variable=variable, command=command,
                               width=60, checkbox_width=20, checkbox_height=20,
                               fg_color=ACCENT, hover_color=ACCENT, text_color=FG)

    def show(self, name: str) -> None:
        """Show the tab of this kind."""
        self._pages[name].tkraise()
        for tab_name, tab in self._tabs.items():
            active = tab_name == name
            tab.configure(fg_color=ACCENT if active else BG_INPUT,
                          hover_color=ACCENT_HOVER if active else BORDER)

    def _on_group_toggled(self, name: str) -> None:
        select = self._group_vars[name].get()
        for ext in self._groups[name]:
            self._vars[ext].set(select)
        self._changed()

    def _changed(self) -> None:
        self._refresh()
        if self._on_change:
            self._on_change()

    def _refresh(self) -> None:
        """Bring the tab counts and the "All" boxes in line with the ticked types."""
        for name, exts in self._groups.items():
            ticked = sum(self._vars[ext].get() for ext in exts)
            self._tabs[name].configure(text=f"{name} {ticked}/{len(exts)}")
            self._group_vars[name].set(ticked == len(exts))

    def get_selected(self) -> list[str]:
        return [ext for ext, var in self._vars.items() if var.get()]

    def set_selected(self, extensions: list[str]) -> None:
        wanted = {ext.lower() for ext in extensions}
        for ext, var in self._vars.items():
            var.set(ext in wanted)
        self._refresh()
