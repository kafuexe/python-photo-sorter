"""One photo shown over the whole window until the next click or choice."""

import tkinter as tk
from concurrent.futures import Future
from tkinter import messagebox

import customtkinter as ctk
from PIL import Image, ImageTk

from ..models.review import Choice, Photo
from ..utils.open_file import open_with_default_app
from .theme import BG, BG_INPUT, BORDER, ERROR, FG, FG_DIM, SUCCESS

MARGIN = 20
CAPTION = 50
BUTTONS = 60  # room for the buttons, below the caption
LOADING_MS = 30


def open_folder(photo: Photo, window) -> None:
    """Show the folder that holds the photo in the file manager."""
    try:
        open_with_default_app(photo.path.parent)
    except OSError as e:
        messagebox.showerror("Error", f"Could not open {photo.path.parent}:\n{e}", parent=window)


class LargePreview(tk.Canvas):
    def __init__(self, window, loading: Future, small: Image.Image | None, photo: Photo,
                 choice: Choice | None = None, on_choose=None):
        """loading gives the large picture; small is shown until it is there.

        With on_choose there are buttons to reject, skip or keep. It gets the new choice, or
        None when the button of the present choice takes that back.
        """
        super().__init__(window, bg=BG, highlightthickness=0)
        self._loading = loading
        self._picture = small
        self._message = "" if small else "Loading..."
        self._photo = photo
        self._image = None
        self._timer: str | None = None

        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(self)  # Canvas.tkraise would raise a drawing, not the canvas
        self.focus_set()
        # This canvas covers everything, so the click cannot also reach what is below it.
        self.bind("<Button-1>", self._click)
        self.tag_bind("path", "<Enter>", lambda _: self.configure(cursor="hand2"))
        self.tag_bind("path", "<Leave>", lambda _: self.configure(cursor=""))
        for event in ("<Button-2>", "<Button-3>", "<Escape>"):
            self.bind(event, lambda _: self.close())
        self._below = CAPTION
        if on_choose:
            self._below += BUTTONS
            self._add_buttons(choice, on_choose)
        self.bind("<Configure>", lambda _: self._draw())
        self._wait()

    def _add_buttons(self, present: Choice | None, on_choose) -> None:
        row = ctk.CTkFrame(self, fg_color=BG)
        row.place(relx=0.5, rely=1, y=-MARGIN - 6, anchor=tk.S)
        for choice, text, key, color, hover in (
                (Choice.reject, "\u2190  Reject", "<Left>", ERROR, "#c24431"),
                (Choice.skip, "\u2191  Skip", "<Up>", BG_INPUT, BORDER),
                (Choice.keep, "Keep  \u2192", "<Right>", SUCCESS, "#2f8a4c")):
            def choose(_event=None, new=None if choice is present else choice) -> None:
                self.close()
                on_choose(new)
            ctk.CTkButton(row, text="Take back" if choice is present else text, width=130,
                          height=38, fg_color=color, hover_color=hover, text_color="#ffffff",
                          command=choose).pack(side=tk.LEFT, padx=6)
            self.bind(key, choose)

    def _click(self, event) -> None:
        left, top, right, bottom = self.bbox("path") or (0, 0, 0, 0)
        if left <= event.x <= right and top <= event.y <= bottom:
            open_folder(self._photo, self)
        else:
            self.close()

    def _wait(self) -> None:
        self._timer = None
        if not self._loading.done():
            self._timer = self.after(LOADING_MS, self._wait)
            return
        try:
            self._picture, self._message = self._loading.result(), ""
        except Exception:
            self._picture, self._message = None, "This picture cannot be shown."
        self._draw()

    def _draw(self) -> None:
        width, height = self.winfo_width(), self.winfo_height()
        room = (width - 2 * MARGIN, height - MARGIN - self._below)
        if min(room) < 10:
            return
        self.delete("all")
        middle = (width // 2, MARGIN + room[1] // 2)
        if self._picture:
            scale = min(room[0] / self._picture.width, room[1] / self._picture.height)
            size = [max(1, round(side * scale)) for side in self._picture.size]
            self._image = ImageTk.PhotoImage(
                self._picture.resize(size, Image.Resampling.BILINEAR), master=self)
            self.create_image(*middle, image=self._image)
        else:
            self.create_text(*middle, text=self._message, fill=FG, font=("", 15))
        self.create_text(width // 2, height - self._below + 16, text=self._photo.key,
                         fill=FG, font=("", 11, "underline"), tags="path")
        self.create_text(width // 2, height - 15, fill=FG_DIM,
                         text="Click the photo to close, or its path to open the folder", font=("", 9))

    def close(self) -> None:
        if self._timer:
            self.after_cancel(self._timer)
        window = self.master
        self.destroy()
        window.focus_set()
