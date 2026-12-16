"""Reading CSV rows so that one bad row is reported instead of stopping the import."""

import csv
from collections.abc import Iterator, Mapping

type Row = Mapping[str | None, str | list[str] | None]


def csv_rows(reader: "csv.DictReader[str]") -> Iterator[Row | csv.Error]:
    """Each data row, or the `csv.Error` that row raised (a field over the size limit, say).

    The reader moves past the bad row, so the caller can report it and carry on.
    """
    while True:
        try:
            row = next(reader)
        except StopIteration:
            return
        except csv.Error as exc:
            yield exc
            continue
        yield row


def cell_count_problem(row: Row) -> str | None:
    """Why the row doesn't have one cell per header column, or None if it does.

    `DictReader` files surplus cells under the key None and fills missing ones with None,
    which would otherwise read as blank cells and let a truncated row through.
    """
    if None in row:
        return "row has more cells than the header"
    if any(value is None for value in row.values()):
        return "row has fewer cells than the header"
    return None
