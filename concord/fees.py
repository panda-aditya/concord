"""Razorpay fee arithmetic shared by the generator and the matcher (ADR-004). Integer only."""


def round_half_up_div(numerator: int, denominator: int) -> int:
    """`numerator / denominator` rounded half up, for non-negative integers."""
    return (2 * numerator + denominator) // (2 * denominator)


def fee_and_tax(amount: int, fee_bps: int, gst_percent: int) -> tuple[int, int]:
    """Razorpay fee (inclusive of GST) and its GST part, in paise."""
    base_fee = round_half_up_div(amount * fee_bps, 10_000)
    tax = round_half_up_div(base_fee * gst_percent, 100)
    return base_fee + tax, tax


def amount_for_net(net: int, fee_bps: int, gst_percent: int) -> int | None:
    """The smallest payment amount whose net (amount less fee and GST) is exactly `net` paise,
    or None if no amount nets to it."""
    if net <= 0:
        return None
    # fee = amount * rate, rounded twice (the base fee, then its GST), so it's within
    # 1 + gst/200 paise of exact, and the net is within that of amount * (1 - rate). With
    # rate = numerator / denominator, every amount that nets to `net` lies in
    # [(net - slack) / (1 - rate), (net + slack) / (1 - rate)].
    denominator = 10_000 * 100
    numerator = fee_bps * (100 + gst_percent)
    if numerator >= denominator:
        return None  # the fee takes the whole payment, or more
    slack = 2 + gst_percent // 200
    keep = denominator - numerator
    low = max(1, (net - slack) * denominator // keep)
    high = -(-(net + slack) * denominator // keep)
    for amount in range(low, high + 1):
        fee, _tax = fee_and_tax(amount, fee_bps, gst_percent)
        if amount - fee == net:
            return amount
    return None
