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
    # The net of an amount is within a paisa or two of amount * (1 - rate), so search near it.
    rate_denominator = 10_000 * 100
    rate_numerator = fee_bps * (100 + gst_percent)
    guess = net * rate_denominator // (rate_denominator - rate_numerator)
    for amount in range(max(1, guess - 5), guess + 6):
        fee, _tax = fee_and_tax(amount, fee_bps, gst_percent)
        if amount - fee == net:
            return amount
    return None
