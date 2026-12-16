from datetime import UTC, datetime
from pathlib import Path

import pytest

from concord.ingest import format_ledger_csv, parse_ledger_csv, parse_ledger_json, read_ledger_csv
from concord.models import LedgerStatus


def test_reads_fixture(phase1_dir: Path) -> None:
    result = read_ledger_csv(phase1_dir / "ledger.csv")
    assert result.issues == []
    assert result.duplicates == []
    assert [e.id for e in result.records] == ["L-1001", "L-1002", "L-1003", "L-1004"]
    first = result.records[0]
    assert first.amount_due == 149900
    assert first.created_at == datetime(2026, 12, 15, 4, 30, tzinfo=UTC)
    assert first.status is LedgerStatus.PAID
    assert first.meta == {"channel": "web"}
    third = result.records[2]
    assert third.amount_due == 79950
    assert third.customer_ref is None
    assert result.records[3].meta == {}


def test_round_trip(phase1_dir: Path) -> None:
    first = read_ledger_csv(phase1_dir / "ledger.csv").records
    text = format_ledger_csv(first)
    second = parse_ledger_csv(text).records
    assert second == first
    assert format_ledger_csv(second) == text


def test_naive_timestamp_is_read_as_ist() -> None:
    text = "id,receipt,amount_due,created_at\nL-1,R-1,10,2026-12-15T05:30:00\n"
    (entry,) = parse_ledger_csv(text).records
    assert entry.created_at == datetime(2026, 12, 15, 0, 0, tzinfo=UTC)


def test_bad_rows_are_reported_not_dropped_silently() -> None:
    text = (
        "id,receipt,amount_due,created_at\n"
        "L-1,R-1,10.005,2026-12-15T05:30:00\n"  # sub-paise amount
        "L-2,R-2,abc,2026-12-15T05:30:00\n"
        "L-3,R-3,1.50,2026-12-15T05:30:00\n"
    )
    result = parse_ledger_csv(text)
    assert [e.id for e in result.records] == ["L-3"]
    assert len(result.issues) == 2
    assert result.issues[0].startswith("ledger line 2")


def test_duplicates_are_dropped_and_recorded() -> None:
    row = "L-1,R-1,10.00,2026-12-15T05:30:00+05:30\n"
    text = "id,receipt,amount_due,created_at\n" + row + row + "L-1,R-1,11.00,2026-12-15T05:30:00\n"
    result = parse_ledger_csv(text)
    assert len(result.records) == 1
    assert [d.identical for d in result.duplicates] == [True, False]
    assert len(result.issues) == 1


def test_missing_columns_raise() -> None:
    with pytest.raises(ValueError, match="missing columns"):
        parse_ledger_csv("id,receipt\nL-1,R-1\n")


def test_json_matches_csv(phase1_dir: Path) -> None:
    json_text = (
        '[{"id": "L-1001", "receipt": "INV-1001", "customer_ref": "CUST-77",'
        ' "amount_due": "1499.00", "created_at": "2026-12-15T10:00:00+05:30",'
        ' "status": "paid", "channel": "web"}]'
    )
    from_json = parse_ledger_json(json_text).records
    from_csv = read_ledger_csv(phase1_dir / "ledger.csv").records[:1]
    assert from_json == from_csv
