"""Text for people to read."""


def format_size(size: int) -> str:
    """Sizes in GB, or in MB when they would round to almost nothing."""
    gb = size / 1024 ** 3
    return f"{gb:,.2f} GB" if gb >= 0.1 or size == 0 else f"{size / 1024 ** 2:,.1f} MB"


def format_duration(seconds: float) -> str:
    """Such as 4.2s, 45s, 12 min 30s, 1 h 7 min or 26 h."""
    if seconds < 9.95:
        return f"{seconds:.1f}s"
    seconds = round(seconds)
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        minutes, seconds = divmod(seconds, 60)
        return f"{minutes} min {seconds}s" if seconds else f"{minutes} min"
    hours, minutes = divmod(round(seconds / 60), 60)
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"
