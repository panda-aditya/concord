"""Exact conversion between rupee strings and integer paise. No floats involved."""

import re

from concord.models import Paise

_RUPEE_RE = re.compile(
    r"^(?P<sign>-)?\s*(?:INR|₹)?\s*(?P<sign2>-)?"
    r"(?P<whole>\d+|[1-9]\d{0,2}(?:,\d{3})+|[1-9]\d?(?:,\d{2})*,\d{3})"
    r"(?:\.(?P<frac>\d{1,2}))?$",
    re.IGNORECASE | re.ASCII,
)


def parse_rupees(text: str) -> Paise:
    """Parse a rupee amount such as `1,23,456.78`, `₹ 500`, `-12.5` or `INR 10.00` into paise.

    An optional `₹` or `INR` marker may precede the number. Commas must form valid Indian
    (`1,23,456`) or Western (`123,456`) grouping; anything else, such as `1,50` or `1 2.50`, is
    rejected rather than guessed. More than two decimal places is an error: a sub-paise amount
    can't be represented exactly.
    """
    match = _RUPEE_RE.fullmatch(text.strip())
    if match is None or (match.group("sign") and match.group("sign2")):
        raise ValueError(f"not a rupee amount: {text!r}")
    frac = (match.group("frac") or "").ljust(2, "0")
    paise = int(match.group("whole").replace(",", "")) * 100 + int(frac)
    return -paise if (match.group("sign") or match.group("sign2")) else paise


def format_rupees(paise: Paise) -> str:
    """Format paise as a plain rupee string with two decimals, e.g. `123456.78`."""
    if type(paise) is not int:
        raise TypeError(f"paise must be int, got {type(paise).__name__}")
    sign = "-" if paise < 0 else ""
    whole, frac = divmod(abs(paise), 100)
    return f"{sign}{whole}.{frac:02d}"
