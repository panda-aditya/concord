"""Loop A: ledger entries <-> Razorpay recon rows.

Recon rows are first grouped into orders: payments by `order_id`, refunds to the payment they
refund, dispute rows to each other by `dispute_id` and to the payment their description names.
A ledger entry then matches one whole group, never part of one, so split payments, refunds and
dispute pairs are handled by arithmetic over the group rather than by search (ADR-016).

Keys, strongest first:
- the Razorpay order id the ledger recorded (authoritative: a ledger entry with one never falls
  back to its receipt);
- the receipt, exactly, then normalised (`INV-000123` = `inv000123` = `INV-123`), then without
  its prefix (`000123`);
- the receipt at edit distance 1, only for ledger entries whose receipt matches no order at all,
  and only with the first payment within a few days.

A pair is accepted only when the amounts balance to the paise, the dates fit, and the pairing is
unique on both sides. Anything else is left for the residue, never guessed.
"""

from collections import Counter, defaultdict
from collections.abc import Iterable, Set
from dataclasses import dataclass
from datetime import timedelta
from enum import IntEnum

from pydantic import JsonValue

from concord.match.common import (
    exception_id,
    fee_problem,
    ledger_ref,
    proposal_id,
    sort_refs,
    txn_ref,
)
from concord.match.config import MatchConfig
from concord.match.gate import loop_a_date_problems, signed_gross
from concord.match.inputs import ReconInputs
from concord.match.keys import alnum_upper, deletion_variants, receipt_keys, within_one_edit
from concord.match.orders import order_components
from concord.models import (
    ExceptionCategory,
    LedgerEntry,
    Loop,
    MatchProposal,
    RazorpayTxn,
    ReconException,
    RecordRef,
    Stage,
    TxnType,
)


class Tier(IntEnum):
    ORDER_ID = 0
    EXACT = 1
    NORMALISED = 2
    PREFIXLESS = 3
    FUZZY = 4


_RULES = {
    Tier.ORDER_ID: "order_id",
    Tier.EXACT: "receipt_exact",
    Tier.NORMALISED: "receipt_normalised",
    Tier.PREFIXLESS: "receipt_prefixless",
    Tier.FUZZY: "receipt_edit1",
}


@dataclass(frozen=True)
class OrderGroup:
    """Recon rows that belong to one order (or one stray adjustment)."""

    id: str
    rows: tuple[RazorpayTxn, ...]
    order_id: str | None
    receipt: str | None
    gross: int
    """Σ signed gross: payments minus refunds, plus adjustment nets."""
    open_hold: int
    """Funds held by disputes that have no matching release, in paise."""
    problems: tuple[str, ...]
    fee_problems: tuple[str, ...]

    @property
    def refs(self) -> tuple[RecordRef, ...]:
        return tuple(txn_ref(t) for t in self.rows)

    @property
    def payments(self) -> tuple[RazorpayTxn, ...]:
        return tuple(t for t in self.rows if t.type is TxnType.PAYMENT)

    @property
    def is_single_payment(self) -> bool:
        return len(self.rows) == 1 and self.rows[0].type is TxnType.PAYMENT


def build_groups(txns: Iterable[RazorpayTxn], config: MatchConfig) -> list[OrderGroup]:
    rows = sorted(txns, key=lambda t: t.entity_id)
    by_id = {t.entity_id: t for t in rows}
    members: dict[tuple[str, ...], list[RazorpayTxn]] = {}
    for entity_id, group in order_components(rows).items():
        members.setdefault(group, []).append(by_id[entity_id])

    groups: list[OrderGroup] = []
    for group_rows in members.values():
        ordered = tuple(sorted(group_rows, key=lambda t: (t.created_at, t.entity_id)))
        order_ids = sorted({t.order_id for t in ordered if t.order_id})
        receipts = sorted({t.order_receipt for t in ordered if t.order_receipt})
        problems: list[str] = []
        if len(order_ids) > 1:
            problems.append(f"rows carry different order ids {order_ids}")
        if len(receipts) > 1:
            problems.append(f"rows carry different receipts {receipts}")
        held: dict[str, int] = defaultdict(int)
        for t in ordered:
            if t.type is TxnType.ADJUSTMENT and t.dispute_id:
                held[t.dispute_id] += t.credit - t.debit
        fee_problems = [p for p in (fee_problem(t, config) for t in ordered) if p]
        groups.append(
            OrderGroup(
                id=min(t.entity_id for t in ordered),
                rows=ordered,
                order_id=order_ids[0] if len(order_ids) == 1 else None,
                receipt=receipts[0] if len(receipts) == 1 else None,
                gross=sum(signed_gross(t) for t in ordered),
                open_hold=sum(-net for net in held.values() if net < 0),
                problems=tuple(problems),
                fee_problems=tuple(fee_problems),
            )
        )
    groups.sort(key=lambda g: g.id)
    return groups


_MIN_FUZZY_KEY = 4
"""Shorter receipt keys are too short for one edit to mean a typo rather than another receipt."""


def _fuzzy_keys(receipt: str) -> tuple[str, str]:
    """Keys compared at edit distance 1: the receipt with its zeros (`INV000402`, so a typo
    in a leading zero is one edit) and the number without prefix or zeros (`402`)."""
    return alnum_upper(receipt), receipt_keys(receipt)[1]


def ledger_order_id(entry: LedgerEntry, config: MatchConfig) -> str | None:
    for key in config.ledger_order_id_keys:
        value = entry.meta.get(key, "").strip()
        if value:
            return value
    return None


class _Mode(IntEnum):
    ORDER = 0
    RECEIPT = 1
    FUZZY = 2


@dataclass(frozen=True)
class _Edge:
    group: OrderGroup
    tier: Tier
    blockers: tuple[str, ...]
    """Why this pair can't be accepted as is; empty means it balances and fits."""
    arithmetic_ok: bool


@dataclass(frozen=True)
class _LedgerView:
    entry: LedgerEntry
    mode: _Mode
    edges: tuple[_Edge, ...]
    note: str = ""
    near: tuple[_Edge, ...] = ()
    """For a receipt that matches only orders it doesn't balance with: orders whose receipt is
    one edit away and that balance and fit (the receipt may be a typo of another order's)."""
    rivals: tuple[str, ...] = ()
    """For a receipt that balances with exactly one order: other orders one edit away that
    balance too and were paid at least as close to the entry's date. If nobody else claims one,
    the receipt itself may be the typo, so the matcher abstains."""

    @property
    def balanced(self) -> tuple[_Edge, ...]:
        return tuple(e for e in self.edges if not e.blockers)


class LoopA:
    def __init__(self, inputs: ReconInputs, config: MatchConfig) -> None:
        self.inputs = inputs
        self.config = config
        self.groups = build_groups(inputs.txns, config)
        self.group_by_order = {g.order_id: g for g in self.groups if g.order_id}
        self.group_keys = {
            g.id: receipt_keys(g.receipt) for g in self.groups if g.receipt is not None
        }
        self.group_fuzzy_keys = {
            g.id: _fuzzy_keys(g.receipt) for g in self.groups if g.receipt is not None
        }
        self.by_gross: dict[int, list[OrderGroup]] = defaultdict(list)
        for g in self.groups:
            if g.payments:
                self.by_gross[g.gross].append(g)
        self.order_claims = Counter(
            oid for e in inputs.ledger if (oid := ledger_order_id(e, config)) is not None
        )

    # -- candidate edges ------------------------------------------------------------------

    def _live_groups(self, consumed: Set[RecordRef]) -> list[OrderGroup]:
        return [g for g in self.groups if g.payments and not any(ref in consumed for ref in g.refs)]

    def _assess(self, entry: LedgerEntry, group: OrderGroup, tier: Tier) -> _Edge:
        blockers: list[str] = []
        delta = entry.amount_due - group.gross
        arithmetic_ok = delta == 0
        if not arithmetic_ok:
            blockers.append(f"ledger {entry.amount_due} vs rows {group.gross} (delta {delta})")
        blockers += group.problems
        blockers += group.fee_problems
        blockers += loop_a_date_problems(entry, group.rows, self.config)
        if tier is Tier.FUZZY:
            first = group.payments[0].created_at
            window = timedelta(days=self.config.fuzzy_receipt_window_days)
            if abs(first - entry.created_at) > window:
                blockers.append("receipt only near-matches and the first payment is not close")
            twins = [
                g.id
                for g in self.by_gross[group.gross]
                if g.id != group.id and abs(g.payments[0].created_at - entry.created_at) <= window
            ]
            if twins:
                blockers.append(
                    f"receipt only near-matches and {len(twins)} other order(s) nearby have the "
                    "same amount, so the amount is no evidence"
                )
        return _Edge(group, tier, tuple(blockers), arithmetic_ok)

    def _views(self, consumed: Set[RecordRef]) -> list[_LedgerView]:
        live = self._live_groups(consumed)
        live_ids = {g.id for g in live}
        by_exact: dict[str, list[OrderGroup]] = defaultdict(list)
        by_norm: dict[str, list[OrderGroup]] = defaultdict(list)
        by_pre: dict[str, list[OrderGroup]] = defaultdict(list)
        by_variant: dict[str, list[OrderGroup]] = defaultdict(list)
        for g in live:
            if g.receipt is None or (g.order_id and self.order_claims[g.order_id]):
                continue  # no receipt, or a ledger entry owns this order by its id
            norm, pre = self.group_keys[g.id]
            # A receipt with no letters or digits (`---`) normalises to "" and identifies
            # nothing, not even as an exact match.
            if norm:
                by_exact[g.receipt].append(g)
                by_norm[norm].append(g)
            if pre:
                by_pre[pre].append(g)
            for key in self.group_fuzzy_keys[g.id]:
                if len(key) < _MIN_FUZZY_KEY:
                    continue
                for variant in set(deletion_variants(key)):
                    by_variant[variant].append(g)

        def near_groups(entry: LedgerEntry, skip: Set[str]) -> list[OrderGroup]:
            mine = _fuzzy_keys(entry.receipt)
            near: dict[str, OrderGroup] = {}
            for key in mine:
                if len(key) < _MIN_FUZZY_KEY:
                    continue
                for variant in set(deletion_variants(key)):
                    for g in by_variant.get(variant, []):
                        if g.id in skip or g.id in near:
                            continue
                        theirs = self.group_fuzzy_keys[g.id]
                        if any(
                            min(len(a), len(b)) >= _MIN_FUZZY_KEY and within_one_edit(a, b)
                            for a, b in zip(mine, theirs, strict=True)
                        ):
                            near[g.id] = g
            return [g for _, g in sorted(near.items())]

        def near_edges(entry: LedgerEntry, skip: Set[str]) -> tuple[_Edge, ...]:
            assessed = (self._assess(entry, g, Tier.FUZZY) for g in near_groups(entry, skip))
            return tuple(e for e in assessed if not e.blockers)

        def rivals(entry: LedgerEntry, matched: OrderGroup, skip: Set[str]) -> tuple[str, ...]:
            window = timedelta(days=self.config.fuzzy_receipt_window_days)
            gap = abs(matched.payments[0].created_at - entry.created_at)
            return tuple(
                g.id
                for g in near_groups(entry, skip)
                if g.gross == entry.amount_due
                and not g.problems
                and abs(g.payments[0].created_at - entry.created_at) <= min(gap, window)
                and not loop_a_date_problems(entry, g.rows, self.config)
            )

        views: list[_LedgerView] = []
        for entry in self.inputs.ledger:
            if ledger_ref(entry) in consumed:
                continue
            oid = ledger_order_id(entry, self.config)
            if oid is not None:
                group = self.group_by_order.get(oid)
                if self.order_claims[oid] > 1:
                    views.append(
                        _LedgerView(entry, _Mode.ORDER, (), f"order {oid} named by 2+ entries")
                    )
                elif group is None or group.id not in live_ids:
                    views.append(_LedgerView(entry, _Mode.ORDER, (), f"no rows for order {oid}"))
                else:
                    edge = self._assess(entry, group, Tier.ORDER_ID)
                    views.append(_LedgerView(entry, _Mode.ORDER, (edge,)))
                continue

            tiers: dict[str, tuple[Tier, OrderGroup]] = {}
            norm, pre = receipt_keys(entry.receipt)
            for tier, found in (
                (Tier.EXACT, by_exact.get(entry.receipt, [])),
                (Tier.NORMALISED, by_norm.get(norm, []) if norm else []),
                (Tier.PREFIXLESS, by_pre.get(pre, []) if pre else []),
            ):
                for g in found:
                    tiers.setdefault(g.id, (tier, g))
            if tiers:
                edges = tuple(
                    self._assess(entry, g, tier) for _, (tier, g) in sorted(tiers.items())
                )
                skip = set(tiers)
                fitting = [e for e in edges if not e.blockers]
                if len(fitting) == 1:
                    found = rivals(entry, fitting[0].group, skip)
                    view = _LedgerView(entry, _Mode.RECEIPT, edges, rivals=found)
                elif fitting:
                    view = _LedgerView(entry, _Mode.RECEIPT, edges)
                else:
                    view = _LedgerView(entry, _Mode.RECEIPT, edges, near=near_edges(entry, skip))
                views.append(view)
                continue
            views.append(_LedgerView(entry, _Mode.FUZZY, near_edges(entry, set())))
        return views

    @staticmethod
    def _claimants(views: list[_LedgerView]) -> dict[str, list[str]]:
        """Ledger ids with a claim on each group. Receipt claims count even when they don't
        balance: an entry whose receipt points at a group may be its true owner."""
        claims: dict[str, list[str]] = defaultdict(list)
        for view in views:
            for edge in view.edges:
                if view.mode is _Mode.RECEIPT or not edge.blockers:
                    claims[edge.group.id].append(view.entry.id)
            for edge in view.near:
                claims[edge.group.id].append(view.entry.id)
        return claims

    # -- proposals ------------------------------------------------------------------------

    def propose(self, stage: Stage, consumed: Set[RecordRef]) -> list[MatchProposal]:
        # Loop A has no S3 rules: many-to-many is order grouping, done in S2 (ADR-016).
        views = self._views(consumed)
        claims = self._claimants(views)
        proposals: list[MatchProposal] = []
        for view in views:
            balanced = view.balanced
            if not balanced and len(view.near) == 1:
                balanced = view.near  # receipt typo'd into another order's receipt
            elif len(balanced) != 1 or (view.mode is _Mode.RECEIPT and len(view.edges) != 1):
                continue
            if len(balanced) != 1:
                continue
            edge = balanced[0]
            if view.mode is not _Mode.ORDER and claims[edge.group.id] != [view.entry.id]:
                continue
            if any(not claims[rival] for rival in view.rivals):
                continue
            exact_key = edge.tier in (Tier.ORDER_ID, Tier.EXACT)
            natural = Stage.S1 if exact_key and edge.group.is_single_payment else Stage.S2
            if not self.config.allows(natural, stage):
                continue
            proposals.append(self._proposal(view.entry, edge, natural))
        return proposals

    def _confidence(self, edge: _Edge) -> int:
        cfg = self.config
        if edge.tier in (Tier.ORDER_ID, Tier.EXACT):
            return cfg.conf_exact if edge.group.is_single_payment else cfg.conf_a_keyed_arithmetic
        return {
            Tier.NORMALISED: cfg.conf_a_normalised_receipt,
            Tier.PREFIXLESS: cfg.conf_a_prefixless_receipt,
            Tier.FUZZY: cfg.conf_a_fuzzy_receipt,
        }[edge.tier]

    def _proposal(self, entry: LedgerEntry, edge: _Edge, stage: Stage) -> MatchProposal:
        group = edge.group
        members = sort_refs([ledger_ref(entry), *group.refs])
        rows: list[JsonValue] = [
            {"id": t.entity_id, "type": t.type.value, "amount": t.amount, "signed": signed_gross(t)}
            for t in group.rows
        ]
        evidence: dict[str, JsonValue] = {
            "key": _RULES[edge.tier],
            "ledger_receipt": entry.receipt,
            "order_id": group.order_id,
            "order_receipt": group.receipt,
            "amount_due": entry.amount_due,
            "rows": rows,
            "rows_total": group.gross,
        }
        rule = _RULES[edge.tier] if group.is_single_payment else f"{_RULES[edge.tier]}+arithmetic"
        return MatchProposal(
            id=proposal_id(Loop.A, members),
            loop=Loop.A,
            members=members,
            stage=stage,
            rule=rule,
            confidence_bps=self._confidence(edge),
            evidence=evidence,
            delta=0,
        )

    # -- residue --------------------------------------------------------------------------

    def exceptions(self, consumed: Set[RecordRef]) -> list[ReconException]:
        views = self._views(consumed)
        claims = self._claimants(views)
        out: list[ReconException] = []
        covered: set[str] = set()

        def add(
            category: ExceptionCategory,
            records: Iterable[RecordRef],
            at_risk: int,
            diagnosis: str,
        ) -> None:
            refs = sort_refs(records)
            out.append(
                ReconException(
                    id=exception_id(Loop.A, category, refs),
                    loop=Loop.A,
                    records=refs,
                    category=category,
                    amount_at_risk=abs(at_risk),
                    diagnosis=diagnosis,
                )
            )

        held_back = self.inputs.quarantined
        for view in views:
            entry = view.entry
            here = ledger_ref(entry)
            balanced = view.balanced
            nearby = [here, *(r for e in view.edges for r in e.group.refs)]
            held = sorted(r.id for r in nearby if r in held_back)
            if held:
                for edge in view.edges:
                    covered.add(edge.group.id)
                add(
                    ExceptionCategory.DUPLICATE,
                    [here, *(r for e in view.edges for r in e.group.refs)],
                    entry.amount_due,
                    f"{held} appear more than once with different contents; held back from "
                    "matching",
                )
                continue
            if not view.edges:
                if "named by 2+" in view.note:
                    add(ExceptionCategory.AMBIGUOUS_MATCH, [here], entry.amount_due, view.note)
                else:
                    reason = view.note or f"no Razorpay order matches receipt {entry.receipt!r}"
                    add(ExceptionCategory.ORPHAN_LEDGER, [here], entry.amount_due, reason)
                continue
            for edge in view.edges:
                covered.add(edge.group.id)
            if balanced:
                others = sorted(set(claims[balanced[0].group.id]) - {entry.id})
                candidates = ", ".join(e.group.id for e in view.edges)
                detail = f"; also claimed by {others}" if others else ""
                add(
                    ExceptionCategory.AMBIGUOUS_MATCH,
                    [here, *(r for e in view.edges for r in e.group.refs)],
                    entry.amount_due,
                    f"amounts fit more than one way (candidates: {candidates}{detail})",
                )
                continue
            if len(view.edges) > 1:
                add(
                    ExceptionCategory.AMBIGUOUS_MATCH,
                    [here, *(r for e in view.edges for r in e.group.refs)],
                    entry.amount_due,
                    "receipt points at several orders and none balances",
                )
                continue
            edge = next(iter(view.edges))
            group = edge.group
            records = [here, *group.refs]
            delta = entry.amount_due - group.gross
            if edge.arithmetic_ok:
                category = (
                    ExceptionCategory.FEE_ANOMALY
                    if group.fee_problems
                    else ExceptionCategory.AMBIGUOUS_MATCH
                )
                add(category, records, entry.amount_due, "; ".join(edge.blockers))
            elif group.open_hold and delta == group.open_hold:
                add(
                    ExceptionCategory.DISPUTE_HOLD,
                    records,
                    group.open_hold,
                    f"{group.open_hold} paise held by an open or lost dispute",
                )
            elif any(t.type is TxnType.REFUND for t in group.rows):
                refunded = sum(t.amount for t in group.rows if t.type is TxnType.REFUND)
                add(
                    ExceptionCategory.PARTIAL_REFUND,
                    records,
                    delta,
                    f"Razorpay refunded {refunded} paise, leaving {group.gross} received; "
                    f"the ledger expects {entry.amount_due}",
                )
            elif delta > 0:
                add(
                    ExceptionCategory.PARTIAL_PAYMENT,
                    records,
                    delta,
                    f"paid {group.gross} of {entry.amount_due} paise",
                )
            else:
                add(
                    ExceptionCategory.OVERPAYMENT,
                    records,
                    delta,
                    f"received {group.gross} paise against {entry.amount_due} due; "
                    f"{-delta} paise more than the ledger expects",
                )

        for group in self.groups:
            if group.id in covered or all(ref in consumed for ref in group.refs):
                continue
            held = [r.id for r in group.refs if r in held_back]
            if held:
                add(
                    ExceptionCategory.DUPLICATE,
                    [r for r in group.refs if r not in consumed],
                    group.gross,
                    f"order includes {held}, which appear more than once with different "
                    "contents; held back from matching",
                )
                continue
            refunds = [t for t in group.rows if t.type is TxnType.REFUND]
            if group.payments:
                add(
                    ExceptionCategory.ORPHAN_PAYMENT,
                    group.refs,
                    group.gross,
                    f"no ledger entry for order {group.order_id or group.receipt or group.id}",
                )
            elif refunds:
                parents = sorted({t.payment_id or "an unknown payment" for t in refunds})
                add(
                    ExceptionCategory.ORPHAN_PAYMENT,
                    group.refs,
                    group.gross,
                    f"refund of {', '.join(parents)}, which is not in this export",
                )
            elif any(t.dispute_id for t in group.rows):
                add(
                    ExceptionCategory.DISPUTE_HOLD,
                    group.refs,
                    group.open_hold or group.gross,
                    "dispute rows that name no payment in this export",
                )
            else:
                add(
                    ExceptionCategory.ADJUSTMENT,
                    group.refs,
                    group.gross,
                    "Razorpay adjustment with no ledger counterpart",
                )
        return out
