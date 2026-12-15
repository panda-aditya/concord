"""Consistency checks for a generated dataset, run through the real ingest adapters.

`check_dataset` reads the dataset's files exactly as the pipeline would and verifies:
- every adapter parses its file with no issues, and the duplicates it drops are exactly the
  ones ground truth lists;
- the truth partitions every record of each loop into exactly one match or exception;
- every true match balances to the paise (Loop A: ledger amount equals the signed sum of its
  recon rows; Loop B: bank credit equals the sum of its settlements);
- settlements derived from recon rows equal the generator's settlements (the settlement
  invariant), and every payment row satisfies `credit == amount - fee` with fee and GST
  consistent with the configured rates;
- unexplained deductions equal the gap between settlements and the bank credit;
- nothing in the exports (ledger rows, recon rows, settlements, any statement line) is dated
  after the snapshot day.
"""

from collections import Counter
from collections.abc import Iterable
from datetime import date, datetime

from concord.fees import fee_and_tax
from concord.ingest import (
    IST,
    derive_settlements,
    parse_bank_csv,
    parse_bank_lines,
    parse_ledger_csv,
    parse_recon_json,
)
from concord.models import ExceptionCategory, Loop, RazorpayTxn, RecordKind, RecordRef, TxnType
from concord.synth.generator import SynthDataset
from concord.synth.writer import dataset_texts


def signed_gross(txn: RazorpayTxn) -> int:
    """A row's effect on what the customer paid the merchant: payments add, refunds subtract,
    adjustments count as their net."""
    if txn.type is TxnType.PAYMENT:
        return txn.amount
    if txn.type is TxnType.REFUND:
        return -txn.amount
    return txn.credit - txn.debit


def ist_date(moment: datetime) -> date:
    return moment.astimezone(IST).date()


def _refs(kind: RecordKind, ids: Iterable[str]) -> set[RecordRef]:
    return {RecordRef(kind=kind, id=i) for i in ids}


def check_dataset(dataset: SynthDataset) -> list[str]:
    """Return a list of problems; empty means the dataset is consistent."""
    problems: list[str] = []
    texts = dataset_texts(dataset)
    ledger = parse_ledger_csv(texts["ledger.csv"])
    recon = parse_recon_json(texts["recon.json"])
    bank = parse_bank_csv(texts["bank.csv"])
    settlements = derive_settlements(recon.records)
    for name, issues in (
        ("ledger", ledger.issues),
        ("recon", recon.issues),
        ("bank", bank.issues),
        ("settlements", settlements.issues),
    ):
        problems += [f"{name}: {issue}" for issue in issues]

    truth = dataset.truth
    dropped = Counter(
        (kind, d.dropped_id, d.dropped_index, kind, d.kept_id, d.kept_index)
        for kind, found in (
            (RecordKind.LEDGER, ledger.duplicates),
            (RecordKind.RAZORPAY_TXN, recon.duplicates),
            (RecordKind.BANK_CREDIT, bank.duplicates),
        )
        for d in found
    )
    expected = Counter(
        (
            d.record.kind,
            d.record.id,
            d.index,
            d.duplicate_of.kind,
            d.duplicate_of.id,
            d.duplicate_of_index,
        )
        for d in truth.duplicates
    )
    if dropped != expected:
        problems.append(f"duplicates dropped by ingest {dropped} != truth {expected}")

    ledger_by_id = {e.id: e for e in ledger.records}
    txn_by_id = {t.entity_id: t for t in recon.records}
    settlement_by_id = {s.id: s for s in settlements.records}
    bank_by_id = {b.id: b for b in bank.records}

    universe = {
        Loop.A: _refs(RecordKind.LEDGER, ledger_by_id) | _refs(RecordKind.RAZORPAY_TXN, txn_by_id),
        Loop.B: _refs(RecordKind.SETTLEMENT, settlement_by_id)
        | _refs(RecordKind.BANK_CREDIT, bank_by_id),
    }
    seen: Counter[tuple[Loop, RecordRef]] = Counter()
    for match in truth.matches:
        seen.update((match.loop, ref) for ref in match.members)
    for exc in truth.exceptions:
        seen.update((exc.loop, ref) for ref in exc.records)
    for loop, refs in universe.items():
        missing = [r for r in refs if seen[(loop, r)] == 0]
        if missing:
            problems.append(f"loop {loop}: {len(missing)} records in no truth group")
    repeated = [key for key, count in seen.items() if count > 1]
    if repeated:
        problems.append(f"{len(repeated)} records in more than one truth group")
    unknown = [key for key in seen if key[1] not in universe[key[0]]]
    if unknown:
        problems.append(f"{len(unknown)} truth records not present in the files")

    def present(loop: Loop, refs: Iterable[RecordRef]) -> bool:
        """Whether every record exists; groups that name a missing one are reported above."""
        return all(ref in universe[loop] for ref in refs)

    for match in truth.matches:
        if not present(match.loop, match.members):
            continue
        if match.loop is Loop.A:
            ledger_amount = sum(
                ledger_by_id[r.id].amount_due for r in match.members if r.kind is RecordKind.LEDGER
            )
            gross = sum(
                signed_gross(txn_by_id[r.id])
                for r in match.members
                if r.kind is RecordKind.RAZORPAY_TXN
            )
            if ledger_amount != gross:
                problems.append(f"{match.id}: ledger {ledger_amount} != recon {gross}")
        else:
            settled = sum(
                settlement_by_id[r.id].amount
                for r in match.members
                if r.kind is RecordKind.SETTLEMENT
            )
            credited = sum(
                bank_by_id[r.id].amount for r in match.members if r.kind is RecordKind.BANK_CREDIT
            )
            if settled != credited:
                problems.append(f"{match.id}: settlements {settled} != bank {credited}")

    for exc in truth.exceptions:
        if not present(exc.loop, exc.records):
            continue
        if exc.category is ExceptionCategory.UNSETTLED:
            net = sum(settlement_by_id[r.id].amount for r in exc.records)
            if abs(net) != exc.amount_at_risk:
                problems.append(f"{exc.id}: unsettled at risk {exc.amount_at_risk} != |{net}|")
            continue
        if exc.category is not ExceptionCategory.UNEXPLAINED_DEDUCTION:
            continue
        settled = sum(
            settlement_by_id[r.id].amount for r in exc.records if r.kind is RecordKind.SETTLEMENT
        )
        credited = sum(
            bank_by_id[r.id].amount for r in exc.records if r.kind is RecordKind.BANK_CREDIT
        )
        if settled - credited != exc.amount_at_risk:
            problems.append(f"{exc.id}: gap {settled - credited} != {exc.amount_at_risk}")

    for original in dataset.settlements:
        derived = settlement_by_id.get(original.id)
        if derived is None:
            problems.append(f"{original.id}: missing from derived settlements")
            continue
        if (derived.amount, derived.utr, derived.txn_ids) != (
            original.amount,
            original.utr,
            original.txn_ids,
        ):
            problems.append(f"{original.id}: derived settlement differs from generated")

    as_of = truth.meta.as_of
    if as_of is not None:
        late_bank = [
            line for line in parse_bank_lines(texts["bank.csv"]) if line.value_date > as_of
        ]
        late_ledger = [e.id for e in ledger.records if ist_date(e.created_at) > as_of]
        late_settled = [
            t.entity_id
            for t in recon.records
            if t.settled_at is not None and ist_date(t.settled_at) > as_of
        ]
        late_rows = [t.entity_id for t in recon.records if ist_date(t.created_at) > as_of]
        for label, late in (
            ("statement lines", late_bank),
            ("ledger rows", late_ledger),
            ("settled rows", late_settled),
            ("recon rows", late_rows),
        ):
            if late:
                problems.append(f"{len(late)} {label} after the snapshot day {as_of}")

    cfg = dataset.config
    for txn in recon.records:
        if txn.type is not TxnType.PAYMENT:
            continue
        if txn.credit != txn.amount - txn.fee:
            problems.append(f"{txn.entity_id}: credit != amount - fee")
        if txn.method is None or txn.method not in cfg.fee_bps:
            problems.append(f"{txn.entity_id}: unknown method {txn.method}")
            continue
        if (txn.fee, txn.tax) != fee_and_tax(txn.amount, cfg.fee_bps[txn.method], cfg.gst_percent):
            problems.append(f"{txn.entity_id}: fee/tax inconsistent with configured rate")

    return problems
