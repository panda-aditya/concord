"""Which Razorpay recon rows belong to the same order.

Payments join by `order_id`; a refund joins the payment it refunds (or its order); dispute rows
join each other by `dispute_id` and the payment their description names. Loop A matches a
ledger entry to one whole order, and the gate refuses a Loop A match that leaves part of an
order out.
"""

import re
from collections import defaultdict
from collections.abc import Iterable

from concord.models import RazorpayTxn, TxnType

_PAYMENT_ID = re.compile(r"\bpay_[0-9A-Za-z]+\b")


class _UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        root = x
        while self.parent[root] != root:
            root = self.parent[root]
        while self.parent[x] != root:
            self.parent[x], x = root, self.parent[x]
        return root

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            # Keep the smaller root so the structure doesn't depend on union order.
            lo, hi = sorted((ra, rb))
            self.parent[hi] = lo


def linked_payment_ids(txn: RazorpayTxn) -> list[str]:
    """Payment ids a refund or adjustment row points at: its `payment_id`, and for dispute
    rows any `pay_…` id named in the description."""
    ids: list[str] = []
    if txn.payment_id:
        ids.append(txn.payment_id)
    description = txn.raw.get("description")
    if txn.type is TxnType.ADJUSTMENT and isinstance(description, str):
        ids += [m for m in _PAYMENT_ID.findall(description) if m not in ids]
    return ids


def order_components(txns: Iterable[RazorpayTxn]) -> dict[str, tuple[str, ...]]:
    """Each row's entity id -> the sorted entity ids of every row in its order."""
    rows = sorted(txns, key=lambda t: t.entity_id)
    payments = {t.entity_id for t in rows if t.type is TxnType.PAYMENT}
    uf = _UnionFind()
    for t in rows:
        node = f"txn:{t.entity_id}"
        uf.find(node)
        if t.type is TxnType.PAYMENT:
            if t.order_id:
                uf.union(node, f"order:{t.order_id}")
        elif t.type is TxnType.REFUND:
            if t.payment_id in payments:
                uf.union(node, f"txn:{t.payment_id}")
            elif t.order_id:
                uf.union(node, f"order:{t.order_id}")
        elif t.type is TxnType.ADJUSTMENT:
            if t.dispute_id:
                uf.union(node, f"dispute:{t.dispute_id}")
            for pid in linked_payment_ids(t):
                if pid in payments:
                    uf.union(node, f"txn:{pid}")
    members: dict[str, list[str]] = defaultdict(list)
    for t in rows:
        members[uf.find(f"txn:{t.entity_id}")].append(t.entity_id)
    component: dict[str, tuple[str, ...]] = {}
    for ids in members.values():
        group = tuple(sorted(ids))
        for entity_id in group:
            component[entity_id] = group
    return component
