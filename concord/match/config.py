"""Matcher settings. Every window, cap and confidence the pipeline uses comes from here."""

import hashlib
import json

from pydantic import BaseModel, ConfigDict, Field

from concord.models import Stage

ALL_STAGES: tuple[Stage, ...] = (Stage.S1, Stage.S2, Stage.S3)


class MatchConfig(BaseModel):
    """Settings for the deterministic pipeline (S1, S2, S3 and the gate).

    Windows are in calendar days. Confidence values are basis points (10000 = certain).
    """

    model_config = ConfigDict(frozen=True, extra="forbid")

    stages: tuple[Stage, ...] = ALL_STAGES
    """Stages to run, for ablation. The gate always runs."""

    # Loop A ---------------------------------------------------------------------------------
    ledger_order_id_keys: tuple[str, ...] = ("rzp_order_id", "razorpay_order_id")
    """Ledger `meta` keys that hold the Razorpay order id, checked in this order."""
    payment_before_ledger_days: int = Field(default=1, ge=0)
    """A payment may predate its ledger entry by at most this many days (clock skew, backdating)."""
    payment_after_ledger_days: int = Field(default=30, ge=0)
    """A payment may follow its ledger entry by at most this many days."""
    followup_days: int = Field(default=120, ge=0)
    """Refunds and dispute rows may follow the ledger entry by at most this many days."""
    fuzzy_receipt_window_days: int = Field(default=3, ge=0)
    """A receipt that only matches at edit distance 1 also needs its first payment within this
    many days of the ledger entry."""

    # Loop B ---------------------------------------------------------------------------------
    bank_max_lag_days: int = Field(default=10, ge=0)
    """A bank credit's value date may follow a settlement's date by at most this many days, and
    never precede it. Covers payout lag, holidays and batching spread."""
    max_deduction_paise: int = Field(default=50_000, ge=0)
    """Largest shortfall treated as a bank deduction when classifying unmatched credits."""
    subset_max_candidates: int = Field(default=24, ge=1)
    """If more settlements than this fall in a credit's window, the search is not attempted and
    the credit goes to review."""
    subset_max_size: int = Field(default=6, ge=2)
    subset_max_solutions: int = Field(default=8, ge=2)
    """Stop enumerating once this many subsets fit; any count above 1 already means abstain."""
    subset_max_nodes: int = Field(default=200_000, ge=1)
    """Work cap per search. A search that hits it is treated as ambiguous, never accepted."""

    # Fees -----------------------------------------------------------------------------------
    gst_percent: int = Field(default=18, ge=0)
    fee_bps: dict[str, int] | None = None
    """Expected fee rate per payment method, if known. None checks only the GST identity."""
    fee_tolerance_paise: int = Field(default=1, ge=0)
    tax_tolerance_paise: int = Field(default=1, ge=0)

    # Confidence (basis points) ----------------------------------------------------------------
    conf_exact: int = 10_000
    conf_a_keyed_arithmetic: int = 9_900
    conf_a_normalised_receipt: int = 9_800
    conf_a_prefixless_receipt: int = 9_500
    conf_a_fuzzy_receipt: int = 9_000
    conf_b_fuzzy_utr: int = 9_500
    conf_b_amount_only: int = 9_000
    conf_b_subset_anchored: int = 9_500
    conf_b_subset_fuzzy_anchor: int = 9_300
    conf_b_subset_unanchored: int = 9_000

    def allows(self, natural: Stage, current: Stage) -> bool:
        """Whether a proposal whose rule belongs to stage `natural` may be accepted during the
        `current` stage's pass. Later passes also accept earlier stages' rules, because
        consuming records can make an earlier rule's pairing unique."""
        return natural in self.stages and ALL_STAGES.index(natural) <= ALL_STAGES.index(current)

    def config_hash(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
