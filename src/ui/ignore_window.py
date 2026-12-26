import tkinter as tk

import customtkinter as ctk

from ..utils.ignore_rules import pattern_problem
from .theme import (ACCENT, ACCENT_HOVER, BG, BG_INPUT, BG_SURFACE, BORDER, ERROR, FG, FG_DIM,
                    FG_HEADING)

WIDTH, HEIGHT = 520, 470

EXAMPLES = [
    ("^IMG_", "names that start with IMG_"),
    (r"\(\d+\)", "names with a number in brackets, like beach (2).jpg"),
    ("screenshot", "names that contain screenshot"),
    ("thumbnails/", "everything in a folder called thumbnails"),
]


class IgnoreRow(ctk.CTkFrame):
    """One pattern: its text, a remove button, and what is wrong with it, if anything."""

    def __init__(self, parent, pattern: str, on_change, on_remove):
        super().__init__(parent, fg_color="transparent")
        self._on_change = on_change
        self.grid_columnconfigure(0, weight=1)

        self.text = tk.StringVar(self, value=pattern)
        self.entry = ctk.CTkEntry(self, textvariable=self.text,
                                  font=ctk.CTkFont(family="Consolas", size=14),
                                  fg_color=BG_INPUT, border_color=BORDER, text_color=FG)
        self.entry.grid(row=0, column=0, sticky=tk.EW, padx=(0, 6))
        ctk.CTkButton(self, text="\u2715", width=32, command=lambda: on_remove(self),
                      fg_color=BG_INPUT, hover_color=BORDER, text_color=FG_DIM,
                      border_width=1, border_color=BORDER).grid(row=0, column=1)
        self.problem = ctk.CTkLabel(self, text="", height=18, font=ctk.CTkFont(size=11),
                                    text_color=ERROR)

        self._check()
        self.text.trace_add("write", lambda *_: self._changed())

    def _changed(self) -> None:
        self._check()
        self._on_change()

    def _check(self) -> None:
        problem = pattern_problem(self.text.get())
        self.entry.configure(border_color=ERROR if problem else BORDER)
        self.problem.configure(text=f"Not a valid regex: {problem}" if problem else "")
        if problem:
            self.problem.grid(row=1, column=0, sticky=tk.W, padx=4)
        else:
            self.problem.grid_remove()


class IgnoreWindow(ctk.CTkToplevel):
    """Edits the ignore patterns, one row each. Calls on_change(patterns) on every edit."""

    def __init__(self, parent, patterns: list[str], on_change):
        super().__init__(parent, fg_color=BG)
        self._on_change = on_change
        self.rows: list[IgnoreRow] = []

        self.title("Ignore Files")
        self.minsize(WIDTH, HEIGHT)
        self.transient(parent)
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        ctk.CTkLabel(self, text="Ignore Files", font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=FG_HEADING).grid(row=0, column=0, sticky=tk.W, padx=20, pady=(14, 0))
        ctk.CTkLabel(self, text="A file that matches any of these regular expressions stays where it is.",
                     font=ctk.CTkFont(size=12), text_color=FG_DIM
                     ).grid(row=1, column=0, sticky=tk.W, padx=20, pady=(0, 8))

        self._list = ctk.CTkScrollableFrame(self, fg_color=BG_SURFACE, corner_radius=8,
                                            scrollbar_button_color=BORDER,
                                            scrollbar_button_hover_color=FG_DIM)
        self._list.grid(row=2, column=0, sticky=tk.NSEW, padx=20)

        examples = ctk.CTkFrame(self, fg_color="transparent")
        examples.grid(row=3, column=0, sticky=tk.EW, padx=20, pady=(10, 0))
        for i, (pattern, meaning) in enumerate(EXAMPLES):
            ctk.CTkLabel(examples, text=pattern, height=20, text_color=ACCENT,
                         font=ctk.CTkFont(family="Consolas", size=12)
                         ).grid(row=i, column=0, sticky=tk.W, padx=(0, 16))
            ctk.CTkLabel(examples, text=meaning, height=20, text_color=FG_DIM,
                         font=ctk.CTkFont(size=12)).grid(row=i, column=1, sticky=tk.W)
        ctk.CTkLabel(examples, text="Upper and lower case count as the same. "
                                    "Use / between folders, also on Windows.",
                     height=20, text_color=FG_DIM, font=ctk.CTkFont(size=12)
                     ).grid(row=len(EXAMPLES), column=0, columnspan=2, sticky=tk.W, pady=(4, 0))

        buttons = ctk.CTkFrame(self, fg_color="transparent")
        buttons.grid(row=4, column=0, sticky=tk.EW, padx=20, pady=14)
        ctk.CTkButton(buttons, text="+ Add pattern", width=120,
                      command=lambda: self.add_row().entry.focus_set(),
                      fg_color=BG_SURFACE, hover_color=BORDER, text_color=FG,
                      border_width=1, border_color=BORDER).pack(side=tk.LEFT)
        ctk.CTkButton(buttons, text="Done", width=90, command=self.destroy, fg_color=ACCENT,
                      hover_color=ACCENT_HOVER, text_color="#11111b").pack(side=tk.RIGHT)

        for pattern in patterns or [""]:
            self._append(pattern)

        x = parent.winfo_x() + (parent.winfo_width() - WIDTH) // 2
        y = parent.winfo_y() + (parent.winfo_height() - HEIGHT) // 2
        self.geometry(f"{WIDTH}x{HEIGHT}+{max(x, 0)}+{max(y, 0)}")

    @property
    def patterns(self) -> list[str]:
        texts = [row.text.get() for row in self.rows]
        return [text for text in texts if text.strip()]

    def add_row(self, pattern: str = "") -> IgnoreRow:
        row = self._append(pattern)
        self._changed()
        return row

    def remove_row(self, row: IgnoreRow) -> None:
        self.rows.remove(row)
        row.destroy()
        if not self.rows:
            self._append("")
        self._changed()

    def _append(self, pattern: str) -> IgnoreRow:
        row = IgnoreRow(self._list, pattern, self._changed, self.remove_row)
        row.pack(fill=tk.X, padx=(4, 8), pady=4)
        self.rows.append(row)
        return row

    def _changed(self) -> None:
        self._on_change(self.patterns)


def show_ignore_window(parent, patterns: list[str], on_change) -> None:
    window = IgnoreWindow(parent, patterns, on_change)
    window.wait_visibility()
    window.grab_set()
    window.rows[-1].entry.focus_set()
