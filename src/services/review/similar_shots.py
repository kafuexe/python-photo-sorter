"""Finds photos that show the same thing: copies, bursts, and retakes."""

import numpy as np

from .photo_features import BLUR, HUES, METADATA, PRINT, TAKEN, TYPE, WORDY_TYPES

SAME = 0.95  # how alike two prints must be, from 0 to 1
SAME_IN_BURST = 0.8  # enough for photos taken within seconds of each other
SAME_PAGE = 0.99  # pages of text all look alike when tiny
BURST_SECONDS = 10
OTHER_COLORS = 0.15  # prints have no color, so photos may not differ in it by this much
CHUNK = 1024
LOG_PIXELS, TALL = METADATA.start + 1, METADATA.start + 4


def group_similar(rows: np.ndarray) -> list[np.ndarray]:
    """Groups of two or more similar photos, as places in rows. No photo is in two groups.

    Every photo in a group is similar to one and the same photo, so that a long series
    of small changes does not end up as one group.
    """
    places = np.flatnonzero(rows[:, PRINT].any(axis=1))
    rows = rows[places]
    prints, hues, tall = rows[:, PRINT], rows[:, HUES], rows[:, TALL]
    day, second = rows[:, TAKEN].T
    wordy = rows[:, TYPE][:, WORDY_TYPES].any(axis=1)

    alike: list[np.ndarray] = []
    for start in range(0, len(rows), CHUNK):
        part = slice(start, start + CHUNK)
        likeness = prints[part] @ prints.T
        burst = ((day[part, None] > 0) & (day[part, None] == day)
                 & (np.abs(second[part, None] - second) <= BURST_SECONDS))
        needed = np.where(burst, SAME_IN_BURST, SAME)
        needed = np.where(wordy[part, None] | wordy, SAME_PAGE, needed)
        for photo, found in enumerate((likeness > needed) & (tall[part, None] == tall), start):
            others = np.flatnonzero(found)
            differs = np.abs(hues[others] - hues[photo]).sum(axis=1)
            alike.append(others[differs < OTHER_COLORS])

    free = np.ones(len(rows), dtype=bool)
    groups = []
    for middle in sorted(range(len(rows)), key=lambda i: len(alike[i]), reverse=True):
        if free[middle]:
            group = alike[middle][free[alike[middle]]]
            free[group] = False
            if len(group) > 1:
                groups.append(places[group])
    return groups


def sharpest(rows: np.ndarray) -> int:
    """The place of the best of several similar photos: the sharpest of the large ones."""
    pixels = rows[:, LOG_PIXELS]
    small = pixels < pixels.max() - 0.25  # a copy with fewer pixels, such as a sent one
    blur = rows[:, BLUR].sum(axis=1).round(3)
    # Between equally sharp copies, the largest file has lost the least.
    return int(np.lexsort((-rows[:, METADATA.start], blur, small))[0])
