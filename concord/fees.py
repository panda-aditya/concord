"""Razorpay fee arithmetic shared by the generator and the matcher (ADR-004). Integer only."""


def round_half_up_div(numerator: int, denominator: int) -> int:
    """`numerator / denominator` rounded half up, for non-negative integers."""
    return (2 * numerator + denominator) // (2 * denominator)


def fee_and_tax(amount: int, fee_bps: int, gst_percent: int) -> tuple[int, int]:
    """Razorpay fee (inclusive of GST) and its GST part, in paise."""
    base_fee = round_half_up_div(amount * fee_bps, 10_000)
    tax = round_half_up_div(base_fee * gst_percent, 100)
    return base_fee + tax, tax
