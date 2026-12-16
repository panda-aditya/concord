"""Pipeline outputs: match proposals, exceptions, proposed journal entries and audit events."""

from enum import StrEnum

from pydantic import Field, JsonValue

from concord.models.base import Bps, CanonicalModel, NonNegPaise, Paise, UtcDatetime


class Loop(StrEnum):
    A = "A"
    """Transaction level: ledger entry <-> Razorpay recon rows."""
    B = "B"
    """Cash level: settlements <-> bank credits."""


class RecordKind(StrEnum):
    LEDGER = "ledger"
    RAZORPAY_TXN = "razorpay_txn"
    SETTLEMENT = "settlement"
    BANK_CREDIT = "bank_credit"


class RecordRef(CanonicalModel):
    """A typed reference to a source record."""

    kind: RecordKind
    id: str = Field(min_length=1)

    def __hash__(self) -> int:
        # Frozen models are hashable at runtime; this makes it explicit for type checkers.
        return hash((self.kind, self.id))


class Stage(StrEnum):
    S1 = "S1"
    S2 = "S2"
    S3 = "S3"
    AGENT = "agent"
    HUMAN = "human"


class ExceptionCategory(StrEnum):
    ORPHAN_LEDGER = "orphan_ledger"
    ORPHAN_PAYMENT = "orphan_payment"
    PARTIAL_PAYMENT = "partial_payment"
    PARTIAL_REFUND = "partial_refund"
    OVERPAYMENT = "overpayment"
    """Payments exceed what the ledger says is due, with no refund involved."""
    DISPUTE_HOLD = "dispute_hold"
    ADJUSTMENT = "adjustment"
    DUPLICATE = "duplicate"
    FEE_ANOMALY = "fee_anomaly"
    MISSING_UTR = "missing_utr"
    GARBLED_UTR = "garbled_utr"
    BATCHED_CREDIT_AMBIGUOUS = "batched_credit_ambiguous"
    UNEXPLAINED_DEDUCTION = "unexplained_deduction"
    ORPHAN_BANK_CREDIT = "orphan_bank_credit"
    UNSETTLED = "unsettled"
    AMBIGUOUS_MATCH = "ambiguous_match"
    """More than one counterpart fits equally well (Loop A); the matcher abstains."""


class ProposedJournalEntry(CanonicalModel):
    """A journal entry Concord proposes (never posts), e.g. bank charges for a shortfall."""

    debit_account: str = Field(min_length=1)
    credit_account: str = Field(min_length=1)
    amount: NonNegPaise
    memo: str
    category: ExceptionCategory
    links: tuple[RecordRef, ...] = ()


class MatchProposal(CanonicalModel):
    """A proposed group of records that belong together, with the evidence for it."""

    id: str = Field(min_length=1)
    loop: Loop
    members: tuple[RecordRef, ...] = Field(min_length=2)
    stage: Stage
    rule: str = Field(min_length=1)
    confidence_bps: Bps
    evidence: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    delta: Paise = 0
    """Unexplained difference in paise. Must be 0, or fully covered by `journal_entries`."""
    journal_entries: tuple[ProposedJournalEntry, ...] = ()


class ExceptionStatus(StrEnum):
    OPEN = "open"
    AUTO_RESOLVED = "auto_resolved"
    NEEDS_REVIEW = "needs_review"
    UNRESOLVED = "unresolved"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class ReconException(CanonicalModel):
    """A record or cluster of records the pipeline could not safely auto-match."""

    id: str = Field(min_length=1)
    loop: Loop
    records: tuple[RecordRef, ...] = Field(min_length=1)
    category: ExceptionCategory
    amount_at_risk: NonNegPaise
    diagnosis: str = ""
    proposed_resolution: MatchProposal | None = None
    status: ExceptionStatus = ExceptionStatus.OPEN
    agent_trace_id: str | None = None


class Actor(StrEnum):
    SYSTEM = "system"
    STAGE = "stage"
    AGENT = "agent"
    HUMAN = "human"


class AuditEvent(CanonicalModel):
    """One append-only, hash-chained audit log entry."""

    seq: int = Field(ge=0, strict=True)
    ts: UtcDatetime
    run_id: str = Field(min_length=1)
    actor: Actor
    action: str = Field(min_length=1)
    payload: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue])
    prev_hash: str
    hash: str
