import pytest

from src.ui.review_window import count_photos, format_size


@pytest.mark.parametrize("size, text", [
    (0, "0.00 GB"),
    (5 * 1024 ** 2, "5.0 MB"),
    (1024 ** 3 // 2, "0.50 GB"),
    (1234 * 1024 ** 3, "1,234.00 GB"),
])
def test_format_size(size, text):
    assert format_size(size) == text


def test_count_photos():
    assert count_photos(1) == "1 photo"
    assert count_photos(1200) == "1,200 photos"
