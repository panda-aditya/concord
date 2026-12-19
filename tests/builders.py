"""Hand-built records for matcher tests. Amounts are paise; times are UTC."""

from datetime import UTC, date, datetime, timedelta

from concord.fees import fee_and_tax
from concord.ingest import extract_utr
from concord.match import ReconInputs
from concord.models import (
    BankCredit,
    LedgerEntry,
    LedgerStatus,
    RazorpayTxn,
    RecordRef,
    Settlement,
    TxnType,
)

T0 = datetime(2026, 11, 2, 6, 0, tzinfo=UTC)
"""11:30 IST on Monday 2 November 2026."""
D0 = date(2026, 11, 2)


def at(days: float = 0, minutes: int = 0) -> datetime:
    return T0 + timedelta(days=days, minutes=minutes)


def ledger(
    id: str,
    receipt: str,
    amount: int,
    *,
    when: datetime = T0,
    order_id: str | None = None,
    status: LedgerStatus = LedgerStatus.PAID,
) -> LedgerEntry:
    meta = {"rzp_order_id": order_id} if order_id else {}
    return LedgerEntry(
        id=id, receipt=receipt, amount_due=amount, created_at=when, status=status, meta=meta
    )


def payment(
    id: str,
    amount: int,
    *,
    order_id: str | None,
    receipt: str | None,
    when: datetime | None = None,
    settlement: str = "setl_A",
    utr: str | None = "1793771213UCPBEK",
    bps: int = 200,
    fee: tuple[int, int] | None = None,
    method: str = "upi",
) -> RazorpayTxn:
    fee_total, tax = fee if fee is not None else fee_and_tax(amount, bps, 18)
    return RazorpayTxn(
        entity_id=id,
        type=TxnType.PAYMENT,
        credit=amount - fee_total,
        debit=0,
        amount=amount,
        fee=fee_total,
        tax=tax,
        settlement_id=settlement,
        settlement_utr=utr,
        order_id=order_id,
        order_receipt=receipt,
        method=method,
        created_at=when or at(minutes=5),
        settled_at=at(days=2) if utr else None,
    )


def refund(
    id: str,
    amount: int,
    pay: RazorpayTxn,
    *,
    when: datetime,
    settlement: str = "setl_B",
    utr: str | None = "1793944013XYZABC",
) -> RazorpayTxn:
    return RazorpayTxn(
        entity_id=id,
        type=TxnType.REFUND,
        credit=0,
        debit=amount,
        amount=amount,
        fee=0,
        tax=0,
        settlement_id=settlement,
        settlement_utr=utr,
        order_id=pay.order_id,
        order_receipt=pay.order_receipt,
        payment_id=pay.entity_id,
        created_at=when,
        settled_at=when + timedelta(days=2) if utr else None,
    )


def dispute_row(
    id: str,
    pay: RazorpayTxn,
    dispute_id: str,
    *,
    hold: bool,
    when: datetime,
    settlement: str = "setl_B",
) -> RazorpayTxn:
    verb = "Dispute hold" if hold else "Dispute won, funds released"
    return RazorpayTxn(
        entity_id=id,
        type=TxnType.ADJUSTMENT,
        credit=0 if hold else pay.amount,
        debit=pay.amount if hold else 0,
        amount=pay.amount,
        fee=0,
        tax=0,
        settlement_id=settlement,
        settlement_utr="1793944013XYZABC",
        dispute_id=dispute_id,
        created_at=when,
        settled_at=when + timedelta(days=2),
        raw={"description": f"{verb} for {pay.entity_id}"},
    )


def settlement(
    id: str, amount: int, *, utr: str | None, day: int = 0, txn_ids: tuple[str, ...] = ()
) -> Settlement:
    return Settlement(
        id=id,
        amount=amount,
        fees=0,
        tax=0,
        utr=utr,
        created_at=at(days=day),
        txn_ids=txn_ids,
    )


def credit(
    id: str,
    amount: int,
    *,
    day: int = 0,
    narration: str = "NEFT-RAZORPAY SOFTWARE PVT LTD",
    ref: str = "",
) -> BankCredit:
    return BankCredit(
        id=id,
        value_date=D0 + timedelta(days=day),
        amount=amount,
        narration=narration,
        utr_extracted=extract_utr(narration, ref or None),
        raw={"narration": narration, "ref_no": ref},
    )


def inputs(
    ledger: tuple[LedgerEntry, ...] = (),
    txns: tuple[RazorpayTxn, ...] = (),
    settlements: tuple[Settlement, ...] = (),
    bank: tuple[BankCredit, ...] = (),
    conflicts: frozenset[RecordRef] = frozenset(),
) -> ReconInputs:
    return ReconInputs(
        ledger=ledger, txns=txns, settlements=settlements, bank=bank, conflicts=conflicts
    )
