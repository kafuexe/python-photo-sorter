import pytest

from src.models.scan_progress import ScanEstimate, ScanProgress


def test_time_left_follows_the_speed_so_far():
    assert ScanProgress(folders=25, total_folders=100).seconds_left(10) == pytest.approx(30)
    assert ScanProgress(folders=100, total_folders=100).seconds_left(10) == 0
    assert ScanProgress(folders=120, total_folders=100).seconds_left(10) == 0
    assert ScanProgress(folders=0).seconds_left(10) is None


def test_the_bar_never_passes_the_end():
    assert ScanProgress(folders=25, total_folders=100).fraction == 0.25
    assert ScanProgress(folders=120, total_folders=100).fraction == 1


def test_sources_scanned_before_count_for_what_they_had():
    estimate = ScanEstimate(["a", "b", "c"], {"a": 10, "b": 1000, "c": 90})
    assert estimate.total(1, 0, 1, 0.5) == 1100
    assert estimate.total(2, 10, 400, 0.9) == 1100
    assert estimate.total(3, 1010, 90, 1.0) == 1100


def test_a_source_that_changed_since_is_corrected():
    estimate = ScanEstimate(["a", "b"], {"a": 10, "b": 10})
    assert estimate.total(1, 0, 50, 0.5) == 110  # grew: go by the fraction
    assert estimate.total(1, 0, 4, 1.0) == 14    # shrank: it is done


def test_new_sources_are_estimated_from_what_is_seen():
    estimate = ScanEstimate(["a", "b", "c"], {})
    assert estimate.total(1, 0, 5, 0.5) == 30
    assert estimate.total(3, 20, 10, 1.0) == 30


def test_the_estimate_is_right_at_the_end():
    for known in ({}, {"a": 3}, {"a": 900, "b": 2}):
        assert ScanEstimate(["a", "b"], known).total(2, 40, 7, 1.0) == 47
