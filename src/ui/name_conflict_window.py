import tkinter as tk
from pathlib import Path

import customtkinter as ctk

from ..models.same_name import NameConflict
from .theme import (ACCENT, ACCENT_HOVER, BG, BG_INPUT, BG_SURFACE, BORDER, ERROR, FG,
                    FG_DIM, FG_HEADING)

_NOT_ALLOWED = '<>:"/\\|?*'
_WIDTH = 560


def name_problem(name: str, destination: Path) -> str | None:
    """Why a photo can't be given this name (without extension), or None if it can."""
    if not name:
        return "Type a name first."
    if any(char in _NOT_ALLOWED for char in name):
        return f"A name can't contain any of {' '.join(_NOT_ALLOWED)}"
    if name.endswith("."):
        return "A name can't end with a dot."
    if (destination.parent / f"{name}{destination.suffix}").exists():
        return "That name is taken too. Try another."
    return None


class NameConflictWindow(ctk.CTkToplevel):
    """Asks what to call a photo whose name is taken.

    Calls on_answer(path, number_the_rest) once. Closing the window answers None,
    which leaves the photo in its source folder.
    """

    def __init__(self, parent, conflict: NameConflict, on_answer):
        super().__init__(parent, fg_color=BG)
        self._conflict = conflict
        self._on_answer = on_answer

        self.title("Same name, different photo")
        self.resizable(False, False)
        self.transient(parent)
        self.protocol("WM_DELETE_WINDOW", lambda: self._answer(None))
        self.grid_columnconfigure(0, weight=1)

        ctk.CTkLabel(self, text=f"Two different photos are called {conflict.destination.name}",
                     font=ctk.CTkFont(size=15, weight="bold"), text_color=FG_HEADING,
                     wraplength=_WIDTH, justify=tk.LEFT
                     ).grid(row=0, column=0, sticky=tk.W, padx=20, pady=(16, 8))

        paths = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=8)
        paths.grid(row=1, column=0, sticky=tk.EW, padx=20)
        for row, (label, path) in enumerate((("Keeps its name:", conflict.destination),
                                             ("Needs a new name:", conflict.source))):
            ctk.CTkLabel(paths, text=label, text_color=FG_DIM, anchor=tk.W
                         ).grid(row=row, column=0, sticky=tk.NW, padx=12, pady=6)
            ctk.CTkLabel(paths, text=str(path), text_color=FG, wraplength=_WIDTH - 150,
                         justify=tk.LEFT, anchor=tk.W
                         ).grid(row=row, column=1, sticky=tk.W, padx=(0, 12), pady=6)

        rename = ctk.CTkFrame(self, fg_color="transparent")
        rename.grid(row=2, column=0, sticky=tk.EW, padx=20, pady=(14, 0))
        rename.grid_columnconfigure(0, weight=1)
        self._new_name = tk.StringVar(value=conflict.destination.stem)
        entry = ctk.CTkEntry(rename, textvariable=self._new_name, fg_color=BG_INPUT,
                             border_color=BORDER, text_color=FG)
        entry.grid(row=0, column=0, sticky=tk.EW)
        entry.bind("<Return>", lambda _: self.rename())
        ctk.CTkLabel(rename, text=conflict.destination.suffix, text_color=FG_DIM
                     ).grid(row=0, column=1, padx=(4, 8))
        ctk.CTkButton(rename, text="Rename", width=90, command=self.rename, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, text_color="#11111b").grid(row=0, column=2)

        self._problem = ctk.CTkLabel(self, text="", text_color=ERROR, height=20)
        self._problem.grid(row=3, column=0, sticky=tk.W, padx=20)

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=4, column=0, sticky=tk.W, padx=20, pady=(4, 0))
        number = conflict.numbered.stem.rsplit(" ", 1)[-1]
        for text, number_the_rest in ((f"Add {number}", False),
                                      ("Add a number to all the rest", True)):
            ctk.CTkButton(buttons, text=text, fg_color=BG_SURFACE, hover_color=BORDER,
                          text_color=FG, border_width=1, border_color=BORDER,
                          command=lambda rest=number_the_rest: self.add_number(rest)
                          ).pack(side=tk.LEFT, padx=(0, 8))

        ctk.CTkLabel(self, text="Close this window to leave the photo where it is.",
                     font=ctk.CTkFont(size=11), text_color=FG_DIM
                     ).grid(row=5, column=0, sticky=tk.W, padx=20, pady=(8, 12))

        # Center over the app
        self.update_idletasks()
        x = parent.winfo_rootx() + (parent.winfo_width() - self.winfo_reqwidth()) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - self.winfo_reqheight()) // 2
        self.geometry(f"+{max(x, 0)}+{max(y, 0)}")

        self.wait_visibility()
        self.grab_set()
        self.lift()
        entry.focus_set()
        entry.select_range(0, tk.END)

    def rename(self) -> None:
        name = self._new_name.get().strip()
        destination = self._conflict.destination
        problem = name_problem(name, destination)
        if problem:
            self._problem.configure(text=problem)
        else:
            self._answer(destination.parent / f"{name}{destination.suffix}")

    def add_number(self, number_the_rest: bool = False) -> None:
        self._answer(self._conflict.numbered, number_the_rest)

    def _answer(self, path: Path | None, number_the_rest: bool = False) -> None:
        try:
            self.grab_release()
            self.destroy()
        finally:
            self._on_answer(path, number_the_rest)  # the sort is waiting for this
