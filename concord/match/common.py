"""Small shared pieces: stable ids, record refs and the fee check."""

import hashlib
from collections.abc import Iterable

from concord.fees import round_half_up_div
from concord.match.config import MatchConfig
from concord.models import (
    BankCredit,
    ExceptionCategory,
    LedgerEntry,
    Loop,
    RazorpayTxn,
    RecordKind,
    RecordRef,
    Settlement,
    TxnType,
)


def ledger_ref(entry: LedgerEntry) -> RecordRef:
    return RecordRef(kind=RecordKind.LEDGER, id=entry.id)


def txn_ref(txn: RazorpayTxn) -> RecordRef:
    return RecordRef(kind=RecordKind.RAZORPAY_TXN, id=txn.entity_id)


def settlement_ref(settlement: Settlement) -> RecordRef:
    return RecordRef(kind=RecordKind.SETTLEMENT, id=settlement.id)


def bank_ref(credit: BankCredit) -> RecordRef:
    return RecordRef(kind=RecordKind.BANK_CREDIT, id=credit.id)


_KIND_ORDER = {
    RecordKind.LEDGER: 0,
    RecordKind.RAZORPAY_TXN: 1,
    RecordKind.SETTLEMENT: 2,
    RecordKind.BANK_CREDIT: 3,
}


def sort_refs(refs: Iterable[RecordRef]) -> tuple[RecordRef, ...]:
    """Unique refs in a canonical order: by kind (ledger, recon, settlement, bank), then id."""
    return tuple(sorted(set(refs), key=lambda r: (_KIND_ORDER[r.kind], r.id)))


def _digest(*parts: str) -> str:
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()[:16]


def proposal_id(loop: Loop, members: Iterable[RecordRef]) -> str:
    """Id derived from the member set, so the same match always gets the same id."""
    refs = sort_refs(members)
    return f"M{loop.value}-" + _digest(loop.value, *(f"{r.kind.value}:{r.id}" for r in refs))


def exception_id(loop: Loop, category: ExceptionCategory, records: Iterable[RecordRef]) -> str:
    refs = sort_refs(records)
    parts = (loop.value, category.value, *(f"{r.kind.value}:{r.id}" for r in refs))
    return f"X{loop.value}-" + _digest(*parts)


def fee_problem(txn: RazorpayTxn, config: MatchConfig) -> str | None:
    """Why a payment's fee or GST looks wrong (DOMAIN.md, fee model), or None.

    Always checks that GST is `gst_percent` of the fee before tax, within the tolerance. When
    the merchant's fee rates are configured, also checks the fee against the method's rate.
    """
    if txn.type is not TxnType.PAYMENT:
        return None
    base = txn.fee - txn.tax
    expected_tax = round_half_up_div(base * config.gst_percent, 100)
    if abs(txn.tax - expected_tax) > config.tax_tolerance_paise:
        return (
            f"{txn.entity_id}: tax {txn.tax} paise is not {config.gst_percent}% of the "
            f"{base} paise fee (expected {expected_tax})"
        )
    if config.fee_bps is not None:
        if txn.method is None or txn.method not in config.fee_bps:
            return f"{txn.entity_id}: no configured fee rate for method {txn.method!r}"
        expected_base = round_half_up_div(txn.amount * config.fee_bps[txn.method], 10_000)
        if abs(base - expected_base) > config.fee_tolerance_paise:
            return (
                f"{txn.entity_id}: fee before tax {base} paise, expected {expected_base} at "
                f"{config.fee_bps[txn.method]} bps for {txn.method}"
            )
    return None
