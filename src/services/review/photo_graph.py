"""Links photos with similar metadata, and places linked photos near each other."""

from dataclasses import dataclass

import numpy as np

from ...models.review import Photo, PictureType

LINKS_PER_PHOTO = 4
CHUNK = 256
ROUNDS = 200
PUSH, MIDDLE, PULL = 2.0, 0.3, 0.8


@dataclass(frozen=True)
class Nodes:
    """Places between 0 and 1, and links as pairs of node numbers."""
    spots: np.ndarray
    links: np.ndarray


@dataclass(frozen=True)
class PhotoGraph:
    photos: list[Photo]
    nodes: Nodes
    groups: list[tuple[PictureType, str]]  # the picture type and the first folder
    group_of: np.ndarray  # for each photo
    group_nodes: Nodes
    links_between: np.ndarray  # for each link of two groups: how many of their photos are linked


def build_graph(photos: list[Photo], types: list[PictureType],
                metadata: np.ndarray) -> PhotoGraph:
    scaled = _one_scale(metadata)
    links = link_similar(scaled)
    names = [(kind, photo.key.rpartition("/")[0].split("/")[0])
             for photo, kind in zip(photos, types)]
    groups = list(dict.fromkeys(names))
    number = {name: i for i, name in enumerate(groups)}
    group_of = np.array([number[name] for name in names], dtype=int)
    between = np.sort(group_of[links], axis=1)
    between, counts = np.unique(between[between[:, 0] != between[:, 1]], axis=0,
                                return_counts=True)
    return PhotoGraph(photos, Nodes(place(_overview(scaled), links), links), groups, group_of,
                      Nodes(place(np.random.default_rng(0).random((len(groups), 2)), between, counts),
                            between), counts)


def _one_scale(metadata: np.ndarray) -> np.ndarray:
    spread = metadata.std(axis=0)
    return np.clip((metadata - metadata.mean(axis=0)) / np.where(spread > 1e-6, spread, 1), -3, 3)


def _overview(scaled: np.ndarray) -> np.ndarray:
    """A first position for each row: the two directions in which the rows differ most.

    From random positions, thousands of photos would not find their way to similar ones.
    """
    _, directions = np.linalg.eigh(np.atleast_2d(scaled.T @ scaled))
    spots = scaled @ directions[:, -2:]
    return 0.5 + spots / (2 * np.abs(spots).max() + 1e-9)


def link_similar(scaled: np.ndarray) -> np.ndarray:
    """Pairs of places in the list: each photo with the few that have the closest metadata."""
    count = min(LINKS_PER_PHOTO, len(scaled) - 1)
    if count < 1:
        return np.empty((0, 2), dtype=int)
    length = (scaled ** 2).sum(axis=1)
    pairs = []
    for start in range(0, len(scaled), CHUNK):
        part = np.arange(start, min(start + CHUNK, len(scaled)))
        distance = length[part, None] + length - 2 * scaled[part] @ scaled.T
        distance[np.arange(len(part)), part] = np.inf  # not to itself
        nearest = np.argpartition(distance, count - 1, axis=1)[:, :count]
        pairs.append(np.column_stack([np.repeat(part, count), nearest.ravel()]))
    return np.unique(np.sort(np.concatenate(pairs), axis=1), axis=0)


def _push_kernel(cells: int) -> np.ndarray:
    """How a node in one cell pushes a node in another: away, and weaker with the distance."""
    step = np.fft.fftfreq(2 * cells, 1 / (2 * cells))
    right, down = np.meshgrid(step, step, indexing="ij")
    return np.fft.rfft2(np.stack([right, down]) / (right ** 2 + down ** 2 + 1))


def place(spots: np.ndarray, links: np.ndarray,
          strength: np.ndarray | float = 1.0) -> np.ndarray:
    """A position between 0 and 1 for each node, across and down, from a first guess.

    Links pull together, all nodes push each other away, and a weak pull to the middle
    keeps separate parts from drifting off. The same input always gives the same picture.
    The pushes are worked out once for each cell of a grid, not for each pair of nodes, so
    the time grows with the number of nodes and not with its square.
    """
    random = np.random.default_rng(0)
    count = len(spots)
    cells = 128 if count < 5000 else 256  # finer for many, to tell neighbors apart
    kernel = _push_kernel(cells)
    # Nodes on one spot would never part.
    spots = np.clip(spots + random.normal(0, 0.02, spots.shape), 0, 1)
    first, second = links.T
    ends = np.concatenate([first, second])
    pull = np.broadcast_to(strength, len(links))
    # A node with many links would otherwise be thrown about.
    degree = np.maximum(np.bincount(ends, np.tile(pull, 2), count), 1e-9)
    for step in range(ROUNDS):
        cell = np.minimum((spots * cells).astype(int), cells - 1).T
        crowd = np.zeros((2 * cells, 2 * cells))
        np.add.at(crowd, tuple(cell), 1)
        push = np.fft.irfft2(np.fft.rfft2(crowd) * kernel)[:, cell[0], cell[1]].T
        move = PUSH * 128 / cells / count * push + MIDDLE * (0.5 - spots)
        gap = (spots[second] - spots[first]) * pull[:, None]
        for axis in range(2):
            along = np.concatenate([gap[:, axis], -gap[:, axis]])
            move[:, axis] += PULL * np.bincount(ends, along, count) / degree
        # Smaller steps towards the end let the picture settle.
        longest = 0.1 * (1 - step / ROUNDS)
        length = np.maximum(np.linalg.norm(move, axis=1, keepdims=True), 1e-9)
        spots = np.clip(spots + move * np.minimum(1, longest / length), 0, 1)
    # Nodes in one cell do not push each other, so some lie exactly on top of another.
    spots += random.uniform(-1, 1, spots.shape) / cells
    low, high = spots.min(axis=0), spots.max(axis=0)
    return (spots - low) / np.maximum(high - low, 1e-9)


def spread_out(centers: np.ndarray, radii: np.ndarray, size: np.ndarray) -> np.ndarray:
    """Move circles apart until few overlap, and keep them inside an area of this size."""
    random = np.random.default_rng(0)
    needed = radii[:, None] + radii
    for _ in range(60):
        # Two circles pressed into the same corner need a nudge to have a way apart.
        centers = centers + random.normal(0, 0.3, centers.shape)
        apart = centers[:, None] - centers
        distance = np.maximum(np.linalg.norm(apart, axis=2), 1e-6)
        overlap = np.maximum(needed - distance, 0)
        np.fill_diagonal(overlap, 0)
        centers += (apart * (overlap / distance)[:, :, None]).sum(axis=1) * 0.4
        centers = np.clip(centers, radii[:, None], np.maximum(size - radii[:, None], radii[:, None]))
    return centers
