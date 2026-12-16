import json
from datetime import UTC, datetime
from pathlib import Path

from concord.ingest import (
    derive_settlements,
    format_recon_json,
    parse_recon_items,
    parse_recon_json,
    read_recon_json,
)
from concord.models import TxnType


def test_reads_fixture(phase1_dir: Path) -> None:
    result = read_recon_json(phase1_dir / "recon.json")
    assert result.issues == []
    txns = result.records
    assert [t.type for t in txns] == [TxnType.PAYMENT] * 3 + [TxnType.REFUND]
    pay = txns[0]
    assert (pay.amount, pay.fee, pay.tax, pay.credit, pay.debit) == (149900, 3538, 540, 146362, 0)
    assert pay.created_at == datetime(2026, 12, 15, 4, 35, tzinfo=UTC)
    assert pay.order_receipt == "INV-1001"
    assert pay.raw["card_network"] == "Visa"
    refund = txns[3]
    assert refund.net == -50000
    assert refund.payment_id == "pay_Q2b3c4d5e6f7g8"


def test_payment_identity_holds_in_fixture(phase1_dir: Path) -> None:
    for txn in read_recon_json(phase1_dir / "recon.json").records:
        if txn.type is TxnType.PAYMENT:
            assert txn.credit == txn.amount - txn.fee
        if txn.type is TxnType.REFUND:
            assert (txn.debit, txn.credit) == (txn.amount, 0)


def test_round_trip(phase1_dir: Path) -> None:
    original_text = (phase1_dir / "recon.json").read_text(encoding="utf-8")
    first = parse_recon_json(original_text).records
    text = format_recon_json(first)
    second = parse_recon_json(text).records
    assert second == first
    assert format_recon_json(second) == text
    # Every field of every original item survives, including ones Concord doesn't model.
    original_items = json.loads(original_text)["items"]
    written_items = json.loads(text)["items"]
    assert written_items == original_items


def test_accepts_bare_list(phase1_dir: Path) -> None:
    envelope = json.loads((phase1_dir / "recon.json").read_text(encoding="utf-8"))
    assert parse_recon_json(json.dumps(envelope["items"])).records == (
        read_recon_json(phase1_dir / "recon.json").records
    )


def _item(**overrides: object) -> dict[str, object]:
    item: dict[str, object] = {
        "entity_id": "pay_X",
        "type": "payment",
        "debit": 0,
        "credit": 97100,
        "amount": 100000,
        "currency": "INR",
        "fee": 2900,
        "tax": 0,
        "created_at": 1797309300,
        "settled_at": None,
        "settlement_id": "setl_X",
        "settlement_utr": None,
    }
    item.update(overrides)
    return item


def test_missing_utr_and_unsettled_are_allowed() -> None:
    (txn,) = parse_recon_items([_item()]).records  # type: ignore[list-item]
    assert txn.settlement_utr is None
    assert txn.settled_at is None


def test_rejects_float_and_string_amounts_and_other_currencies() -> None:
    items = [
        _item(entity_id="pay_1", credit=97100.0),
        _item(entity_id="pay_2", amount="100000"),
        _item(entity_id="pay_3", fee=True),
        _item(entity_id="pay_4", currency="USD"),
        _item(entity_id="pay_5", tax=3000),  # tax above fee
        _item(entity_id="pay_6", type="chargeback"),
    ]
    result = parse_recon_items(items)  # type: ignore[arg-type]
    assert result.records == []
    assert len(result.issues) == 6


def test_duplicates_are_dropped_and_recorded() -> None:
    items = [_item(), _item(), _item(credit=97000)]
    result = parse_recon_items(items)  # type: ignore[arg-type]
    assert len(result.records) == 1
    assert [d.identical for d in result.duplicates] == [True, False]
    assert len(result.issues) == 1


def test_derive_settlements(phase1_dir: Path) -> None:
    txns = read_recon_json(phase1_dir / "recon.json").records
    result = derive_settlements(txns)
    assert result.issues == []
    (setl,) = result.records
    assert setl.id == "setl_Q9z8y7x6w5v4u3"
    assert setl.amount == 146362 + 247050 + 78158 - 50000 == 421570
    assert setl.fees == 3538 + 2950 + 1792
    assert setl.tax == 540 + 450 + 273
    assert setl.utr == "1797391800ab12cd"
    assert setl.txn_ids == tuple(sorted(t.entity_id for t in txns))
    assert setl.amount == sum(t.credit for t in txns) - sum(t.debit for t in txns)


def test_derive_settlements_reports_conflicting_utrs() -> None:
    items = [
        _item(entity_id="pay_1", settlement_utr="AAA"),
        _item(entity_id="pay_2", settlement_utr="BBB"),
    ]
    txns = parse_recon_items(items).records  # type: ignore[arg-type]
    result = derive_settlements(txns)
    assert result.records[0].utr is None
    assert len(result.issues) == 1
