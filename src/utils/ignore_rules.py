"""Decide which files to leave alone, from a list of regular expressions."""
import re
from pathlib import Path


def _compile(pattern: str) -> re.Pattern:
    try:
        return re.compile(pattern, re.IGNORECASE)
    except (re.error, OverflowError) as e:
        raise ValueError(f"Invalid pattern {pattern!r}: {e}") from e


def pattern_problem(pattern: str) -> str | None:
    """Why this is not a valid regular expression, or None if it is one."""
    try:
        _compile(pattern)
    except ValueError as e:
        return str(e.__cause__)
    return None


class IgnoreRules:
    """Matches files that fit any of the patterns. Blank patterns are left out.

    A pattern is searched for in the file name. One that contains a slash is searched
    for in the path below the source folder instead, written with forward slashes.
    Raises ValueError for an invalid pattern, so that no file is sorted by mistake.
    """

    def __init__(self, patterns: list[str]):
        used = [p for p in patterns if p.strip()]
        self._name_rules = [_compile(p) for p in used if "/" not in p]
        self._path_rules = [_compile(p) for p in used if "/" in p]

    def matches(self, file_path: Path, root: Path) -> bool:
        if any(rule.search(file_path.name) for rule in self._name_rules):
            return True
        if not self._path_rules:
            return False
        relative = file_path.relative_to(root).as_posix()
        return any(rule.search(relative) for rule in self._path_rules)
