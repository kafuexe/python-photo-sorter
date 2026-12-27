"""Photos as a graph: similar metadata links them, and the color is the chance of a reject."""

import tkinter as tk
from concurrent.futures import Future, ThreadPoolExecutor

import customtkinter as ctk
import numpy as np
from PIL import Image, ImageColor, ImageDraw, ImageTk

from ..models.review import Choice, Photo
from ..services.review.photo_graph import PhotoGraph, build_graph, spread_out
from ..services.review.review_session import ReviewSession
from .theme import (ACCENT, ACCENT_HOVER, BG_INPUT, BG_SURFACE, BORDER, ERROR, FG, FG_DIM, SUCCESS, WARN)

# shortcut: a larger folder shows this many of its photos, picked at random; raise it once
# drawing no longer goes through Pillow one node at a time.
MOST_PHOTOS = 30_000
PHOTOS, GROUPS = "Photos", "Groups"
SMOOTH = 2  # draw this much larger and shrink, for smooth edges
MARGIN = 40
WAIT_MS = 60
ZOOM_STEP = 1.25
MAX_ZOOM = 60
SPACING = 28  # pixels between photos at first, however many there are
MOST_COVERED = 0.35  # of the graph, by links
LABEL_RADIUS = 44
MOST_LABELS = 40  # with more groups, the small ones are only named under the pointer
LABEL_GAP = 18
COLORS = np.array([ImageColor.getrgb(c) for c in (SUCCESS, WARN, ERROR)], dtype=float)
UNKNOWN = np.array(ImageColor.getrgb(FG_DIM), dtype=float)
BACKGROUND = np.array(ImageColor.getrgb(BG_SURFACE), dtype=float)


def chance_colors(chances: np.ndarray) -> np.ndarray:
    """Green for 0, through yellow, to red for 1. Gray where the chance is not known."""
    colors = np.column_stack([np.interp(chances, (0, 0.5, 1), COLORS[:, i]) for i in range(3)])
    return np.where(np.isnan(chances)[:, None], UNKNOWN, colors)


def link_quality(chances: np.ndarray, links: np.ndarray) -> np.ndarray:
    """Near 1 where both photos will likely be kept, near 0 where either will not."""
    keep = 1 - np.nan_to_num(chances, nan=0.5)
    return keep[links[:, 0]] * keep[links[:, 1]]


def photo_sizes(chances: np.ndarray, links: np.ndarray) -> np.ndarray:
    """How large each photo is drawn. A link to a photo that will likely be kept makes it
    larger, and a link to a likely reject makes it smaller."""
    worth = 1 - 2 * np.nan_to_num(chances, nan=0.5)
    score = np.bincount(links.ravel(), worth[links[:, ::-1]].ravel(), len(chances))
    return np.clip(2 ** (score / 6), 0.4, 3)


class GraphView(ctk.CTkFrame):
    def __init__(self, parent, session: ReviewSession, on_open, on_pick):
        """on_open(photo) is called when a photo is clicked, and on_pick(photos) to show the
        picked ones in the gallery."""
        super().__init__(parent, fg_color="transparent")
        self._session = session
        self._on_open = on_open
        self._pool = ThreadPoolExecutor(1, thread_name_prefix="graph")
        self._building: Future | None = None
        self._graph: PhotoGraph | None = None
        self._chances = np.empty(0)  # for each photo in the graph
        self._chosen = np.empty(0, dtype=bool)
        self._group_spots: tuple | None = None  # the size they were placed for, and the places
        self._picked = np.empty(0, dtype=int)  # photos, by a dragged box or an opened group
        self._box: np.ndarray | None = None  # two opposite corners, in the graph's own places
        self._only: int | None = None  # the one group whose photos are shown
        self._zoom = 1.0
        self._middle = np.array([0.5, 0.5])  # the place shown in the middle
        self._timer: str | None = None
        self._redraw: str | None = None
        self._image = None
        self._pressed: tuple[int, int] | None = None
        self._last = (0, 0)
        self._dragged = False
        # What is on screen: the number, center and radius of each node, and the links.
        self._shown = np.empty(0, dtype=int)
        self._centers, self._radii = np.empty((0, 2)), np.empty(0)
        self._links = np.empty((0, 2), dtype=int)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)
        top = ctk.CTkFrame(self, fg_color="transparent")
        top.grid(row=0, column=0, sticky=tk.EW, pady=(0, 6))
        self._layout = ctk.CTkSegmentedButton(top, values=[PHOTOS, GROUPS],
                                              command=lambda _: self._start_view(),
                                              selected_color=ACCENT, text_color=FG)
        self._layout.set(PHOTOS)
        self._layout.pack(side=tk.LEFT)
        plain = {"fg_color": BG_INPUT, "hover_color": BORDER, "text_color": FG,
                 "border_width": 1, "border_color": BORDER}
        self._all_button = ctk.CTkButton(top, text="Show all", width=90,
                                         command=self._show_all, **plain)
        self._all_button.pack(side=tk.LEFT, padx=8)
        self._pick_button = ctk.CTkButton(
            top, width=150, fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#ffffff",
            command=lambda: on_pick([self._graph.photos[i] for i in self._picked]))
        self._pick_button.pack(side=tk.LEFT)
        self._pick_button.configure(text="Open in Gallery", state=tk.DISABLED)
        ctk.CTkButton(top, text="Refresh", width=90, command=self.reload,
                      **plain).pack(side=tk.RIGHT)
        small = ctk.CTkFont(size=12)
        ctk.CTkLabel(top, text="Reject", text_color=FG_DIM,
                     font=small).pack(side=tk.RIGHT, padx=(6, 16))
        legend = tk.Canvas(top, width=120, height=10, highlightthickness=0)
        for x, color in enumerate(chance_colors(np.linspace(0, 1, 120)).astype(int)):
            legend.create_line(x, 0, x, 10, fill="#%02x%02x%02x" % tuple(color))
        legend.pack(side=tk.RIGHT)
        ctk.CTkLabel(top, text="Keep", text_color=FG_DIM,
                     font=small).pack(side=tk.RIGHT, padx=6)

        self._canvas = tk.Canvas(self, bg=BG_SURFACE, highlightthickness=0)
        self._canvas.grid(row=1, column=0, sticky=tk.NSEW)
        self._note = ctk.CTkLabel(self, text="", text_color=FG_DIM, font=small)
        self._note.grid(row=2, column=0, sticky=tk.W, pady=(4, 6))

        canvas = self._canvas
        canvas.bind("<Configure>", lambda _: self._draw_soon())
        canvas.bind("<Motion>", self._hover)
        for button in (1, 3):  # left picks, right moves
            canvas.bind(f"<ButtonPress-{button}>", self._press)
            canvas.bind(f"<ButtonRelease-{button}>", self._release)
        canvas.bind("<B1-Motion>", self._drag_box)
        canvas.bind("<B3-Motion>", self._drag_graph)
        canvas.bind("<MouseWheel>", lambda e: self._wheel(e, e.delta > 0))
        canvas.bind("<Button-4>", lambda e: self._wheel(e, True))  # Linux
        canvas.bind("<Button-5>", lambda e: self._wheel(e, False))

    # ── Data ───────────────────────────────────────────────────

    def reload(self) -> None:
        """Show the photos read so far, with their newest chances."""
        photos, metadata = self._session.metadata()
        photos, metadata = photos[:MOST_PHOTOS], metadata[:MOST_PHOTOS]
        if self._graph and self._graph.photos == photos:
            self.update_chances()
        elif photos:
            types = [self._session.type_of(photo) for photo in photos]
            if self._building:
                self._building.cancel()
            self._building = self._pool.submit(build_graph, photos, types, metadata)
            self._note.configure(text="Placing the photos...")
            if self._timer is None:
                self._wait()
        else:
            self._graph = None
            self._canvas.delete("all")
            self._note.configure(text="No photos were read yet. Refresh in a moment.")

    def _wait(self) -> None:
        self._timer = None
        if not self._building.done():
            self._timer = self.after(WAIT_MS, self._wait)
            return
        self._graph = self._building.result()
        self._building = None
        self._only = self._group_spots = None
        self.update_chances()
        self._start_view()

    def update_chances(self) -> None:
        """A photo with a choice counts as 0% or 100%, a skipped one as not known."""
        judged = {photo: chance for photo, chance in self._session.ranked()}
        choices = [self._session.choice_of(photo) for photo in self._graph.photos]
        known = {Choice.reject: 1.0, Choice.keep: 0.0}
        self._chances = np.array(
            [known.get(choice, judged.get(photo))
             for photo, choice in zip(self._graph.photos, choices)], dtype=float)
        self._chosen = np.array([choice in known for choice in choices])
        self.draw()

    # ── Drawing ────────────────────────────────────────────────

    def _in_groups(self) -> bool:
        return self._layout.get() == GROUPS

    def _show_all(self) -> None:
        self._show_group(None)

    def _start_view(self) -> None:
        """Everything if there is room, else the middle with the usual space between photos."""
        self._show_all()
        if not self._in_groups() and self._graph and self._spacing() < SPACING * 0.7:
            self._zoom = float(min(SPACING / self._spacing(), MAX_ZOOM))
            # The very middle can be an empty spot between two groups.
            spots = self._graph.nodes.spots
            self._middle = spots[np.argmin(np.linalg.norm(spots - 0.5, axis=1))]
            self.draw()

    def _spacing(self) -> float:
        """Pixels between neighboring photos, which fill an ellipse evenly."""
        return np.sqrt(np.pi / 4 * self._scale().prod() / len(self._graph.photos))

    def _show_group(self, group: int | None) -> None:
        """Show the photos of one group, or everything, filling the window."""
        self._only, self._box = group, None
        self._picked = (np.empty(0, dtype=int) if group is None
                        else np.flatnonzero(self._graph.group_of == group))
        self._zoom, self._middle = 1.0, np.array([0.5, 0.5])
        if group is not None:
            self._layout.set(PHOTOS)
            spots = self._graph.nodes.spots[self._graph.group_of == group]
            low, high = spots.min(axis=0), spots.max(axis=0)
            self._middle = (low + high) / 2
            self._zoom = min(MAX_ZOOM, 1 / max(*(high - low), 1 / MAX_ZOOM))
        self.draw()

    def _group_chances(self) -> np.ndarray:
        """The average of each group's photos that have a chance."""
        known = ~np.isnan(self._chances)
        groups = self._graph.group_of[known]
        count = np.bincount(groups, minlength=len(self._graph.groups))
        total = np.bincount(groups, self._chances[known], len(count))
        return np.where(count > 0, total / np.maximum(count, 1), np.nan)

    def _scale(self) -> np.ndarray:
        """Pixels across and down for the whole graph."""
        size = np.array([self._canvas.winfo_width(), self._canvas.winfo_height()])
        return np.maximum(size - 2 * MARGIN, 1) * self._zoom

    def _window_middle(self) -> np.ndarray:
        return np.array([self._canvas.winfo_width(), self._canvas.winfo_height()]) / 2

    def _draw_soon(self) -> None:
        """Draw once for a burst of wheel turns or size changes."""
        if self._redraw is None:
            self._redraw = self.after_idle(self.draw)

    def draw(self) -> None:
        if self._redraw:
            self.after_cancel(self._redraw)
            self._redraw = None
        width, height = self._canvas.winfo_width(), self._canvas.winfo_height()
        if not self._graph or min(width, height) < 10:
            return
        graph, area = self._graph, (width - 2 * MARGIN) * (height - 2 * MARGIN)
        if self._in_groups():
            nodes, chances = graph.group_nodes, self._group_chances()
            share = np.bincount(graph.group_of) / len(graph.photos)
            alike = np.sqrt(graph.links_between)
            grow = self._zoom ** 0.6
            thick = (1 + 7 * alike / alike.max(initial=1)) * min(grow, 3)
            radii, tint = np.maximum(np.sqrt(share * area) * 0.27, 6), 0.45
            spots = self._place_groups(radii)
            radii = radii * grow
            chosen = np.zeros(len(share), dtype=bool)
            shown = np.arange(len(share))
        else:
            nodes, chances = graph.nodes, self._chances
            spots = nodes.spots
            # Dots keep the same share of the space between them, so zooming in clears a crowd.
            dot = min(self._spacing() * 0.16, 12)
            radii = np.maximum(photo_sizes(chances, nodes.links) * dot, 1.2)
            # Thinner and dimmer in a crowd, where links would otherwise cover everything.
            thick = (0.5 + 3.5 * link_quality(chances, nodes.links) ** 2) * min(dot / 4, 3)
            across = np.diff(spots[nodes.links], axis=1)[:, 0] * self._scale()
            covered = (np.linalg.norm(across, axis=1) * thick).sum() / self._scale().prod()
            thick *= min(1, MOST_COVERED / max(covered, 1e-9))
            tint = 0.45 * np.clip(dot / 2.5, 0.3, 1)
            chosen = self._chosen
            shown = np.arange(len(chances))
            if self._only is not None:
                shown = np.flatnonzero(graph.group_of == self._only)

        centers = (spots - self._middle) * self._scale() + self._window_middle()
        in_view = ((centers > -radii[:, None])
                   & (centers < np.array([width, height]) + radii[:, None])).all(axis=1)
        visible = np.zeros(len(radii), dtype=bool)
        visible[shown] = True
        linked = visible[nodes.links].all(axis=1) & in_view[nodes.links].any(axis=1)
        shown = shown[in_view[shown]]

        self._links = nodes.links[linked]
        picture = self._paint((width, height), centers, radii, chances, chosen, shown,
                              self._links, thick[linked], tint)
        self._image = ImageTk.PhotoImage(picture, master=self)
        self._canvas.delete("all")
        self._canvas.create_image(0, 0, image=self._image, anchor=tk.NW)
        self._shown, self._centers, self._radii = shown, centers, radii
        if self._in_groups():
            self._draw_group_names()
        if self._box is not None:
            corners = (self._box - self._middle) * self._scale() + self._window_middle()
            self._canvas.create_rectangle(*corners.ravel(), outline=ACCENT, width=2, tags="box")
        count = len(self._picked)
        self._pick_button.configure(
            text=f"Open {count:,} in Gallery" if count else "Open in Gallery",
            state=tk.NORMAL if count else tk.DISABLED)
        self._all_button.configure(
            state=tk.DISABLED if self._only is None and self._zoom == 1 else tk.NORMAL)
        self._note.configure(text=self._summary())

    def _place_groups(self, radii: np.ndarray) -> np.ndarray:
        """The groups moved apart so that they do not cover each other in this window."""
        window = 2 * self._window_middle()
        if self._group_spots is None or self._group_spots[0] != tuple(window):
            size = np.maximum(window - 2 * MARGIN, 1)
            places = spread_out(self._graph.group_nodes.spots * size, radii + LABEL_GAP, size)
            self._group_spots = tuple(window), places / size
        return self._group_spots[1]

    def _draw_group_names(self) -> None:
        chances = self._group_chances()
        for i in self._shown:
            x, y = self._centers[i]
            if self._radii[i] >= LABEL_RADIUS:
                self._canvas.create_text(x, y, text=self._group_label(i, "\n"), fill="#ffffff",
                                         justify=tk.CENTER, font=("", 9, "bold"))
            elif len(self._shown) <= MOST_LABELS:
                kind, folder = self._graph.groups[i]
                chance = "" if np.isnan(chances[i]) else f"{chances[i]:.0%}"
                self._canvas.create_text(x, y + self._radii[i] + 2, fill=FG, anchor=tk.N,
                                         text=f"{kind.value}\n{folder}  {chance}",
                                         justify=tk.CENTER, font=("", 8))

    @staticmethod
    def _paint(size, centers, radii, chances, chosen, shown, links, thick,
               tint) -> Image.Image:
        picture = Image.new("RGB", (size[0] * SMOOTH, size[1] * SMOOTH), BG_SURFACE)
        pen = ImageDraw.Draw(picture)
        colors = chance_colors(chances)
        ends = colors[links].mean(axis=1) * tint + BACKGROUND * (1 - tint)
        points = (centers * SMOOTH)[links].reshape(-1, 4).tolist()
        widths = np.maximum(np.rint(thick * SMOOTH), 1).astype(int).tolist()
        for line, color, wide in zip(points, ends.astype(int).tolist(), widths):
            pen.line(line, fill=tuple(color), width=wide)

        order = shown[np.argsort(-radii[shown])]  # small ones on top
        low = ((centers - radii[:, None]) * SMOOTH)[order]
        high = ((centers + radii[:, None]) * SMOOTH)[order]
        for box, color, ring in zip(np.hstack([low, high]).tolist(),
                                    colors[order].astype(int).tolist(), chosen[order].tolist()):
            pen.ellipse(box, fill=tuple(color), outline=FG if ring else BG_SURFACE,
                        width=2 * SMOOTH if ring else SMOOTH // 2)
        return picture.reduce(SMOOTH)

    # ── Words ──────────────────────────────────────────────────

    def _summary(self) -> str:
        if np.isnan(self._chances).all():
            return "Colors appear once you have kept and rejected enough photos."
        if self._in_groups():
            return ("Size: number of photos.  Color: average chance of a reject.  "
                    "Click opens a group, drag selects several.")
        if self._only is not None:
            return self._group_label(self._only, "  \u00b7  ")
        total = self._session.summary().total
        count = f"{len(self._graph.photos):,}"
        if len(self._graph.photos) < total:
            count += f" of {total:,}"
        return (f"{count} photos.  Large: linked to likely keeps.  White ring: you chose.  "
                "Click: choose.  Drag: select.  Right-drag: move.  Wheel: zoom.")

    def _group_label(self, group: int, separator: str) -> str:
        kind, folder = self._graph.groups[group]
        count = int((self._graph.group_of == group).sum())
        chance = self._group_chances()[group]
        lines = [kind.value, folder, f"{count:,} photo{'s' * (count != 1)}",
                 "" if np.isnan(chance) else f"{chance:.0%} reject"]
        return separator.join(line for line in lines if line)

    def _photo_label(self, place: int) -> str:
        photo: Photo = self._graph.photos[place]
        choice = self._session.choice_of(photo)
        chance = self._chances[place]
        if choice:
            verdict = {Choice.reject: "you rejected it", Choice.keep: "you kept it",
                       Choice.skip: "you skipped it"}[choice]
        else:
            verdict = "not compared yet" if np.isnan(chance) else f"{chance:.0%} likely reject"
        kind = self._session.type_of(photo)
        return f"{photo.key}  \u00b7  {verdict}  \u00b7  {kind.value if kind else ''}"

    # ── Input ──────────────────────────────────────────────────

    def _node_at(self, x: int, y: int) -> int | None:
        """The node under the pointer, or a few pixels from it."""
        if not len(self._shown):
            return None
        outside = (np.linalg.norm(self._centers[self._shown] - (x, y), axis=1)
                   - self._radii[self._shown])
        nearest = int(np.argmin(outside))
        return int(self._shown[nearest]) if outside[nearest] < 5 else None

    def _hover(self, event) -> None:
        """Name the node under the pointer and light up its links."""
        canvas = self._canvas
        canvas.delete("hover")
        node = self._node_at(event.x, event.y)
        canvas.configure(cursor="" if node is None else "hand2")
        if node is None:
            if self._graph:
                self._note.configure(text=self._summary())
            return
        for link in self._links[(self._links == node).any(axis=1)]:
            canvas.create_line(*self._centers[link].ravel(), fill=FG, tags="hover")
        (x, y), radius = self._centers[node], self._radii[node] + 2
        canvas.create_oval(x - radius, y - radius, x + radius, y + radius, outline="#ffffff",
                           width=2, tags="hover")
        self._note.configure(text=self._group_label(node, "  \u00b7  ") if self._in_groups()
                             else self._photo_label(node))

    def _press(self, event) -> None:
        self._pressed = self._last = (event.x, event.y)
        self._dragged = False

    def _drags(self, event) -> bool:
        """Whether the pointer moved far enough since the press to be more than a click."""
        if self._pressed is None or not self._graph:
            return False
        self._dragged |= max(abs(event.x - self._pressed[0]), abs(event.y - self._pressed[1])) > 3
        return self._dragged

    def _drag_box(self, event) -> None:
        if self._drags(event):
            self._canvas.delete("box", "hover")
            self._canvas.create_rectangle(*self._pressed, event.x, event.y, outline=ACCENT,
                                          width=2, tags="box")

    def _drag_graph(self, event) -> None:
        """Move what is drawn; the rest is drawn on release."""
        if self._drags(event):
            self._canvas.move("all", event.x - self._last[0], event.y - self._last[1])
            self._last = (event.x, event.y)

    def _pick(self, corners: np.ndarray) -> None:
        """Pick the photos, or the groups, with their center in this box on screen."""
        low, high = corners.min(axis=0), corners.max(axis=0)
        centers = self._centers[self._shown]
        nodes = self._shown[((centers >= low) & (centers <= high)).all(axis=1)]
        self._picked = (np.flatnonzero(np.isin(self._graph.group_of, nodes))
                        if self._in_groups() else nodes)
        self._box = ((corners - self._window_middle()) / self._scale() + self._middle
                     if len(nodes) else None)
        self.draw()

    def _release(self, event) -> None:
        pressed, self._pressed = self._pressed, None
        if pressed is None or not self._graph:
            return
        if self._dragged:
            if event.num == 1:
                self._pick(np.array([pressed, (event.x, event.y)], dtype=float))
            else:
                self._middle = self._middle - np.subtract(self._last, pressed) / self._scale()
                self.draw()
            return
        if event.num != 1:
            return
        node = self._node_at(event.x, event.y)
        if node is None:
            return
        if self._in_groups():
            self._show_group(node)
        else:
            self._on_open(self._graph.photos[node])

    def _wheel(self, event, closer: bool) -> None:
        """Zoom, keeping what is under the pointer in its place."""
        if not self._graph or self._pressed:
            return
        from_middle = np.array([event.x, event.y]) - self._window_middle()
        under = self._middle + from_middle / self._scale()
        self._zoom = float(np.clip(self._zoom * (ZOOM_STEP if closer else 1 / ZOOM_STEP),
                                   1, MAX_ZOOM))
        self._middle = under - from_middle / self._scale()
        if self._zoom == 1:
            self._middle = np.array([0.5, 0.5])
        self._draw_soon()

    def close(self) -> None:
        for timer in (self._timer, self._redraw):
            if timer:
                self.after_cancel(timer)
        self._timer = self._redraw = None
        self._pool.shutdown(wait=False, cancel_futures=True)
