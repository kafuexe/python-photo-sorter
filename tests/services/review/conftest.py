import numpy as np
import pytest
from PIL import Image


@pytest.fixture
def library(tmp_path):
    """A folder with 24 black photos, 6 of them in a subfolder, and 36 colorful ones."""
    rng = np.random.default_rng(0)
    (tmp_path / "2024").mkdir()
    for i in range(24):
        pixels = rng.integers(0, 8, (60, 80, 3), dtype=np.uint8)
        folder = tmp_path / "2024" if i < 6 else tmp_path
        Image.fromarray(pixels).save(folder / f"black_{i:02}.jpg")
    for i in range(36):
        pixels = rng.integers(60, 255, (6, 8, 3), dtype=np.uint8)
        Image.fromarray(pixels).resize((80, 60)).save(tmp_path / f"color_{i:02}.jpg")
    return tmp_path
