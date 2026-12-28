from datetime import date, datetime

# Timestamps count from the start of 1970, so an empty (zero) one reads as this day,
# or as the day before in a time zone west of UTC.
_EMPTY_DAYS = (date(1970, 1, 1), date(1969, 12, 31))


def is_empty_date(value: datetime) -> bool:
    """Whether a date is what an empty timestamp reads as, not a real date."""
    return value.date() in _EMPTY_DAYS
