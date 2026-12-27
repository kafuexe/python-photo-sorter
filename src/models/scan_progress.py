from dataclasses import dataclass


@dataclass(frozen=True)
class ScanProgress:
    """How far the search for files is."""
    files: int = 0          # found so far
    folders: int = 0        # searched so far
    total_folders: float = 1  # estimate, see ScanEstimate
    source: int = 1         # number of the source being searched, from 1

    @property
    def fraction(self) -> float:
        return min(1.0, self.folders / self.total_folders)

    def seconds_left(self, elapsed: float) -> float | None:
        """None until there is something to base it on."""
        if not self.folders:
            return None
        return elapsed / self.folders * max(0.0, self.total_folders - self.folders)


class ScanEstimate:
    """Estimates how many folders there are in all the sources together.

    A source counts for the folders it had at the last scan. For a new one the folders
    listed so far tell how much is left, and a source not started yet is taken to be as
    large as the others are on average.
    """

    def __init__(self, sources: list[str], known: dict[str, int]):
        self._sources = sources
        self._known = known

    def total(self, source: int, folders_before: int, folders: int, fraction: float) -> float:
        """source counts from 1; folders and fraction are how far the search of it is."""
        current = folders / fraction if fraction else 1
        last = self._known.get(self._sources[source - 1], 0)
        if fraction < 1 and last > folders:
            current = last
        so_far = folders_before + current
        average = so_far / source
        return so_far + sum(self._known.get(s, average) for s in self._sources[source:])
