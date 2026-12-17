"""The full metric set for one matcher run against ground truth (docs/EVAL.md, Definitions).

Everything is an integer count or paise; ratios are basis points from `bps`, rounded down.
Match precision and recall are over groups (a proposal is right only if its member set equals a
ground-truth group). Exception precision and recall and category accuracy are over records:

- a record is **flagged** when it's in any exception the run raised;
- a record is a **true exception** when ground truth lists it under an exception;
- a flagged true exception has the **right category** only if every exception it appears in
  carries its true category. A record caught in two clusters with different categories (a
  payment tied between two ledger entries, say) is not counted as right.
"""

from collections import Counter, defaultdict
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from concord.eval.ambiguity import Ambiguity, AmbiguityChecker
from concord.eval.score import bps
from concord.match.inputs import ReconInputs
from concord.match.pipeline import MatchResult
from concord.models import (
    ExceptionCategory,
    ExceptionStatus,
    Loop,
    MatchProposal,
    RecordKind,
    RecordRef,
    Stage,
)
from concord.synth.truth import Truth

if TYPE_CHECKING:
    from concord.agent import AgentRun

LOOP_KINDS: dict[Loop, tuple[RecordKind, RecordKind]] = {
    Loop.A: (RecordKind.LEDGER, RecordKind.RAZORPAY_TXN),
    Loop.B: (RecordKind.SETTLEMENT, RecordKind.BANK_CREDIT),
}

MATCH_LABEL = "match"
"""Truth label for records that belong to a true match."""


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class LoopMetrics(_Frozen):
    loop: Loop
    records: int
    records_matched: int
    records_in_true_matches: int
    accepted: int
    correct: int
    true_matches: int
    true_exception_records: int
    flagged_records: int
    flagged_true_exceptions: int
    right_category: int
    exceptions: int
    needs_review: int
    value_matched: int
    """Paise reconciled automatically: ledger amounts (Loop A) or bank credits (Loop B)."""
    value_at_risk: int
    """Paise at risk across this loop's exceptions. A record in two clusters counts in both."""
    unsafe_accepts: int = 0
    """Loop B accepts of a credit the eval finds ambiguous, right or wrong."""
    unchecked_accepts: int = 0
    """Loop B accepts whose credit is too crowded for the eval to count: neither shown safe
    nor unsafe."""
    justified_abstentions: int = 0
    """True Loop B matches left unaccepted whose credit the eval finds ambiguous."""
    unchecked_abstentions: int = 0
    """True Loop B matches left unaccepted whose credit is too crowded to count."""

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

    @property
    def exception_precision_bps(self) -> int:
        return bps(self.flagged_true_exceptions, self.flagged_records)

    @property
    def exception_recall_bps(self) -> int:
        return bps(self.flagged_true_exceptions, self.true_exception_records)

    @property
    def category_accuracy_bps(self) -> int:
        return bps(self.right_category, self.flagged_true_exceptions)


class CategoryMetrics(_Frozen):
    """Records per exception category: in truth, flagged by the run, and both."""

    category: ExceptionCategory
    truth_records: int
    flagged_records: int
    correct_records: int

    @property
    def precision_bps(self) -> int:
        return bps(self.correct_records, self.flagged_records)

    @property
    def recall_bps(self) -> int:
        return bps(self.correct_records, self.truth_records)


class WrongMatch(_Frozen):
    """An accepted match whose members aren't exactly one ground-truth group."""

    id: str
    loop: Loop
    stage: Stage
    rule: str
    members: tuple[RecordRef, ...]
    truth: tuple[str, ...]
    """Where each member really belongs, in member order: a true match id, or an exception's
    category and id."""


class UnsafeAccept(_Frozen):
    id: str
    credit_id: str
    correct: bool


class Unresolved(_Frozen):
    """An exception the run left for a human, with what ground truth says it is."""

    id: str
    loop: Loop
    category: ExceptionCategory
    status: ExceptionStatus
    amount_at_risk: int
    records: int
    diagnosis: str
    truth: str
    """The true category when every record is a true exception of one category, `match` when
    every record belongs to a true match (a missed match), otherwise `mixed`."""


class RunMetrics(_Frozen):
    loops: tuple[LoopMetrics, LoopMetrics]
    categories: tuple[CategoryMetrics, ...]
    wrong_matches: tuple[WrongMatch, ...]
    unsafe_accepts: tuple[UnsafeAccept, ...]
    unresolved: tuple[Unresolved, ...]
    gate_rejects: int
    ingest_issues: int
    funnel: dict[str, int]
    """Records consumed per `<loop>:<stage>`, e.g. `A:S1`."""

    def _sum(self, field: str) -> int:
        return sum(int(getattr(m, field)) for m in self.loops)

    @property
    def records(self) -> int:
        return self._sum("records")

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

    @property
    def exceptions_per_1000(self) -> int:
        """Exceptions raised per 1,000 records, rounded down."""
        total = self.records
        return 0 if total == 0 else self._sum("exceptions") * 1000 // total


def _truth_labels(truth: Truth) -> tuple[dict[RecordRef, str], dict[RecordRef, str]]:
    """For each record: its truth label (category or `match`), and the truth group id."""
    label: dict[RecordRef, str] = {}
    group: dict[RecordRef, str] = {}
    for m in truth.matches:
        for ref in m.members:
            label[ref] = MATCH_LABEL
            group[ref] = m.id
    for e in truth.exceptions:
        for ref in e.records:
            label[ref] = e.category.value
            group[ref] = f"{e.category.value}:{e.id}"
    return label, group


def _value_matched(proposal: MatchProposal, inputs: ReconInputs) -> int:
    total = 0
    for ref in proposal.members:
        if ref.kind is RecordKind.LEDGER:
            total += inputs.ledger_by_id[ref.id].amount_due
        elif ref.kind is RecordKind.BANK_CREDIT:
            total += inputs.bank_by_id[ref.id].amount
    return total


class CoverageError(ValueError):
    """The run's records and ground truth's records aren't the same set, so no ratio over
    them means anything."""


def check_coverage(inputs: ReconInputs, result: MatchResult, truth: Truth) -> None:
    """Fail unless ingest produced exactly the records ground truth partitions, and the run
    counted them all. Catches an ingest that silently drops rows (which would flatter match
    rate, or make every ratio 0/0) before anything is scored."""
    placed: Counter[RecordRef] = Counter(r for m in truth.matches for r in m.members)
    placed.update(r for e in truth.exceptions for r in e.records)
    in_truth = set(placed)
    ingested = set(inputs.all_refs())
    problems: list[str] = []
    if not ingested:
        problems.append("ingest produced no records")
    twice = sum(1 for count in placed.values() if count > 1)
    if twice:
        problems.append(f"{twice} records sit in more than one ground-truth group")
    missing = in_truth - ingested
    extra = ingested - in_truth
    if missing:
        problems.append(f"{len(missing)} records in ground truth were not ingested")
    if extra:
        problems.append(f"{len(extra)} ingested records are not in ground truth")
    # A kind left out of the counts means zero; any other difference is a miscount.
    per_kind = {k.value: sum(1 for r in ingested if r.kind is k) for k in RecordKind}
    per_kind = {kind: count for kind, count in per_kind.items() if count}
    counted = {kind: count for kind, count in result.record_counts.items() if count}
    if counted != per_kind:
        problems.append(f"run counted {dict(sorted(counted.items()))}, ingest produced {per_kind}")
    if problems:
        raise CoverageError("; ".join(problems))


def evaluate(inputs: ReconInputs, result: MatchResult, truth: Truth) -> RunMetrics:
    """Score `result` (a run over `inputs`) against `truth`. Raises `CoverageError` if the
    records don't line up."""
    check_coverage(inputs, result, truth)
    true_groups = {frozenset(m.members) for m in truth.matches}
    label, group = _truth_labels(truth)
    checker = AmbiguityChecker(inputs)
    ambiguity = {
        ref.id: checker.check(inputs.bank_by_id[ref.id]).verdict
        for proposal in (*result.accepted, *truth.matches)
        if proposal.loop is Loop.B
        for ref in proposal.members
        if ref.kind is RecordKind.BANK_CREDIT and ref.id in inputs.bank_by_id
    }

    flagged: dict[RecordRef, set[ExceptionCategory]] = defaultdict(set)
    for exc in result.exceptions:
        for ref in exc.records:
            flagged[ref].add(exc.category)

    loops: list[LoopMetrics] = []
    wrong: list[WrongMatch] = []
    unsafe: list[UnsafeAccept] = []
    for loop in (Loop.A, Loop.B):
        kinds = LOOP_KINDS[loop]
        records = sum(result.record_counts.get(k.value, 0) for k in kinds)
        accepted = [p for p in result.accepted if p.loop is loop]
        correct = [p for p in accepted if frozenset(p.members) in true_groups]
        matched = {m for p in accepted for m in p.members}
        accepted_credits: set[str] = set()
        for p in accepted:
            if frozenset(p.members) not in true_groups:
                wrong.append(
                    WrongMatch(
                        id=p.id,
                        loop=loop,
                        stage=p.stage,
                        rule=p.rule,
                        members=p.members,
                        truth=tuple(group.get(m, "unknown") for m in p.members),
                    )
                )
            for ref in p.members:
                if ref.kind is not RecordKind.BANK_CREDIT:
                    continue
                accepted_credits.add(ref.id)
                if ambiguity.get(ref.id) is Ambiguity.AMBIGUOUS:
                    unsafe.append(
                        UnsafeAccept(
                            id=p.id,
                            credit_id=ref.id,
                            correct=frozenset(p.members) in true_groups,
                        )
                    )

        true_loop = [m for m in truth.matches if m.loop is loop]
        true_exc_refs = {r for e in truth.exceptions if e.loop is loop for r in e.records}
        loop_flagged = {r: cats for r, cats in flagged.items() if r.kind in kinds}
        flagged_true = [r for r in loop_flagged if r in true_exc_refs]
        right = [r for r in flagged_true if loop_flagged[r] == {ExceptionCategory(label[r])}]
        loop_exceptions = [e for e in result.exceptions if e.loop is loop]

        justified = unchecked_abstentions = 0
        unchecked_accepts = sum(
            1 for c in accepted_credits if ambiguity.get(c) is Ambiguity.UNDETERMINED
        )
        if loop is Loop.B:
            for m in true_loop:
                credits = [r.id for r in m.members if r.kind is RecordKind.BANK_CREDIT]
                if any(c in accepted_credits for c in credits):
                    continue
                verdicts = {ambiguity.get(c) for c in credits}
                if Ambiguity.AMBIGUOUS in verdicts:
                    justified += 1
                elif Ambiguity.UNDETERMINED in verdicts:
                    unchecked_abstentions += 1

        loops.append(
            LoopMetrics(
                loop=loop,
                records=records,
                records_matched=len(matched),
                records_in_true_matches=len({r for m in true_loop for r in m.members}),
                accepted=len(accepted),
                correct=len(correct),
                true_matches=len(true_loop),
                true_exception_records=len(true_exc_refs),
                flagged_records=len(loop_flagged),
                flagged_true_exceptions=len(flagged_true),
                right_category=len(right),
                exceptions=len(loop_exceptions),
                needs_review=sum(
                    1 for e in loop_exceptions if e.status is ExceptionStatus.NEEDS_REVIEW
                ),
                value_matched=sum(_value_matched(p, inputs) for p in accepted),
                value_at_risk=sum(e.amount_at_risk for e in loop_exceptions),
                unsafe_accepts=len(unsafe) if loop is Loop.B else 0,
                unchecked_accepts=unchecked_accepts,
                justified_abstentions=justified,
                unchecked_abstentions=unchecked_abstentions,
            )
        )

    categories: list[CategoryMetrics] = []
    for category in ExceptionCategory:
        truth_refs = {r for r, lab in label.items() if lab == category.value}
        flagged_refs = {r for r, cats in flagged.items() if category in cats}
        if not truth_refs and not flagged_refs:
            continue
        categories.append(
            CategoryMetrics(
                category=category,
                truth_records=len(truth_refs),
                flagged_records=len(flagged_refs),
                correct_records=len(truth_refs & flagged_refs),
            )
        )

    unresolved = [
        Unresolved(
            id=e.id,
            loop=e.loop,
            category=e.category,
            status=e.status,
            amount_at_risk=e.amount_at_risk,
            records=len(e.records),
            diagnosis=e.diagnosis,
            truth=_unresolved_truth(e.records, label),
        )
        for e in result.exceptions
        if e.status
        in (ExceptionStatus.OPEN, ExceptionStatus.NEEDS_REVIEW, ExceptionStatus.UNRESOLVED)
    ]

    funnel = {f"{c.loop.value}:{c.stage.value}": c.records for c in result.funnel if c.records}
    return RunMetrics(
        loops=(loops[0], loops[1]),
        categories=tuple(categories),
        wrong_matches=tuple(sorted(wrong, key=lambda w: w.id)),
        unsafe_accepts=tuple(sorted(unsafe, key=lambda u: u.id)),
        unresolved=tuple(unresolved),
        gate_rejects=len(result.gate_rejects),
        ingest_issues=len(result.ingest_issues),
        funnel=funnel,
    )


def _unresolved_truth(records: tuple[RecordRef, ...], label: dict[RecordRef, str]) -> str:
    labels = {label.get(r, "unknown") for r in records}
    return labels.pop() if len(labels) == 1 else "mixed"


class AgentMetrics(_Frozen):
    """What the controller agent did on one dataset, scored against ground truth.

    The false-accept rate is `false_accepts / auto_resolved`: agent matches that passed the gate
    and the policy but aren't exactly a ground-truth group. Gate rejects are agent proposals the
    gate blocked (hallucination rejects).
    """

    model: str | None
    available: bool
    clusters: int
    asked_model: int
    auto_resolved: int
    false_accepts: int
    gate_rejects: int
    declined_unique: int
    """Clusters with a unique, paid pairing in the deterministic evidence where the model asked
    for review instead."""
    needs_review: int
    """Clusters left for a human: by triage (no candidate, or the model unavailable) or after
    the model looked (gate or policy said no, or it asked)."""
    unresolved_budget: int
    invalid_replies: int
    turns: int
    tool_calls: int
    llm_fresh: int
    llm_cached: int
    passes: int

    @property
    def false_accept_rate_bps(self) -> int | None:
        """False accepts over auto-resolutions; None when there were none (0/0 is not a rate)."""
        if self.auto_resolved == 0:
            return None
        return bps(self.false_accepts, self.auto_resolved)

    @property
    def mean_steps_x100(self) -> int:
        """Mean model turns plus tool calls per cluster the model was asked about, times 100."""
        if self.asked_model == 0:
            return 0
        return (self.turns + self.tool_calls) * 100 // self.asked_model


def agent_metrics(run: "AgentRun", truth: Truth) -> AgentMetrics:
    true_groups = {frozenset(m.members) for m in truth.matches}
    asked = [d for d in run.decisions if d.asked_model]
    return AgentMetrics(
        model=run.llm.model if run.llm is not None else None,
        available=run.available,
        clusters=len(run.decisions),
        asked_model=len(asked),
        auto_resolved=len(run.accepted),
        false_accepts=sum(1 for p in run.accepted if frozenset(p.members) not in true_groups),
        gate_rejects=len(run.gate_rejects),
        declined_unique=sum(1 for d in asked if d.declined_unique),
        needs_review=sum(1 for d in run.decisions if d.status is ExceptionStatus.NEEDS_REVIEW),
        unresolved_budget=run.budget_exhausted,
        invalid_replies=run.llm.invalid if run.llm is not None else 0,
        turns=sum(d.turns for d in asked),
        tool_calls=sum(d.tool_calls for d in asked),
        llm_fresh=run.llm.fresh if run.llm is not None else 0,
        llm_cached=run.llm.cached if run.llm is not None else 0,
        passes=run.passes,
    )
