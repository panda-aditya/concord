"""Seeded generator for all three sources plus ground truth.

`generate(config, seed)` is a pure function: the same `(config, seed)` always gives the same
dataset, and `write_dataset` writes it byte for byte the same. Randomness comes from named
sub-streams (`random.Random` seeded with a string), so turning one noise knob up doesn't
reshuffle unrelated draws.

Process (see docs/PLAN.md §6):
1. Orders over `n_days` calendar days, with histogram or price-point amounts.
2. Payments: full, split, partial, or none (orphan); some payments have no ledger entry.
3. Refunds (full or partial), disputes (hold, then release or not) and stray adjustments.
4. Recon rows grouped into settlements on a T+N business-day cycle; non-positive nets carry
   forward. Exports are taken on a snapshot day: later events don't exist yet, later
   settlements are unprocessed (no UTR), and credits still in transit aren't on the statement.
5. Bank statement: one credit per settlement or batch, with narration templates, UTR noise,
   value-date lag, short credits, stray credits, bank charges and duplicated lines.
"""

import hashlib
import itertools
import random
import string
from collections import defaultdict
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from functools import partial as partial_fn

from pydantic import JsonValue

from concord.fees import amount_for_net, fee_and_tax, round_half_up_div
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

GENERATOR_VERSION = "5"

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
    card: tuple[str, str, str] | None = None
    """(network, issuer, type) for card payments."""


@dataclass
class _BankItem:
    line: BankLine
    settlement_ids: tuple[str, ...] = ()
    deduction: int = 0
    stray: bool = False
    key: str = ""
    """Content-based scope for this line's own draws (e.g. duplication)."""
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
        self._scope = "global"
        self._id_counters: dict[str, int] = {}
        self._used_ids: set[str] = set()
        self._ties = 0
        last_order_day = config.start_date + timedelta(days=config.n_days - 1)
        self.as_of: date | None = (
            self.cal.add_business_days(last_order_day, config.snapshot_lag_days)
            if config.snapshot_cutoff
            else None
        )
        """The day the exports are taken. Nothing after it is processed or on the statement."""

        self.ledger: list[LedgerEntry] = []
        self.drafts: list[_Draft] = []
        self.matches_a: list[tuple[RecordRef, ...]] = []
        self.matches_b: list[tuple[RecordRef, ...]] = []
        self.exceptions: list[tuple[Loop, ExceptionCategory, tuple[RecordRef, ...], int, str]] = []

    # -- randomness ---------------------------------------------------------------------------

    def enter(self, scope: str) -> None:
        """Start drawing for a new entity (an order, a settlement day, a bank line).

        Streams are keyed by `(seed, scope, mechanism)`, so a change in one order's draws or one
        knob never shifts the draws of another order or another mechanism.
        """
        self._scope = scope
        self._streams.clear()

    def rng(self, name: str) -> random.Random:
        stream = self._streams.get(name)
        if stream is None:
            stream = random.Random(f"concord:{self.seed}:{self._scope}:{name}")
            self._streams[name] = stream
        return stream

    def chance(self, name: str, p: float) -> bool:
        # Always draw, so the stream advances the same way whatever p is.
        return self.rng(name).random() < p

    def new_id(self, prefix: str) -> str:
        """An id derived from `(seed, scope, prefix, n)`, stable when other entities change."""
        key = f"{self._scope}:{prefix}"
        while True:
            n = self._id_counters.get(key, 0)
            self._id_counters[key] = n + 1
            digest = hashlib.sha256(f"concord:{self.seed}:{key}:{n}".encode()).digest()
            value = int.from_bytes(digest, "big")
            chars: list[str] = []
            for _ in range(14):
                value, digit = divmod(value, 62)
                chars.append(_BASE62[digit])
            candidate = prefix + "".join(chars)
            if candidate not in self._used_ids:
                self._used_ids.add(candidate)
                return candidate

    # -- amounts and time ---------------------------------------------------------------------

    def draw_amount(self) -> int:
        """Order amount in paise. Integer-only sampling, so it's identical on every platform."""
        r = self.rng("amounts")
        if r.random() < self.cfg.price_point_rate:
            return r.choice(self.cfg.price_points_rupees) * 100
        buckets = self.cfg.amount_buckets_rupees
        weight, low, high = r.choices(buckets, weights=[b[0] for b in buckets])[0]
        del weight
        rupees = r.randint(low, high)
        if r.random() < self.cfg.whole_rupee_rate:
            return rupees * 100
        return rupees * 100 + r.randrange(100)

    def at(self, day: date, start_hour: int, end_hour: int, stream: str) -> datetime:
        seconds = self.rng(stream).randrange((end_hour - start_hour) * 3600)
        return datetime.combine(day, time(start_hour), tzinfo=IST) + timedelta(seconds=seconds)

    @staticmethod
    def ist_date(moment: datetime) -> date:
        return moment.astimezone(IST).date()

    def follow_up(self, after: datetime, days: int, stream: str) -> datetime | None:
        """A follow-up event `days` after `after`, or None if it falls after the snapshot day
        (it hasn't happened yet when the exports are taken)."""
        day = self.ist_date(after) + timedelta(days=days)
        moment = max(self.at(day, 9, 21, stream), after + timedelta(minutes=1))
        if self.as_of is not None and self.ist_date(moment) > self.as_of:
            return None
        return moment

    # -- Loop A: orders, payments, refunds, disputes ----------------------------------------------

    def draw_method(self) -> str:
        methods = sorted(self.cfg.method_mix)
        r = self.rng("methods")
        return r.choices(methods, weights=[self.cfg.method_mix[m] for m in methods])[0]

    def payment(
        self,
        order_id: str,
        receipt: str,
        amount: int,
        created: datetime,
        method: str | None = None,
    ) -> _Draft:
        if method is None:
            method = self.draw_method()
        r = self.rng("methods")
        fee, tax = fee_and_tax(amount, self.cfg.fee_bps[method], self.cfg.gst_percent)
        card = None
        if method == "card":
            card = (
                r.choice(("Visa", "MasterCard", "RuPay")),
                r.choice(("HDFC", "ICIC", "SBIN", "UTIB")),
                r.choice(("credit", "debit")),
            )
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
            card=card,
        )

    def refund(self, pay: _Draft, amount: int) -> _Draft | None:
        # The id is drawn even when the refund is after the snapshot day, so ids of later
        # entities don't depend on the snapshot day.
        entity_id = self.new_id("rfnd_")
        days = self.rng("refunds").randint(1, 10)
        created = self.follow_up(pay.created_at, days, "refunds")
        if created is None:
            return None
        return _Draft(
            entity_id=entity_id,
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
            card=pay.card,
        )

    def dispute_adjustment(
        self, pay: _Draft, dispute_id: str, after: datetime, hold: bool
    ) -> _Draft | None:
        entity_id = self.new_id("adj_")
        r = self.rng("disputes")
        days = r.randint(3, 15) if hold else r.randint(5, 20)
        created = self.follow_up(after, days, "disputes")
        if created is None:
            return None
        verb = "Dispute hold" if hold else "Dispute won, funds released"
        return _Draft(
            entity_id=entity_id,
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
            self.enter(f"order:{i}")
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

            # The order's fate is fixed before the snapshot day is applied: a refund dated after
            # it hasn't happened yet, but nothing else happens in its place. So a later snapshot
            # only ever adds events to an earlier one.
            if full_refund:
                refunds = [x for x in (self.refund(p, p.amount) for p in pays) if x is not None]
                self.drafts.extend(refunds)
                members += [self.txn_ref(x) for x in refunds]
                refunded = sum(x.amount for x in refunds)
                if refunded == amount:
                    book(0, LedgerStatus.CANCELLED, {"refunded": format_rupees(amount)})
                elif refunded:
                    # Some legs of a split payment are refunded so far: book what's refunded.
                    book(
                        amount - refunded,
                        LedgerStatus.PAID,
                        {"refunded": format_rupees(refunded)},
                    )
                else:
                    book(amount, LedgerStatus.PAID, {})
                self.matches_a.append((ledger_ref, *members))
                continue

            first = pays[0]
            share = self.rng("refunds").randint(1, 9)
            refund_amount = max(100, (first.amount * share // 10) // 100 * 100)
            if partial_refund and first.amount >= 200:
                refund = self.refund(first, refund_amount)
                if refund is None:
                    book(amount, LedgerStatus.PAID, {})
                else:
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
                if hold is not None:
                    self.drafts.append(hold)
                    members.append(self.txn_ref(hold))
                    release = (
                        self.dispute_adjustment(pay, dispute_id, hold.created_at, hold=False)
                        if dispute_won
                        else None
                    )
                    if release is not None:
                        self.drafts.append(release)
                        members.append(self.txn_ref(release))
                    else:
                        outcome = "lost" if not dispute_won else "still open at the snapshot day"
                        self.exception(
                            Loop.A,
                            ExceptionCategory.DISPUTE_HOLD,
                            (ledger_ref, *members),
                            pay.amount,
                            f"dispute {dispute_id} {outcome}; funds held or debited",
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
        for offset in range(self.cfg.n_days):
            day = self.cfg.start_date + timedelta(days=offset)
            self.enter(f"adjustment:{day.isoformat()}")
            r = self.rng("adjustments")
            if r.random() >= self.noise.adjustment_rate or not self.cal.is_business_day(day):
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
                tie = self.tie_order(day, net, settlements)
                if tie is not None:
                    pending.append(tie)
                self.enter(f"settlement:{day.isoformat()}")
                processed = net > 0 and (self.as_of is None or day <= self.as_of)
                txns_here, settlement = self.make_settlement(day, pending, processed)
                txns.extend(txns_here)
                settlements.append(settlement)
                pending = []
            day = self.cal.roll_forward(day + timedelta(days=1))
        return txns, settlements

    def tie_order(self, day: date, net: int, earlier: list[Settlement]) -> _Draft | None:
        """With chance `tie_rate`, one extra order that makes this settlement's total equal a
        larger settlement's from the previous week, so the two are indistinguishable by amount.

        The order is ordinary in every other way: booked in the ledger, paid once, matched in
        Loop A. It's placed on the latest order day that settles on `day`, and only if that day
        exists by the snapshot, so a later snapshot only adds to an earlier one.
        """
        cfg = self.cfg
        self.enter(f"tie:{day.isoformat()}")
        if not self.chance("ties", self.noise.tie_rate) or net <= 0:
            return None
        # The latest order date that settles on `day`. It depends only on the config, never on
        # the snapshot, so every snapshot that has this tie puts it on the same day.
        last_order_day = cfg.start_date + timedelta(days=(cfg.n_orders - 1) // cfg.orders_per_day)
        order_day: date | None = None
        candidate = min(day, last_order_day)
        while candidate >= cfg.start_date:
            settles = self.cal.add_business_days(candidate, cfg.settlement_days)
            if settles == day:
                order_day = candidate
                break
            if settles < day:
                break
            candidate -= timedelta(days=1)
        if order_day is None or (self.as_of is not None and order_day > self.as_of):
            return None
        largest = max(high for _w, _low, high in cfg.amount_buckets_rupees) * 100
        target = next(
            (
                s
                for s in reversed(earlier)
                if day - timedelta(days=7) <= self.ist_date(s.created_at) < day
                and 1_000 <= s.amount - net <= largest
            ),
            None,
        )
        if target is None:
            return None
        method = self.draw_method()
        amount = amount_for_net(target.amount - net, cfg.fee_bps[method], cfg.gst_percent)
        if amount is None:
            return None

        self._ties += 1
        n = cfg.n_orders + self._ties
        receipt, ledger_id = f"INV-{n:06d}", f"L-{n:06d}"
        order_id = self.new_id("order_")
        created = self.at(order_day, 8, 23, "orders")
        meta: dict[str, str] = {}
        if self.chance("ledger_order_id", cfg.ledger_order_id_rate):
            meta["rzp_order_id"] = order_id
        customer = f"CUST-{self.rng('customers').randint(1, cfg.n_orders // 3 + 1):05d}"
        ledger_created = created - timedelta(seconds=self.rng("orders").randint(0, 120))
        self.book_ledger(
            ledger_id, receipt, customer, ledger_created, meta, amount, LedgerStatus.PAID, {}
        )
        pay_time = created + timedelta(seconds=self.rng("orders").randint(30, 900))
        pay = self.payment(order_id, receipt, amount, pay_time, method)
        self.drafts.append(pay)
        self.matches_a.append((RecordRef(kind=RecordKind.LEDGER, id=ledger_id), self.txn_ref(pay)))
        return pay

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
            if settlement.amount > 0:
                note = "settlement not processed by the snapshot date; no UTR, no bank credit"
            elif settlement.amount == 0:
                note = "rows net to zero; nothing to pay out or recover"
            else:
                note = (
                    f"rows net to {settlement.amount} paise; Razorpay recovers this from a "
                    "future payout, so no bank credit is due"
                )
            self.exception(
                Loop.B,
                ExceptionCategory.UNSETTLED,
                (RecordRef(kind=RecordKind.SETTLEMENT, id=settlement_id),),
                abs(settlement.amount),
                note,
            )
        return txns, settlement

    def make_txn(
        self, d: _Draft, settlement_id: str, utr: str | None, settled_at: datetime | None
    ) -> RazorpayTxn:
        network, issuer, card_type = d.card or (None, None, None)
        raw: dict[str, JsonValue] = {
            "posted_at": None,
            "description": d.description,
            "notes": [],
            "card_network": network,
            "card_issuer": issuer,
            "card_type": card_type,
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
        """Statement lines.

        Each payout draws whether it waits for the next settlement and goes out together with
        it (up to four settlements). Batches run over every settlement that will be paid out
        (positive amount), processed by the snapshot day or not, and a batch is on the
        statement only if its value date is on or before the snapshot day. A payout waiting
        for a settlement that doesn't exist yet is in transit. So a later snapshot only adds
        lines to an earlier one.
        """
        noise = self.noise
        payable = sorted(
            (s for s in settlements if s.amount > 0), key=lambda s: (s.created_at, s.id)
        )
        if not payable:
            return []
        items: list[_BankItem] = []
        payout_days: list[date] = []
        i = 0
        while i < len(payable):
            batch = [payable[i]]
            i += 1
            waiting = False
            while len(batch) < 4:
                self.enter(f"batch:{batch[-1].id}")
                if not self.chance("batching", noise.batching_rate):
                    break
                if i == len(payable):
                    # Nothing to wait for in the full history; at a snapshot, the next
                    # settlement just hasn't happened yet.
                    waiting = self.as_of is not None
                    break
                batch.append(payable[i])
                i += 1
            self.enter(f"bank:{batch[0].id}")
            settle_day = self.ist_date(batch[-1].created_at)
            lag = self.rng("lag").randint(0, noise.date_lag_days)
            value_date = self.cal.add_business_days(settle_day, lag)
            payout_days.append(value_date)
            amount = sum(s.amount for s in batch)
            if self.as_of is not None and (waiting or value_date > self.as_of):
                # Members not processed yet already have their own exception.
                for s in (s for s in batch if s.utr is not None):
                    self.exception(
                        Loop.B,
                        ExceptionCategory.UNSETTLED,
                        (RecordRef(kind=RecordKind.SETTLEMENT, id=s.id),),
                        s.amount,
                        f"processed; bank credit not on the statement by {self.as_of.isoformat()}",
                    )
                continue
            deduction = 0
            if self.chance("deduction", noise.unexplained_delta_rate) and amount > 100:
                cap = max(100, min(50_000, amount // 10))
                deduction = self.rng("deduction").randint(100, cap)
                amount -= deduction
            utr = batch[0].utr
            assert utr is not None
            line_utr: str | None = utr.upper()
            missing = self.chance("utr_missing", noise.utr_missing_rate)
            garbled = self.chance("utr_garble", noise.utr_garble_rate)
            if missing:
                line_utr = None
            elif garbled:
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
                _BankItem(
                    line=line,
                    settlement_ids=tuple(s.id for s in batch),
                    deduction=deduction,
                    key=f"credit:{batch[0].id}",
                )
            )

        first_day = min(payout_days)
        last_day = self.as_of if self.as_of is not None else max(payout_days)
        for settlement in payable:
            self.enter(f"stray:{settlement.id}")
            r = self.rng("stray")
            if r.random() >= noise.orphan_rate:
                continue
            offset = r.randint(0, 5)
            day = self.cal.add_business_days(self.ist_date(settlement.created_at), offset)
            if self.as_of is not None and day > self.as_of:
                continue
            ref = "".join(r.choice(string.digits) for _ in range(12))
            text = r.choice(_STRAY_NARRATIONS).format(ref=ref, name=r.choice(_NAMES))
            amount = r.randint(5_000, 20_000_000)
            line = BankLine(
                txn_date=day, value_date=day, narration=text, ref_no="", credit=amount, debit=0,
                balance=0,
            )  # fmt: skip
            items.append(_BankItem(line=line, stray=True, key=f"stray:{settlement.id}"))

        if self.cfg.bank_charge_lines_per_week:
            day = first_day
            while day <= last_day:
                if day.weekday() == 0:
                    self.enter(f"charges:{day.isoformat()}")
                    r = self.rng("charges")
                    value_date = self.cal.roll_forward(day)
                    for j in range(self.cfg.bank_charge_lines_per_week):
                        if self.as_of is not None and value_date > self.as_of:
                            break
                        line = BankLine(
                            txn_date=day,
                            value_date=value_date,
                            narration=r.choice(_CHARGE_NARRATIONS),
                            ref_no="",
                            credit=0,
                            debit=r.randint(500, 5_000),
                            balance=0,
                        )
                        items.append(_BankItem(line=line, key=f"charge:{day.isoformat()}:{j}"))
                day += timedelta(days=1)

        items.sort(key=lambda it: (it.line.value_date, it.line.debit > 0, it.line.narration))
        balance = self.cfg.opening_balance_paise
        for it in items:
            balance += it.line.credit - it.line.debit
            it.line = replace(it.line, balance=balance)

        with_dups: list[_BankItem] = []
        for it in items:
            with_dups.append(it)
            self.enter(f"bank-duplicate:{it.key}")
            if self.chance("duplicates_bank", noise.duplicate_rate):
                with_dups.append(_BankItem(line=it.line, duplicate_of=len(with_dups) - 1))
        return with_dups

    # -- assembly -------------------------------------------------------------------------------

    def bank_truth(self, bank: list[_BankItem]) -> list[TruthDuplicate]:
        """Ground truth for the statement: Loop B matches, orphan credits, short credits, and
        the duplicated lines (returned)."""
        duplicates: list[TruthDuplicate] = []
        for index, item in enumerate(bank):
            line_ref = RecordRef(kind=RecordKind.BANK_CREDIT, id=bank_line_id(index + 1))
            if item.duplicate_of is not None:
                original = bank[item.duplicate_of]
                if original.line.credit:
                    duplicates.append(
                        TruthDuplicate(
                            record=line_ref,
                            index=index,
                            duplicate_of=RecordRef(
                                kind=RecordKind.BANK_CREDIT,
                                id=bank_line_id(item.duplicate_of + 1),
                            ),
                            duplicate_of_index=item.duplicate_of,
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
        return duplicates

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
        duplicates = self.bank_truth(bank)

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
                as_of=self.as_of,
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
            ref = (
                RecordRef(kind=RecordKind.LEDGER, id=row.id)
                if isinstance(row, LedgerEntry)
                else RecordRef(kind=RecordKind.RAZORPAY_TXN, id=row.entity_id)
            )
            self.enter(f"{stream}:{ref.id}")
            if self.chance(stream, self.noise.duplicate_rate):
                out.append(row)
                duplicates.append(
                    TruthDuplicate(
                        record=ref,
                        index=len(out) - 1,
                        duplicate_of=ref,
                        duplicate_of_index=len(out) - 2,
                    )
                )
        return out


def generate(config: SynthConfig, seed: int) -> SynthDataset:
    """Generate a dataset. Deterministic in `(config, seed)`."""
    return _Generator(config, seed).run()


@dataclass(frozen=True)
class SynthBank:
    """A bank statement synthesised for given settlements, with its Loop B ground truth."""

    lines: list[BankLine]
    matches: tuple[tuple[RecordRef, ...], ...]
    exceptions: tuple[tuple[Loop, ExceptionCategory, tuple[RecordRef, ...], int, str], ...]
    duplicates: tuple[TruthDuplicate, ...]


def bank_for_settlements(
    settlements: list[Settlement], config: SynthConfig, seed: int
) -> SynthBank:
    """A statement for settlements that already exist (e.g. real test-mode ones, whose payout
    Razorpay stubs), drawn with `config`'s bank noise. Unprocessed settlements (no UTR) are
    left out: they have no payout yet. There is no snapshot day; every payout is on it."""
    gen = _Generator(config, seed)
    gen.as_of = None
    bank = gen.bank_items([s for s in settlements if s.utr is not None])
    duplicates = gen.bank_truth(bank)
    return SynthBank(
        lines=[item.line for item in bank],
        matches=tuple(gen.matches_b),
        exceptions=tuple(gen.exceptions),
        duplicates=tuple(duplicates),
    )
