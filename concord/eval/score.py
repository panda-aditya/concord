"""Score a matcher run against ground truth: precision, recall and match rate per loop.

The minimum Phase 3 needs to check its acceptance criteria. Phase 4 builds the full metric set
(exception precision and recall, categories, value, workload) on top of this. Ratios are kept
as integer counts; `bps` gives basis points rounded down, so 9,999.9 never shows as 10,000.
"""

from dataclasses import dataclass

from concord.match.pipeline import MatchResult
from concord.models import Loop, RecordKind, RecordRef
from concord.synth.truth import Truth

_LOOP_KINDS = {
    Loop.A: (RecordKind.LEDGER, RecordKind.RAZORPAY_TXN),
    Loop.B: (RecordKind.SETTLEMENT, RecordKind.BANK_CREDIT),
}


def bps(numerator: int, denominator: int) -> int:
    """`numerator / denominator` in basis points, rounded down. 10,000 when there's nothing to
    count, since nothing was got wrong."""
    return 10_000 if denominator == 0 else numerator * 10_000 // denominator


@dataclass(frozen=True)
class LoopScore:
    loop: Loop
    accepted: int
    correct: int
    true_matches: int
    records: int
    records_matched: int
    records_in_true_matches: int
    """The ceiling on records matched: the rest are true exceptions."""

    @property
    def wrong(self) -> int:
        return self.accepted - self.correct

    @property
    def precision_bps(self) -> int:
        return bps(self.correct, self.accepted)

    @property
    def recall_bps(self) -> int:
        return bps(self.correct, self.true_matches)

    @property
    def match_rate_bps(self) -> int:
        return bps(self.records_matched, self.records)

    @property
    def ceiling_bps(self) -> int:
        return bps(self.records_in_true_matches, self.records)


@dataclass(frozen=True)
class Score:
    loops: tuple[LoopScore, LoopScore]
    wrong_matches: tuple[str, ...]
    """Ids of accepted matches that don't equal a ground-truth group."""

    def _sum(self, field: str) -> int:
        return sum(int(getattr(s, field)) for s in self.loops)

    @property
    def precision_bps(self) -> int:
        return bps(self._sum("correct"), self._sum("accepted"))

    @property
    def recall_bps(self) -> int:
        return bps(self._sum("correct"), self._sum("true_matches"))

    @property
    def match_rate_bps(self) -> int:
        return bps(self._sum("records_matched"), self._sum("records"))

    @property
    def ceiling_bps(self) -> int:
        return bps(self._sum("records_in_true_matches"), self._sum("records"))


def score(result: MatchResult, truth: Truth) -> Score:
    true_groups = {frozenset(m.members): m for m in truth.matches}
    wrong: list[str] = []
    loops: list[LoopScore] = []
    for loop in (Loop.A, Loop.B):
        accepted = [p for p in result.accepted if p.loop is loop]
        correct = [p for p in accepted if frozenset(p.members) in true_groups]
        wrong += [p.id for p in accepted if frozenset(p.members) not in true_groups]
        kinds = _LOOP_KINDS[loop]
        records = sum(result.record_counts.get(k.value, 0) for k in kinds)
        matched: set[RecordRef] = {m for p in accepted for m in p.members}
        in_true = {m for t in truth.matches if t.loop is loop for m in t.members}
        loops.append(
            LoopScore(
                loop=loop,
                accepted=len(accepted),
                correct=len(correct),
                true_matches=sum(1 for t in truth.matches if t.loop is loop),
                records=records,
                records_matched=len(matched),
                records_in_true_matches=len(in_true),
            )
        )
    return Score(loops=(loops[0], loops[1]), wrong_matches=tuple(sorted(wrong)))


def format_bps(value: int) -> str:
    """`9876` -> `98.76%`."""
    return f"{value // 100}.{value % 100:02d}%"
