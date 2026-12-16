from datetime import date
from pathlib import Path

from concord.ingest import (
    BankLine,
    extract_utr,
    format_bank_csv,
    parse_bank_csv,
    parse_bank_lines,
    read_bank_csv,
    utr_candidates,
)


def test_reads_fixture(phase1_dir: Path) -> None:
    result = read_bank_csv(phase1_dir / "bank.csv")
    assert result.issues == []
    assert result.skipped == 1  # the SMS charges debit line
    first, second = result.records
    assert first.id == "bnk_000001"
    assert first.value_date == date(2026, 12, 16)
    assert first.amount == 421570
    assert first.utr_extracted == "1797391800AB12CD"
    assert second.id == "bnk_000003"
    assert second.amount == 125000
    assert second.utr_extracted == "634512345678"


def test_round_trip(phase1_dir: Path) -> None:
    text = (phase1_dir / "bank.csv").read_text(encoding="utf-8")
    lines = parse_bank_lines(text)
    rewritten = format_bank_csv(lines)
    assert parse_bank_lines(rewritten) == lines
    assert format_bank_csv(parse_bank_lines(rewritten)) == rewritten

    def without_raw(t: str) -> list[object]:
        return [c.model_copy(update={"raw": {}}) for c in parse_bank_csv(t).records]

    assert without_raw(rewritten) == without_raw(text)


def test_duplicate_lines_are_dropped_and_recorded() -> None:
    line = BankLine(
        txn_date=date(2026, 12, 16),
        value_date=date(2026, 12, 16),
        narration="NEFT-1797391800AB12CD-RAZORPAY",
        ref_no="",
        credit=1000,
        debit=0,
        balance=1000,
    )
    result = parse_bank_csv(format_bank_csv([line, line]))
    assert [c.id for c in result.records] == ["bnk_000001"]
    assert result.duplicates[0].dropped_id == "bnk_000002"


def test_utr_extraction() -> None:
    assert extract_utr("NEFT-UTIBR52026121512345678-RAZORPAY SOFTWARE") == (
        "UTIBR52026121512345678"
    )
    assert extract_utr("neft/1797391800ab12cd/razorpay") == "1797391800AB12CD"
    assert extract_utr("RAZORPAY SETTLEMENT") is None
    assert extract_utr("RAZORPAY", ref_no="1797391800ab12cd") == "1797391800AB12CD"
    assert utr_candidates("IMPS 123456789012 X 1797391800ab12cd") == [
        "123456789012",
        "1797391800AB12CD",
    ]
