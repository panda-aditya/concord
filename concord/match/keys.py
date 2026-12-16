"""Key normalisation and edit distance for receipts and UTRs."""

import re
from collections.abc import Iterator

_NON_ALNUM = re.compile(r"[^0-9A-Za-z]")
_PREFIX_DIGITS = re.compile(r"([A-Z]*)([0-9]+)")


def alnum_upper(text: str) -> str:
    return _NON_ALNUM.sub("", text).upper()


def receipt_keys(receipt: str) -> tuple[str, str]:
    """`(normalised, prefixless)` forms of a merchant receipt.

    `normalised` keeps the letter prefix but drops separators, case and leading zeros of the
    number: `INV-000123`, `inv000123` and `INV-123` all give `INV123`. `prefixless` also drops
    the prefix (`000123` gives `123`), for ledgers that store only the number. A receipt that
    isn't letters-then-digits keeps its upper-cased alphanumerics in both forms.
    """
    text = alnum_upper(receipt)
    m = _PREFIX_DIGITS.fullmatch(text)
    if m is None:
        return text, text
    prefix, digits = m.groups()
    number = digits.lstrip("0") or "0"
    return prefix + number, number


def deletion_variants(text: str) -> Iterator[str]:
    """`text` and every string made by deleting one character. Two strings within edit
    distance 1 (substitution, insertion, deletion or adjacent transposition) share at least
    one variant, so these are index keys for finding near matches."""
    yield text
    for i in range(len(text)):
        yield text[:i] + text[i + 1 :]


def within_one_edit(a: str, b: str) -> bool:
    """True if `a` and `b` differ by at most one substitution, insertion, deletion or adjacent
    transposition (optimal string alignment distance <= 1)."""
    if a == b:
        return True
    la, lb = len(a), len(b)
    if abs(la - lb) > 1:
        return False
    if la == lb:
        diffs = [i for i in range(la) if a[i] != b[i]]
        if len(diffs) == 1:
            return True
        if len(diffs) == 2:
            i, j = diffs
            return j == i + 1 and a[i] == b[j] and a[j] == b[i]
        return False
    short, long = (a, b) if la < lb else (b, a)
    i = 0
    while i < len(short) and short[i] == long[i]:
        i += 1
    return short[i:] == long[i + 1 :]
