from dataclasses import dataclass
from enum import Enum
from pathlib import Path


class Choice(Enum):
    keep = "keep"
    reject = "reject"
    skip = "skip"  # no opinion: not shown again, and nothing is learned from it


class PictureType(Enum):
    """What kind of picture it is; the value is how the window names it."""
    dark = "Dark or blank"
    screenshot = "Screenshot"
    document = "Document"
    message = "From a messaging app"
    camera = "Camera photo"
    other = "Other picture"


@dataclass(frozen=True)
class Photo:
    """A picture under the reviewed folder. key is its path relative to that folder."""
    key: str
    path: Path
    size: int
    mtime: int


@dataclass(frozen=True)
class ReviewSummary:
    total: int
    reviewed: int
    scanned: int
    skipped: int
    rejected: int
    rejected_bytes: int
    # Marked rejects plus the photos predicted to be rejected; None until there is enough to go on.
    estimated: int | None
    estimated_bytes: int | None
