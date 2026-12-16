"""Time helpers shared by adapters."""

from datetime import UTC, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), name="IST")
"""India Standard Time. India has no daylight saving, so a fixed offset is exact."""


def parse_timestamp(text: str, default_tz: timezone = IST) -> datetime:
    """Parse an ISO 8601 timestamp. A timestamp without an offset is read in `default_tz`."""
    value = datetime.fromisoformat(text.strip())
    if value.tzinfo is None:
        value = value.replace(tzinfo=default_tz)
    try:
        return value.astimezone(UTC)
    except OverflowError:
        raise ValueError(f"timestamp out of range: {text.strip()}") from None


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def from_unix(seconds: int) -> datetime:
    """Convert unix seconds (as used by the Razorpay API) to a UTC datetime.

    Uses integer arithmetic; out-of-range values raise `ValueError`.
    """
    try:
        return _EPOCH + timedelta(seconds=seconds)
    except OverflowError:
        raise ValueError(f"timestamp out of range: {seconds}") from None


def to_unix(value: datetime) -> int:
    if value.tzinfo is None:
        raise ValueError("naive datetime")
    return (value - _EPOCH) // timedelta(seconds=1)
