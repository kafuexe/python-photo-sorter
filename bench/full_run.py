"""Full copy runs, one reader thread against the default, on fresh libraries.

    python bench/full_run.py            # all cores
    python bench/full_run.py --cores 2  # pin to 2 logical cores, as a weak CPU
"""
import argparse
import ctypes
import os
import shutil

import sort_photos as bench
from src.models.processing_config import ProcessingConfig
from src.services.processing_service import default_read_workers

COUNT = 4000


def pin(cores):
    """Restrict this process to the first `cores` logical processors."""
    if os.name == "nt":
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = ctypes.c_void_p
        kernel32.SetProcessAffinityMask.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        assert kernel32.SetProcessAffinityMask(kernel32.GetCurrentProcess(), (1 << cores) - 1)
    else:
        os.sched_setaffinity(0, range(cores))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cores", type=int)
    args = parser.parse_args()
    if args.cores:
        pin(args.cores)
        os.cpu_count = lambda: args.cores  # so the default is chosen as on such a PC

    settings = [1, default_read_workers()]
    for round_no, order in enumerate((settings, settings[::-1])):
        for workers in order:
            name = f"full-{round_no}-{workers}"
            bench.LIBRARY, output = bench.ROOT / name, bench.ROOT / f"{name}-out"
            shutil.rmtree(output, ignore_errors=True)
            bench.generate(COUNT)
            service = bench.build_service()
            service._read_workers = workers
            config = ProcessingConfig(bench.LIBRARY, output, selected_extensions=["jpg"])
            for label in ("first", "repeat"):
                shutil.rmtree(output, ignore_errors=True)
                results, stats = service.process(config)
                assert len(results) == COUNT and not any(r.error for r in results)
                print(f"RESULT cores={args.cores or os.cpu_count()} workers={workers} "
                      f"{label}={stats.total:.2f}s read-wait={stats.extract:.2f}s", flush=True)
            shutil.rmtree(bench.LIBRARY)
            shutil.rmtree(output)


if __name__ == "__main__":
    main()
