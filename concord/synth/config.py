"""Generator configuration: business parameters, the noise model and difficulty presets.

Floats are allowed here (probabilities and distribution parameters). Nothing in this module is
money: amounts are drawn from these parameters and converted to int paise in the generator.
"""

import hashlib
import json
import math
from datetime import date
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

Prob = Annotated[float, Field(ge=0.0, le=1.0)]

_MAX_ORDER_RUPEES = 1_000_000_000
"""₹100 crore: an upper bound on any order amount, far above any realistic one."""
_MAX_WEIGHT = 1_000_000
"""Bucket weights pass through a float when sampled; this keeps them exact."""


class NoiseConfig(BaseModel):
    """Noise knobs, each a probability (0 to 1) except `date_lag_days`."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    batching_rate: Prob = 0.0
    """Chance that the next settlement is credited in the same bank line as the previous one."""
    utr_missing_rate: Prob = 0.0
    """Chance a settlement's bank line carries no UTR, neither in the narration nor the ref."""
    utr_garble_rate: Prob = 0.0
    """Chance the UTR on a bank line has two adjacent characters swapped or one dropped."""
    narration_noise: Prob = 0.0
    """Chance a narration is truncated, re-cased or given a different bank prefix."""
    date_lag_days: int = Field(default=0, ge=0, le=7)
    """Bank value date lags the settlement date by 0 to this many business days."""
    receipt_mismatch_rate: Prob = 0.0
    """Chance the ledger's receipt differs from the order receipt (prefix, zeros, typo)."""
    partial_refund_rate: Prob = 0.0
    """Chance a paid order gets a partial refund (booked in the ledger)."""
    full_refund_rate: Prob = 0.0
    """Chance a paid order is fully refunded and cancelled in the ledger."""
    dispute_rate: Prob = 0.0
    """Chance a payment is disputed: funds held, then won (released) or lost."""
    adjustment_rate: Prob = 0.0
    """Adjustments per settlement with no ledger counterpart (Razorpay fee corrections etc.)."""
    unexplained_delta_rate: Prob = 0.0
    """Chance a bank credit arrives short by a small amount no record explains."""
    orphan_rate: Prob = 0.0
    """Rate of orphans in each source: unpaid ledger entries, unbooked payments, stray credits."""
    duplicate_rate: Prob = 0.0
    """Chance each exported row is duplicated in its export."""
    tie_rate: Prob = 0.0
    """Chance a settlement gets one extra, ordinary order sized so the settlement's total equals,
    to the paisa, that of a larger settlement from the previous week (when there is one). A bank
    credit for either can then be paid by either, so amounts alone can't say which it was."""


class SynthConfig(BaseModel):
    """Everything that defines a dataset, apart from the seed."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    preset: str = "custom"
    n_orders: int = Field(default=500, ge=1, le=1_000_000)
    orders_per_day: int = Field(default=12, ge=1)
    start_date: date = date(2026, 11, 2)
    settlement_days: int = Field(default=2, ge=1, le=10)
    """Settlement cycle T+N in business days. At least 1: the generator settles a day's
    payments at mid-day, so T+0 would settle evening payments before they exist."""
    holidays: tuple[date, ...] = (
        date(2026, 11, 9),
        date(2026, 11, 24),
        date(2026, 12, 25),
    )
    """Bank holidays (illustrative). Weekends are always non-business days."""

    fee_bps: dict[str, int] = Field(
        default_factory=lambda: {"upi": 150, "card": 200, "netbanking": 190, "wallet": 210}
    )
    """Razorpay fee rate per payment method, in basis points of the amount (before GST)."""
    gst_percent: int = 18
    method_mix: dict[str, float] = Field(
        default_factory=lambda: {"upi": 0.55, "card": 0.25, "netbanking": 0.12, "wallet": 0.08}
    )

    amount_buckets_rupees: tuple[tuple[int, int, int], ...] = (
        (5, 10, 199),
        (12, 200, 499),
        (20, 500, 999),
        (25, 1_000, 1_999),
        (18, 2_000, 3_999),
        (11, 4_000, 7_999),
        (6, 8_000, 19_999),
        (2, 20_000, 59_999),
        (1, 60_000, 200_000),
    )
    """Order amount histogram as (weight, min rupees, max rupees): many small, few large,
    median around ₹1,500. Integer-only, so sampling is identical on every platform."""
    price_points_rupees: tuple[int, ...] = (199, 299, 499, 799, 999, 1499, 1999, 2499)
    price_point_rate: Prob = 0.3
    """Share of orders priced at a catalogue price point. Higher means more equal amounts."""
    whole_rupee_rate: Prob = 0.85
    """Share of other orders whose amount is a whole number of rupees."""

    split_payment_rate: Prob = 0.02
    """Chance an order is paid in 2 or 3 payments that sum to the amount."""
    partial_payment_rate: Prob = 0.01
    """Chance an order is only partly paid (a true exception)."""
    ledger_order_id_rate: Prob = 1.0
    """Chance the ledger records the Razorpay order id in its metadata."""
    dispute_win_rate: Prob = 0.6
    snapshot_cutoff: bool = True
    """Take the exports on a snapshot day: later settlements stay unprocessed (no UTR) and later
    bank credits are not on the statement yet."""
    snapshot_lag_days: int = Field(default=2, ge=0, le=30)
    """Snapshot day = last order day + this many business days."""

    opening_balance_paise: int = 50_000_000
    bank_charge_lines_per_week: int = 1

    noise: NoiseConfig = NoiseConfig()

    @model_validator(mode="after")
    def _check(self) -> "SynthConfig":
        if not self.method_mix:
            raise ValueError("method_mix is empty")
        missing = sorted(set(self.method_mix) - set(self.fee_bps))
        if missing:
            raise ValueError(f"methods without a fee rate: {missing}")
        if not all(0 < w < math.inf for w in self.method_mix.values()):
            raise ValueError("method_mix weights must be positive and finite")
        if any(bps < 0 for bps in self.fee_bps.values()):
            raise ValueError("fee_bps must be non-negative")
        if not self.amount_buckets_rupees:
            raise ValueError("amount_buckets_rupees is empty")
        for weight, low, high in self.amount_buckets_rupees:
            if not (0 < weight <= _MAX_WEIGHT and 1 <= low <= high <= _MAX_ORDER_RUPEES):
                raise ValueError(f"bad amount bucket {(weight, low, high)}")
        if not self.price_points_rupees or not all(
            1 <= p <= _MAX_ORDER_RUPEES for p in self.price_points_rupees
        ):
            raise ValueError(f"price points must be from ₹1 to ₹{_MAX_ORDER_RUPEES}")
        return self

    @property
    def n_days(self) -> int:
        return max(1, -(-self.n_orders // self.orders_per_day))

    def config_hash(self) -> str:
        """Stable hash of the configuration, for reports and dataset metadata."""
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


PRESETS: dict[str, SynthConfig] = {
    "easy": SynthConfig(
        preset="easy",
        price_point_rate=0.2,
        split_payment_rate=0.02,
        partial_payment_rate=0.0,
        ledger_order_id_rate=1.0,
        noise=NoiseConfig(
            date_lag_days=1,
            partial_refund_rate=0.02,
            full_refund_rate=0.01,
            orphan_rate=0.01,
        ),
    ),
    "realistic": SynthConfig(
        preset="realistic",
        price_point_rate=0.3,
        split_payment_rate=0.03,
        partial_payment_rate=0.01,
        ledger_order_id_rate=0.7,
        noise=NoiseConfig(
            batching_rate=0.1,
            utr_missing_rate=0.05,
            utr_garble_rate=0.03,
            narration_noise=0.3,
            date_lag_days=2,
            receipt_mismatch_rate=0.05,
            partial_refund_rate=0.04,
            full_refund_rate=0.02,
            dispute_rate=0.01,
            adjustment_rate=0.05,
            unexplained_delta_rate=0.02,
            orphan_rate=0.02,
            duplicate_rate=0.01,
            tie_rate=0.03,
        ),
    ),
    "hard": SynthConfig(
        preset="hard",
        price_point_rate=0.45,
        split_payment_rate=0.05,
        partial_payment_rate=0.02,
        ledger_order_id_rate=0.4,
        noise=NoiseConfig(
            batching_rate=0.3,
            utr_missing_rate=0.15,
            utr_garble_rate=0.1,
            narration_noise=0.6,
            date_lag_days=3,
            receipt_mismatch_rate=0.15,
            partial_refund_rate=0.08,
            full_refund_rate=0.03,
            dispute_rate=0.03,
            adjustment_rate=0.15,
            unexplained_delta_rate=0.05,
            orphan_rate=0.05,
            duplicate_rate=0.03,
            tie_rate=0.08,
        ),
    ),
    "adversarial": SynthConfig(
        preset="adversarial",
        price_point_rate=0.7,
        split_payment_rate=0.08,
        partial_payment_rate=0.04,
        ledger_order_id_rate=0.2,
        noise=NoiseConfig(
            batching_rate=0.5,
            utr_missing_rate=0.35,
            utr_garble_rate=0.2,
            narration_noise=0.9,
            date_lag_days=3,
            receipt_mismatch_rate=0.3,
            partial_refund_rate=0.12,
            full_refund_rate=0.04,
            dispute_rate=0.05,
            adjustment_rate=0.3,
            unexplained_delta_rate=0.1,
            orphan_rate=0.1,
            duplicate_rate=0.05,
            tie_rate=0.15,
        ),
    ),
}


def preset_config(name: str, n_orders: int) -> SynthConfig:
    try:
        base = PRESETS[name]
    except KeyError:
        raise ValueError(f"unknown preset {name!r}; choose from {sorted(PRESETS)}") from None
    return SynthConfig.model_validate({**base.model_dump(), "n_orders": n_orders})


def clean_config(n_orders: int) -> SynthConfig:
    """No noise and nothing that produces an exception: every record belongs to a true match."""
    return SynthConfig(
        preset="clean",
        n_orders=n_orders,
        split_payment_rate=0.02,
        partial_payment_rate=0.0,
        snapshot_cutoff=False,
        bank_charge_lines_per_week=0,
        noise=NoiseConfig(),
    )
