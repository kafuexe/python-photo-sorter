"""Experiment: does reading metadata on several threads help?

Each trial generates its own library, so its first read is a true first read,
then reads it again for the repeat-run figure. src/ is not changed.

    python bench/parallel_read.py
"""
import shutil
import time
from concurrent.futures import ThreadPoolExecutor

import sort_photos as bench

COUNT = 4000
WORKERS = [1, 4, 8, 16]
ROUNDS = 2


def read_all(extractor, files, workers):
    start = time.perf_counter()
    if workers == 1:
        results = [extractor.extract(f) for f in files]
    else:
        with ThreadPoolExecutor(workers) as pool:
            results = list(pool.map(extractor.extract, files))
    return results, time.perf_counter() - start


def main():
    extractor = bench.build_service()._extractor
    for round_no in range(ROUNDS):
        # Reverse every other round so drift does not favour one setting.
        for workers in WORKERS if round_no % 2 == 0 else WORKERS[::-1]:
            bench.LIBRARY = bench.ROOT / f"trial-{round_no}-{workers}"
            bench.generate(COUNT)
            files = sorted(bench.LIBRARY.iterdir())
            first, t_first = read_all(extractor, files, workers)
            again, t_again = read_all(extractor, files, workers)
            # Undated files fall back to file times, which are stable per file.
            sequential, _ = read_all(extractor, files, 1)
            assert first == again == sequential, "threaded results differ"
            print(f"RESULT round={round_no} workers={workers:2d} "
                  f"first={t_first:6.2f}s repeat={t_again:6.2f}s", flush=True)
            shutil.rmtree(bench.LIBRARY)


if __name__ == "__main__":
    main()
