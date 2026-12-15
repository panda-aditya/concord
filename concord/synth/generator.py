"""Seeded generator for all three sources plus ground truth.

`generate(config, seed)` is a pure function: the same `(config, seed)` always gives the same
dataset, and `write_dataset` writes it byte for byte the same. Randomness comes from named
sub-streams (`random.Random` seeded with a string), so turning one noise knob up doesn't
reshuffle unrelated draws.

Process (see docs/PLAN.md §6):
1. Orders over `n_days` calendar days, with log-normal or price-point amounts.
2. Payments: full, split, partial, or none (orphan); some payments have no ledger entry.
3. Refunds (full or partial), disputes (hold, then release or not) and stray adjustments.
4. Recon rows grouped into settlements on a T+N business-day cycle; non-positive nets carry
   forward. Settlements due after the last order day are left unprocessed (no UTR).
5. Bank statement: one credit per settlement or batch, with narration templates, UTR noise,
   value-date lag, short credits, stray credits, bank charges and duplicated lines.
"""

import itertools
import random
import string
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from functools import partial as partial_fn

from pydantic import JsonValue

from concord.ingest.bank import BankLine, bank_line_id
from concord.ingest.money import format_rupees
from concord.ingest.timeutil import IST, to_unix
from concord.models import (
    ExceptionCategory,
    LedgerEntry,
    LedgerStatus,
    Loop,
    RazorpayTxn,
    RecordKind,
    RecordRef,
    Settlement,
    TxnType,
)
from concord.synth.calendar import BusinessCalendar
from concord.synth.config import SynthConfig
from concord.synth.truth import Truth, TruthDuplicate, TruthException, TruthMatch, TruthMeta

GENERATOR_VERSION = "1"

_BASE62 = string.digits + string.ascii_letters
_UTR_TAIL = string.ascii_lowercase + string.digits

_SETTLEMENT_NARRATIONS = (
    "NEFT-{utr}-RAZORPAY SOFTWARE PVT LTD",
    "NEFT/{utr}/RAZORPAY PAYMENTS PRIVATE LIMITED",
    "BY NEFT {utr} RAZORPAY SOFTWARE PRIVATE LTD",
    "RTGS-{utr}-RAZORPAY SOFTWARE PVT LTD-SETTLEMENT",
    "NEFT CR-{utr}-RAZORPAY SOFTWARE PVT LTD",
)
_SETTLEMENT_NARRATIONS_NO_UTR = (
    "NEFT-RAZORPAY SOFTWARE PVT LTD",
    "BY NEFT RAZORPAY SOFTWARE PRIVATE LTD SETTLEMENT",
    "RAZORPAY SOFTWARE PVT LTD-SETTLEMENT",
)
_STRAY_NARRATIONS = (
    "IMPS/P2A/{ref}/{name}/PAYMENT",
    "UPI/{ref}/{name}/UPI",
    "NEFT-{name}-INVOICE PAYMENT",
    "INT.CR. SB A/C",
    "CASH DEPOSIT BY SELF",
)
_NAMES = ("ACME TRADERS", "SHARMA AND SONS", "R K ENTERPRISES", "PRIYA MEHTA", "NOVA RETAIL")
_CHARGE_NARRATIONS = ("SMS ALERT CHARGES", "ACCOUNT MAINTENANCE CHG", "NEFT CHARGES INCL GST")
_ADJUSTMENT_DESCRIPTIONS = ("Fee correction", "Settlement adjustment", "Reversal of excess fee")


def round_half_up_div(numerator: int, denominator: int) -> int:
    """`numerator / denominator` rounded half up, for non-negative integers."""
    return (2 * numerator + denominator) // (2 * denominator)


def fee_and_tax(amount: int, fee_bps: int, gst_percent: int) -> tuple[int, int]:
    """Razorpay fee (inclusive of GST) and its GST part, in paise (ADR-004)."""
    base_fee = round_half_up_div(amount * fee_bps, 10_000)
    tax = round_half_up_div(base_fee * gst_percent, 100)
    return base_fee + tax, tax


@dataclass
class _Draft:
    """A recon row before it's assigned to a settlement."""

    entity_id: str
    type: TxnType
    amount: int
    credit: int
    debit: int
    fee: int
    tax: int
    created_at: datetime
    order_id: str | None = None
    order_receipt: str | None = None
    payment_id: str | None = None
    dispute_id: str | None = None
    method: str | None = None
    description: str | None = None


@dataclass
class _BankItem:
    line: BankLine
    settlement_ids: tuple[str, ...] = ()
    deduction: int = 0
    stray: bool = False
    duplicate_of: int | None = None
    """Index into the item list of the line this one duplicates."""


@dataclass
class SynthDataset:
    """A generated dataset: the three exports (duplicates included) and the ground truth."""

    config: SynthConfig
    seed: int
    ledger_rows: list[LedgerEntry]
    recon_rows: list[RazorpayTxn]
    bank_lines: list[BankLine]
    truth: Truth
    settlements: list[Settlement] = field(default_factory=list[Settlement])
    """Settlements as Razorpay sees them, for checks; Concord derives its own from recon rows."""


class _Generator:
    def __init__(self, config: SynthConfig, seed: int) -> None:
        self.cfg = config
        self.noise = config.noise
        self.seed = seed
        self.cal = BusinessCalendar(config.holidays)
        self._streams: dict[str, random.Random] = {}
        self._used_ids: set[str] = set()

        self.ledger: list[LedgerEntry] = []
        self.drafts: list[_Draft] = []
        self.matches_a: list[tuple[RecordRef, ...]] = []
        self.matches_b: list[tuple[RecordRef, ...]] = []
        self.exceptions: list[tuple[Loop, ExceptionCategory, tuple[RecordRef, ...], int, str]] = []

    # -- randomness ---------------------------------------------------------------------------

    def rng(self, name: str) -> random.Random:
        stream = self._streams.get(name)
        if stream is None:
            stream = random.Random(f"concord:{self.seed}:{name}")
            self._streams[name] = stream
        return stream

    def chance(self, name: str, p: float) -> bool:
        # Always draw, so the stream advances the same way whatever p is.
        return self.rng(name).random() < p

    def new_id(self, prefix: str) -> str:
        r = self.rng("ids")
        while True:
            candidate = prefix + "".join(r.choice(_BASE62) for _ in range(14))
            if candidate not in self._used_ids:
                self._used_ids.add(candidate)
                return candidate

    # -- amounts and time ---------------------------------------------------------------------

    def draw_amount(self) -> int:
        r = self.rng("amounts")
        if r.random() < self.cfg.price_point_rate:
            return r.choice(self.cfg.price_points_rupees) * 100
        rupees = r.lognormvariate(self.cfg.amount_log_mean, self.cfg.amount_log_sigma)
        rupees = min(max(rupees, self.cfg.min_amount_rupees), self.cfg.max_amount_rupees)
        if r.random() < self.cfg.whole_rupee_rate:
            return round(rupees) * 100
        return round(rupees * 100)

    def at(self, day: date, start_hour: int, end_hour: int, stream: str) -> datetime:
        seconds = self.rng(stream).randrange((end_hour - start_hour) * 3600)
        return datetime.combine(day, time(start_hour), tzinfo=IST) + timedelta(seconds=seconds)

    @staticmethod
    def ist_date(moment: datetime) -> date:
        return moment.astimezone(IST).date()

    # -- Loop A: orders, payments, refunds, disputes ----------------------------------------------

    def payment(self, order_id: str, receipt: str, amount: int, created: datetime) -> _Draft:
        methods = list(self.cfg.method_mix)
        method = self.rng("methods").choices(methods, weights=list(self.cfg.method_mix.values()))[0]
        fee, tax = fee_and_tax(amount, self.cfg.fee_bps[method], self.cfg.gst_percent)
        return _Draft(
            entity_id=self.new_id("pay_"),
            type=TxnType.PAYMENT,
            amount=amount,
            credit=amount - fee,
            debit=0,
            fee=fee,
            tax=tax,
            created_at=created,
            order_id=order_id,
            order_receipt=receipt,
            method=method,
        )

    def refund(self, pay: _Draft, amount: int) -> _Draft:
        days = self.rng("refunds").randint(1, 10)
        created = self.at(self.ist_date(pay.created_at) + timedelta(days=days), 9, 21, "refunds")
        return _Draft(
            entity_id=self.new_id("rfnd_"),
            type=TxnType.REFUND,
            amount=amount,
            credit=0,
            debit=amount,
            fee=0,
            tax=0,
            created_at=created,
            order_id=pay.order_id,
            order_receipt=pay.order_receipt,
            payment_id=pay.entity_id,
            method=pay.method,
        )

    def dispute_adjustment(
        self, pay: _Draft, dispute_id: str, after: datetime, hold: bool
    ) -> _Draft:
        r = self.rng("disputes")
        days = r.randint(3, 15) if hold else r.randint(5, 20)
        created = self.at(self.ist_date(after) + timedelta(days=days), 10, 18, "disputes")
        verb = "Dispute hold" if hold else "Dispute won, funds released"
        return _Draft(
            entity_id=self.new_id("adj_"),
            type=TxnType.ADJUSTMENT,
            amount=pay.amount,
            credit=0 if hold else pay.amount,
            debit=pay.amount if hold else 0,
            fee=0,
            tax=0,
            created_at=created,
            dispute_id=dispute_id,
            description=f"{verb} for {pay.entity_id}",
        )

    def noisy_receipt(self, receipt: str) -> str:
        if not self.chance("receipt_noise", self.noise.receipt_mismatch_rate):
            return receipt
        r = self.rng("receipt_noise")
        prefix, digits = receipt.split("-", 1)
        kind = r.randrange(4)
        if kind == 0:
            return digits  # prefix dropped
        if kind == 1:
            return f"{prefix}-{digits.lstrip('0') or '0'}"  # leading zeros dropped
        if kind == 2:
            return f"{prefix.lower()}{digits}"  # case and separator changed
        pos = r.randrange(len(digits))  # one-digit typo
        wrong = r.choice([d for d in string.digits if d != digits[pos]])
        return f"{prefix}-{digits[:pos]}{wrong}{digits[pos + 1 :]}"

    def split_amount(self, amount: int, parts: int) -> list[int]:
        rupees = amount // 100
        r = self.rng("splits")
        cuts = sorted(r.sample(range(1, rupees), parts - 1)) if rupees > parts else []
        if len(cuts) != parts - 1:
            return [amount]
        bounds = [0, *cuts, rupees]
        pieces = [(b - a) * 100 for a, b in itertools.pairwise(bounds)]
        pieces[-1] += amount - rupees * 100
        return pieces

    def orders(self) -> None:
        cfg, noise = self.cfg, self.noise
        for i in range(cfg.n_orders):
            day = cfg.start_date + timedelta(days=i // cfg.orders_per_day)
            created = self.at(day, 8, 23, "orders")
            amount = self.draw_amount()
            receipt = f"INV-{i + 1:06d}"
            order_id = self.new_id("order_")
            ledger_id = f"L-{i + 1:06d}"
            ledger_ref = RecordRef(kind=RecordKind.LEDGER, id=ledger_id)

            r = self.rng("fate")
            unpaid = r.random() < noise.orphan_rate
            unbooked = r.random() < noise.orphan_rate
            partial = r.random() < cfg.partial_payment_rate and amount > 200
            split = r.random() < cfg.split_payment_rate
            full_refund = r.random() < noise.full_refund_rate
            partial_refund = r.random() < noise.partial_refund_rate
            disputed = r.random() < noise.dispute_rate
            dispute_won = r.random() < cfg.dispute_win_rate

            meta: dict[str, str] = {}
            if self.chance("ledger_order_id", cfg.ledger_order_id_rate):
                meta["rzp_order_id"] = order_id
            customer = f"CUST-{self.rng('customers').randint(1, cfg.n_orders // 3 + 1):05d}"
            ledger_created = created - timedelta(seconds=self.rng("orders").randint(0, 120))

            book = partial_fn(
                self.book_ledger,
                ledger_id,
                self.noisy_receipt(receipt),
                customer,
                ledger_created,
                meta,
            )

            if unpaid:
                book(amount, LedgerStatus.OPEN, {})
                self.exception(
                    Loop.A, ExceptionCategory.ORPHAN_LEDGER, (ledger_ref,), amount, "never paid"
                )
                continue

            pay_time = created + timedelta(seconds=self.rng("orders").randint(30, 900))
            if partial:
                paid = round_half_up_div(amount * self.rng("splits").randint(3, 9), 10)
                paid = min(max(paid, 100), amount - 100)
                pay = self.payment(order_id, receipt, paid, pay_time)
                self.drafts.append(pay)
                if unbooked:
                    self.exception(
                        Loop.A,
                        ExceptionCategory.ORPHAN_PAYMENT,
                        (self.txn_ref(pay),),
                        paid,
                        "payment with no ledger entry",
                    )
                    continue
                book(amount, LedgerStatus.PARTIALLY_PAID, {})
                self.exception(
                    Loop.A,
                    ExceptionCategory.PARTIAL_PAYMENT,
                    (ledger_ref, self.txn_ref(pay)),
                    amount - paid,
                    f"paid {paid} of {amount} paise",
                )
                continue

            parts = self.rng("splits").randint(2, 3) if split else 1
            pays = [
                self.payment(order_id, receipt, piece, pay_time + timedelta(minutes=5 * k))
                for k, piece in enumerate(self.split_amount(amount, parts))
            ]
            self.drafts.extend(pays)
            members: list[RecordRef] = [self.txn_ref(p) for p in pays]

            if unbooked:
                self.exception(
                    Loop.A,
                    ExceptionCategory.ORPHAN_PAYMENT,
                    tuple(members),
                    amount,
                    "payment with no ledger entry",
                )
                continue

            if full_refund:
                refunds = [self.refund(p, p.amount) for p in pays]
                self.drafts.extend(refunds)
                members += [self.txn_ref(x) for x in refunds]
                book(0, LedgerStatus.CANCELLED, {"refunded": format_rupees(amount)})
                self.matches_a.append((ledger_ref, *members))
                continue

            if partial_refund and pays[0].amount >= 200:
                first = pays[0]
                share = self.rng("refunds").randint(1, 9)
                refund_amount = max(100, (first.amount * share // 10) // 100 * 100)
                refund = self.refund(first, refund_amount)
                self.drafts.append(refund)
                members.append(self.txn_ref(refund))
                book(
                    amount - refund_amount,
                    LedgerStatus.PAID,
                    {"refunded": format_rupees(refund_amount)},
                )
                self.matches_a.append((ledger_ref, *members))
                continue

            book(amount, LedgerStatus.PAID, {})
            if disputed and len(pays) == 1:
                pay = pays[0]
                dispute_id = self.new_id("disp_")
                hold = self.dispute_adjustment(pay, dispute_id, pay.created_at, hold=True)
                self.drafts.append(hold)
                members.append(self.txn_ref(hold))
                if dispute_won:
                    release = self.dispute_adjustment(pay, dispute_id, hold.created_at, hold=False)
                    self.drafts.append(release)
                    members.append(self.txn_ref(release))
                else:
                    self.exception(
                        Loop.A,
                        ExceptionCategory.DISPUTE_HOLD,
                        (ledger_ref, *members),
                        pay.amount,
                        f"dispute {dispute_id} lost; funds debited",
                    )
                    continue
            self.matches_a.append((ledger_ref, *members))

    def book_ledger(
        self,
        ledger_id: str,
        receipt: str,
        customer: str,
        created_at: datetime,
        meta: dict[str, str],
        amount_due: int,
        status: LedgerStatus,
        extra: dict[str, str],
    ) -> None:
        self.ledger.append(
            LedgerEntry(
                id=ledger_id,
                receipt=receipt,
                customer_ref=customer,
                amount_due=amount_due,
                created_at=created_at,
                status=status,
                meta={**meta, **extra},
            )
        )

    def stray_adjustments(self) -> None:
        if not self.drafts:
            return
        first = min(self.ist_date(d.created_at) for d in self.drafts)
        r = self.rng("adjustments")
        for offset in range(self.cfg.n_days):
            day = first + timedelta(days=offset)
            if not self.cal.is_business_day(day) or r.random() >= self.noise.adjustment_rate:
                continue
            amount = r.randint(100, 20_000)
            credit = r.random() < 0.5
            adj = _Draft(
                entity_id=self.new_id("adj_"),
                type=TxnType.ADJUSTMENT,
                amount=amount,
                credit=amount if credit else 0,
                debit=0 if credit else amount,
                fee=0,
                tax=0,
                created_at=self.at(day, 10, 18, "adjustments"),
                description=r.choice(_ADJUSTMENT_DESCRIPTIONS),
            )
            self.drafts.append(adj)
            self.exception(
                Loop.A,
                ExceptionCategory.ADJUSTMENT,
                (self.txn_ref(adj),),
                amount,
                "Razorpay adjustment with no ledger counterpart",
            )

    # -- settlements ----------------------------------------------------------------------------

    def settle(self) -> tuple[list[RazorpayTxn], list[Settlement]]:
        cfg = self.cfg
        due: dict[date, list[_Draft]] = defaultdict(list)
        for draft in self.drafts:
            day = self.cal.add_business_days(self.ist_date(draft.created_at), cfg.settlement_days)
            due[day].append(draft)

        last_order_day = cfg.start_date + timedelta(days=cfg.n_days - 1)
        first_unprocessed = self.cal.add_business_days(last_order_day, cfg.settlement_days)

        txns: list[RazorpayTxn] = []
        settlements: list[Settlement] = []
        pending: list[_Draft] = []
        day = min(due) if due else cfg.start_date
        last_due = max(due) if due else day
        while pending or day <= last_due:
            pending.extend(due.get(day, []))
            net = sum(d.credit - d.debit for d in pending)
            is_last = day >= last_due and not any(k > day for k in due)
            if pending and (net > 0 or is_last):
                processed = not (cfg.unprocessed_tail and day >= first_unprocessed) and net > 0
                txns_here, settlement = self.make_settlement(day, pending, processed)
                txns.extend(txns_here)
                settlements.append(settlement)
                pending = []
            day = self.cal.roll_forward(day + timedelta(days=1))
        return txns, settlements

    def make_settlement(
        self, day: date, rows: list[_Draft], processed: bool
    ) -> tuple[list[RazorpayTxn], Settlement]:
        settlement_id = self.new_id("setl_")
        settled_at = self.at(day, 10, 14, "settlements") if processed else None
        utr = None
        if settled_at is not None:
            tail = "".join(self.rng("settlements").choice(_UTR_TAIL) for _ in range(6))
            utr = f"{to_unix(settled_at)}{tail}"
        rows = sorted(rows, key=lambda d: (d.created_at, d.entity_id))
        txns = [self.make_txn(d, settlement_id, utr, settled_at) for d in rows]
        settlement = Settlement(
            id=settlement_id,
            amount=sum(t.net for t in txns),
            fees=sum(t.fee for t in txns),
            tax=sum(t.tax for t in txns),
            utr=utr,
            created_at=settled_at or datetime.combine(day, time(10), tzinfo=IST),
            txn_ids=tuple(sorted(t.entity_id for t in txns)),
        )
        if not processed:
            self.exception(
                Loop.B,
                ExceptionCategory.UNSETTLED,
                (RecordRef(kind=RecordKind.SETTLEMENT, id=settlement_id),),
                max(settlement.amount, 0),
                "settlement not processed yet; no UTR and no bank credit",
            )
        return txns, settlement

    def make_txn(
        self, d: _Draft, settlement_id: str, utr: str | None, settled_at: datetime | None
    ) -> RazorpayTxn:
        card = d.method == "card"
        r = self.rng("card")
        raw: dict[str, JsonValue] = {
            "posted_at": None,
            "description": d.description,
            "notes": [],
            "card_network": r.choice(("Visa", "MasterCard", "RuPay")) if card else None,
            "card_issuer": r.choice(("HDFC", "ICIC", "SBIN", "UTIB")) if card else None,
            "card_type": r.choice(("credit", "debit")) if card else None,
        }
        return RazorpayTxn(
            entity_id=d.entity_id,
            type=d.type,
            credit=d.credit,
            debit=d.debit,
            amount=d.amount,
            fee=d.fee,
            tax=d.tax,
            settlement_id=settlement_id,
            settlement_utr=utr,
            order_id=d.order_id,
            order_receipt=d.order_receipt,
            payment_id=d.payment_id,
            dispute_id=d.dispute_id,
            method=d.method,
            credit_type="default",
            on_hold=False,
            settled=settled_at is not None,
            created_at=d.created_at,
            settled_at=settled_at,
            raw=raw,
        )

    # -- Loop B: bank statement -----------------------------------------------------------------

    def garble(self, utr: str) -> str:
        r = self.rng("utr_noise")
        if r.random() < 0.5 and len(utr) > 2:
            i = r.randrange(len(utr) - 1)
            if utr[i] != utr[i + 1]:
                return utr[:i] + utr[i + 1] + utr[i] + utr[i + 2 :]
        i = r.randrange(len(utr))
        return utr[:i] + utr[i + 1 :]

    def narration_for(self, utr: str | None) -> tuple[str, str]:
        r = self.rng("narration")
        if utr is None:
            text = r.choice(_SETTLEMENT_NARRATIONS_NO_UTR)
            ref = ""
        else:
            text = r.choice(_SETTLEMENT_NARRATIONS).format(utr=utr)
            ref = utr if r.random() < 0.5 else ""
        if self.chance("narration_noise", self.noise.narration_noise):
            kind = r.randrange(3)
            if kind == 0:
                text = text[: r.randint(24, 40)]
            elif kind == 1:
                text = text.lower() if r.random() < 0.5 else text.title()
            else:
                text = r.choice(("INW ", "CR ", "BY TRANSFER-")) + text
        return text, ref

    def bank_items(self, settlements: list[Settlement]) -> list[_BankItem]:
        noise = self.noise
        processed = sorted(
            (s for s in settlements if s.utr is not None), key=lambda s: (s.created_at, s.id)
        )
        items: list[_BankItem] = []
        i = 0
        while i < len(processed):
            batch = [processed[i]]
            i += 1
            while (
                i < len(processed)
                and len(batch) < 4
                and self.chance("batching", noise.batching_rate)
            ):
                batch.append(processed[i])
                i += 1
            settle_day = self.ist_date(batch[-1].created_at)
            lag = self.rng("lag").randint(0, noise.date_lag_days)
            value_date = self.cal.add_business_days(settle_day, lag)
            amount = sum(s.amount for s in batch)
            deduction = 0
            if self.chance("deduction", noise.unexplained_delta_rate):
                deduction = self.rng("deduction").randint(100, max(100, min(50_000, amount // 10)))
                amount -= deduction
            utr = batch[0].utr
            assert utr is not None
            line_utr: str | None = utr.upper()
            if self.chance("utr_missing", noise.utr_missing_rate):
                line_utr = None
            elif self.chance("utr_garble", noise.utr_garble_rate):
                line_utr = self.garble(line_utr)
            narration, ref = self.narration_for(line_utr)
            line = BankLine(
                txn_date=value_date,
                value_date=value_date,
                narration=narration,
                ref_no=ref,
                credit=amount,
                debit=0,
                balance=0,
            )
            items.append(
                _BankItem(line=line, settlement_ids=tuple(s.id for s in batch), deduction=deduction)
            )

        if not items:
            return items
        first_day = min(it.line.value_date for it in items)
        last_day = max(it.line.value_date for it in items)
        span = (last_day - first_day).days + 1
        r = self.rng("stray")
        for _ in range(len(items)):
            if r.random() >= noise.orphan_rate:
                continue
            day = self.cal.roll_forward(first_day + timedelta(days=r.randrange(span)))
            ref = "".join(r.choice(string.digits) for _ in range(12))
            text = r.choice(_STRAY_NARRATIONS).format(ref=ref, name=r.choice(_NAMES))
            amount = r.randint(5_000, 20_000_000)
            line = BankLine(
                txn_date=day, value_date=day, narration=text, ref_no="", credit=amount, debit=0,
                balance=0,
            )  # fmt: skip
            items.append(_BankItem(line=line, stray=True))

        r = self.rng("charges")
        if self.cfg.bank_charge_lines_per_week:
            day = first_day
            while day <= last_day:
                if day.weekday() == 0:
                    for _ in range(self.cfg.bank_charge_lines_per_week):
                        line = BankLine(
                            txn_date=day,
                            value_date=self.cal.roll_forward(day),
                            narration=r.choice(_CHARGE_NARRATIONS),
                            ref_no="",
                            credit=0,
                            debit=r.randint(500, 5_000),
                            balance=0,
                        )
                        items.append(_BankItem(line=line))
                day += timedelta(days=1)

        items.sort(key=lambda it: (it.line.value_date, it.line.debit > 0, it.line.narration))
        balance = self.cfg.opening_balance_paise
        for it in items:
            balance += it.line.credit - it.line.debit
            it.line = replace(it.line, balance=balance)

        with_dups: list[_BankItem] = []
        for it in items:
            with_dups.append(it)
            if self.chance("duplicates_bank", noise.duplicate_rate):
                with_dups.append(_BankItem(line=it.line, duplicate_of=len(with_dups) - 1))
        return with_dups

    # -- assembly -------------------------------------------------------------------------------

    @staticmethod
    def txn_ref(d: _Draft) -> RecordRef:
        return RecordRef(kind=RecordKind.RAZORPAY_TXN, id=d.entity_id)

    def exception(
        self,
        loop: Loop,
        category: ExceptionCategory,
        records: tuple[RecordRef, ...],
        at_risk: int,
        note: str,
    ) -> None:
        self.exceptions.append((loop, category, records, at_risk, note))

    def run(self) -> SynthDataset:
        self.orders()
        self.stray_adjustments()
        txns, settlements = self.settle()
        bank = self.bank_items(settlements)

        duplicates: list[TruthDuplicate] = []
        for index, item in enumerate(bank):
            line_ref = RecordRef(kind=RecordKind.BANK_CREDIT, id=bank_line_id(index + 1))
            if item.duplicate_of is not None:
                original = bank[item.duplicate_of]
                if original.line.credit:
                    duplicates.append(
                        TruthDuplicate(
                            record=line_ref,
                            duplicate_of=RecordRef(
                                kind=RecordKind.BANK_CREDIT,
                                id=bank_line_id(item.duplicate_of + 1),
                            ),
                        )
                    )
                continue
            if item.stray:
                self.exception(
                    Loop.B,
                    ExceptionCategory.ORPHAN_BANK_CREDIT,
                    (line_ref,),
                    item.line.credit,
                    "credit with no Razorpay settlement",
                )
            elif item.settlement_ids:
                refs = tuple(
                    RecordRef(kind=RecordKind.SETTLEMENT, id=s) for s in item.settlement_ids
                )
                if item.deduction:
                    self.exception(
                        Loop.B,
                        ExceptionCategory.UNEXPLAINED_DEDUCTION,
                        (*refs, line_ref),
                        item.deduction,
                        f"bank credit short by {item.deduction} paise",
                    )
                else:
                    self.matches_b.append((*refs, line_ref))

        ledger_rows = sorted(self.ledger, key=lambda e: e.id)
        ledger_rows = self.with_duplicates(ledger_rows, "duplicates_ledger", duplicates)
        recon_order = sorted(txns, key=lambda t: (t.settlement_id, t.created_at, t.entity_id))
        recon_rows = self.with_duplicates(recon_order, "duplicates_recon", duplicates)

        truth = Truth(
            meta=TruthMeta(
                preset=self.cfg.preset,
                seed=self.seed,
                n_orders=self.cfg.n_orders,
                generator_version=GENERATOR_VERSION,
                config_hash=self.cfg.config_hash(),
            ),
            matches=tuple(
                TruthMatch(id=f"{loop.value}-{n + 1:06d}", loop=loop, members=members)
                for loop, groups in ((Loop.A, self.matches_a), (Loop.B, self.matches_b))
                for n, members in enumerate(groups)
            ),
            exceptions=tuple(
                TruthException(
                    id=f"X-{n + 1:06d}",
                    loop=loop,
                    category=category,
                    records=records,
                    amount_at_risk=at_risk,
                    note=note,
                )
                for n, (loop, category, records, at_risk, note) in enumerate(self.exceptions)
            ),
            duplicates=tuple(duplicates),
        )
        return SynthDataset(
            config=self.cfg,
            seed=self.seed,
            ledger_rows=ledger_rows,
            recon_rows=recon_rows,
            bank_lines=[item.line for item in bank],
            truth=truth,
            settlements=settlements,
        )

    def with_duplicates[R: (LedgerEntry, RazorpayTxn)](
        self, rows: list[R], stream: str, duplicates: list[TruthDuplicate]
    ) -> list[R]:
        out: list[R] = []
        for row in rows:
            out.append(row)
            if self.chance(stream, self.noise.duplicate_rate):
                out.append(row)
                ref = (
                    RecordRef(kind=RecordKind.LEDGER, id=row.id)
                    if isinstance(row, LedgerEntry)
                    else RecordRef(kind=RecordKind.RAZORPAY_TXN, id=row.entity_id)
                )
                duplicates.append(TruthDuplicate(record=ref, duplicate_of=ref))
        return out


def generate(config: SynthConfig, seed: int) -> SynthDataset:
    """Generate a dataset. Deterministic in `(config, seed)`."""
    return _Generator(config, seed).run()
