"""A scrolling gallery of photos: likeliest rejects first, those with one choice, or similar shots."""

import tkinter as tk
from bisect import bisect_right
from collections import OrderedDict
from concurrent.futures import Future, ThreadPoolExecutor, wait
from tkinter import ttk

import customtkinter as ctk
from PIL import Image, ImageTk

from ..models.review import Choice, Photo, SimilarShots
from ..utils.format_utils import format_size
from ..utils.image_loader import open_picture
from .large_preview import LargePreview
from .theme import ACCENT, ACCENT_HOVER, BG_INPUT, BG_SURFACE, BORDER, ERROR, FG, FG_DIM, SUCCESS

MIN_SIZE, START_SIZE, MAX_SIZE = 120, 170, 500  # of a photo in the gallery
ZOOM_STEP = 1.15
GAP = 12
CAPTION = 40
HEADER = 44  # above each group of similar shots
# Photos are loaded at one of these sizes, with how many to keep in memory at each.
KEEP_LOADED = {256: 400, 512: 100}
LOADING_MS = 60
SHIFT = 0x1  # in the state of a Tk event
LARGE_SIDE = 1600
LETTER_WIDTH = 7  # about, in the text below a photo

FILTERS = {"Not chosen yet": None, "Rejected": Choice.reject, "Kept": Choice.keep,
           "Skipped": Choice.skip}
SIMILAR = "Similar shots"

OUTLINES = {Choice.reject: ERROR, Choice.keep: SUCCESS, Choice.skip: FG_DIM}
BADGES = {Choice.reject: "REJECTED", Choice.keep: "KEPT", Choice.skip: "SKIPPED"}


class GalleryView(ctk.CTkFrame):
    """Draws only the photos in view, so the number of photos does not matter.

    The order stays as it was when the photos were given, so that nothing moves
    under the pointer while choosing.
    """

    def __init__(self, parent, get_ranked, get_chosen, get_similar, choice_of, type_of,
                 on_mark):
        """get_ranked() gives (photo, chance) pairs of photos without a choice, and
        get_chosen(choice) the photos that have it. get_similar() gives SimilarShots.
        on_mark(photos, choice, teaches) saves one choice for all of them."""
        super().__init__(parent, fg_color="transparent")
        self._get_ranked = get_ranked
        self._get_chosen = get_chosen
        self._get_similar = get_similar
        self._choice_of = choice_of
        self._type_of = type_of
        self._on_mark = on_mark
        self._photos: list[tuple[Photo, float | None]] = []
        self._only: set[Photo] | None = None  # when showing a part picked elsewhere
        # With similar shots, each group starts a new row under a header.
        self._groups: list[SimilarShots] = []
        self._starts = [0]  # the place of the first photo of each group
        self._tops = [0]  # where each group starts on the canvas
        self._buttons: list[tuple[tuple[int, int, int, int], int]] = []  # in the headers in view
        self._thinned: dict[int, list[tuple[Photo, Choice]]] = {}  # groups done with the button
        self._pool = ThreadPoolExecutor(2, thread_name_prefix="gallery")
        self._size = START_SIZE
        self._thumbs: OrderedDict[tuple[Photo, int], Future] = OrderedDict()
        # What is on screen: the picture each image was made from, its size, and the image.
        self._images: dict[Photo, tuple[Image.Image, int, ImageTk.PhotoImage]] = {}
        self._large: Future | None = None  # the photo last opened in a large preview
        self._timer: str | None = None
        self._selecting = False
        self._selected: set[Photo] = set()
        self._range_start = 0  # where a Shift-click selects from
        self.enabled = True

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        self._filter = ctk.CTkSegmentedButton(self, values=[*FILTERS, SIMILAR],
                                              command=lambda _: self.reload(),
                                              selected_color=ACCENT, text_color=FG)
        self._filter.set(next(iter(FILTERS)))
        self._filter.grid(row=0, column=0, columnspan=2, sticky=tk.W, pady=(0, 6))

        zoom = ctk.CTkFrame(self, fg_color="transparent")
        zoom.grid(row=0, column=0, columnspan=2, sticky=tk.E, pady=(0, 6))
        ctk.CTkLabel(zoom, text="Size", text_color=FG_DIM,
                     font=ctk.CTkFont(size=12)).pack(side=tk.LEFT, padx=(0, 6))
        self._slider = ctk.CTkSlider(zoom, from_=MIN_SIZE, to=MAX_SIZE, width=160,
                                     button_color=ACCENT, button_hover_color=ACCENT_HOVER,
                                     command=lambda size: self.resize_photos(round(size)))
        self._slider.set(self._size)
        self._slider.pack(side=tk.LEFT)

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
        self._select_all_button = ctk.CTkButton(top, text="Select all", width=80,
                                                command=self.select_all, **plain)
        self._everything_button = ctk.CTkButton(top, text="Show all photos", width=120,
                                                command=lambda: self.show_only(None), **plain)
        self._sort_button.pack(side=tk.RIGHT)
        self._select_button.pack(side=tk.RIGHT, padx=(8, 0))
        self._note = ctk.CTkLabel(top, text="", text_color=FG_DIM, font=ctk.CTkFont(size=12))
        self._note.pack(side=tk.LEFT)

        self._canvas = tk.Canvas(self, bg=BG_SURFACE, highlightthickness=0,
                                 yscrollincrement=self._tile_height // 3)
        self._canvas.grid(row=2, column=0, sticky=tk.NSEW)
        self._scrollbar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._scroll)
        self._scrollbar.grid(row=2, column=1, sticky=tk.NS)
        self._canvas.configure(yscrollcommand=self._scrollbar.set)

        self._canvas.bind("<Configure>", lambda _: self.draw())
        self._canvas.bind("<Button-1>", lambda e: self._click(e, Choice.reject))
        self._canvas.bind("<Button-2>", self._enlarge)
        self._canvas.bind("<Button-3>", lambda e: self._click(e, Choice.keep))
        self._canvas.bind("<Control-Button-3>", lambda e: self._click(e, Choice.skip))
        self._canvas.bind("<MouseWheel>", lambda e: self._wheel(-1 if e.delta > 0 else 1))
        self._canvas.bind("<Control-MouseWheel>", lambda e: self._zoom(e, e.delta > 0))
        self._canvas.bind("<Control-Button-4>", lambda e: self._zoom(e, True))  # Linux
        self._canvas.bind("<Control-Button-5>", lambda e: self._zoom(e, False))
        self._canvas.bind("<Button-4>", lambda _: self._wheel(-1))  # Linux
        self._canvas.bind("<Button-5>", lambda _: self._wheel(1))

    def show_only(self, photos: list[Photo] | None) -> None:
        """Show just these photos, or everything again. The filter works within them."""
        self._only = None if photos is None else set(photos)
        self._filter.set(next(iter(FILTERS)))
        if photos is None:
            self._everything_button.pack_forget()
        else:
            self._everything_button.pack(side=tk.RIGHT, before=self._select_button, padx=8)
        self.reload()

    def reload(self) -> None:
        """Show the photos that fit the filter now, sorted by the newest chances."""
        self._groups, self._starts = [], [0]
        self._thinned.clear()
        choice = FILTERS.get(self._filter.get())
        if self._shows_similar:
            # A group that is only partly picked is still shown whole, to compare its photos.
            self._groups = [group for group in self._get_similar()
                            if self._only is None or not self._only.isdisjoint(group.photos)]
            self._photos = [(photo, None) for group in self._groups for photo in group.photos]
            for group in self._groups[:-1]:
                self._starts.append(self._starts[-1] + len(group.photos))
        elif choice is None:
            self._photos = self._get_ranked()
        else:
            self._photos = [(photo, None) for photo in self._get_chosen(choice)]
        if self._only is not None and not self._shows_similar:
            self._photos = [item for item in self._photos if item[0] in self._only]
        self._selected.clear()
        self._range_start = 0
        self._show_toolbar()
        self._canvas.yview_moveto(0)
        self.draw()

    @property
    def _shows_similar(self) -> bool:
        return self._filter.get() == SIMILAR

    def _mark(self, photos: list[Photo], choice: Choice | None) -> None:
        # Rejecting one of several similar shots does not mean that such photos are bad.
        teaches = not (self._shows_similar and choice is Choice.reject)
        self._on_mark(photos, choice, teaches)

    def _show_toolbar(self) -> None:
        count = len(self._selected)
        state = tk.NORMAL if count else tk.DISABLED
        self._reject_button.configure(text=f"Reject {count:,}", state=state)
        self._keep_button.configure(text=f"Keep {count:,}", state=state)
        if self._selecting:
            self._note.configure(text="Click selects, Shift-click a range. Middle-click enlarges.")
            return
        showing = self._filter.get()
        if self._shows_similar:
            if self._groups:
                size = format_size(sum(group.spare_bytes for group in self._groups))
                note = f"{len(self._groups):,} groups, {size} to free."
            else:
                note = "No similar shots found so far."
            self._note.configure(text=f"{note}  Left: reject.  Right: keep.  Middle: enlarge.")
            return
        if FILTERS[showing]:
            note = "Newest first." if self._photos else f"No photos are {showing.lower()}."
        elif not self._photos:
            note = "Every photo has a choice."
        elif self._photos[0][1] is None:
            note = "Not sorted yet."
        else:
            note = "Likeliest first."
        if self._only is not None:
            note = f"{len(self._photos):,} of the {len(self._only):,} picked.  {note}"
        self._note.configure(text=f"{note}  Left: reject.  Right: keep.  Ctrl+right: skip.  "
                                  "Again: undo.  Middle: enlarge.")

    # ── Selecting several ──────────────────────────────────────

    def toggle_selecting(self) -> None:
        """Switch between clicks that choose and clicks that select."""
        self._selecting = not self._selecting
        self._selected.clear()
        self._range_start = 0
        if self._selecting:
            self._select_button.configure(text="Done", fg_color=ACCENT, hover_color=ACCENT_HOVER)
            self._keep_button.pack(side=tk.RIGHT, before=self._note, padx=(8, 0))
            self._reject_button.pack(side=tk.RIGHT, padx=8, before=self._note)
            self._select_all_button.pack(side=tk.RIGHT, before=self._note)
        else:
            self._select_button.configure(text="Select several", fg_color=BG_INPUT,
                                          hover_color=BORDER)
            self._keep_button.pack_forget()
            self._reject_button.pack_forget()
            self._select_all_button.pack_forget()
        self._show_toolbar()
        self.draw()

    def select_all(self) -> None:
        self._selected = {photo for photo, _ in self._photos}
        self._show_toolbar()
        self.draw()

    def mark_selected(self, choice: Choice) -> None:
        if not self.enabled or not self._selected:
            return
        self._mark([photo for photo, _ in self._photos if photo in self._selected], choice)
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

    # ── Photo size ─────────────────────────────────────────────

    @property
    def _tile_width(self) -> int:
        return self._size + GAP

    @property
    def _tile_height(self) -> int:
        return self._size + CAPTION + GAP

    @property
    def _load_side(self) -> int:
        """The size to load photos at: the smallest that is sharp at the current size."""
        return next(side for side in KEEP_LOADED if side >= self._size)

    def resize_photos(self, size: int, anchor: int | None = None) -> None:
        """Show photos at this size. The anchor, a place in the list, stays where it is."""
        size = max(MIN_SIZE, min(MAX_SIZE, size))
        if size == self._size:
            return
        visible = self._visible()
        if anchor is None:
            anchor = visible[0] if visible else 0
        from_top = self._corner(anchor)[1] - self._canvas.canvasy(0)

        self._size = size
        self._slider.set(size)
        self._canvas.configure(yscrollincrement=self._tile_height // 3)
        height = self._set_scroll_region()
        self._canvas.yview_moveto(max(0, self._corner(anchor)[1] - from_top) / height)
        self.draw()

    def _zoom(self, event, larger: bool) -> None:
        size = self._size * ZOOM_STEP if larger else self._size / ZOOM_STEP
        self.resize_photos(round(size), self._place_at(event))

    # ── Drawing ────────────────────────────────────────────────

    def _columns(self) -> int:
        return max(1, (self._canvas.winfo_width() - GAP) // self._tile_width)

    def _visible(self) -> range:
        """The places in the list that are in view."""
        top = self._canvas.canvasy(0)
        bottom = top + self._canvas.winfo_height()
        return range(self._row_at(top)[0], self._row_at(bottom)[1])

    def _row_at(self, y: float) -> tuple[int, int]:
        """The first place of the row at this height, and the first place after that row."""
        group = max(0, bisect_right(self._tops, y) - 1)
        start, end = self._starts[group], self._end(group)
        columns = self._columns()
        row = max(0, int((y - self._tops[group] - self._header) // self._tile_height))
        first = start + row * columns
        return min(first, end), min(first + columns, end)

    def _end(self, group: int) -> int:
        return self._starts[group + 1] if group + 1 < len(self._starts) else len(self._photos)

    @property
    def _header(self) -> int:
        return HEADER if self._groups else 0

    def _corner(self, place: int) -> tuple[int, int]:
        columns = self._columns()
        left = (self._canvas.winfo_width() - columns * self._tile_width + GAP) // 2
        group = bisect_right(self._starts, place) - 1
        row, column = divmod(place - self._starts[group], columns)
        return (left + column * self._tile_width,
                self._tops[group] + self._header + row * self._tile_height)

    def _set_scroll_region(self) -> int:
        """Make room for every photo. Returns the height."""
        columns, top = self._columns(), GAP
        self._tops = []
        for group, start in enumerate(self._starts):
            self._tops.append(top)
            rows = -(-(self._end(group) - start) // columns)
            top += self._header + rows * self._tile_height
        height = max(top, self._canvas.winfo_height())
        self._canvas.configure(scrollregion=(0, 0, self._canvas.winfo_width(), height))
        return height

    def draw(self) -> None:
        if self._timer:
            self.after_cancel(self._timer)
            self._timer = None
        if not self.winfo_ismapped():
            return
        self._set_scroll_region()
        self._canvas.delete("all")
        visible = self._visible()
        in_view = {self._photos[place][0] for place in visible}
        self._images = {p: image for p, image in self._images.items() if p in in_view}
        # Photos scrolled past before they loaded would only delay the ones in view.
        side = self._load_side
        for key in [key for key, thumb in self._thumbs.items()
                    if not thumb.done() and (key[0] not in in_view or key[1] != side)]:
            self._thumbs.pop(key).cancel()

        waiting = False
        for place in visible:
            waiting |= self._draw_tile(place)
        self._draw_headers()
        while len(self._thumbs) > max(KEEP_LOADED[side], len(visible)):
            self._thumbs.popitem(last=False)
        if waiting:
            self._timer = self.after(LOADING_MS, self.draw)

    def _draw_headers(self) -> None:
        self._buttons.clear()
        top = self._canvas.canvasy(0)
        bottom = top + self._canvas.winfo_height()
        for number, group in enumerate(self._groups):
            y = self._tops[number]
            if y + HEADER < top or y > bottom:
                continue
            x = self._corner(self._starts[number])[0]
            spare = self._spare(group)
            text = f"{len(group.photos)} similar shots"
            if spare:
                text += f"  \u00b7  {format_size(sum(p.size for p in spare))} to free"
            title = self._canvas.create_text(x, y + HEADER // 2 - 4, text=text, fill=FG,
                                             anchor=tk.W, font=("", 11, "bold"))
            if number in self._thinned:
                label = "Undo"
            elif spare:
                kept = self._choice_of(group.photos[0]) is Choice.keep
                label = f"Reject the other {len(spare)}" if kept else (
                    f"Keep the sharpest, reject {len(spare)}")
            else:
                continue
            left = self._canvas.bbox(title)[2] + 24
            button = self._canvas.create_text(left, y + HEADER // 2 - 4, text=label, fill=FG,
                                              anchor=tk.W, font=("", 10))
            x1, y1, x2, y2 = self._canvas.bbox(button)
            box = (x1 - 10, y1 - 5, x2 + 10, y2 + 5)
            self._canvas.tag_lower(self._canvas.create_rectangle(
                *box, fill=BG_INPUT, outline=BORDER), button)
            self._buttons.append((box, number))

    def _spare(self, group: SimilarShots) -> list[Photo]:
        """What the button above a group rejects: only photos without a choice."""
        if self._choice_of(group.photos[0]) is Choice.reject:
            return []  # then the others must stay
        return [photo for photo in group.spare if self._choice_of(photo) is None]

    def _press_button(self, number: int) -> None:
        group = self._groups[number]
        if number in self._thinned:
            for photo, choice in self._thinned.pop(number):
                if self._choice_of(photo) is choice:  # not changed since
                    self._mark([photo], None)
            return
        spare, best = self._spare(group), group.photos[0]
        done = [(photo, Choice.reject) for photo in spare]
        if self._choice_of(best) is None:
            self._mark([best], Choice.keep)
            done.append((best, Choice.keep))
        self._mark(spare, Choice.reject)
        self._thinned[number] = done

    def _draw_tile(self, place: int) -> bool:
        """Draw one photo. Returns whether it is still loading."""
        photo, chance = self._photos[place]
        x, y = self._corner(place)
        canvas = self._canvas
        choice = self._choice_of(photo)
        size = self._size

        key = (photo, self._load_side)
        thumb = self._thumbs.get(key)
        if thumb is None and self.enabled:
            thumb = self._pool.submit(lambda: open_picture(photo.path, key[1])[0])
            self._thumbs[key] = thumb
        elif thumb is not None:
            self._thumbs.move_to_end(key)

        loading = thumb is not None and not thumb.done()
        canvas.create_rectangle(x, y, x + size, y + size, fill=BG_INPUT, outline="")
        middle = (x + size // 2, y + size // 2)
        picture = self._loaded_picture(photo)
        if picture:
            canvas.create_image(*middle, image=self._image_of(photo, picture))
        else:
            canvas.create_text(*middle, text="..." if loading else "Cannot be shown", fill=FG_DIM)

        if choice:
            canvas.create_rectangle(x + 1, y + 1, x + size - 1, y + size - 1,
                                    outline=OUTLINES[choice], width=4)
            canvas.create_rectangle(x, y, x + 84, y + 22, fill=OUTLINES[choice], outline="")
            canvas.create_text(x + 42, y + 11, text=BADGES[choice], fill="#ffffff",
                               font=("", 9, "bold"))

        elif self._groups and self._groups[bisect_right(self._starts, place) - 1].photos[0] is photo:
            canvas.create_rectangle(x, y, x + 84, y + 22, fill=ACCENT, outline="")
            canvas.create_text(x + 42, y + 11, text="SHARPEST", fill="#ffffff",
                               font=("", 9, "bold"))

        if photo in self._selected:
            canvas.create_rectangle(x + 1, y + 1, x + size - 1, y + size - 1,
                                    outline=ACCENT, width=6)
            canvas.create_oval(x + size - 32, y + 8, x + size - 8, y + 32,
                               fill=ACCENT, outline="#ffffff", width=2)
            canvas.create_text(x + size - 20, y + 20, text="\u2713", fill="#ffffff",
                               font=("", 11, "bold"))

        kind = self._type_of(photo)
        if self._shows_similar or FILTERS[self._filter.get()]:
            title = photo.path.name
            letters = size // LETTER_WIDTH
            if len(title) > letters:
                title = title[:letters - 1] + "\u2026"
        else:
            title = "Not compared yet" if chance is None else f"{chance:.0%} likely reject"
        canvas.create_text(x, y + size + 5, text=title, fill=FG, anchor=tk.NW, font=("", 10))
        canvas.create_text(x, y + size + 21, text=kind.value if kind else "", fill=FG_DIM,
                           anchor=tk.NW, font=("", 9))
        return loading

    def _loaded_picture(self, photo: Photo) -> Image.Image | None:
        """The photo as loaded for the current size, or for another one until that is there."""
        for side in sorted(KEEP_LOADED, key=lambda side: side != self._load_side):
            thumb = self._thumbs.get((photo, side))
            if thumb and thumb.done() and not thumb.cancelled() and thumb.exception() is None:
                return thumb.result()
        shown = self._images.get(photo)
        return shown[0] if shown else None

    def _image_of(self, photo: Photo, picture: Image.Image) -> ImageTk.PhotoImage:
        shown = self._images.get(photo)
        if shown is None or shown[0] is not picture or shown[1] != self._size:
            scale = self._size / max(picture.size)
            size = [max(1, round(side * scale)) for side in picture.size]
            image = ImageTk.PhotoImage(picture.resize(size, Image.Resampling.BILINEAR),
                                       master=self)
            shown = self._images[photo] = (picture, self._size, image)
        return shown[2]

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
            if left <= x < left + self._size and top <= y < top + self._size + CAPTION:
                return place
        return None

    def _click(self, event, choice: Choice) -> None:
        if not self.enabled:
            return
        x, y = event.x, self._canvas.canvasy(event.y)
        for (left, top, right, bottom), number in self._buttons:
            if left <= x <= right and top <= y <= bottom:
                if choice is Choice.reject:  # the left button
                    self._press_button(number)
                    self.draw()
                return
        place = self._place_at(event)
        if place is None:
            return
        if self._selecting:
            self._select(place, to_here=bool(event.state & SHIFT))
        else:
            photo = self._photos[place][0]
            self._mark([photo], None if self._choice_of(photo) is choice else choice)
        self.draw()

    def _enlarge(self, event) -> None:
        place = self._place_at(event)
        if place is None or not self.enabled:
            return
        photo = self._photos[place][0]
        self._large = self._pool.submit(lambda: open_picture(photo.path, LARGE_SIDE)[0])
        LargePreview(self.winfo_toplevel(), self._large, self._loaded_picture(photo), photo.key)
