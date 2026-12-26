"""A scrolling gallery of photos: likeliest rejects first, or those with one choice."""

import tkinter as tk
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from tkinter import ttk

import customtkinter as ctk
from PIL import ImageTk

from ..models.review import Choice, Photo
from ..utils.image_loader import open_picture
from .large_preview import LargePreview
from .theme import ACCENT, ACCENT_HOVER, BG_INPUT, BG_SURFACE, BORDER, ERROR, FG, FG_DIM, SUCCESS

THUMB = 170
GAP = 12
CAPTION = 40
TILE_WIDTH = THUMB + GAP
TILE_HEIGHT = THUMB + CAPTION + GAP
KEEP_LOADED = 400
LOADING_MS = 60
SHIFT = 0x1  # in the state of a Tk event
LARGE_SIDE = 1600
NAME_LENGTH = 24

FILTERS = {"Not chosen yet": None, "Rejected": Choice.reject, "Kept": Choice.keep,
           "Skipped": Choice.skip}

OUTLINES = {Choice.reject: ERROR, Choice.keep: SUCCESS, Choice.skip: FG_DIM}
BADGES = {Choice.reject: "REJECTED", Choice.keep: "KEPT", Choice.skip: "SKIPPED"}


class GalleryView(ctk.CTkFrame):
    """Draws only the photos in view, so the number of photos does not matter.

    The order stays as it was when the photos were given, so that nothing moves
    under the pointer while choosing.
    """

    def __init__(self, parent, get_ranked, get_chosen, choice_of, type_of,
                 on_mark):
        """get_ranked() gives (photo, chance) pairs of photos without a choice, and
        get_chosen(choice) the photos that have it. on_mark(photos, choice) saves one choice
        for all of them."""
        super().__init__(parent, fg_color="transparent")
        self._get_ranked = get_ranked
        self._get_chosen = get_chosen
        self._choice_of = choice_of
        self._type_of = type_of
        self._on_mark = on_mark
        self._photos: list[tuple[Photo, float | None]] = []
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="gallery")
        self._thumbs: OrderedDict[Photo, Future] = OrderedDict()
        self._images: dict[Photo, ImageTk.PhotoImage] = {}
        self._large: Future | None = None  # the photo last opened in a large preview
        self._timer: str | None = None
        self._selecting = False
        self._selected: set[Photo] = set()
        self._range_start = 0  # where a Shift-click selects from
        self.enabled = True

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._filter = ctk.CTkSegmentedButton(self, values=list(FILTERS),
                                              command=lambda _: self.reload(),
                                              selected_color=ACCENT, text_color=FG)
        self._filter.set(next(iter(FILTERS)))
        self._filter.grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 6))

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=1, column=0, columnspan=2, sticky=tk.EW, pady=(0, 6))
        plain = {"fg_color": BG_INPUT, "hover_color": BORDER, "text_color": FG,
                 "border_width": 1, "border_color": BORDER}
        self._sort_button = ctk.CTkButton(top, text="Sort again", width=100,
                                          command=self.reload, **plain)
        self._select_button = ctk.CTkButton(top, text="Select several", width=110,
                                            command=self.toggle_selecting, **plain)
        self._keep_button = ctk.CTkButton(
            top, width=90, fg_color=SUCCESS, hover_color="#2f8a4c", text_color="#ffffff",
            command=lambda: self.mark_selected(Choice.keep))
        self._reject_button = ctk.CTkButton(
            top, width=90, fg_color=ERROR, hover_color="#c24431", text_color="#ffffff",
            command=lambda: self.mark_selected(Choice.reject))
        self._sort_button.pack(side=tk.RIGHT)
        self._select_button.pack(side=tk.RIGHT, padx=8)
        self._note = ctk.CTkLabel(top, text="", text_color=FG_DIM, font=ctk.CTkFont(size=12))
        self._note.pack(side=tk.LEFT)

        self._canvas = tk.Canvas(self, bg=BG_SURFACE, highlightthickness=0,
                                 yscrollincrement=TILE_HEIGHT // 3)
        self._canvas.grid(row=2, column=0, sticky=tk.NSEW)
        self._scrollbar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._scroll)
        self._scrollbar.grid(row=2, column=1, sticky=tk.NS)
        self._canvas.configure(yscrollcommand=self._scrollbar.set)

        self._canvas.bind("<Configure>", lambda _: self.draw())
        self._canvas.bind("<Button-1>", lambda e: self._click(e, Choice.reject))
        self._canvas.bind("<Button-2>", self._enlarge)
        self._canvas.bind("<Button-3>", lambda e: self._click(e, Choice.keep))
        self._canvas.bind("<MouseWheel>", lambda e: self._wheel(-1 if e.delta > 0 else 1))
        self._canvas.bind("<Button-4>", lambda _: self._wheel(-1))  # Linux
        self._canvas.bind("<Button-5>", lambda _: self._wheel(1))

    def reload(self) -> None:
        """Show the photos that fit the filter now, sorted by the newest chances."""
        choice = FILTERS[self._filter.get()]
        if choice is None:
            self._photos = self._get_ranked()
        else:
            self._photos = [(photo, None) for photo in self._get_chosen(choice)]
        self._selected.clear()
        self._range_start = 0
        self._show_toolbar()
        self._canvas.yview_moveto(0)
        self.draw()

    def _show_toolbar(self) -> None:
        count = len(self._selected)
        state = tk.NORMAL if count else tk.DISABLED
        self._reject_button.configure(text=f"Reject {count:,}", state=state)
        self._keep_button.configure(text=f"Keep {count:,}", state=state)
        if self._selecting:
            self._note.configure(text="Click selects, Shift-click a range. Middle-click enlarges.")
            return
        showing = self._filter.get()
        if FILTERS[showing]:
            note = "Newest first." if self._photos else f"No photos are {showing.lower()}."
        elif not self._photos:
            note = "Every photo has a choice."
        elif self._photos[0][1] is None:
            note = "Not sorted yet."
        else:
            note = "Likeliest first."
        self._note.configure(text=f"{note}  Left-click: reject.  Right-click: keep.  "
                                  "Again: undo.  Middle: enlarge.")

    # ── Selecting several ──────────────────────────────────────

    def toggle_selecting(self) -> None:
        """Switch between clicks that choose and clicks that select."""
        self._selecting = not self._selecting
        self._selected.clear()
        self._range_start = 0
        if self._selecting:
            self._select_button.configure(text="Done", fg_color=ACCENT, hover_color=ACCENT_HOVER)
            self._keep_button.pack(side=tk.RIGHT, before=self._note)
            self._reject_button.pack(side=tk.RIGHT, padx=8, before=self._note)
        else:
            self._select_button.configure(text="Select several", fg_color=BG_INPUT,
                                          hover_color=BORDER)
            self._keep_button.pack_forget()
            self._reject_button.pack_forget()
        self._show_toolbar()
        self.draw()

    def mark_selected(self, choice: Choice) -> None:
        if not self.enabled or not self._selected:
            return
        self._on_mark([photo for photo, _ in self._photos if photo in self._selected], choice)
        self._selected.clear()
        self._show_toolbar()
        self.draw()

    def _select(self, place: int, to_here: bool) -> None:
        if to_here:
            first, last = sorted((self._range_start, place))
            self._selected.update(photo for photo, _ in self._photos[first:last + 1])
        else:
            self._selected ^= {self._photos[place][0]}
            self._range_start = place
        self._show_toolbar()

    def release_files(self) -> None:
        """Close every photo file, so that Windows lets the photos be moved or deleted."""
        loading = list(self._thumbs.values())
        self._thumbs.clear()
        if self._large:
            loading.append(self._large)
            self._large = None
        for thumb in loading:
            thumb.cancel()
        wait([thumb for thumb in loading if not thumb.cancelled()])

    def close(self) -> None:
        if self._timer:
            self.after_cancel(self._timer)
            self._timer = None
        self._pool.shutdown(wait=False, cancel_futures=True)

    # ── Drawing ────────────────────────────────────────────────

    def _columns(self) -> int:
        return max(1, (self._canvas.winfo_width() - GAP) // TILE_WIDTH)

    def _visible(self) -> range:
        """The places in the list that are in view."""
        columns = self._columns()
        top = self._canvas.canvasy(0)
        bottom = top + self._canvas.winfo_height()
        first = max(0, int((top - GAP) // TILE_HEIGHT)) * columns
        last = (int((bottom - GAP) // TILE_HEIGHT) + 1) * columns
        return range(min(first, len(self._photos)), min(last, len(self._photos)))

    def _corner(self, place: int) -> tuple[int, int]:
        columns = self._columns()
        left = (self._canvas.winfo_width() - columns * TILE_WIDTH + GAP) // 2
        return left + place % columns * TILE_WIDTH, GAP + place // columns * TILE_HEIGHT

    def draw(self) -> None:
        if self._timer:
            self.after_cancel(self._timer)
            self._timer = None
        if not self.winfo_ismapped():
            return
        width = self._canvas.winfo_width()
        rows = -(-len(self._photos) // self._columns())
        height = max(GAP + rows * TILE_HEIGHT, self._canvas.winfo_height())
        self._canvas.configure(scrollregion=(0, 0, width, height))

        self._canvas.delete("all")
        visible = self._visible()
        in_view = {self._photos[place][0] for place in visible}
        self._images = {p: image for p, image in self._images.items() if p in in_view}
        # Photos scrolled past before they loaded would only delay the ones in view.
        for photo in [p for p, t in self._thumbs.items() if p not in in_view and not t.done()]:
            self._thumbs.pop(photo).cancel()

        waiting = False
        for place in visible:
            waiting |= self._draw_tile(place)
        while len(self._thumbs) > KEEP_LOADED:
            self._thumbs.popitem(last=False)
        if waiting:
            self._timer = self.after(LOADING_MS, self.draw)

    def _draw_tile(self, place: int) -> bool:
        """Draw one photo. Returns whether it is still loading."""
        photo, chance = self._photos[place]
        x, y = self._corner(place)
        canvas = self._canvas
        choice = self._choice_of(photo)

        thumb = self._thumbs.get(photo)
        if thumb is None and self.enabled:
            thumb = self._pool.submit(lambda: open_picture(photo.path, THUMB)[0])
            self._thumbs[photo] = thumb
        elif thumb is not None:
            self._thumbs.move_to_end(photo)

        loading = thumb is not None and not thumb.done()
        if photo not in self._images and thumb is not None and thumb.done():
            try:
                self._images[photo] = ImageTk.PhotoImage(thumb.result(), master=self)
            except Exception:
                pass  # shown as "Cannot be shown" below
        canvas.create_rectangle(x, y, x + THUMB, y + THUMB, fill=BG_INPUT, outline="")
        middle = (x + THUMB // 2, y + THUMB // 2)
        if photo in self._images:
            canvas.create_image(*middle, image=self._images[photo])
        else:
            canvas.create_text(*middle, text="..." if loading else "Cannot be shown", fill=FG_DIM)

        if choice:
            canvas.create_rectangle(x + 1, y + 1, x + THUMB - 1, y + THUMB - 1,
                                    outline=OUTLINES[choice], width=4)
            canvas.create_rectangle(x, y, x + 84, y + 22, fill=OUTLINES[choice], outline="")
            canvas.create_text(x + 42, y + 11, text=BADGES[choice], fill="#ffffff",
                               font=("", 9, "bold"))

        if photo in self._selected:
            canvas.create_rectangle(x + 1, y + 1, x + THUMB - 1, y + THUMB - 1,
                                    outline=ACCENT, width=6)
            canvas.create_oval(x + THUMB - 32, y + 8, x + THUMB - 8, y + 32,
                               fill=ACCENT, outline="#ffffff", width=2)
            canvas.create_text(x + THUMB - 20, y + 20, text="\u2713", fill="#ffffff",
                               font=("", 11, "bold"))

        kind = self._type_of(photo)
        if FILTERS[self._filter.get()]:
            title = photo.path.name
            if len(title) > NAME_LENGTH:
                title = title[:NAME_LENGTH - 1] + "\u2026"
        else:
            title = "Not compared yet" if chance is None else f"{chance:.0%} likely reject"
        canvas.create_text(x, y + THUMB + 5, text=title, fill=FG, anchor=tk.NW, font=("", 10))
        canvas.create_text(x, y + THUMB + 21, text=kind.value if kind else "", fill=FG_DIM,
                           anchor=tk.NW, font=("", 9))
        return loading

    # ── Input ──────────────────────────────────────────────────

    def _scroll(self, *args) -> None:
        self._canvas.yview(*args)
        self.draw()

    def _wheel(self, steps: int) -> None:
        self._canvas.yview_scroll(steps, "units")
        self.draw()

    def _place_at(self, event) -> int | None:
        """The place in the list of the photo under the pointer."""
        x, y = event.x, self._canvas.canvasy(event.y)
        for place in self._visible():
            left, top = self._corner(place)
            if left <= x < left + THUMB and top <= y < top + THUMB + CAPTION:
                return place
        return None

    def _click(self, event, choice: Choice) -> None:
        place = self._place_at(event)
        if place is None or not self.enabled:
            return
        if self._selecting:
            self._select(place, to_here=bool(event.state & SHIFT))
        else:
            photo = self._photos[place][0]
            self._on_mark([photo], None if self._choice_of(photo) is choice else choice)
        self.draw()

    def _enlarge(self, event) -> None:
        place = self._place_at(event)
        if place is None or not self.enabled:
            return
        photo = self._photos[place][0]
        self._large = self._pool.submit(lambda: open_picture(photo.path, LARGE_SIDE)[0])
        thumb = self._thumbs.get(photo)
        ready = thumb is not None and thumb.done() and thumb.exception() is None
        LargePreview(self.winfo_toplevel(), self._large, thumb.result() if ready else None,
                     photo.key)
