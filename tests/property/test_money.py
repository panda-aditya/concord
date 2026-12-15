"""Money is always int paise: exact parsing, and floats are rejected everywhere."""

from datetime import UTC, date, datetime

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from concord.ingest import format_rupees, parse_rupees
from concord.models import BankCredit, LedgerEntry, RazorpayTxn, Settlement

paise = st.integers(min_value=-(10**13), max_value=10**13)


@given(paise)
def test_rupee_format_parse_round_trip(value: int) -> None:
    assert parse_rupees(format_rupees(value)) == value


@given(st.integers(min_value=0, max_value=10**11), st.integers(min_value=0, max_value=99))
def test_parse_handles_indian_grouping(whole: int, frac: int) -> None:
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    grouped = ",".join([*groups, tail])
    assert parse_rupees(f"₹ {grouped}.{frac:02d}") == whole * 100 + frac


@given(st.floats(allow_nan=False, allow_infinity=False))
def test_format_rejects_floats(value: float) -> None:
    with pytest.raises(TypeError):
        format_rupees(value)  # type: ignore[arg-type]


@pytest.mark.parametrize("text", ["1.234", "1e5", "", "₹", "1.2.3", "--1", "12,34.5x"])
def test_parse_rejects_malformed(text: str) -> None:
    with pytest.raises(ValueError, match="not a rupee amount"):
        parse_rupees(text)


NOW = datetime(2026, 12, 15, tzinfo=UTC)
MONEY_FIELDS = {
    LedgerEntry: (
        {"id": "L", "receipt": "R", "amount_due": 1, "created_at": NOW},
        ["amount_due"],
    ),
    RazorpayTxn: (
        {
            "entity_id": "pay_1",
            "type": "payment",
            "credit": 1,
            "debit": 0,
            "amount": 1,
            "fee": 0,
            "tax": 0,
            "settlement_id": "setl_1",
            "created_at": NOW,
        },
        ["credit", "debit", "amount", "fee", "tax"],
    ),
    Settlement: (
        {"id": "setl_1", "amount": 1, "fees": 0, "tax": 0, "created_at": NOW, "txn_ids": ()},
        ["amount", "fees", "tax"],
    ),
    BankCredit: (
        {"id": "bnk_1", "value_date": date(2026, 12, 15), "amount": 1, "narration": ""},
        ["amount"],
    ),
}


@pytest.mark.parametrize("model", list(MONEY_FIELDS), ids=lambda m: m.__name__)
@given(value=st.floats(allow_nan=False, allow_infinity=False, min_value=0, max_value=1e12))
def test_models_reject_float_money(model: type, value: float) -> None:
    base, fields = MONEY_FIELDS[model]
    model(**base)  # the valid base constructs
    for field in fields:
        with pytest.raises(ValidationError):
            model(**{**base, field: value})


@pytest.mark.parametrize("model", list(MONEY_FIELDS), ids=lambda m: m.__name__)
def test_models_reject_bool_and_string_money(model: type) -> None:
    base, fields = MONEY_FIELDS[model]
    for field in fields:
        for bad in (True, "1"):
            with pytest.raises(ValidationError):
                model(**{**base, field: bad})


def test_naive_datetimes_are_rejected() -> None:
    base, _ = MONEY_FIELDS[LedgerEntry]
    with pytest.raises(ValidationError):
        LedgerEntry(**{**base, "created_at": datetime(2026, 12, 15)})  # noqa: DTZ001
