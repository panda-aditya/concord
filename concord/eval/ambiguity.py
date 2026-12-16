"""Whether a bank credit could be paid out by more than one set of settlements (ADR-014).

The eval decides this itself, with its own fixed window and no caps borrowed from the matcher,
so narrowing the matcher's window or search can't make its accepts look safer. A credit is
**ambiguous** when two or more sets of candidate settlements sum exactly to it. Accepting an
ambiguous credit is an *unsafe accept* even when the pick happens to be right; abstaining on
one is a *justified abstention*.

Candidates are processed settlements (they have a UTR) with a positive amount, dated 0 to
`EVAL_WINDOW_DAYS` days before the credit's value date. The only identity evidence the eval
honours is an exact UTR: a settlement whose UTR another credit carries exactly is that credit's,
so it isn't a candidate here; and if this credit carries a settlement's UTR exactly, every set
must include that settlement.
"""

from collections import Counter
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from concord.match.inputs import ReconInputs, ist_date
from concord.models import BankCredit, Settlement

EVAL_WINDOW_DAYS = 14
"""Wider than the matcher's default (10 days), so the eval sees ties the matcher might not."""

MAX_POOL = 40
"""Above this many candidates the count is not attempted and the credit is `UNDETERMINED`.
Splitting the pool in half keeps the work near 2 x 2^20 sums at this size."""


class Ambiguity(StrEnum):
    UNIQUE = "unique"
    """Exactly one set fits."""
    AMBIGUOUS = "ambiguous"
    """Two or more sets fit."""
    NONE = "none"
    """No set fits (a short credit, or one with no settlements in reach)."""
    UNDETERMINED = "undetermined"
    """Too many candidates to count."""


@dataclass(frozen=True)
class CreditAmbiguity:
    credit_id: str
    verdict: Ambiguity
    candidates: int


def _subset_sums(amounts: list[int], cap: int) -> Counter[int]:
    """How many subsets of `amounts` reach each total, for totals up to `cap`."""
    sums: Counter[int] = Counter({0: 1})
    for amount in amounts:
        step: Counter[int] = Counter()
        for total, count in sums.items():
            reached = total + amount
            if reached <= cap:
                step[reached] += count
        sums.update(step)
    return sums


def count_fits(amounts: list[int], target: int, limit: int = 2) -> int:
    """Subsets of `amounts` (all positive) that sum to `target`, counted up to `limit`.

    Meet in the middle: subset sums of each half, then pairs that add up to the target. The
    empty set counts only if the target is zero, which callers never ask for.
    """
    half = len(amounts) // 2
    left = _subset_sums(amounts[:half], target)
    right = _subset_sums(amounts[half:], target)
    found = 0
    for total, count in left.items():
        found += count * right.get(target - total, 0)
        if found >= limit:
            return limit
    return found


class AmbiguityChecker:
    """Classifies bank credits against the settlements in one set of inputs."""

    def __init__(self, inputs: ReconInputs) -> None:
        self._payable: list[Settlement] = [
            s for s in inputs.settlements if s.utr is not None and s.amount > 0
        ]
        self._by_utr: dict[str, Settlement] = {
            s.utr: s for s in inputs.settlements if s.utr is not None
        }
        # Exact UTR identity: the credit that carries a settlement's UTR owns that settlement.
        self._owner: dict[str, str] = {}
        for credit in sorted(inputs.bank, key=lambda c: c.id):
            utr = credit.utr_extracted
            if utr is not None and utr in self._by_utr:
                self._owner.setdefault(self._by_utr[utr].id, credit.id)

    def check(self, credit: BankCredit) -> CreditAmbiguity:
        earliest = credit.value_date - timedelta(days=EVAL_WINDOW_DAYS)
        anchor: Settlement | None = None
        if credit.utr_extracted is not None:
            anchor = self._by_utr.get(credit.utr_extracted)
        pool: list[Settlement] = []
        for s in self._payable:
            if not earliest <= ist_date(s.created_at) <= credit.value_date:
                continue
            if anchor is not None and s.id == anchor.id:
                continue
            owner = self._owner.get(s.id)
            if owner is not None and owner != credit.id:
                continue
            pool.append(s)

        target = credit.amount
        if anchor is not None:
            in_window = anchor.amount > 0 and anchor.utr is not None
            in_window = in_window and earliest <= ist_date(anchor.created_at) <= credit.value_date
            if not in_window:
                return CreditAmbiguity(credit.id, Ambiguity.NONE, len(pool))
            target -= anchor.amount
            if target == 0:
                # The anchor alone fits; any other set would have to sum to zero, and amounts
                # are positive, so this is unique.
                return CreditAmbiguity(credit.id, Ambiguity.UNIQUE, len(pool) + 1)
            if target < 0:
                return CreditAmbiguity(credit.id, Ambiguity.NONE, len(pool) + 1)

        amounts = sorted(s.amount for s in pool if s.amount <= target)
        candidates = len(amounts) + (1 if anchor is not None else 0)
        if len(amounts) > MAX_POOL:
            return CreditAmbiguity(credit.id, Ambiguity.UNDETERMINED, candidates)
        if target <= 0:
            return CreditAmbiguity(credit.id, Ambiguity.NONE, candidates)
        fits = count_fits(amounts, target)
        verdict = {0: Ambiguity.NONE, 1: Ambiguity.UNIQUE}.get(fits, Ambiguity.AMBIGUOUS)
        return CreditAmbiguity(credit.id, verdict, candidates)
