"""Time ways to list a folder. Only reads names: python -m bench.list_files FOLDER [SECONDS]

Each way runs twice, in turn, since the system remembers folders it has just listed.
A way that takes longer than SECONDS (60 when left out) is stopped.
"""
import os
import queue
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from src.utils.list_files import list_files

SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".heic", ".mp4", ".mov", ".avi"}


def with_rglob(root, is_late):
    for path in root.rglob("*"):
        if is_late():
            return
        if path.is_file() and path.suffix.lower() in SUFFIXES:
            yield path


def with_scandir(root, is_late):
    return list_files(root, SUFFIXES, is_late)


def with_threads(count):
    def list_one(folder):
        folders, files = [], []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        if not entry.is_junction():
                            folders.append(entry.path)
                    elif os.path.splitext(entry.name)[1].lower() in SUFFIXES:
                        files.append(entry.path)
        except OSError:
            pass
        return folders, files

    def run(root, is_late):
        done = queue.SimpleQueue()
        with ThreadPoolExecutor(count) as pool:
            def submit(folder):
                pool.submit(lambda: done.put(list_one(folder)))
            submit(str(root))
            waiting = 1
            while waiting and not is_late():
                folders, files = done.get()
                waiting += len(folders) - 1
                for folder in folders:
                    submit(folder)
                yield from files
            pool.shutdown(cancel_futures=True)
    return run


WAYS = {"rglob": with_rglob, "scandir": with_scandir,
        "4 threads": with_threads(4), "16 threads": with_threads(16)}


def main():
    root = Path(sys.argv[1])
    limit = float(sys.argv[2]) if len(sys.argv) > 2 else 60
    for _ in range(2):
        for name, way in WAYS.items():
            late = threading.Event()
            timer = threading.Timer(limit, late.set)
            timer.start()
            started = time.perf_counter()
            found = sum(1 for _ in way(root, late.is_set))
            seconds = time.perf_counter() - started
            timer.cancel()
            print(f"{name:10}  {seconds:7.2f}s  {found:,} files{'  (stopped)' if late.is_set() else ''}")


if __name__ == "__main__":
    main()
