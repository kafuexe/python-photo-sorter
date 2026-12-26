"""One photo shown over the whole window until the next click."""

import tkinter as tk
from concurrent.futures import Future

from PIL import Image, ImageTk

from .theme import BG, FG, FG_DIM

MARGIN = 20
CAPTION = 50
LOADING_MS = 30


class LargePreview(tk.Canvas):
    def __init__(self, window, loading: Future, small: Image.Image | None, caption: str):
        """loading gives the large picture; small is shown until it is there."""
        super().__init__(window, bg=BG, highlightthickness=0)
        self._loading = loading
        self._picture = small
        self._message = "" if small else "Loading..."
        self._caption = caption
        self._image = None
        self._timer: str | None = None

        self.place(x=0, y=0, relwidth=1, relheight=1)
        tk.Misc.tkraise(self)  # Canvas.tkraise would raise a drawing, not the canvas
        self.focus_set()
        # This canvas covers everything, so the click cannot also reach what is below it.
        for event in ("<Button-1>", "<Button-2>", "<Button-3>", "<Escape>"):
            self.bind(event, lambda _: self.close())
        self.bind("<Configure>", lambda _: self._draw())
        self._wait()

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
        room = (width - 2 * MARGIN, height - MARGIN - CAPTION)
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
        self.create_text(width // 2, height - CAPTION + 16, text=self._caption, fill=FG,
                         font=("", 11))
        self.create_text(width // 2, height - 15, text="Click anywhere to close", fill=FG_DIM,
                         font=("", 9))

    def close(self) -> None:
        if self._timer:
            self.after_cancel(self._timer)
        window = self.master
        self.destroy()
        window.focus_set()
