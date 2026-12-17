"""Adapter for the merchant's internal ledger (orders or invoices) as CSV or JSON.

CSV columns: `id, receipt, customer_ref, amount_due, created_at, status`, plus any extra
columns, which are kept in `meta`. `amount_due` is in rupees (e.g. `1499.00`) and parsed
exactly to paise. `created_at` is ISO 8601; without an offset it's read as IST.
"""

import csv
import io
import json
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from concord.ingest.csvrows import cell_count_problem, csv_rows
from concord.ingest.money import format_rupees, parse_rupees
from concord.ingest.result import Duplicate, IngestResult
from concord.ingest.timeutil import IST, parse_timestamp
from concord.models import LedgerEntry, LedgerStatus

LEDGER_COLUMNS = ("id", "receipt", "customer_ref", "amount_due", "created_at", "status")


def _cell(row: Mapping[str | None, str | list[str] | None], key: str) -> str:
    value = row.get(key)
    return value.strip() if isinstance(value, str) else ""


def _required(row: Mapping[str | None, str | list[str] | None], key: str) -> str:
    value = _cell(row, key)
    if not value:
        raise ValueError(f"missing {key}")
    return value


class _JsonNumber(str):
    """A JSON number kept as its source text, so it never passes through a binary float and
    stays distinguishable from a string holding the same digits."""

    __slots__ = ()


def _reject_constant(name: str) -> object:
    raise ValueError(f"{name} is not valid JSON")


def _compact(value: object) -> str:
    """Compact JSON for a parsed value, writing numbers back exactly as they were written."""
    if isinstance(value, _JsonNumber):
        return str(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "[" + ",".join(_compact(v) for v in cast(list[object], value)) + "]"
    if isinstance(value, dict):
        fields = cast(dict[object, object], value).items()
        inner = ",".join(
            f"{json.dumps(str(k), ensure_ascii=False)}:{_compact(v)}" for k, v in fields
        )
        return "{" + inner + "}"
    raise ValueError(f"unexpected JSON value {value!r}")


def _json_cell(value: object) -> str:
    """A JSON value as cell text: scalars as written, objects and arrays as compact JSON."""
    if value is None:
        return ""
    if isinstance(value, dict | list):
        return _compact(cast(object, value))
    return str(value)


def _entry_from_row(row: Mapping[str | None, str | list[str] | None]) -> LedgerEntry:
    problem = cell_count_problem(row)
    if problem:
        raise ValueError(problem)
    meta = {k: v for k, v in row.items() if isinstance(k, str) and k not in LEDGER_COLUMNS and v}
    return LedgerEntry(
        id=_required(row, "id"),
        receipt=_required(row, "receipt"),
        customer_ref=_cell(row, "customer_ref") or None,
        amount_due=parse_rupees(_required(row, "amount_due")),
        created_at=parse_timestamp(_required(row, "created_at"), IST),
        status=LedgerStatus((_cell(row, "status") or "open").lower()),
        meta={k: v for k, v in meta.items() if isinstance(v, str)},
    )


def _dedupe(
    entries: Iterable[tuple[int, LedgerEntry]], issues: list[str]
) -> IngestResult[LedgerEntry]:
    seen: dict[str, tuple[int, LedgerEntry]] = {}
    kept: list[LedgerEntry] = []
    duplicates: list[Duplicate] = []
    variants: list[LedgerEntry] = []
    for index, entry in entries:
        found = seen.get(entry.id)
        if found is None:
            seen[entry.id] = (index, entry)
            kept.append(entry)
            continue
        first_index, first = found
        identical = first == entry
        duplicates.append(
            Duplicate(
                kept_id=first.id,
                dropped_id=entry.id,
                identical=identical,
                kept_index=first_index,
                dropped_index=index,
            )
        )
        if not identical:
            issues.append(f"ledger id {entry.id} appears twice with different contents")
            variants.append(entry)
    return IngestResult(records=kept, duplicates=duplicates, issues=issues, variants=variants)


def parse_ledger_csv(text: str) -> IngestResult[LedgerEntry]:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    missing = {"id", "receipt", "amount_due", "created_at"} - set(reader.fieldnames or ())
    if missing:
        raise ValueError(f"ledger CSV is missing columns: {sorted(missing)}")
    entries: list[tuple[int, LedgerEntry]] = []
    issues: list[str] = []
    for line_no, row in enumerate(csv_rows(reader), start=2):
        if isinstance(row, csv.Error):
            issues.append(f"ledger line {line_no}: {row}")
            continue
        try:
            entries.append((line_no - 2, _entry_from_row(row)))
        except (ValueError, ValidationError) as exc:
            issues.append(f"ledger line {line_no}: {exc}")
    return _dedupe(entries, issues)


def read_ledger_csv(path: Path) -> IngestResult[LedgerEntry]:
    return parse_ledger_csv(path.read_text(encoding="utf-8"))


def parse_ledger_json(text: str) -> IngestResult[LedgerEntry]:
    """Parse a JSON array of objects with the same fields as the CSV (amounts in rupees).

    Numbers are kept as their original text, so `1499.005` is rejected as sub-paise instead of
    being rounded through a binary float, and nested `[1]` and `["1"]` stay different. `NaN`
    and `Infinity` aren't JSON and are rejected.
    """
    data = json.loads(
        text,
        parse_float=_JsonNumber,
        parse_int=_JsonNumber,
        parse_constant=_reject_constant,
    )
    if not isinstance(data, list):
        raise ValueError("ledger JSON must be an array of objects")
    entries: list[tuple[int, LedgerEntry]] = []
    issues: list[str] = []
    for index, item in enumerate(cast(list[object], data)):
        if not isinstance(item, dict):
            issues.append(f"ledger item {index}: not an object")
            continue
        fields = cast(dict[object, object], item)
        row: dict[str | None, str | list[str] | None] = {
            str(k): _json_cell(v) for k, v in fields.items()
        }
        try:
            entries.append((index, _entry_from_row(row)))
        except (ValueError, ValidationError) as exc:
            issues.append(f"ledger item {index}: {exc}")
    return _dedupe(entries, issues)


def format_ledger_csv(entries: Iterable[LedgerEntry]) -> str:
    entries = list(entries)
    meta_keys = sorted({key for entry in entries for key in entry.meta})
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=[*LEDGER_COLUMNS, *meta_keys], lineterminator="\n")
    writer.writeheader()
    for entry in entries:
        writer.writerow(
            {
                "id": entry.id,
                "receipt": entry.receipt,
                "customer_ref": entry.customer_ref or "",
                "amount_due": format_rupees(entry.amount_due),
                "created_at": entry.created_at.astimezone(IST).isoformat(),
                "status": entry.status.value,
                **entry.meta,
            }
        )
    return out.getvalue()


def write_ledger_csv(entries: Iterable[LedgerEntry], path: Path) -> None:
    path.write_text(format_ledger_csv(entries), encoding="utf-8", newline="")
