"""Small pictures that tell photos and videos apart in a list."""

import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

from .theme import ACCENT, WARN

SIZE = 16
GAP = 4  # between the icon and the name
DETAIL = 8  # drawn this many times larger, then shrunk, for smooth edges


def _draw(color: str, shapes) -> Image.Image:
    picture = Image.new("RGBA", ((SIZE + GAP) * DETAIL, SIZE * DETAIL))
    draw = ImageDraw.Draw(picture)

    def scaled(*points):
        return [value * DETAIL for value in points]

    draw.rounded_rectangle(scaled(0.5, 2, 15.5, 14), radius=2 * DETAIL, fill=color)
    shapes(draw, scaled)
    return picture.resize((SIZE + GAP, SIZE), Image.Resampling.LANCZOS)


def _landscape(draw, scaled) -> None:
    draw.ellipse(scaled(10, 4, 13, 7), fill="white")
    draw.polygon(scaled(2, 12.5, 6, 6, 9, 10.5, 10.5, 8.5, 14, 12.5), fill="white")


def _play_sign(draw, scaled) -> None:
    draw.polygon(scaled(6, 4.5, 11.5, 8, 6, 11.5), fill="white")


def photo_icon(master: tk.Misc) -> ImageTk.PhotoImage:
    return ImageTk.PhotoImage(_draw(ACCENT, _landscape), master=master)


def video_icon(master: tk.Misc) -> ImageTk.PhotoImage:
    return ImageTk.PhotoImage(_draw(WARN, _play_sign), master=master)
