"""Adapter for bank statement CSV exports.

The default format follows a common Indian bank export: `txn_date, value_date, narration,
ref_no, debit, credit, balance`, dates as `DD/MM/YYYY`, amounts in rupees with optional grouping
commas. Only credit lines become `BankCredit`s; debit lines are counted as skipped. Each line
gets a stable id `bnk_<line>` from its position in the file, since statements carry no ids.
"""

import csv
import io
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from pydantic import ValidationError

from concord.ingest.money import format_rupees, parse_rupees
from concord.ingest.narration import extract_utr
from concord.ingest.result import Duplicate, IngestResult
from concord.models import BankCredit


@dataclass(frozen=True)
class BankCsvFormat:
    txn_date: str = "txn_date"
    value_date: str = "value_date"
    narration: str = "narration"
    ref_no: str = "ref_no"
    debit: str = "debit"
    credit: str = "credit"
    balance: str = "balance"
    date_format: str = "%d/%m/%Y"

    @property
    def columns(self) -> tuple[str, ...]:
        return (
            self.txn_date,
            self.value_date,
            self.narration,
            self.ref_no,
            self.debit,
            self.credit,
            self.balance,
        )


DEFAULT_FORMAT = BankCsvFormat()


def bank_line_id(line: int) -> str:
    """Id for the `line`-th data row (1-based, header excluded)."""
    return f"bnk_{line:06d}"


def _parse_date(text: str, fmt: str) -> date:
    return datetime.strptime(text.strip(), fmt).date()  # noqa: DTZ007 - a calendar date, no time


def parse_bank_csv(text: str, fmt: BankCsvFormat = DEFAULT_FORMAT) -> IngestResult[BankCredit]:
    reader = csv.DictReader(io.StringIO(text))
    required = {fmt.value_date, fmt.narration, fmt.credit}
    missing = required - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"bank CSV is missing columns: {sorted(missing)}")

    credits: list[BankCredit] = []
    duplicates: list[Duplicate] = []
    issues: list[str] = []
    skipped = 0
    seen: dict[tuple[date, int, str, str], str] = {}
    for line, row in enumerate(reader, start=1):
        credit_text = (row.get(fmt.credit) or "").strip()
        try:
            if not credit_text or parse_rupees(credit_text) == 0:
                skipped += 1
                continue
            narration = (row.get(fmt.narration) or "").strip()
            ref_no = (row.get(fmt.ref_no) or "").strip()
            credit = BankCredit(
                id=bank_line_id(line),
                value_date=_parse_date(row[fmt.value_date], fmt.date_format),
                amount=parse_rupees(credit_text),
                narration=narration,
                utr_extracted=extract_utr(narration, ref_no or None),
                raw={k: v for k, v in row.items() if v is not None},
            )
        except (ValueError, ValidationError) as exc:
            issues.append(f"bank line {line}: {exc}")
            continue
        key = (credit.value_date, credit.amount, credit.narration, ref_no)
        first_id = seen.get(key)
        if first_id is not None:
            duplicates.append(Duplicate(kept_id=first_id, dropped_id=credit.id, identical=True))
            continue
        seen[key] = credit.id
        credits.append(credit)
    return IngestResult(records=credits, duplicates=duplicates, issues=issues, skipped=skipped)


def read_bank_csv(path: Path, fmt: BankCsvFormat = DEFAULT_FORMAT) -> IngestResult[BankCredit]:
    return parse_bank_csv(path.read_text(encoding="utf-8"), fmt)


@dataclass(frozen=True)
class BankLine:
    """One statement line as written by the generator: a credit or a debit, never both."""

    txn_date: date
    value_date: date
    narration: str
    ref_no: str
    credit: int
    debit: int
    balance: int


def format_bank_csv(lines: Iterable[BankLine], fmt: BankCsvFormat = DEFAULT_FORMAT) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(fmt.columns), lineterminator="\n")
    writer.writeheader()
    for line in lines:
        writer.writerow(
            {
                fmt.txn_date: line.txn_date.strftime(fmt.date_format),
                fmt.value_date: line.value_date.strftime(fmt.date_format),
                fmt.narration: line.narration,
                fmt.ref_no: line.ref_no,
                fmt.debit: format_rupees(line.debit) if line.debit else "",
                fmt.credit: format_rupees(line.credit) if line.credit else "",
                fmt.balance: format_rupees(line.balance),
            }
        )
    return out.getvalue()


def write_bank_csv(
    lines: Iterable[BankLine], path: Path, fmt: BankCsvFormat = DEFAULT_FORMAT
) -> None:
    path.write_text(format_bank_csv(lines, fmt), encoding="utf-8", newline="")


def parse_bank_lines(text: str, fmt: BankCsvFormat = DEFAULT_FORMAT) -> list[BankLine]:
    """Parse every statement line (credits and debits) without filtering or deduping.

    Used to round-trip statements and by tests; the pipeline uses `parse_bank_csv`.
    """
    lines: list[BankLine] = []
    for row in csv.DictReader(io.StringIO(text)):
        credit = (row.get(fmt.credit) or "").strip()
        debit = (row.get(fmt.debit) or "").strip()
        lines.append(
            BankLine(
                txn_date=_parse_date(row[fmt.txn_date], fmt.date_format),
                value_date=_parse_date(row[fmt.value_date], fmt.date_format),
                narration=(row.get(fmt.narration) or "").strip(),
                ref_no=(row.get(fmt.ref_no) or "").strip(),
                credit=parse_rupees(credit) if credit else 0,
                debit=parse_rupees(debit) if debit else 0,
                balance=parse_rupees(row[fmt.balance]),
            )
        )
    return lines
