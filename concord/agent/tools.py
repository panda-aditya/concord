"""The agent's read-only tools. None of them changes the run; each returns plain JSON.

Every tool takes one string argument, so a small local model can call them reliably. Unknown
ids and malformed arguments come back as `{"error": ...}` rather than raising: the model sees
its mistake and can try again within its step budget.
"""

from collections.abc import Callable, Set
from datetime import datetime, timedelta

from pydantic import JsonValue

from concord.agent.evidence import LoopACandidate, Residue, receipt_distance
from concord.match import gate
from concord.match.common import bank_ref, proposal_id, settlement_ref, sort_refs
from concord.match.config import MatchConfig
from concord.match.inputs import ReconInputs, ist_date
from concord.match.keys import alnum_upper
from concord.match.loop_b import credit_tokens, looks_like_razorpay
from concord.match.subset import find_subsets
from concord.models import (
    BankCredit,
    LedgerEntry,
    Loop,
    MatchProposal,
    RazorpayTxn,
    RecordKind,
    RecordRef,
    Settlement,
    Stage,
)

TOOL_NAMES = (
    "search_candidates",
    "get_settlement_breakdown",
    "compute_delta",
    "find_subsets",
    "lookup_ledger",
    "parse_narration",
)

TOOL_HELP = {
    "search_candidates": "record id -> leftover records that could be its counterpart",
    "get_settlement_breakdown": "settlement id -> its recon rows and how they sum",
    "compute_delta": "comma-separated record ids -> the gate's verdict and delta for that match",
    "find_subsets": "bank credit id -> sets of leftover settlements that sum to it exactly",
    "lookup_ledger": "receipt text -> ledger entries with a receipt within 2 edits",
    "parse_narration": "bank credit id -> UTR-like tokens in its narration and reference",
}

_MAX_ITEMS = 12
"""Most items any tool returns, so a reply never floods the model's context."""


def _ts(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%MZ")


def describe(ref: RecordRef, inputs: ReconInputs) -> dict[str, JsonValue]:
    """A record's fields that matter for reconciliation, amounts in paise."""
    if ref.kind is RecordKind.LEDGER:
        e: LedgerEntry = inputs.ledger_by_id[ref.id]
        return {
            "id": e.id,
            "kind": "ledger",
            "receipt": e.receipt,
            "amount_due": e.amount_due,
            "created": _ts(e.created_at),
            "status": e.status.value,
        }
    if ref.kind is RecordKind.RAZORPAY_TXN:
        t: RazorpayTxn = inputs.txn_by_id[ref.id]
        return {
            "id": t.entity_id,
            "kind": t.type.value,
            "amount": t.amount,
            "order_receipt": t.order_receipt,
            "order_id": t.order_id,
            "created": _ts(t.created_at),
        }
    if ref.kind is RecordKind.SETTLEMENT:
        s: Settlement = inputs.settlement_by_id[ref.id]
        return {
            "id": s.id,
            "kind": "settlement",
            "amount": s.amount,
            "date": ist_date(s.created_at).isoformat(),
            "utr": s.utr,
        }
    c: BankCredit = inputs.bank_by_id[ref.id]
    return {
        "id": c.id,
        "kind": "bank_credit",
        "amount": c.amount,
        "value_date": c.value_date.isoformat(),
        "narration": c.narration,
    }


def candidate_json(c: LoopACandidate, residue: Residue) -> dict[str, JsonValue]:
    return {
        "members": [r.id for r in c.members],
        "ledger": c.entry.id,
        "ledger_receipt": c.entry.receipt,
        "ledger_status": c.entry.status.value,
        "order_receipt": c.group.receipt,
        "amount": c.entry.amount_due,
        "balances": True,
        "receipt_edits": c.receipt_distance,
        "payment_minutes_after_ledger": c.gap_minutes,
        "only_candidate_on_both_sides": residue.unique(c),
        "blocked_from_auto_resolution": [*c.blockers],
    }


class Tools:
    """Tool implementations over one state of the run (`consumed` is what's matched so far)."""

    def __init__(
        self, inputs: ReconInputs, config: MatchConfig, consumed: Set[RecordRef], residue: Residue
    ) -> None:
        self.inputs = inputs
        self.config = config
        self.consumed = consumed
        self.residue = residue
        self.handlers: dict[str, Callable[[str], dict[str, JsonValue]]] = {
            "search_candidates": self.search_candidates,
            "get_settlement_breakdown": self.get_settlement_breakdown,
            "compute_delta": self.compute_delta,
            "find_subsets": self.find_subsets,
            "lookup_ledger": self.lookup_ledger,
            "parse_narration": self.parse_narration,
        }

    def call(self, name: str, arg: str) -> dict[str, JsonValue]:
        handler = self.handlers.get(name)
        if handler is None:
            return {"error": f"unknown tool {name!r}; tools are {list(TOOL_NAMES)}"}
        return handler(arg.strip())

    def resolve(self, record_id: str) -> RecordRef | None:
        """The record with this id, whatever its kind (ids don't collide across sources)."""
        rid = record_id.strip()
        for kind, index in (
            (RecordKind.LEDGER, self.inputs.ledger_by_id),
            (RecordKind.RAZORPAY_TXN, self.inputs.txn_by_id),
            (RecordKind.SETTLEMENT, self.inputs.settlement_by_id),
            (RecordKind.BANK_CREDIT, self.inputs.bank_by_id),
        ):
            if rid in index:
                return RecordRef(kind=kind, id=rid)
        return None

    def _live_window(self, credit: BankCredit) -> list[Settlement]:
        earliest = credit.value_date - timedelta(days=self.config.bank_max_lag_days)
        return sorted(
            (
                s
                for s in self.inputs.settlements
                if s.utr is not None
                and s.amount > 0
                and settlement_ref(s) not in self.consumed
                and earliest <= ist_date(s.created_at) <= credit.value_date
            ),
            key=lambda s: s.id,
        )

    # -- tools ----------------------------------------------------------------------------

    def search_candidates(self, arg: str) -> dict[str, JsonValue]:
        ref = self.resolve(arg)
        if ref is None:
            return {"error": f"no record {arg!r}"}
        if ref in self.consumed:
            return {"record": arg, "note": "already matched", "candidates": []}
        if ref.kind in (RecordKind.LEDGER, RecordKind.RAZORPAY_TXN):
            found = self.residue.candidates_near([ref])
            return {
                "record": arg,
                "candidates": [candidate_json(c, self.residue) for c in found[:_MAX_ITEMS]],
                "rule": "same amount to the paise, receipts within 2 edits, payment within the "
                "hour after the ledger entry",
            }
        if ref.kind is RecordKind.BANK_CREDIT:
            credit = self.inputs.bank_by_id[ref.id]
            window = self._live_window(credit)
            return {
                "record": arg,
                "settlements_in_window": [
                    describe(settlement_ref(s), self.inputs) for s in window[:_MAX_ITEMS]
                ],
                "in_window": len(window),
            }
        settlement = self.inputs.settlement_by_id[ref.id]
        day = ist_date(settlement.created_at)
        credits = [
            c
            for c in self.inputs.bank
            if bank_ref(c) not in self.consumed
            and c.amount > 0
            and 0 <= (c.value_date - day).days <= self.config.bank_max_lag_days
        ]
        return {
            "record": arg,
            "credits_in_window": [describe(bank_ref(c), self.inputs) for c in credits[:_MAX_ITEMS]],
            "in_window": len(credits),
        }

    def get_settlement_breakdown(self, arg: str) -> dict[str, JsonValue]:
        s = self.inputs.settlement_by_id.get(arg)
        if s is None:
            return {"error": f"no settlement {arg!r}"}
        rows: list[JsonValue] = []
        net = 0
        for tid in s.txn_ids[:_MAX_ITEMS]:
            t = self.inputs.txn_by_id.get(tid)
            if t is None:
                continue
            rows.append({"id": t.entity_id, "type": t.type.value, "net": t.net})
        net = sum(self.inputs.txn_by_id[t].net for t in s.txn_ids if t in self.inputs.txn_by_id)
        return {
            **describe(settlement_ref(s), self.inputs),
            "rows": rows,
            "row_count": len(s.txn_ids),
            "rows_net_total": net,
            "matches_amount": net == s.amount,
        }

    def proposal_for(self, refs: list[RecordRef]) -> MatchProposal | str:
        """A proposal over `refs` for the gate to judge, or why one can't be formed."""
        members = sort_refs(refs)
        if len(members) < 2:
            return "a match needs at least two records"
        kinds = {r.kind for r in members}
        if kinds <= {RecordKind.LEDGER, RecordKind.RAZORPAY_TXN}:
            loop = Loop.A
        elif kinds <= {RecordKind.SETTLEMENT, RecordKind.BANK_CREDIT}:
            loop = Loop.B
        else:
            return "a match can't mix ledger/recon records with settlements/bank credits"
        return MatchProposal(
            id=proposal_id(loop, members),
            loop=loop,
            members=members,
            stage=Stage.AGENT,
            rule="agent_proposal",
            confidence_bps=0,
            delta=0,
        )

    def parse_ids(self, ids: list[str] | str) -> tuple[list[RecordRef], list[str]]:
        raw = ids.split(",") if isinstance(ids, str) else ids
        refs: list[RecordRef] = []
        unknown: list[str] = []
        for rid in (x.strip() for x in raw):
            if not rid:
                continue
            ref = self.resolve(rid)
            if ref is None:
                unknown.append(rid)
            else:
                refs.append(ref)
        return refs, unknown

    def compute_delta(self, arg: str) -> dict[str, JsonValue]:
        refs, unknown = self.parse_ids(arg)
        if unknown:
            return {"error": f"unknown ids {unknown}"}
        proposal = self.proposal_for(refs)
        if isinstance(proposal, str):
            return {"error": proposal}
        verdict = gate.check(proposal, self.inputs, self.consumed, self.config)
        return {
            "members": [r.id for r in proposal.members],
            "delta": verdict.delta,
            "gate_passes": verdict.ok and verdict.delta == 0,
            "problems": list(verdict.reasons),
        }

    def find_subsets(self, arg: str) -> dict[str, JsonValue]:
        credit = self.inputs.bank_by_id.get(arg)
        if credit is None:
            return {"error": f"no bank credit {arg!r}"}
        window = self._live_window(credit)
        if len(window) > self.config.subset_max_candidates:
            return {"credit": arg, "error": f"{len(window)} settlements in window; too many"}
        search = find_subsets(
            credit.amount,
            [(s.id, s.amount) for s in window],
            max_size=self.config.subset_max_size,
            max_solutions=self.config.subset_max_solutions,
            max_nodes=self.config.subset_max_nodes,
        )
        return {
            "credit": arg,
            "amount": credit.amount,
            "sets_that_fit": [list(sol) for sol in search.solutions],
            "search_complete": search.complete,
        }

    def lookup_ledger(self, arg: str) -> dict[str, JsonValue]:
        if not arg:
            return {"error": "give a receipt to look up"}
        found: list[JsonValue] = []
        for e in sorted(self.inputs.ledger, key=lambda e: e.id):
            distance = receipt_distance(arg, e.receipt, 2)
            if distance <= 2:
                entry = describe(RecordRef(kind=RecordKind.LEDGER, id=e.id), self.inputs)
                entry["edits"] = distance
                entry["already_matched"] = RecordRef(kind=RecordKind.LEDGER, id=e.id) in (
                    self.consumed
                )
                found.append(entry)
        return {"receipt": arg, "entries": found[:_MAX_ITEMS], "found": len(found)}

    def parse_narration(self, arg: str) -> dict[str, JsonValue]:
        credit = self.inputs.bank_by_id.get(arg)
        if credit is None:
            return {"error": f"no bank credit {arg!r}"}
        tokens: list[JsonValue] = list(credit_tokens(credit))
        wanted = {alnum_upper(str(t)) for t in tokens}
        named: list[JsonValue] = [
            *sorted(
                s.id
                for s in self.inputs.settlements
                if s.utr is not None and alnum_upper(s.utr) in wanted
            )
        ]
        return {
            "credit": arg,
            "narration": credit.narration,
            "utr_like_tokens": tokens,
            "from_razorpay": looks_like_razorpay(credit),
            "settlements_named_exactly": named,
        }
