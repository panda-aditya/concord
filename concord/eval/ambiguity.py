"""Whether a bank credit could be paid out by more than one set of settlements (ADR-014).

The eval decides this itself, with its own fixed window and no caps borrowed from the matcher,
so narrowing the matcher's window or search can't make its accepts look safer. A credit is
**ambiguous** when two or more sets of candidate settlements sum exactly to it. Accepting an
ambiguous credit is an *unsafe accept* even when the pick happens to be right; abstaining on
one is a *justified abstention*.

Candidates are processed settlements (they have a UTR) with a positive amount, dated 0 to
`EVAL_WINDOW_DAYS` days before the credit's value date. The only identity evidence the eval
honours is an exact UTR, compared after normalising case and separators, found anywhere in the
credit's narration or reference column. A settlement another credit names that way is that
credit's, so it isn't a candidate here; a settlement this credit names must be in every set. A
UTR that two settlements share identifies neither, so it counts for nothing.
"""

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from concord.ingest.narration import normalise_utr, utr_candidates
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
        by_utr: dict[str, list[Settlement]] = defaultdict(list)
        for s in inputs.settlements:
            if s.utr is not None:
                by_utr[normalise_utr(s.utr)].append(s)
        # A UTR identifies a settlement only if no other settlement carries it too.
        self._by_utr: dict[str, Settlement] = {
            utr: group[0] for utr, group in by_utr.items() if len(group) == 1
        }
        self._named: dict[str, frozenset[str]] = {
            c.id: frozenset(self._by_utr[token].id for token in _tokens(c) if token in self._by_utr)
            for c in inputs.bank
        }
        self._named_by: dict[str, set[str]] = defaultdict(set)
        for credit_id, settlement_ids in self._named.items():
            for sid in settlement_ids:
                self._named_by[sid].add(credit_id)

    def check(self, credit: BankCredit) -> CreditAmbiguity:
        earliest = credit.value_date - timedelta(days=EVAL_WINDOW_DAYS)

        def in_window(s: Settlement) -> bool:
            return earliest <= ist_date(s.created_at) <= credit.value_date

        anchor_ids = self._named.get(credit.id, frozenset())
        anchors = [s for s in self._payable if s.id in anchor_ids]
        if len(anchors) != len(anchor_ids) or not all(in_window(s) for s in anchors):
            # The credit names a settlement it can't be paying: unprocessed, netting to zero
            # or less, or outside the window.
            return CreditAmbiguity(credit.id, Ambiguity.NONE, len(anchor_ids))

        pool = [
            s
            for s in self._payable
            if s.id not in anchor_ids
            and in_window(s)
            and not (self._named_by.get(s.id, set()) - {credit.id})
        ]
        target = credit.amount - sum(s.amount for s in anchors)
        amounts = sorted(s.amount for s in pool if s.amount <= target)
        candidates = len(amounts) + len(anchors)
        if target < 0 or (target == 0 and not anchors):
            return CreditAmbiguity(credit.id, Ambiguity.NONE, candidates)
        if target == 0:
            # The anchors alone fit; any other set would need extra settlements summing to
            # zero, and every candidate is positive.
            return CreditAmbiguity(credit.id, Ambiguity.UNIQUE, candidates)
        if len(amounts) > MAX_POOL:
            return CreditAmbiguity(credit.id, Ambiguity.UNDETERMINED, candidates)
        fits = count_fits(amounts, target)
        verdict = {0: Ambiguity.NONE, 1: Ambiguity.UNIQUE}.get(fits, Ambiguity.AMBIGUOUS)
        return CreditAmbiguity(credit.id, verdict, candidates)


def _tokens(credit: BankCredit) -> set[str]:
    """Every UTR-like token in the credit's narration and any other column of its bank row
    (the reference column's name depends on the bank's format), normalised."""
    tokens = set(utr_candidates(credit.narration))
    for value in credit.raw.values():
        tokens.update(utr_candidates(value))
    if credit.utr_extracted:
        tokens.add(normalise_utr(credit.utr_extracted))
    return tokens
