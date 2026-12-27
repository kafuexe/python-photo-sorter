"""Saves photo descriptions in the reviewed folder, so each photo is read only once."""

import json
import logging
import os
from pathlib import Path

import numpy as np

from ...models.review import Photo
from .photo_features import FEATURE_COUNT, FEATURES_VERSION
from .selection_store import REVIEW_DIR

logger = logging.getLogger(__name__)

CACHE_FILE = "photo_features.npz"


class FeatureCache:
    def __init__(self, folder: Path):
        self._path = folder / REVIEW_DIR / CACHE_FILE

    def load(self) -> dict[str, tuple[int, int, np.ndarray]]:
        """Return {key: (size, mtime, features)}, or nothing if it is missing or outdated."""
        try:
            with np.load(self._path, allow_pickle=False) as data:
                features = data["features"]
                if int(data["version"]) != FEATURES_VERSION or features.shape[1] != FEATURE_COUNT:
                    return {}
                keys = json.loads(data["keys"].tobytes())
                stamps = data["stamps"].tolist()
        except FileNotFoundError:
            return {}
        except Exception as e:  # only a cache: a damaged one is rebuilt
            logger.warning("Ignoring unreadable %s: %s", self._path, e)
            return {}
        return {key: (size, mtime, row)
                for key, (size, mtime), row in zip(keys, stamps, features)}

    def save(self, rows: dict[str, tuple[int, int, np.ndarray]]) -> None:
        if not rows:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        temp = self._path.with_suffix(".tmp")
        with open(temp, "wb") as f:
            np.savez(
                f,
                version=FEATURES_VERSION,
                keys=np.frombuffer(json.dumps(list(rows)).encode(), dtype=np.uint8),
                stamps=np.array([(size, mtime) for size, mtime, _ in rows.values()],
                                dtype=np.int64),
                features=np.stack([row for _, _, row in rows.values()]),
            )
        os.replace(temp, self._path)

    @staticmethod
    def matches(row: tuple[int, int, np.ndarray], photo: Photo) -> bool:
        return row[0] == photo.size and abs(row[1] - photo.mtime) <= 2
