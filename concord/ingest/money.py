"""Exact conversion between rupee strings and integer paise. No floats involved."""

import re

from concord.models import Paise

_RUPEE_RE = re.compile(r"^(?P<sign>-)?(?P<whole>\d+)(?:\.(?P<frac>\d{1,2}))?$")


def parse_rupees(text: str) -> Paise:
    """Parse a rupee amount such as `1,23,456.78`, `₹ 500`, `-12.5` or `INR 10.00` into paise.

    Grouping commas (Indian or Western), spaces, a `₹` sign and an `INR` prefix are ignored.
    More than two decimal places is an error: a sub-paise amount can't be represented exactly.
    """
    cleaned = text.strip().replace(",", "").replace("₹", "").replace(" ", "")
    if cleaned.upper().startswith("INR"):
        cleaned = cleaned[3:]
    match = _RUPEE_RE.fullmatch(cleaned)
    if match is None:
        raise ValueError(f"not a rupee amount: {text!r}")
    frac = (match.group("frac") or "").ljust(2, "0")
    paise = int(match.group("whole")) * 100 + int(frac)
    return -paise if match.group("sign") else paise


def format_rupees(paise: Paise) -> str:
    """Format paise as a plain rupee string with two decimals, e.g. `123456.78`."""
    if type(paise) is not int:
        raise TypeError(f"paise must be int, got {type(paise).__name__}")
    sign = "-" if paise < 0 else ""
    whole, frac = divmod(abs(paise), 100)
    return f"{sign}{whole}.{frac:02d}"
