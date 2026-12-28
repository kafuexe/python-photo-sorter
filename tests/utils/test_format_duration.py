import pytest

from src.utils.format_utils import format_duration


@pytest.mark.parametrize("seconds, text", [
    (0, "0.0s"), (4.24, "4.2s"), (9.96, "10s"), (45.4, "45s"), (59.7, "1 min"), (60, "1 min"),
    (750, "12 min 30s"), (3599.6, "1 h"), (3600, "1 h"), (4000.4, "1 h 7 min"),
    (7199, "2 h"), (93_600, "26 h"),
])
def test_format_duration(seconds, text):
    assert format_duration(seconds) == text
