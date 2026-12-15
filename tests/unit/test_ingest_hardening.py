"""Regression tests for ingest edge cases found in review."""

import pytest

from concord.ingest import parse_bank_csv, parse_ledger_csv, parse_ledger_json, parse_recon_items
from concord.ingest.money import parse_rupees

HEADER = "txn_date,value_date,narration,ref_no,debit,credit,balance\n"


@pytest.mark.parametrize(
    ("text", "paise"),
    [
        ("1,23,456.78", 12345678),
        ("123,456.78", 12345678),
        ("1,234", 123400),
        ("12,34,567", 123456700),
        ("₹ 1,499.00", 149900),
        ("INR 10.5", 1050),
        ("-₹ 5", -500),
        ("₹-5", -500),
        ("0.07", 7),
    ],
)
def test_parse_rupees_accepts_valid_grouping(text: str, paise: int) -> None:
    assert parse_rupees(text) == paise


@pytest.mark.parametrize("text", ["1,50", "1 2.50", "12,3456", "1,,234", ",123", "1,234,56", "--5"])
def test_parse_rupees_rejects_bad_grouping(text: str) -> None:
    with pytest.raises(ValueError, match="not a rupee amount"):
        parse_rupees(text)


def test_ledger_json_numbers_are_not_rounded_through_floats() -> None:
    text = (
        '[{"id": "L-1", "receipt": "R-1", "amount_due": 1.00000000000000001,'
        ' "created_at": "2026-12-15T10:00:00+05:30"},'
        ' {"id": "L-2", "receipt": "R-2", "amount_due": 1499.5,'
        ' "created_at": "2026-12-15T10:00:00+05:30"},'
        ' {"id": "L-3", "receipt": "R-3", "amount_due": 1499,'
        ' "created_at": "2026-12-15T10:00:00+05:30"}]'
    )
    result = parse_ledger_json(text)
    assert [(e.id, e.amount_due) for e in result.records] == [("L-2", 149950), ("L-3", 149900)]
    assert len(result.issues) == 1


def test_one_bad_ledger_row_does_not_abort_the_import() -> None:
    json_text = (
        '[{"id": "L-1", "amount_due": "1.00", "created_at": "2026-12-15T10:00:00"},'
        ' {"id": "L-2", "receipt": "R-2", "amount_due": "2.00",'
        ' "created_at": "2026-12-15T10:00:00"}]'
    )
    result = parse_ledger_json(json_text)
    assert [e.id for e in result.records] == ["L-2"]
    assert "missing receipt" in result.issues[0]

    csv_text = (
        "id,receipt,amount_due,created_at\nL-1,R-1\nL-2,R-2,2.00,2026-12-15T10:00:00,extra\n"
        "L-3,R-3,3.00,2026-12-15T10:00:00\n"
    )
    result = parse_ledger_csv(csv_text)
    assert [e.id for e in result.records] == ["L-3"]
    assert len(result.issues) == 2


def _recon_item(**overrides: object) -> dict[str, object]:
    item: dict[str, object] = {
        "entity_id": "pay_X",
        "type": "payment",
        "debit": 0,
        "credit": 97100,
        "amount": 100000,
        "fee": 2900,
        "tax": 0,
        "created_at": 1797309300,
        "settlement_id": "setl_X",
    }
    item.update(overrides)
    return item


def test_recon_booleans_must_be_json_booleans() -> None:
    items = [
        _recon_item(entity_id="pay_1", settled="false"),
        _recon_item(entity_id="pay_2", on_hold=1),
        _recon_item(entity_id="pay_3", settled=False, on_hold=None),
    ]
    result = parse_recon_items(items)  # type: ignore[arg-type]
    assert [t.entity_id for t in result.records] == ["pay_3"]
    assert result.records[0].settled is False
    assert result.records[0].on_hold is False
    assert len(result.issues) == 2


def test_recon_timestamp_out_of_range_is_an_issue() -> None:
    result = parse_recon_items([_recon_item(created_at=10**30)])  # type: ignore[list-item]
    assert result.records == []
    assert "out of range" in result.issues[0]


def test_bank_credit_and_debit_are_validated() -> None:
    text = HEADER + (
        "16/12/2026,16/12/2026,NO AMOUNTS,,,,100.00\n"
        "16/12/2026,16/12/2026,BOTH,,10.00,20.00,110.00\n"
        "16/12/2026,16/12/2026,CHARGES,,5.00,,105.00\n"
        "16/12/2026,16/12/2026,GOOD,,,20.00,125.00\n"
        "16/12/2026,16/12/2026,ZERO CREDIT,,,0.00,125.00\n"
    )
    result = parse_bank_csv(text)
    assert [c.narration for c in result.records] == ["GOOD"]
    assert result.skipped == 1
    assert len(result.issues) == 3


def test_bank_dedupe_keeps_genuine_repeat_postings() -> None:
    text = HEADER + (
        "16/12/2026,16/12/2026,NEFT,,,100.00,1100.00\n"
        "16/12/2026,16/12/2026,NEFT,,,100.00,1200.00\n"
        "16/12/2026,16/12/2026,NEFT,,,100.00,1200.00\n"
    )
    result = parse_bank_csv(text)
    assert [c.id for c in result.records] == ["bnk_000001", "bnk_000002"]
    (dup,) = result.duplicates
    assert (dup.kept_id, dup.dropped_id, dup.kept_index, dup.dropped_index) == (
        "bnk_000002",
        "bnk_000003",
        1,
        2,
    )


def test_duplicate_positions_distinguish_copies() -> None:
    result = parse_recon_items([_recon_item(), _recon_item()])  # type: ignore[list-item]
    (dup,) = result.duplicates
    assert (dup.kept_index, dup.dropped_index) == (0, 1)


@pytest.mark.parametrize(
    "text",
    [
        "\u0967\u0968\u0969",
        "\u0661\u0662\u0663",
        "\uff11\uff12\uff13",
        "0,123",
        "000,123",
        "01,23,456",
    ],
)
def test_parse_rupees_rejects_non_ascii_digits_and_zero_led_groups(text: str) -> None:
    with pytest.raises(ValueError, match="not a rupee amount"):
        parse_rupees(text)


def test_bank_lines_without_balance_are_kept_and_flagged() -> None:
    text = HEADER + ("16/12/2026,16/12/2026,NEFT,,,100.00,\n16/12/2026,16/12/2026,NEFT,,,100.00,\n")
    result = parse_bank_csv(text)
    assert [c.id for c in result.records] == ["bnk_000001", "bnk_000002"]
    assert result.duplicates == []
    assert "no balance" in result.issues[0]


def test_recon_settled_defaults_from_settled_at() -> None:
    unsettled = _recon_item(entity_id="pay_1", settled=None, settled_at=None)
    settled = _recon_item(entity_id="pay_2", settled_at=1797391800)
    result = parse_recon_items([unsettled, settled])  # type: ignore[list-item]
    assert [t.settled for t in result.records] == [False, True]


def test_ledger_json_nested_values_are_kept_as_json() -> None:
    text = (
        '[{"id": "L-1", "receipt": "R-1", "amount_due": "1.00",'
        ' "created_at": "2026-12-15T10:00:00", "tags": {"a": [1, 2]}}]'
    )
    (entry,) = parse_ledger_json(text).records
    assert entry.meta == {"tags": '{"a":["1","2"]}'}
