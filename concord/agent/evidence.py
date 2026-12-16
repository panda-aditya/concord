"""Deterministic evidence over the residue: what the agent's tools and policy both rely on.

The matcher refuses a Loop A pairing whenever a receipt is ambiguous: for example a typo that
turns one order's receipt into another order's real one. Once the matcher has finished, many of
those records are left over on both sides. Among the leftovers, a ledger entry and an order can
still pick each other out: the amounts balance to the paise, the receipts are close, the
payment came soon after the entry, and neither side has any other such partner. `Residue` finds
those pairings, and reports every near-candidate, so the agent can propose them and the policy
can check that the evidence is unique (ADR-022).
"""

from collections import defaultdict
from collections.abc import Iterable, Set
from dataclasses import dataclass
from datetime import timedelta

from concord.match.common import ledger_ref, sort_refs
from concord.match.config import MatchConfig
from concord.match.gate import loop_a_date_problems
from concord.match.inputs import ReconInputs
from concord.match.keys import receipt_keys
from concord.match.loop_a import OrderGroup, build_groups, ledger_order_id
from concord.models import LedgerEntry, RecordRef


def edit_distance(a: str, b: str, cap: int) -> int:
    """Optimal string alignment distance (substitutions, insertions, deletions and adjacent
    transpositions), or `cap + 1` once it is known to exceed `cap`."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    previous2: list[int] = []
    previous = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        current = [i] + [0] * len(b)
        for j in range(1, len(b) + 1):
            cost = 0 if a[i - 1] == b[j - 1] else 1
            best = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost)
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                best = min(best, previous2[j - 2] + 1)
            current[j] = best
        if min(current) > cap:
            return cap + 1
        previous2, previous = previous, current
    return min(previous[-1], cap + 1)


def receipt_distance(a: str, b: str, cap: int) -> int:
    """Edit distance between two receipts, compared normalised and without their prefixes
    (`INV-000123` and `inv-123` are 0 apart), capped at `cap + 1`."""
    norm_a, pre_a = receipt_keys(a)
    norm_b, pre_b = receipt_keys(b)
    if not norm_a or not norm_b:
        return cap + 1
    return min(edit_distance(norm_a, norm_b, cap), edit_distance(pre_a, pre_b, cap))


@dataclass(frozen=True)
class EvidenceRules:
    """How close a leftover ledger entry and order must be to count as each other's only
    partner. Tuned on seeds 0-9 only."""

    max_receipt_distance: int = 2
    min_gap_minutes: int = -5
    """The order's first payment may precede the ledger entry by at most this much (clock skew
    between the two systems)."""
    max_gap_minutes: int = 60
    """... and must follow it within this long. A checkout payment comes minutes after the order
    is created; a payment days away from an entry with a similar receipt is more likely another
    customer's."""


@dataclass(frozen=True)
class LoopACandidate:
    """A leftover ledger entry and a leftover order that balance and sit close together."""

    entry: LedgerEntry
    group: OrderGroup
    receipt_distance: int
    gap_minutes: int
    """First payment minus ledger entry, in whole minutes rounded toward zero (negative if the
    payment came first). For display; the window check uses the exact gap."""
    blockers: tuple[str, ...] = ()
    """Why this pairing can never be auto-resolved, even if it is unique: a quarantined record,
    a fee anomaly, conflicting rows, or another ledger entry naming the order. A blocked
    pairing still counts as a rival when checking whether another pairing is unique."""

    @property
    def members(self) -> tuple[RecordRef, ...]:
        return sort_refs([ledger_ref(self.entry), *self.group.refs])


class Residue:
    """Loop A records the matcher left over, indexed for the agent's searches."""

    def __init__(
        self,
        inputs: ReconInputs,
        config: MatchConfig,
        consumed: Set[RecordRef],
        rules: EvidenceRules | None = None,
    ) -> None:
        self.inputs = inputs
        self.config = config
        self.rules = rules or EvidenceRules()
        # Quarantined records stay in the indexes: one may be the real partner of a clean
        # record, so it must count as a rival. Pairings that contain one are blocked instead.
        self.held = inputs.quarantined
        self.groups = [
            g
            for g in build_groups(inputs.txns, config)
            if g.payments and not any(r in consumed for r in g.refs)
        ]
        self.entries = [e for e in inputs.ledger if ledger_ref(e) not in consumed]
        # The dropped copies of conflicting records: any copy may be the true one, so each
        # competes as a rival. They share their kept copy's id, so they are quarantined, and a
        # pairing with one is always blocked.
        rival_entries = [e for e in inputs.ledger_variants if ledger_ref(e) not in consumed]
        rival_groups = [
            g
            for g in build_groups(inputs.txn_variants, config)
            if g.payments and not any(r in consumed for r in g.refs)
        ]
        self.order_claims: dict[str, list[str]] = defaultdict(list)
        for e in (*inputs.ledger, *inputs.ledger_variants):
            oid = ledger_order_id(e, config)
            if oid is not None and e.id not in self.order_claims[oid]:
                self.order_claims[oid].append(e.id)
        self.group_by_row = {t.entity_id: g for g in self.groups for t in g.rows}
        self.entry_by_id = {e.id: e for e in self.entries}
        self.groups_by_gross: dict[int, list[OrderGroup]] = defaultdict(list)
        for g in (*self.groups, *rival_groups):
            self.groups_by_gross[g.gross].append(g)
        self.entries_by_due: dict[int, list[LedgerEntry]] = defaultdict(list)
        for e in (*self.entries, *rival_entries):
            self.entries_by_due[e.amount_due].append(e)

    def assess(self, entry: LedgerEntry, group: OrderGroup) -> LoopACandidate | None:
        """The pairing, if it balances, its dates fit, the receipts are close and the payment
        came soon enough; otherwise None. A pairing that fits but must never be auto-resolved
        comes back with `blockers`."""
        rules = self.rules
        if entry.amount_due != group.gross or group.receipt is None:
            return None
        named = ledger_order_id(entry, self.config)
        if named is not None and named != group.order_id:
            # The ledger names its order explicitly; the matcher treats that as authoritative.
            return None
        gap = group.payments[0].created_at - entry.created_at
        if not (
            timedelta(minutes=rules.min_gap_minutes)
            <= gap
            <= timedelta(minutes=rules.max_gap_minutes)
        ):
            return None
        gap_minutes = int(gap.total_seconds() / 60)
        distance = receipt_distance(entry.receipt, group.receipt, rules.max_receipt_distance)
        if distance > rules.max_receipt_distance:
            return None
        if loop_a_date_problems(entry, group.rows, self.config):
            return None
        return LoopACandidate(entry, group, distance, gap_minutes, self._blockers(entry, group))

    def _blockers(self, entry: LedgerEntry, group: OrderGroup) -> tuple[str, ...]:
        blockers = [*group.problems, *group.fee_problems]
        held = sorted(r.id for r in (ledger_ref(entry), *group.refs) if r in self.held)
        if held:
            blockers.append(f"quarantined records {held}")
        if group.order_id is not None:
            rivals = [i for i in self.order_claims.get(group.order_id, []) if i != entry.id]
            if rivals:
                blockers.append(f"order {group.order_id} is named by ledger entries {rivals}")
        return tuple(blockers)

    def orders_for(self, entry: LedgerEntry) -> list[LoopACandidate]:
        found = (self.assess(entry, g) for g in self.groups_by_gross.get(entry.amount_due, []))
        return [c for c in found if c is not None]

    def entries_for(self, group: OrderGroup) -> list[LoopACandidate]:
        found = (self.assess(e, group) for e in self.entries_by_due.get(group.gross, []))
        return [c for c in found if c is not None]

    def unique(self, candidate: LoopACandidate) -> bool:
        """True if each side of the pairing has no other partner among the leftovers."""
        return [c.group.id for c in self.orders_for(candidate.entry)] == [candidate.group.id] and [
            c.entry.id for c in self.entries_for(candidate.group)
        ] == [candidate.entry.id]

    def unique_pairs(self) -> list[LoopACandidate]:
        """Every unblocked pairing whose two sides pick each other out, in ledger id order."""
        pairs: list[LoopACandidate] = []
        for entry in sorted(self.entries, key=lambda e: e.id):
            found = self.orders_for(entry)
            if len(found) == 1 and not found[0].blockers and self.unique(found[0]):
                pairs.append(found[0])
        return pairs

    def candidates_near(self, refs: Iterable[RecordRef]) -> list[LoopACandidate]:
        """Every pairing that touches any of `refs`, sorted, without duplicates."""
        seen: dict[tuple[str, str], LoopACandidate] = {}
        for ref in refs:
            entry = self.entry_by_id.get(ref.id)
            found = self.orders_for(entry) if entry is not None else []
            group = self.group_by_row.get(ref.id)
            if group is not None:
                found += self.entries_for(group)
            for c in found:
                seen.setdefault((c.entry.id, c.group.id), c)
        return [seen[k] for k in sorted(seen)]
