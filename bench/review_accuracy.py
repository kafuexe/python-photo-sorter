"""How often reject guesses agree with the choices already made in a folder.

Reads the photos and choices of the folder and changes nothing.
Usage: python bench/review_accuracy.py <output folder>
"""
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from src.models.review import Choice, Photo, PictureType
from src.services.review.photo_features import BLUR, COMPARED_COUNT, TYPE, describe
from src.services.review.reject_model import chances_unseen
from src.services.review.selection_store import SelectionStore
from src.services.review.similar_shots import group_similar

PARTS = 5


def main(folder: Path) -> None:
    store = SelectionStore(folder)
    photos, rejected = [], []
    for key in store.keys():
        path = folder / key
        if not path.exists():
            continue
        stat = path.stat()
        photo = Photo(key, path, stat.st_size, int(stat.st_mtime))
        choice = store.choice_for(photo)
        if choice in (Choice.keep, Choice.reject) and store.teaches(key):
            photos.append(photo)
            rejected.append(choice is Choice.reject)
    rejected = np.array(rejected, dtype=bool)
    print(f"{rejected.sum()} rejected, {(~rejected).sum()} kept")
    with ThreadPoolExecutor(4) as pool:
        rows = np.stack(list(pool.map(describe, photos)))

    groups = group_similar(rows)
    print(f"{len(groups)} groups of similar shots, {sum(map(len, groups))} photos in them")
    kinds = list(PictureType)
    for kind in kinds:
        of_kind = rows[:, TYPE][:, kinds.index(kind)] > 0
        print(f"  {kind.value}: {of_kind.sum()}, {rejected[of_kind].sum()} of them rejected")

    without_blur = rows[:, :COMPARED_COUNT].copy()
    without_blur[:, BLUR.start:BLUR.stop + 1] = 0  # and the strength of the edges
    types = without_blur[:, TYPE]
    types[:, kinds.index(PictureType.other)] += types[:, kinds.index(PictureType.pocket)]
    types[:, kinds.index(PictureType.pocket)] = 0
    for name, used in (("without blur", without_blur), ("with blur", rows[:, :COMPARED_COUNT])):
        results = []
        for seed in range(10):  # the result depends a little on how photos are split
            part = np.random.default_rng(seed).integers(0, PARTS, len(rows))
            for group in groups:
                part[group] = part[group[0]]
            guessed = chances_unseen(used, np.arange(len(rows)), rejected, part) >= 0.5
            results.append([(guessed == rejected).mean(), guessed[rejected].mean(),
                            guessed[~rejected].mean()])
        right, found, wrong = np.mean(results, axis=0)
        print(f"{name}: {right:.1%} right, finds {found:.1%} of rejects,"
              f" takes {wrong:.1%} of kept photos for rejects")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
