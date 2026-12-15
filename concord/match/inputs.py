"""The records a matcher run works on, and loading them from a dataset directory."""

import hashlib
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from concord.ingest import (
    IST,
    derive_settlements,
    parse_bank_csv,
    parse_ledger_csv,
    parse_recon_json,
)
from concord.models import BankCredit, LedgerEntry, RazorpayTxn, RecordKind, RecordRef, Settlement


def ist_date(moment: datetime) -> date:
    return moment.astimezone(IST).date()


@dataclass(frozen=True)
class ReconInputs:
    """Deduplicated canonical records from the three sources, plus derived settlements."""

    ledger: tuple[LedgerEntry, ...]
    txns: tuple[RazorpayTxn, ...]
    settlements: tuple[Settlement, ...]
    bank: tuple[BankCredit, ...]
    issues: tuple[str, ...] = ()
    """Ingest issues, kept for the report. The matcher works on whatever parsed."""
    ledger_by_id: dict[str, LedgerEntry] = field(init=False, repr=False, compare=False)
    txn_by_id: dict[str, RazorpayTxn] = field(init=False, repr=False, compare=False)
    settlement_by_id: dict[str, Settlement] = field(init=False, repr=False, compare=False)
    bank_by_id: dict[str, BankCredit] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        indexes = (
            ("ledger_by_id", {e.id: e for e in self.ledger}, len(self.ledger)),
            ("txn_by_id", {t.entity_id: t for t in self.txns}, len(self.txns)),
            ("settlement_by_id", {s.id: s for s in self.settlements}, len(self.settlements)),
            ("bank_by_id", {b.id: b for b in self.bank}, len(self.bank)),
        )
        for name, index, size in indexes:
            if len(index) != size:
                raise ValueError(f"duplicate ids in {name.removesuffix('_by_id')}")
            object.__setattr__(self, name, index)

    def all_refs(self) -> list[RecordRef]:
        """Every record, in a stable order."""
        return [
            *(RecordRef(kind=RecordKind.LEDGER, id=e.id) for e in self.ledger),
            *(RecordRef(kind=RecordKind.RAZORPAY_TXN, id=t.entity_id) for t in self.txns),
            *(RecordRef(kind=RecordKind.SETTLEMENT, id=s.id) for s in self.settlements),
            *(RecordRef(kind=RecordKind.BANK_CREDIT, id=b.id) for b in self.bank),
        ]

    def exists(self, ref: RecordRef) -> bool:
        if ref.kind is RecordKind.LEDGER:
            return ref.id in self.ledger_by_id
        if ref.kind is RecordKind.RAZORPAY_TXN:
            return ref.id in self.txn_by_id
        if ref.kind is RecordKind.SETTLEMENT:
            return ref.id in self.settlement_by_id
        return ref.id in self.bank_by_id

    def fingerprint(self) -> str:
        """Hash of the records' content, for run ids."""
        h = hashlib.sha256()
        for group in (self.ledger, self.txns, self.settlements, self.bank):
            for record in group:
                h.update(record.model_dump_json(exclude={"raw"}).encode("utf-8"))
                h.update(b"\n")
            h.update(b"\x1e")
        return h.hexdigest()


def inputs_from_texts(ledger_csv: str, recon_json: str, bank_csv: str) -> ReconInputs:
    ledger = parse_ledger_csv(ledger_csv)
    recon = parse_recon_json(recon_json)
    bank = parse_bank_csv(bank_csv)
    settlements = derive_settlements(recon.records)
    issues = [
        *(f"ledger: {i}" for i in ledger.issues),
        *(f"recon: {i}" for i in recon.issues),
        *(f"bank: {i}" for i in bank.issues),
        *(f"settlements: {i}" for i in settlements.issues),
    ]
    return ReconInputs(
        ledger=tuple(sorted(ledger.records, key=lambda e: e.id)),
        txns=tuple(sorted(recon.records, key=lambda t: t.entity_id)),
        settlements=tuple(settlements.records),
        bank=tuple(bank.records),
        issues=tuple(issues),
    )


def load_inputs(directory: Path) -> ReconInputs:
    """Read `ledger.csv`, `recon.json` and `bank.csv` from a dataset directory."""
    return inputs_from_texts(
        directory.joinpath("ledger.csv").read_text(encoding="utf-8"),
        directory.joinpath("recon.json").read_text(encoding="utf-8"),
        directory.joinpath("bank.csv").read_text(encoding="utf-8"),
    )
