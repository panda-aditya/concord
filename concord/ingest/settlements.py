"""Derive `Settlement` objects by grouping recon rows on `settlement_id` (see ADR-005)."""

from collections import defaultdict
from collections.abc import Iterable

from concord.ingest.result import IngestResult
from concord.models import RazorpayTxn, Settlement


def derive_settlements(txns: Iterable[RazorpayTxn]) -> IngestResult[Settlement]:
    """Group recon rows into settlements.

    `amount = Σ(credit - debit)`, `fees = Σ fee`, `tax = Σ tax`. The UTR is the rows' common
    `settlement_utr`; if rows disagree it's left empty and reported as an issue. `created_at` is
    the latest `settled_at` of the rows (falling back to `created_at` when unsettled).
    Settlements come out sorted by id, and `txn_ids` sorted, so the result is deterministic.
    """
    groups: dict[str, list[RazorpayTxn]] = defaultdict(list)
    for txn in txns:
        groups[txn.settlement_id].append(txn)

    settlements: list[Settlement] = []
    issues: list[str] = []
    for settlement_id in sorted(groups):
        rows = groups[settlement_id]
        utrs = {row.settlement_utr for row in rows if row.settlement_utr}
        utr: str | None = None
        if len(utrs) == 1:
            utr = next(iter(utrs))
        elif len(utrs) > 1:
            issues.append(f"{settlement_id}: rows carry different UTRs {sorted(utrs)}")
        settlements.append(
            Settlement(
                id=settlement_id,
                amount=sum(row.net for row in rows),
                fees=sum(row.fee for row in rows),
                tax=sum(row.tax for row in rows),
                utr=utr,
                created_at=max(row.settled_at or row.created_at for row in rows),
                txn_ids=tuple(sorted(row.entity_id for row in rows)),
            )
        )
    return IngestResult(records=settlements, issues=issues)
