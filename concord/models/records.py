"""Source records: ledger entries, Razorpay recon rows, settlements and bank credits."""

from datetime import date
from enum import StrEnum

from pydantic import Field, JsonValue, model_validator

from concord.models.base import CanonicalModel, NonNegPaise, Paise, UtcDatetime


class LedgerStatus(StrEnum):
    OPEN = "open"
    PAID = "paid"
    PARTIALLY_PAID = "partially_paid"
    CANCELLED = "cancelled"


class LedgerEntry(CanonicalModel):
    """An order or invoice in the merchant's own books."""

    id: str = Field(min_length=1)
    receipt: str = Field(min_length=1)
    customer_ref: str | None = None
    amount_due: NonNegPaise
    created_at: UtcDatetime
    status: LedgerStatus = LedgerStatus.OPEN
    meta: dict[str, str] = Field(default_factory=dict[str, str])


class TxnType(StrEnum):
    PAYMENT = "payment"
    REFUND = "refund"
    TRANSFER = "transfer"
    ADJUSTMENT = "adjustment"


class RazorpayTxn(CanonicalModel):
    """One row of the Razorpay Settlement Recon API (`/v1/settlements/recon/combined`)."""

    entity_id: str = Field(min_length=1)
    type: TxnType
    credit: NonNegPaise
    debit: NonNegPaise
    amount: NonNegPaise
    fee: NonNegPaise
    tax: NonNegPaise
    settlement_id: str = Field(min_length=1)
    settlement_utr: str | None = None
    order_id: str | None = None
    order_receipt: str | None = None
    payment_id: str | None = None
    dispute_id: str | None = None
    method: str | None = None
    credit_type: str | None = None
    on_hold: bool = False
    settled: bool = True
    created_at: UtcDatetime
    settled_at: UtcDatetime | None = None
    raw: dict[str, JsonValue] = Field(default_factory=dict[str, JsonValue], repr=False)

    @property
    def net(self) -> Paise:
        """Net effect of this row on its settlement: `credit - debit`."""
        return self.credit - self.debit

    @model_validator(mode="after")
    def _tax_within_fee(self) -> "RazorpayTxn":
        if self.tax > self.fee:
            raise ValueError(f"{self.entity_id}: tax {self.tax} exceeds fee {self.fee}")
        return self


class Settlement(CanonicalModel):
    """A Razorpay settlement. Derived by grouping recon rows when the fetch API is unavailable."""

    id: str = Field(min_length=1)
    amount: Paise
    fees: NonNegPaise
    tax: NonNegPaise
    utr: str | None = None
    created_at: UtcDatetime
    txn_ids: tuple[str, ...]


class BankCredit(CanonicalModel):
    """One credit line on the merchant's bank statement."""

    id: str = Field(min_length=1)
    value_date: date
    amount: NonNegPaise
    narration: str
    utr_extracted: str | None = None
    raw: dict[str, str] = Field(default_factory=dict[str, str], repr=False)
