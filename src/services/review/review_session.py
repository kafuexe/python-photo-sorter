"""One review of a folder: what was chosen, what comes next, and what is left to reject."""

import logging
import random
import shutil
import threading
import zlib
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from itertools import islice
from pathlib import Path
from typing import Callable

import numpy as np

from ...models.review import Choice, Photo, PictureType, ReviewSummary
from ...steps.file_finder import BaseFileFinder
from ...utils.image_loader import PICTURE_EXTENSIONS
from ..processing_service import default_read_workers
from .feature_cache import FeatureCache
from .photo_features import METADATA, describe, picture_type
from .reject_model import reject_chances
from .selection_store import REVIEW_DIR, SelectionStore

logger = logging.getLogger(__name__)

# Guesses start once this many photos are kept or rejected, with some of each kind.
MIN_CHOICES = 10
MIN_OF_EACH = 2

LIKELY = 0.5
# One photo in every four, at a random moment, is one that is unlikely to be rejected.
# Seeing only likely rejects would teach the app too little about the rest.
UNLIKELY_EVERY = 4
SAVE_EVERY = 1000


class ReviewSession:
    """Methods may be called from any thread."""

    def __init__(self, folder: Path, file_finder: BaseFileFinder):
        self.folder = folder
        self._lock = threading.RLock()
        self._save_lock = threading.Lock()
        self._store = SelectionStore(folder)
        self._cache = FeatureCache(folder)

        moved_to = self._store.moved_to()
        photos = []
        for path in file_finder.find(folder, PICTURE_EXTENSIONS):
            relative = path.relative_to(folder)
            if relative.parts[0] == REVIEW_DIR or relative.as_posix() in moved_to:
                continue
            try:
                stat = path.stat()
            except OSError:
                continue
            photos.append(Photo(relative.as_posix(), path, stat.st_size, int(stat.st_mtime)))
        # Shuffled the same way each time. Photos are shown and read in this order, so
        # the ones read so far are a fair sample to estimate the whole folder from.
        photos.sort(key=lambda p: (zlib.crc32(p.key.encode("utf-8", "replace")), p.key))
        self._photos = {p.key: p for p in photos}

        self._choices: dict[str, Choice] = {}
        for photo in photos:
            choice = self._store.choice_for(photo)
            if choice:
                self._choices[photo.key] = choice
        # Photos in the order they were reviewed, for going back.
        self._history = [key for key in self._store.keys() if key in self._choices]
        self._position = len(self._history)  # one past the end means a new photo

        removed = self._store.removed_choices()
        self._removed = {k: c for k, c in removed.items() if k not in self._photos}
        self._rows = {
            key: row for key, row in self._cache.load().items()
            if key in self._removed
            or (key in self._photos and FeatureCache.matches(row, self._photos[key]))
        }
        self._chances: dict[str, float] = {}
        self._current: Photo | None = None
        self._upcoming: Photo | None = None
        self._random = random.Random()
        self._turns: list[bool] = []  # for the next few photos: show an unlikely one?
        self._advance()

    # ── Looking through photos ─────────────────────────────────

    @property
    def current(self) -> Photo | None:
        """The photo to show, or None when every photo has a choice."""
        return self._current

    @property
    def upcoming(self) -> Photo | None:
        """The photo that most likely comes next, so that it can be loaded early."""
        return self._upcoming

    @property
    def can_go_back(self) -> bool:
        return self._position > 0

    def choice_of(self, photo: Photo) -> Choice | None:
        return self._choices.get(photo.key)

    def looks_rejected(self, photo: Photo) -> bool:
        return self._chances.get(photo.key, 0.0) >= LIKELY

    def choose(self, choice: Choice) -> None:
        """Save the choice for the current photo and go on to the next one."""
        with self._lock:
            photo = self._current
            if photo is None:
                return
            self._store.set_choice(photo, choice)
            self._choices[photo.key] = choice
            if self._position == len(self._history):
                self._history.append(photo.key)
            self._position += 1
            self._advance()

    def mark(self, photo: Photo, choice: Choice | None) -> None:
        """Save a choice for any photo, as the gallery does. None takes the choice back."""
        with self._lock:
            if photo.key not in self._photos or self._choices.get(photo.key) is choice:
                return
            self._store.set_choice(photo, choice)
            at_new_photo = self._position == len(self._history)
            if choice is None:
                del self._choices[photo.key]
                index = self._history.index(photo.key)
                del self._history[index]
                if index < self._position:
                    self._position -= 1
            else:
                if photo.key not in self._choices:
                    self._history.append(photo.key)
                    if at_new_photo:
                        self._position += 1
                self._choices[photo.key] = choice
            waiting = self._current and self._current.key not in self._choices
            if not (at_new_photo and waiting):
                self._advance()

    def ranked(self) -> list[tuple[Photo, float | None]]:
        """Photos without a choice, likeliest reject first, each with its chance.

        Photos with no chance yet come last.
        """
        with self._lock:
            photos = [(p, self._chances.get(key)) for key, p in self._photos.items()
                      if key not in self._choices]
        return sorted(photos, key=lambda item: -1.0 if item[1] is None else item[1], reverse=True)

    def chosen(self, choice: Choice) -> list[Photo]:
        """Photos with this choice, the newest first."""
        with self._lock:
            return [self._photos[key] for key in reversed(self._history)
                    if self._choices[key] is choice]

    def type_of(self, photo: Photo) -> PictureType | None:
        """What kind of picture it looks like, or None if it was not read yet."""
        row = self._rows.get(photo.key)
        return picture_type(row[2]) if row else None

    def metadata(self) -> tuple[list[Photo], np.ndarray]:
        """The photos read so far, and a row with each one's metadata numbers."""
        with self._lock:
            photos = [photo for key, photo in self._photos.items() if key in self._rows]
            rows = [self._rows[photo.key][2][METADATA] for photo in photos]
        return photos, np.array(rows)

    def back(self) -> None:
        """Return to the photo reviewed before this one. Its choice stays until changed."""
        with self._lock:
            if self._position == 0:
                return
            if self._position == len(self._history):
                self._upcoming = self._current
            self._position -= 1
            self._current = self._photos[self._history[self._position]]

    def _advance(self) -> None:
        if self._position < len(self._history):
            self._current = self._photos[self._history[self._position]]
            return
        upcoming = self._upcoming
        if upcoming is None or upcoming.key in self._choices or upcoming.key not in self._photos:
            upcoming = self._pick(None)
        self._current = upcoming
        self._upcoming = self._pick(upcoming)

    def _pick(self, exclude: Photo | None) -> Photo | None:
        """Choose a photo without a choice: mostly the likeliest reject, sometimes an
        unlikely one."""
        waiting = [key for key in self._photos
                   if key not in self._choices and (exclude is None or key != exclude.key)]
        if not waiting:
            return None
        if not self._chances:
            return self._photos[waiting[0]]
        if not self._turns:
            self._turns = [True] + [False] * (UNLIKELY_EVERY - 1)
            self._random.shuffle(self._turns)
        if self._turns.pop():
            judged = sorted((key for key in waiting if key in self._chances),
                            key=self._chances.__getitem__)
            unlikely = [key for key in judged[:len(judged) // 2 + 1]
                        if self._chances[key] < LIKELY]
            if unlikely:
                return self._photos[self._random.choice(unlikely)]
        return self._photos[max(waiting, key=lambda key: self._chances.get(key, 0.0))]

    # ── Learning ───────────────────────────────────────────────

    def scan(self, cancel: threading.Event, on_scanned: Callable[[], None] = lambda: None) -> None:
        """Read every photo that was not read before. Blocks until done or cancelled."""
        with self._lock:
            waiting = iter([p for p in self._photos.values() if p.key not in self._rows])
        workers = default_read_workers()
        unsaved = 0
        try:
            with ThreadPoolExecutor(workers, thread_name_prefix="review") as pool:
                queued = deque((p, pool.submit(describe, p)) for p in islice(waiting, workers * 2))
                while queued:
                    photo, future = queued.popleft()
                    row = future.result()
                    with self._lock:
                        if photo.key in self._photos or photo.key in self._removed:
                            self._rows[photo.key] = (photo.size, photo.mtime, row)
                    unsaved += 1
                    if unsaved >= SAVE_EVERY:
                        self.save_scan()
                        unsaved = 0
                    on_scanned()
                    if cancel.is_set():
                        continue  # finish what was started, queue nothing more
                    for photo in islice(waiting, 1):
                        queued.append((photo, pool.submit(describe, photo)))
        finally:
            if unsaved:
                self.save_scan()

    def save_scan(self) -> None:
        with self._lock:
            rows = dict(self._rows)
        try:
            with self._save_lock:
                self._cache.save(rows)
        except OSError as e:
            logger.warning("Could not save photo features: %s", e)

    def learn(self) -> None:
        """Work out again which photos look like rejects, using every choice so far."""
        with self._lock:
            keys = list(self._rows)
            rows = [self._rows[key][2] for key in keys]
            choices = {key: choice for key, choice in {**self._removed, **self._choices}.items()
                       if choice is not Choice.skip}
        marked = [i for i, key in enumerate(keys) if key in choices]
        rejected = np.array([choices[keys[i]] is Choice.reject for i in marked], dtype=bool)
        kinds = (int(rejected.sum()), int((~rejected).sum()))
        if sum(kinds) < MIN_CHOICES or min(kinds) < MIN_OF_EACH:
            chances = {}
        else:
            values = reject_chances(np.stack(rows), np.array(marked), rejected)
            chances = dict(zip(keys, values.tolist()))
        with self._lock:
            self._chances = chances

    def summary(self) -> ReviewSummary:
        with self._lock:
            rejects = [self._photos[k] for k, c in self._choices.items() if c is Choice.reject]
            rejected_bytes = sum(p.size for p in rejects)
            estimated = estimated_bytes = None
            scanned = sum(1 for key in self._photos if key in self._rows)

            if self._chances:
                open_photos = [p for p in self._photos.values() if p.key not in self._choices]
                judged = [p for p in open_photos if p.key in self._chances]
                likely = [p for p in judged if self._chances[p.key] >= LIKELY]
                # Photos not read yet are assumed to be like the ones that were.
                scale = len(open_photos) / len(judged) if judged else 1
                estimated = len(rejects) + round(len(likely) * scale)
                estimated_bytes = rejected_bytes + round(sum(p.size for p in likely) * scale)

            skipped = sum(1 for choice in self._choices.values() if choice is Choice.skip)
            return ReviewSummary(len(self._photos), len(self._choices), scanned, skipped,
                                 len(rejects), rejected_bytes, estimated, estimated_bytes)

    # ── Rejected photos ────────────────────────────────────────

    def rejected_photos(self) -> list[Photo]:
        with self._lock:
            return [self._photos[key] for key in self._history
                    if self._choices[key] is Choice.reject]

    def move_rejected(self, target: Path,
                      on_progress: Callable[[int], None] = lambda _: None) -> tuple[int, list[str]]:
        """Move rejected photos to target, keeping their subfolders. Nothing is overwritten."""
        folder, target = self.folder.resolve(), target.resolve()
        if target == folder:
            raise ValueError("Choose a different folder from the one being reviewed.")

        def move(photo: Photo) -> str | None:
            dest = target / photo.key
            number = 1
            while dest.exists():
                dest = (target / photo.key).with_stem(f"{photo.path.stem} ({number})")
                number += 1
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(photo.path), str(dest))
            return dest.relative_to(folder).as_posix() if dest.is_relative_to(folder) else None

        return self._remove("moved", move, on_progress)

    def delete_rejected(self,
                        on_progress: Callable[[int], None] = lambda _: None) -> tuple[int, list[str]]:
        """Permanently delete rejected photos."""
        return self._remove("deleted", lambda photo: photo.path.unlink(), on_progress)

    def _remove(self, how: str, action, on_progress) -> tuple[int, list[str]]:
        """Run action on each rejected photo. Returns how many worked, and the problems."""
        done, problems = 0, []
        for photo in self.rejected_photos():
            try:
                stat = photo.path.stat()
                if stat.st_size != photo.size or abs(int(stat.st_mtime) - photo.mtime) > 2:
                    problems.append(f"{photo.key}: changed since it was reviewed, left in place")
                    continue
                moved_to = action(photo)
                with self._lock:
                    self._forget(photo)
                    self._store.set_removed(photo, how, moved_to)
                done += 1
            except OSError as e:
                logger.error("Could not remove %s: %s", photo.path, e)
                problems.append(f"{photo.key}: {e.strerror or e}")
            on_progress(done)
        with self._lock:
            shown = self._current
            if shown and shown.key in self._photos and shown.key not in self._choices:
                self._upcoming = shown  # stay on the photo that was waiting for a choice
            self._position = len(self._history)
            self._advance()
        return done, problems

    def _forget(self, photo: Photo) -> None:
        del self._photos[photo.key]
        del self._choices[photo.key]
        self._history.remove(photo.key)
        self._removed[photo.key] = Choice.reject
