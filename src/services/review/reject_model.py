"""Learns from the photos already marked which of the others would be rejected."""

import numpy as np

from .photo_features import PICTURE_COUNT

NEIGHBOURS = 5
PICTURE_WEIGHT = 0.7
RIDGE = 3.0
CHUNK = 4096


def _prepare(features: np.ndarray) -> np.ndarray:
    """Put every number on one scale, and let looks count for more than metadata."""
    spread = features.std(axis=0)
    scaled = (features - features.mean(axis=0)) / np.where(spread > 1e-6, spread, 1)
    scaled = np.clip(scaled, -3, 3)
    looks = 1 + PICTURE_COUNT
    scaled[:, :looks] *= np.sqrt(PICTURE_WEIGHT / looks)
    scaled[:, looks:] *= np.sqrt((1 - PICTURE_WEIGHT) / (features.shape[1] - looks))
    return scaled


def _logistic(known: np.ndarray, rejected: np.ndarray, everything: np.ndarray) -> np.ndarray:
    """What rejected photos have in common: one weight for each number."""
    # The scaled rows are about 1 long, so stretch them to give the ridge its usual meaning.
    stretch = np.sqrt(known.shape[1])
    design = np.hstack([known * stretch, np.ones((len(known), 1))]).astype(np.float64)
    ridge = np.full(design.shape[1], RIDGE)
    ridge[-1] = 1e-3
    weights = np.zeros(design.shape[1])
    for _ in range(12):
        chance = 1 / (1 + np.exp(-np.clip(design @ weights, -30, 30)))
        gradient = design.T @ (chance - rejected) + ridge * weights
        curve = (design * (chance * (1 - chance))[:, None]).T @ design + np.diag(ridge)
        step = np.linalg.solve(curve, gradient)
        weights -= step
        if np.abs(step).max() < 1e-4:
            break
    score = everything @ (weights[:-1] * stretch) + weights[-1]
    return 1 / (1 + np.exp(-np.clip(score, -30, 30)))


def _nearest(known: np.ndarray, rejected: np.ndarray, everything: np.ndarray) -> np.ndarray:
    """How many of the most similar marked photos were rejected.

    This catches separate kinds of rejects, such as black photos and documents,
    that no single set of weights describes.
    """
    count = min(NEIGHBOURS, len(known))
    known_length = (known ** 2).sum(axis=1)
    result = np.empty(len(everything))
    for start in range(0, len(everything), CHUNK):
        part = everything[start:start + CHUNK]
        distance = (part ** 2).sum(axis=1)[:, None] + known_length - 2 * part @ known.T
        nearest = np.argpartition(distance, count - 1, axis=1)[:, :count]
        closeness = 1 / (np.maximum(np.take_along_axis(distance, nearest, axis=1), 0) + 0.05)
        result[start:start + CHUNK] = (
            (closeness * rejected[nearest]).sum(axis=1) / closeness.sum(axis=1))
    return result


def reject_chances(features: np.ndarray, marked: np.ndarray, rejected: np.ndarray) -> np.ndarray:
    """The chance, 0 to 1, that each photo would be rejected.

    features: one row per photo. marked: rows that have a choice.
    rejected: for each of those rows, 1 if it was rejected, else 0.
    """
    scaled = _prepare(features)
    known = scaled[marked]
    rejected = rejected.astype(np.float64)
    return (_logistic(known, rejected, scaled) + _nearest(known, rejected, scaled)) / 2
