"""Adapter for bank statement CSV exports.

The default format follows a common Indian bank export: `txn_date, value_date, narration,
ref_no, debit, credit, balance`, dates as `DD/MM/YYYY`, amounts in rupees with optional grouping
commas. Only credit lines become `BankCredit`s; debit lines are counted as skipped. Each line
gets a stable id `bnk_<line>` from its position in the file, since statements carry no ids.
"""

import csv
import io
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from pydantic import ValidationError

from concord.ingest.csvrows import cell_count_problem, csv_rows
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


def _amount(row: Mapping[str | None, str | list[str] | None], column: str) -> int | None:
    """The amount in a debit or credit cell: None if blank, else paise (0 allowed)."""
    value = row.get(column)
    text = value.strip() if isinstance(value, str) else ""
    return parse_rupees(text) if text else None


def _text(row: Mapping[str | None, str | list[str] | None], column: str) -> str:
    value = row.get(column)
    return value.strip() if isinstance(value, str) else ""


def _balance(row: Mapping[str | None, str | list[str] | None], column: str) -> int | None:
    """The running balance, or None if it's blank or unreadable."""
    text = _text(row, column)
    try:
        return parse_rupees(text) if text else None
    except ValueError:
        return None


def parse_bank_csv(text: str, fmt: BankCsvFormat = DEFAULT_FORMAT) -> IngestResult[BankCredit]:
    """Parse a statement into credits.

    A line counts as a skipped debit only if it has a positive debit and no credit. A line with
    neither amount, with both, or with a negative one is reported as an issue, and so is a
    line with more or fewer cells than the header.

    A later line is dropped as a duplicate only when every column matches an earlier one,
    running balance included, and the balance didn't move by this credit since the line
    before. Two genuine postings of the same amount usually leave different balances. When
    they leave the same one (a debit in between brought it back), the balance chain still
    shows the second posting, so it's kept. This assumes oldest-first order; in newest-first
    order such a repeat is dropped as a duplicate.
    """
    reader = csv.DictReader(io.StringIO(text, newline=""))
    required = {fmt.value_date, fmt.narration, fmt.credit}
    missing = required - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"bank CSV is missing columns: {sorted(missing)}")

    credits: list[BankCredit] = []
    duplicates: list[Duplicate] = []
    issues: list[str] = []
    skipped = 0
    seen: dict[tuple[tuple[str, str], ...], tuple[int, str]] = {}
    previous_balance: int | None = None
    for line, item in enumerate(csv_rows(reader), start=1):
        if isinstance(item, csv.Error):
            issues.append(f"bank line {line}: {item}")
            previous_balance = None
            continue
        row = item
        balance = _balance(row, fmt.balance)
        before, previous_balance = previous_balance, balance
        try:
            problem = cell_count_problem(row)
            if problem:
                raise ValueError(problem)
            credit_amount = _amount(row, fmt.credit)
            debit_amount = _amount(row, fmt.debit)
            if (credit_amount or 0) < 0 or (debit_amount or 0) < 0:
                raise ValueError("debit and credit can't be negative")
            if credit_amount and debit_amount:
                raise ValueError("both debit and credit are set")
            if not credit_amount:
                if debit_amount:
                    skipped += 1
                    continue
                raise ValueError("neither debit nor credit is set")
            narration = _text(row, fmt.narration)
            ref_no = _text(row, fmt.ref_no)
            credit = BankCredit(
                id=bank_line_id(line),
                value_date=_parse_date(_text(row, fmt.value_date), fmt.date_format),
                amount=credit_amount,
                narration=narration,
                utr_extracted=extract_utr(narration, ref_no or None),
                raw={k: v for k, v in row.items() if isinstance(k, str) and isinstance(v, str)},
            )
        except (ValueError, ValidationError) as exc:
            issues.append(f"bank line {line}: {exc}")
            continue
        key = tuple(
            (k, v.strip()) for k, v in row.items() if isinstance(k, str) and isinstance(v, str)
        )
        found = seen.get(key)
        if found is not None and balance is None:
            # Without a running balance, a repeat line can't be told apart from a genuine second
            # posting of the same amount. Keep it and let a human decide.
            issues.append(
                f"bank line {line}: identical to {found[1]} and no balance to tell them apart; "
                "kept both"
            )
            credits.append(credit)
            continue
        if found is not None and before is not None and before + credit_amount == balance:
            # The balance moved by exactly this credit since the line before: a second posting
            # that repeats an earlier line, not a copy of it. Later copies repeat this one.
            seen[key] = (line - 1, credit.id)
            credits.append(credit)
            continue
        if found is not None:
            duplicates.append(
                Duplicate(
                    kept_id=found[1],
                    dropped_id=credit.id,
                    identical=True,
                    kept_index=found[0],
                    dropped_index=line - 1,
                )
            )
            continue
        seen[key] = (line - 1, credit.id)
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
    for row in csv.DictReader(io.StringIO(text, newline="")):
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
