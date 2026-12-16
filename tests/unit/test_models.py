from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from concord.models import (
    ExceptionCategory,
    Loop,
    MatchProposal,
    ProposedJournalEntry,
    ReconException,
    RecordKind,
    RecordRef,
    Stage,
)

LEDGER = RecordRef(kind=RecordKind.LEDGER, id="L-1")
PAYMENT = RecordRef(kind=RecordKind.RAZORPAY_TXN, id="pay_1")


def _proposal(**overrides: object) -> MatchProposal:
    fields: dict[str, object] = {
        "id": "m1",
        "loop": Loop.A,
        "members": (LEDGER, PAYMENT),
        "stage": Stage.S1,
        "rule": "receipt_exact",
        "confidence_bps": 10_000,
    }
    fields.update(overrides)
    return MatchProposal.model_validate(fields)


def test_proposal_defaults() -> None:
    proposal = _proposal()
    assert proposal.delta == 0
    assert proposal.journal_entries == ()


@pytest.mark.parametrize(
    "overrides",
    [
        {"members": (LEDGER,)},
        {"confidence_bps": 10_001},
        {"confidence_bps": -1},
        {"confidence_bps": 0.9},
        {"delta": 1.5},
        {"unknown_field": 1},
    ],
)
def test_proposal_rejects_invalid(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        _proposal(**overrides)


def test_models_are_frozen() -> None:
    proposal = _proposal()
    with pytest.raises(ValidationError):
        proposal.rule = "other"  # type: ignore[misc]


def test_exception_with_journal_entry() -> None:
    entry = ProposedJournalEntry(
        debit_account="Bank charges",
        credit_account="Razorpay clearing",
        amount=41200,
        memo="Shortfall on setl_X",
        category=ExceptionCategory.UNEXPLAINED_DEDUCTION,
        links=(RecordRef(kind=RecordKind.SETTLEMENT, id="setl_X"),),
    )
    exc = ReconException(
        id="e1",
        loop=Loop.B,
        records=(RecordRef(kind=RecordKind.BANK_CREDIT, id="bnk_000001"),),
        category=ExceptionCategory.UNEXPLAINED_DEDUCTION,
        amount_at_risk=41200,
        proposed_resolution=_proposal(loop=Loop.B, journal_entries=(entry,), delta=41200),
    )
    round_tripped = ReconException.model_validate_json(exc.model_dump_json())
    assert round_tripped == exc


def test_utc_normalisation() -> None:
    from concord.ingest import IST
    from concord.models import AuditEvent

    event = AuditEvent(
        seq=0,
        ts=datetime(2026, 12, 15, 5, 30, tzinfo=IST),
        run_id="r",
        actor="system",  # type: ignore[arg-type]
        action="start",
        prev_hash="",
        hash="h",
    )
    assert event.ts == datetime(2026, 12, 15, 0, 0, tzinfo=UTC)
    assert event.ts.tzinfo is UTC
