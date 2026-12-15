"""Deterministic extraction of UTR candidates from bank narrations.

Bank narrations look like `NEFT-UTIBR52026121512345678-RAZORPAY SOFTWARE PVT LTD` or
`IMPS/P2A/1568176960VXP0RJ/RAZORPAY`. Formats differ by bank, get truncated and change case.
This module only finds candidates; deciding which candidate matches a settlement is the
matcher's job.
"""

import re

RAIL_PREFIXES = frozenset({"NEFT", "IMPS", "RTGS", "UPI", "NACH", "ACH", "CR", "INW", "P2A"})
_TOKEN_SPLIT = re.compile(r"[^0-9A-Za-z]+")
MIN_UTR_LEN = 12
MAX_UTR_LEN = 22
MIN_UTR_DIGITS = 6


def normalise_utr(text: str) -> str:
    """Canonical form for comparing UTRs: alphanumerics only, upper case."""
    return re.sub(r"[^0-9A-Za-z]", "", text).upper()


def utr_candidates(narration: str) -> list[str]:
    """All tokens in the narration that look like a UTR, normalised, in order of appearance."""
    candidates: list[str] = []
    for token in _TOKEN_SPLIT.split(narration):
        upper = token.upper()
        if upper in RAIL_PREFIXES or not (MIN_UTR_LEN <= len(upper) <= MAX_UTR_LEN):
            continue
        if sum(ch.isdigit() for ch in upper) < MIN_UTR_DIGITS:
            continue
        if upper not in candidates:
            candidates.append(upper)
    return candidates


def extract_utr(narration: str, ref_no: str | None = None) -> str | None:
    """Best single UTR guess: the bank's reference column if it looks like a UTR, else the first
    UTR-like token in the narration. None if nothing qualifies."""
    if ref_no:
        from_ref = utr_candidates(ref_no)
        if from_ref:
            return from_ref[0]
    candidates = utr_candidates(narration)
    return candidates[0] if candidates else None
