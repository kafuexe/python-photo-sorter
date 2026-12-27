"""Text for people to read."""


def format_size(size: int) -> str:
    """Sizes in GB, or in MB when they would round to almost nothing."""
    gb = size / 1024 ** 3
    return f"{gb:,.2f} GB" if gb >= 0.1 or size == 0 else f"{size / 1024 ** 2:,.1f} MB"
