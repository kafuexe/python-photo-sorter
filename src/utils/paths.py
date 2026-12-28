from pathlib import Path


def distinct_folders(folders: list[Path]) -> list[Path]:
    """Drop folders already covered by another one in the list, keeping the order.

    A repeated folder, or one inside another listed folder, would otherwise have
    its files handled twice, because folders are searched recursively.
    """
    resolved = [Path(f).resolve() for f in folders]
    kept = []
    for i, folder in enumerate(resolved):
        repeated = folder in resolved[:i]
        nested = any(other in folder.parents for other in resolved)
        if not repeated and not nested:
            kept.append(Path(folders[i]))
    return kept
