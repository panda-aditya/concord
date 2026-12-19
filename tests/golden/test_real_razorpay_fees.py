"""The five payments of the first live Razorpay test-mode run (`2612180442`, ADR-024), with the
fee and GST Razorpay itself charged.

Every synthetic dataset and the offline fake compute GST with ADR-004's formula, so they can't
tell whether the fee check accepts Razorpay's real numbers. These can: on the two amounts with
paise, Razorpay's GST is one paisa under round-half-up (DOMAIN.md, fee model), right at the
check's tolerance. If the tolerance or the formula changes so that real payments become fee
anomalies, these fail.
"""

import pytest
from builders import inputs, ledger, payment

from concord.match import MatchConfig, run_matcher
from concord.match.common import fee_problem
from concord.models import ExceptionCategory, Loop, RazorpayTxn

# (payment id, order id, receipt, amount, fee incl. GST, GST), all paise, as Razorpay reported
# them for wallet payments captured on 18 December 2026.
REAL_PAYMENTS = (
    ("pay_UDNqyMsHGWJ0YN", "order_UDNj7H1xbb141A", "INV-2612180442001", 193_050, 4_555, 694),
    ("pay_UDNrNpKjKVEHY9", "order_UDNj7RHaztFY0r", "INV-2612180442002", 99_900, 2_358, 360),
    ("pay_UDNrmwBiwQJ6cL", "order_UDNj7Ztd0S0HqN", "INV-2612180442003", 149_900, 3_538, 540),
    ("pay_UDNsFGF738jp23", "order_UDNj7jI50qyRUN", "INV-2612180442004", 282_950, 6_677, 1_018),
    ("pay_UDNshAiSbDA4kY", "order_UDNj7rOyilhrM8", "INV-2612180442005", 79_900, 1_886, 288),
)
OFF_BY_ONE = {"pay_UDNqyMsHGWJ0YN", "pay_UDNsFGF738jp23"}
"""GST one paisa under round-half-up: 694 for 694.98, 1,018 for 1,018.62."""


def _txns() -> list[RazorpayTxn]:
    return [
        payment(pid, amount, order_id=oid, receipt=receipt, fee=(fee, tax), method="wallet")
        for pid, oid, receipt, amount, fee, tax in REAL_PAYMENTS
    ]


@pytest.mark.parametrize(
    "config",
    [MatchConfig(), MatchConfig(fee_bps={"wallet": 200})],
    ids=["gst-identity", "with-wallet-rate"],
)
def test_razorpays_real_fees_pass_the_fee_check(config: MatchConfig) -> None:
    for txn in _txns():
        assert fee_problem(txn, config) is None, txn.entity_id


def test_razorpays_real_payments_match_their_orders_with_no_fee_anomaly() -> None:
    txns = tuple(_txns())
    books = tuple(
        ledger(f"L-{receipt.removeprefix('INV-')}", receipt, amount, order_id=oid)
        for _, oid, receipt, amount, _, _ in REAL_PAYMENTS
    )
    result = run_matcher(inputs(ledger=books, txns=txns), MatchConfig(fee_bps={"wallet": 200}))
    loop_a = [p for p in result.accepted if p.loop is Loop.A]
    assert len(loop_a) == len(REAL_PAYMENTS)
    assert not [x for x in result.exceptions if x.category is ExceptionCategory.FEE_ANOMALY]


def test_the_tolerance_is_what_admits_the_two_off_by_one_amounts() -> None:
    """Why the tolerance stays: with none, two of five real payments become fee anomalies."""
    strict = MatchConfig(tax_tolerance_paise=0)
    flagged = {t.entity_id for t in _txns() if fee_problem(t, strict) is not None}
    assert flagged == OFF_BY_ONE
