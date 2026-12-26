from pathlib import Path

import pytest

from src.utils.ignore_rules import IgnoreRules, pattern_problem

ROOT = Path("photos")


def ignored(patterns, relative):
    return IgnoreRules(patterns).matches(ROOT / relative, ROOT)


@pytest.mark.parametrize("pattern, relative, expected", [
    ("^IMG_", "IMG_1.jpg", True),
    ("^IMG_", "trip/IMG_1.jpg", True),       # ^ is the start of the name, in any folder
    ("^IMG_", "MY_IMG_1.jpg", False),
    (r"\(\d+\)\.jpg$", "beach (2).jpg", True),
    ("screenshot", "Screenshot_1.png", True),  # case does not matter
    ("trip", "trip/a.jpg", False),           # without a slash, folders are not looked at
    ("trip/", "2024/Trip/a.jpg", True),      # with one, they are
    ("^trip/", "2024/trip/a.jpg", False),
    ("^(?!IMG)", "trip/IMG_1.jpg", False),   # "everything except" works in subfolders
    ("photos/", "a.jpg", False),             # the source folder itself is not part of the path
])
def test_matching(pattern, relative, expected):
    assert ignored([pattern], relative) is expected


def test_any_pattern_is_enough():
    assert ignored(["^a", "^b"], "b.jpg")
    assert not ignored(["^a", "^b"], "c.jpg")


@pytest.mark.parametrize("patterns", [[], [""], ["  "]])
def test_blank_patterns_ignore_nothing(patterns):
    assert not ignored(patterns, "a.jpg")


@pytest.mark.parametrize("pattern", ["(", "*.jpg", "[a", "a{99999999999999999999}"])
def test_an_invalid_pattern_has_a_problem_and_is_refused(pattern):
    assert pattern_problem(pattern)
    with pytest.raises(ValueError):
        IgnoreRules([pattern])


@pytest.mark.parametrize("pattern", ["", r"\.jpg$"])
def test_a_valid_pattern_has_no_problem(pattern):
    assert pattern_problem(pattern) is None
