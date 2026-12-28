"""Shows photos one at a time to keep or reject, and suggests likely rejects next."""

import logging
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image, ImageTk

from ..models.review import Choice, Photo
from ..services.review.review_session import MIN_CHOICES, MIN_OF_EACH, ReviewSession
from ..steps.file_finder import BaseFileFinder
from ..utils.format_utils import format_size
from ..utils.image_loader import open_picture
from .gallery_view import LARGE_SIDE, GalleryView
from .graph_view import GraphView
from .large_preview import LargePreview, open_folder
from .theme import (ACCENT, BG, BG_INPUT, BG_SURFACE, BORDER, ERROR, FG, FG_DIM, FG_HEADING,
                    SUCCESS, WARN)

logger = logging.getLogger(__name__)

PREVIEW_SIDE = 1600
REFRESH_MS = 250
ONE_BY_ONE = "One by one"
GALLERY = "Gallery"
GRAPH = "Graph"
BADGES = {
    Choice.reject: ("REJECTED", ERROR),
    Choice.keep: ("KEPT", SUCCESS),
    Choice.skip: ("SKIPPED", BORDER),
}


def count_photos(count: int) -> str:
    return f"{count:,} photo" if count == 1 else f"{count:,} photos"


class ReviewWindow(ctk.CTkToplevel):
    def __init__(self, parent, folder: Path, file_finder: BaseFileFinder):
        super().__init__(parent, fg_color=BG)
        self.title(f"Review Photos \u2014 {folder}")
        self.geometry("960x760")
        self.minsize(760, 560)
        self.protocol("WM_DELETE_WINDOW", self.close)

        self._folder = folder
        self._session: ReviewSession | None = None
        self._error: str | None = None
        self._cancel = threading.Event()
        self._learn_needed = threading.Event()
        self._busy = False       # moving or deleting
        self._closing = None     # called once the window has closed, when that has to wait
        self._closed = False
        self._removed = 0        # progress of moving or deleting
        self._outcome: tuple | None = None
        self._loader = ThreadPoolExecutor(1, thread_name_prefix="preview")
        self._previews: dict = {}  # photo -> its picture, being loaded
        self._shown: Photo | None = None
        self._drawn: tuple | None = None
        self._image = None
        self._redraw: str | None = None  # the timer that waits for a photo to load

        self._build_ui()
        self._bind_keys()
        self.after(100, self._take_focus)

        threading.Thread(target=self._work, args=(file_finder,), daemon=True).start()
        self._tick()

    # ── UI Construction ────────────────────────────────────────

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.grid(row=0, column=0, sticky=tk.EW, padx=20, pady=(16, 8))
        for column in range(3):
            header.grid_columnconfigure(column, weight=1, uniform="stats")
        self._rejected_label = self._stat(header, 0, "Rejected so far", ERROR)
        self._estimate_label = self._stat(header, 1, "Estimated total rejects", WARN)
        self._accuracy_label = ctk.CTkLabel(self._estimate_label.master, text="", height=18,
                                            text_color=FG_DIM, font=ctk.CTkFont(size=12))
        self._reviewed_label = self._stat(header, 2, "Reviewed", FG_HEADING)

        self._mode = ctk.CTkSegmentedButton(self, values=[ONE_BY_ONE, GALLERY, GRAPH],
                                            command=self._show_mode,
                                            selected_color=ACCENT, text_color=FG)
        self._mode.set(ONE_BY_ONE)
        self._mode.grid(row=1, column=0, pady=(0, 8))

        self._canvas = tk.Canvas(self, bg=BG_SURFACE, highlightthickness=0)
        self._canvas.grid(row=2, column=0, sticky=tk.NSEW, padx=20)

        name_font = ctk.CTkFont()
        self._name_label = ctk.CTkLabel(self, text="", text_color=FG, font=name_font,
                                        cursor="hand2")
        self._name_label.bind("<Enter>", lambda _: name_font.configure(underline=True))
        self._name_label.bind("<Leave>", lambda _: name_font.configure(underline=False))
        self._name_label.bind("<Button-1>",
                              lambda _: self._shown and open_folder(self._shown, self))
        self._name_label.grid(row=3, column=0, pady=(8, 0))
        self._hint_label = ctk.CTkLabel(self, text="", text_color=FG_DIM,
                                        font=ctk.CTkFont(size=12))
        self._hint_label.grid(row=4, column=0)

        self._gallery: GalleryView | None = None  # made when first opened
        self._graph: GraphView | None = None

        choices = ctk.CTkFrame(self, fg_color="transparent")
        choices.grid(row=5, column=0, pady=(8, 8))
        big = ctk.CTkFont(size=15, weight="bold")
        self._reject_button = ctk.CTkButton(
            choices, text="\u2190  Reject", width=170, height=44, font=big,
            fg_color=ERROR, hover_color="#c24431", text_color="#ffffff",
            command=lambda: self._choose(Choice.reject))
        self._reject_button.pack(side=tk.LEFT)
        self._skip_button = self._plain_button(
            choices, "\u2191  Skip", lambda: self._choose(Choice.skip), height=44)
        self._skip_button.pack(side=tk.LEFT, padx=(12, 6))
        self._back_button = self._plain_button(choices, "\u2193  Go back", self._back, height=44)
        self._back_button.pack(side=tk.LEFT, padx=(6, 12))
        self._keep_button = ctk.CTkButton(
            choices, text="Keep  \u2192", width=170, height=44, font=big,
            fg_color=SUCCESS, hover_color="#2f8a4c", text_color="#ffffff",
            command=lambda: self._choose(Choice.keep))
        self._keep_button.pack(side=tk.LEFT)

        footer = ctk.CTkFrame(self, fg_color=BG_SURFACE, corner_radius=0)
        footer.grid(row=6, column=0, sticky=tk.EW)
        self._status_label = ctk.CTkLabel(footer, text="", text_color=FG_DIM,
                                          font=ctk.CTkFont(size=12))
        self._status_label.pack(side=tk.LEFT, padx=20, pady=10)
        self._delete_button = self._plain_button(footer, "Delete rejected...", self._delete)
        self._delete_button.configure(text_color=ERROR)
        self._delete_button.pack(side=tk.RIGHT, padx=(8, 20), pady=10)
        self._move_button = self._plain_button(footer, "Move rejected...", self._move)
        self._move_button.pack(side=tk.RIGHT, pady=10)

    @staticmethod
    def _stat(parent, column: int, title: str, color: str) -> ctk.CTkLabel:
        box = ctk.CTkFrame(parent, fg_color=BG_SURFACE, corner_radius=8)
        box.grid(row=0, column=column, sticky=tk.NSEW, padx=(0 if column == 0 else 8, 0))
        ctk.CTkLabel(box, text=title, text_color=FG_DIM,
                     font=ctk.CTkFont(size=12)).pack(anchor=tk.W, padx=12, pady=(6, 0))
        value = ctk.CTkLabel(box, text="\u2014", text_color=color,
                             font=ctk.CTkFont(size=16, weight="bold"))
        value.pack(anchor=tk.W, padx=12, pady=(0, 6))
        return value

    @staticmethod
    def _plain_button(parent, text: str, command, **kwargs) -> ctk.CTkButton:
        return ctk.CTkButton(parent, text=text, command=command, width=130,
                             fg_color=BG_INPUT, hover_color=BORDER, text_color=FG,
                             border_width=1, border_color=BORDER, **kwargs)

    def _bind_keys(self) -> None:
        self.bind("<Left>", lambda _: self._choose(Choice.reject))
        self.bind("<Right>", lambda _: self._choose(Choice.keep))
        self.bind("<Up>", lambda _: self._choose(Choice.skip))
        self.bind("<Down>", lambda _: self._back())
        self.bind("<BackSpace>", lambda _: self._back())
        self._canvas.bind("<Configure>", lambda _: self._draw())

    def _take_focus(self) -> None:
        self.lift()
        self.focus_force()

    # ── Background work ────────────────────────────────────────

    def _work(self, file_finder: BaseFileFinder) -> None:
        """Find the photos, then read them. Touches no widgets: _tick shows the results."""
        try:
            session = ReviewSession(self._folder, file_finder)
        except Exception as e:
            logger.exception("Could not open %s for review", self._folder)
            self._error = str(e)
            return
        self._learn_needed.set()
        threading.Thread(target=self._keep_learning, args=(session,), daemon=True).start()
        self._session = session
        try:
            session.scan(self._cancel, on_scanned=self._learn_needed.set)
        except Exception:
            logger.exception("Reading photos stopped")

    def _keep_learning(self, session: ReviewSession) -> None:
        while not self._cancel.is_set():
            if self._learn_needed.wait(0.5):
                self._learn_needed.clear()
                started = time.perf_counter()
                try:
                    session.learn()
                    session.find_similar()
                except Exception:
                    logger.exception("Could not update the suggestions")
                # One update covers several choices or scans. Resting longer than the work
                # took leaves a slow computer free for showing photos.
                self._cancel.wait(max(0.3, 3 * (time.perf_counter() - started)))

    def _tick(self) -> None:
        if self._error:
            self._draw()
        elif self._session:
            if self._outcome:
                self._show_outcome()
                if self._closed:
                    return
            self._refresh()
        self._ticking = self.after(REFRESH_MS, self._tick)

    # ── Gallery and graph ──────────────────────────────────────

    def _in_gallery(self) -> bool:
        return self._mode.get() == GALLERY

    def _one_by_one(self) -> bool:
        return self._mode.get() == ONE_BY_ONE

    def _show_mode(self, _mode: str) -> None:
        if not self._session:
            self._mode.set(ONE_BY_ONE)
            return
        for view in (self._gallery, self._graph):
            if view:
                view.grid_remove()
        if self._in_gallery():
            if self._gallery is None:
                self._gallery = GalleryView(self, self._session.ranked, self._session.chosen,
                                            self._session.similar_shots,
                                            self._session.choice_of, self._session.type_of,
                                            self._mark)
            # Covers everything between the header and the footer.
            self._gallery.grid(row=2, column=0, rowspan=4, sticky=tk.NSEW, padx=20)
            self._gallery.lift()
            self._gallery.update_idletasks()
            self._gallery.reload()
        elif self._mode.get() == GRAPH:
            if self._graph is None:
                self._graph = GraphView(self, self._session, self._enlarge,
                                        self._open_in_gallery)
            self._graph.grid(row=2, column=0, rowspan=4, sticky=tk.NSEW, padx=20)
            self._graph.lift()
            self._graph.update_idletasks()
            self._graph.reload()
        else:
            self._refresh()
        self.focus_set()  # so that the arrow keys go to the photos

    def _enlarge(self, photo: Photo) -> None:
        if not self._busy:
            large = self._loader.submit(lambda: open_picture(photo.path, LARGE_SIDE)[0])
            LargePreview(self, large, None, photo, self._session.choice_of(photo),
                         lambda choice: self._mark_in_graph(photo, choice))

    def _mark_in_graph(self, photo: Photo, choice: Choice | None) -> None:
        self._mark([photo], choice, teaches=True)
        self._graph.update_chances()

    def _open_in_gallery(self, photos: list[Photo]) -> None:
        self._mode.set(GALLERY)
        self._show_mode(GALLERY)
        self._gallery.show_only(photos)

    def _mark(self, photos: list[Photo], choice: Choice | None, teaches: bool) -> None:
        try:
            self._session.mark_all(photos, choice, teaches)
        except OSError as e:
            messagebox.showerror("Error", f"Could not save the choice:\n{e}", parent=self)
        self._learn_needed.set()
        self._refresh()

    # ── Choosing ───────────────────────────────────────────────

    def _choose(self, choice: Choice) -> None:
        if self._busy or not self._one_by_one() or not self._session or not self._session.current:
            return
        # Only a photo that was on screen can be judged; this ignores a held-down key.
        if not self._picture_ready():
            return
        try:
            self._session.choose(choice)
        except OSError as e:
            messagebox.showerror("Error", f"Could not save your choice:\n{e}", parent=self)
            return
        self._learn_needed.set()
        self._refresh()

    def _back(self) -> None:
        if self._session and not self._busy and self._one_by_one():
            self._session.back()
            self._refresh()

    # ── Showing ────────────────────────────────────────────────

    def _load(self, photo: Photo) -> None:
        if photo not in self._previews:
            self._previews[photo] = self._loader.submit(open_picture, photo.path, PREVIEW_SIDE)

    def _picture_ready(self) -> bool:
        """Whether the current photo is on screen, or known to be unreadable."""
        return self._shown == self._session.current and self._drawn is not None \
            and self._drawn[0] == self._shown

    def _refresh(self) -> None:
        session = self._session
        photo = session.current
        self._shown = photo
        wanted = [p for p in (photo, session.upcoming) if p]
        for old in [p for p in self._previews if p not in wanted]:
            self._previews.pop(old).cancel()
        for p in wanted:
            self._load(p)

        summary = session.summary()
        self._rejected_label.configure(
            text=f"{count_photos(summary.rejected)} \u00b7 {format_size(summary.rejected_bytes)}")
        if summary.estimated is None:
            estimate = "Not enough choices yet"
        else:
            estimate = (f"~{count_photos(summary.estimated)}"
                        f" \u00b7 ~{format_size(summary.estimated_bytes)}")
        self._estimate_label.configure(text=estimate)
        if summary.accuracy:
            self._accuracy_label.configure(
                text=f"{summary.accuracy.right:.0%} right"
                     f" \u00b7 finds {summary.accuracy.rejects_found:.0%} of rejects")
            self._accuracy_label.pack(anchor=tk.W, padx=12, pady=(0, 6))
        else:
            self._accuracy_label.pack_forget()
        reviewed = f"{summary.reviewed:,} of {summary.total:,}"
        if summary.skipped:
            reviewed += f" \u00b7 {summary.skipped:,} skipped"
        self._reviewed_label.configure(text=reviewed)

        if self._busy:
            status = f"Working... {self._removed:,} done"
        elif summary.scanned < summary.total:
            status = f"Comparing photos: {summary.scanned:,} of {summary.total:,} read"
        else:
            status = "Your choices are saved. No photo is removed until you say so."
        self._status_label.configure(text=status)

        def state(enabled) -> str:
            return tk.NORMAL if enabled and not self._busy else tk.DISABLED
        self._reject_button.configure(state=state(photo))
        self._skip_button.configure(state=state(photo))
        self._keep_button.configure(state=state(photo))
        self._back_button.configure(state=state(session.can_go_back))
        self._move_button.configure(state=state(summary.rejected))
        self._delete_button.configure(state=state(summary.rejected))

        if photo:
            taken = datetime.fromtimestamp(photo.mtime).strftime("%Y-%m-%d")
            name = f"{photo.key}  \u00b7  {format_size(photo.size)}  \u00b7  modified {taken}"
            kind = session.type_of(photo)
            if kind:
                name += f"  \u00b7  {kind.value}"
            self._name_label.configure(text=name)
            if session.choice_of(photo):
                hint = "You already chose for this one. Choose again to change it or to go on."
            elif session.looks_rejected(photo):
                hint = "Looks like photos you rejected"
            elif summary.estimated is None:
                hint = (f"Suggestions start after you keep or reject {MIN_CHOICES} photos, "
                        f"at least {MIN_OF_EACH} of each")
            else:
                hint = ""
        else:
            self._name_label.configure(text="")
            hint = ""
        self._hint_label.configure(text=hint)
        self._draw()

    def _draw(self) -> None:
        """Draw the current photo to fit, unless that is what the canvas already shows."""
        width, height = self._canvas.winfo_width(), self._canvas.winfo_height()
        if width < 10 or height < 10:
            return

        choice = None
        picture = None
        if self._error:
            message = f"Could not open this folder for review:\n{self._error}"
        elif not self._session:
            message = "Looking for photos..."
        elif not self._shown:
            if self._session.summary().total:
                message = "All photos are reviewed.\nMove or delete the rejected ones below."
            else:
                message = "There are no photos in the output folder."
        else:
            loading = self._previews.get(self._shown)
            if loading is None or not loading.done():
                # Keep the last photo for the moment this takes, rather than flash a message.
                if self._redraw is None:
                    self._redraw = self.after(15, self._draw_again)
                return
            choice = self._session.choice_of(self._shown)
            try:
                picture = loading.result()[0]
                message = ""
            except Exception:
                message = "This picture cannot be shown.\nThe file may be damaged."

        wanted = (self._shown, choice, width, height, message)
        if wanted == self._drawn:
            return
        self._canvas.delete("all")
        if picture:
            scale = min(width / picture.width, height / picture.height)
            size = (max(1, round(picture.width * scale)), max(1, round(picture.height * scale)))
            self._image = ImageTk.PhotoImage(picture.resize(size, Image.Resampling.BILINEAR),
                                             master=self)
            self._canvas.create_image(width // 2, height // 2, image=self._image)
        else:
            self._canvas.create_text(width // 2, height // 2, text=message, fill=FG,
                                     justify=tk.CENTER, font=("", 15), width=width - 40)
        if choice:
            text, color = BADGES[choice]
            label = self._canvas.create_text(28, 24, text=text, fill="#ffffff", anchor=tk.NW,
                                             font=("", 15, "bold"))
            left, top, right, bottom = self._canvas.bbox(label)
            box = self._canvas.create_rectangle(left - 10, top - 6, right + 10, bottom + 6,
                                                fill=color, outline="")
            self._canvas.tag_lower(box, label)
        self._drawn = wanted

    def _draw_again(self) -> None:
        self._redraw = None
        self._draw()

    # ── Moving and deleting ────────────────────────────────────

    def _move(self) -> None:
        target = filedialog.askdirectory(parent=self, initialdir=self._folder,
                                         title="Move rejected photos to")
        if not target:
            return
        if Path(target).resolve() == self._folder.resolve():
            messagebox.showerror(
                "Error", "Choose a different folder from the one being reviewed.", parent=self)
            return
        self._run_removal(
            "Moved", lambda progress: self._session.move_rejected(Path(target), progress))

    def _delete(self) -> None:
        summary = self._session.summary()
        sure = messagebox.askyesno(
            "Are you sure?",
            f"Permanently delete {count_photos(summary.rejected)} "
            f"({format_size(summary.rejected_bytes)})?\n\n"
            "They will not go to the recycle bin. This cannot be undone.",
            icon="warning", default="no", parent=self)
        if sure:
            self._run_removal("Deleted", self._session.delete_rejected)

    def _run_removal(self, verb: str, action) -> None:
        self._busy = True
        self._removed = 0
        self._previews.clear()  # an open file cannot be moved on Windows
        if self._gallery:
            self._gallery.enabled = False

        def progress(done: int) -> None:
            self._removed = done

        def run() -> None:
            try:
                # Let a preview that is still loading close its file first.
                self._loader.submit(lambda: None).result()
                if self._gallery:
                    self._gallery.release_files()
                self._outcome = (verb, *action(progress))
            except Exception as e:
                logger.exception("%s failed", verb)
                self._outcome = (verb, self._removed, [str(e)])

        threading.Thread(target=run).start()  # not a daemon: never stop halfway a file
        self._refresh()

    def _show_outcome(self) -> None:
        verb, done, problems = self._outcome
        self._outcome = None
        self._busy = False
        self._learn_needed.set()
        if self._gallery:
            self._gallery.enabled = True
            if self._in_gallery():
                self._gallery.reload()
        if self._mode.get() == GRAPH:
            self._graph.reload()
        self._refresh()
        text = f"{verb} {count_photos(done)}."
        if self._closing and not problems:
            self._close_now()
            return
        if problems:
            text += f"\n\n{len(problems)} could not be processed:\n" + "\n".join(problems[:10])
            messagebox.showwarning("Finished with problems", text, parent=self)
            if self._closing:
                self._close_now()
        else:
            messagebox.showinfo("Complete", text, parent=self)

    # ── Lifecycle ──────────────────────────────────────────────

    @property
    def is_busy(self) -> bool:
        return self._busy

    def close(self, then=lambda: None) -> bool:
        """Close the window. While photos are being moved or deleted it asks first.

        Returns False when the window is still open. If it closes later, after the photo
        being moved or deleted, then() is called.
        """
        if self._busy and self._closing:
            self._closing = then
            return False
        if self._busy:
            if not messagebox.askyesno(
                    "Close anyway?",
                    "Rejected photos are still being moved or deleted. Close anyway?\n\n"
                    "The current photo is finished first. The other ones stay where they are, "
                    "and stay rejected.",
                    icon="warning", default="no", parent=self):
                return False
            if self._busy:  # it may have ended during the question
                self._closing = then
                self._session.stop_removing()
                return False
        self._close()
        return True

    def _close_now(self) -> None:
        then = self._closing
        self._close()
        then()

    def _close(self) -> None:
        self._closed = True
        self._cancel.set()  # the scan saves what it has read, then stops
        if self._gallery:
            self._gallery.close()
        if self._graph:
            self._graph.close()
        self._loader.shutdown(wait=False, cancel_futures=True)
        self.after_cancel(self._ticking)
        if self._redraw:
            self.after_cancel(self._redraw)
        self.destroy()
