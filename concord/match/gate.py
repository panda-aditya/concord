"""The invariant gate: the only path to an accepted match, for every stage and the agent.

`check(proposal, inputs, consumed, config)` is a pure function. It recomputes everything from
the records themselves and never trusts what the proposal claims, apart from checking that the
claim agrees with the arithmetic.
"""

from collections import Counter
from collections.abc import Iterable, Set
from dataclasses import dataclass
from datetime import timedelta

from concord.match.config import MatchConfig
from concord.match.inputs import ReconInputs, ist_date
from concord.models import (
    BankCredit,
    LedgerEntry,
    Loop,
    MatchProposal,
    ProposedJournalEntry,
    RazorpayTxn,
    RecordKind,
    RecordRef,
    Settlement,
    TxnType,
)

CONTROL_ACCOUNTS = {
    Loop.A: "Accounts receivable",
    Loop.B: "Razorpay settlements receivable",
}
"""The account each loop's delta sits in. A journal entry explains a delta by moving this
account: crediting it covers a shortfall (positive delta), debiting it covers an excess."""


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reasons: tuple[str, ...]
    delta: int
    """Recomputed difference, expected minus actual: Loop A `amount_due - Σ signed gross`,
    Loop B `Σ settlement amounts - bank credit`."""


def signed_gross(txn: RazorpayTxn) -> int:
    """A row's effect on what the customer has paid: payments add, refunds subtract,
    adjustments count as their net."""
    if txn.type is TxnType.PAYMENT:
        return txn.amount
    if txn.type is TxnType.REFUND:
        return -txn.amount
    return txn.credit - txn.debit


def sign_problem(txn: RazorpayTxn) -> str | None:
    """Why a recon row breaks the sign conventions (DOMAIN.md identities 3 and 4), or None."""
    if txn.type is TxnType.PAYMENT:
        if txn.debit != 0 or txn.credit != txn.amount - txn.fee:
            return f"{txn.entity_id}: payment must have debit 0 and credit = amount - fee"
    elif txn.type is TxnType.REFUND:
        if txn.credit != 0 or txn.debit != txn.amount:
            return f"{txn.entity_id}: refund must have credit 0 and debit = amount"
    elif txn.type is TxnType.ADJUSTMENT:
        if (txn.credit, txn.debit) not in ((txn.amount, 0), (0, txn.amount)):
            return f"{txn.entity_id}: adjustment must move its amount one way"
    else:
        return f"{txn.entity_id}: {txn.type} rows are not matched against the ledger"
    return None


def loop_a_date_problems(
    ledger: LedgerEntry, txns: Iterable[RazorpayTxn], config: MatchConfig
) -> list[str]:
    """Rows dated outside the ledger entry's window (payments and follow-ups differ)."""
    problems: list[str] = []
    opened = ledger.created_at
    for txn in txns:
        if txn.created_at < opened - timedelta(days=config.payment_before_ledger_days):
            problems.append(f"{txn.entity_id} predates {ledger.id} by more than the window")
        limit = (
            config.payment_after_ledger_days
            if txn.type is TxnType.PAYMENT
            else config.followup_days
        )
        if txn.created_at > opened + timedelta(days=limit):
            problems.append(f"{txn.entity_id} is more than {limit} days after {ledger.id}")
    return problems


def lag_problem(credit: BankCredit, settlement: Settlement, config: MatchConfig) -> str | None:
    """Why a bank credit can't be the payout of a settlement on dates alone, or None."""
    lag = (credit.value_date - ist_date(settlement.created_at)).days
    if lag < 0:
        return f"{credit.id} is dated before {settlement.id}"
    if lag > config.bank_max_lag_days:
        return f"{credit.id} is {lag} days after {settlement.id}"
    return None


def journal_effect(proposal: MatchProposal) -> tuple[int, tuple[ProposedJournalEntry, ...]]:
    """The proposal's journal entries' signed effect on its loop's control account (a credit
    adds, a debit subtracts), and the entries that don't move that account at all."""
    control = CONTROL_ACCOUNTS[proposal.loop]
    effect = 0
    stray: list[ProposedJournalEntry] = []
    for je in proposal.journal_entries:
        if je.credit_account == control and je.debit_account != control:
            effect += je.amount
        elif je.debit_account == control and je.credit_account != control:
            effect -= je.amount
        else:
            stray.append(je)
    return effect, tuple(stray)


def _journal_problem(proposal: MatchProposal, delta: int) -> str | None:
    """Why the proposal's journal entries don't account for `delta`, or None. Each entry must
    move the loop's control account, and their signed effect must equal the delta exactly, so
    an entry booking a shortfall can't explain an excess."""
    if delta == 0 and not proposal.journal_entries:
        return None
    control = CONTROL_ACCOUNTS[proposal.loop]
    effect, stray = journal_effect(proposal)
    if stray:
        je = stray[0]
        return f"journal entry {je.debit_account} / {je.credit_account} doesn't move {control}"
    if effect != delta:
        return f"journal entries move {control} by {effect}, but the delta is {delta}"
    return None


def check(
    proposal: MatchProposal,
    inputs: ReconInputs,
    consumed: Set[RecordRef],
    config: MatchConfig,
) -> Verdict:
    reasons: list[str] = []
    members = proposal.members
    repeated = [ref.id for ref, n in Counter(members).items() if n > 1]
    if repeated:
        reasons.append(f"members listed twice: {sorted(repeated)}")
    missing = [ref.id for ref in members if not inputs.exists(ref)]
    if missing:
        return Verdict(False, (*reasons, f"unknown records: {sorted(missing)}"), 0)
    used = sorted(ref.id for ref in members if ref in consumed)
    if used:
        reasons.append(f"already matched: {used}")
    held = sorted(ref.id for ref in members if ref in inputs.quarantined)
    if held:
        reasons.append(f"held back for conflicting duplicates: {held}")

    if proposal.loop is Loop.A:
        delta = _check_loop_a(members, inputs, config, reasons)
    else:
        delta = _check_loop_b(members, inputs, config, reasons)

    if proposal.delta != delta:
        reasons.append(f"claimed delta {proposal.delta} but records give {delta}")
    else:
        problem = _journal_problem(proposal, delta)
        if problem:
            reasons.append(problem)
    return Verdict(not reasons, tuple(reasons), delta)


def _check_loop_a(
    members: tuple[RecordRef, ...],
    inputs: ReconInputs,
    config: MatchConfig,
    reasons: list[str],
) -> int:
    ledgers = [inputs.ledger_by_id[r.id] for r in members if r.kind is RecordKind.LEDGER]
    txns = [inputs.txn_by_id[r.id] for r in members if r.kind is RecordKind.RAZORPAY_TXN]
    loop_a_kinds = (RecordKind.LEDGER, RecordKind.RAZORPAY_TXN)
    others = [r.id for r in members if r.kind not in loop_a_kinds]
    if others:
        reasons.append(f"Loop A takes ledger entries and recon rows only, got {sorted(others)}")
    if len(ledgers) != 1:
        reasons.append(f"Loop A needs exactly one ledger entry, got {len(ledgers)}")
    if not any(t.type is TxnType.PAYMENT for t in txns):
        reasons.append("Loop A needs at least one payment")
    for txn in txns:
        problem = sign_problem(txn)
        if problem:
            reasons.append(problem)

    payment_ids = {t.entity_id for t in txns if t.type is TxnType.PAYMENT}
    order_ids = {t.order_id for t in txns if t.order_id is not None}
    if len(order_ids) > 1:
        reasons.append(f"rows belong to different orders: {sorted(order_ids)}")
    for txn in txns:
        if txn.type is TxnType.REFUND and txn.payment_id and txn.payment_id not in payment_ids:
            reasons.append(f"{txn.entity_id} refunds {txn.payment_id}, which is not in the match")
    # A match takes exactly one whole order: leaving out a refund or dispute row of an
    # included payment could make the rest balance when the order as a whole doesn't, and
    # rows of unrelated orders (without order ids, say) could add up to any ledger amount.
    orders = {inputs.order_of.get(t.entity_id, (t.entity_id,)) for t in txns}
    if len(orders) > 1:
        reasons.append(f"rows from {len(orders)} separate orders: {sorted(orders)}")
    included = {t.entity_id for t in txns}
    left_out = sorted(
        {rid for t in txns for rid in inputs.order_of.get(t.entity_id, ())} - included
    )
    if left_out:
        reasons.append(f"rows of the same order left out of the match: {left_out}")

    if len(ledgers) != 1:
        return 0
    ledger = ledgers[0]
    reasons.extend(loop_a_date_problems(ledger, txns, config))
    return ledger.amount_due - sum(signed_gross(t) for t in txns)


def _check_loop_b(
    members: tuple[RecordRef, ...],
    inputs: ReconInputs,
    config: MatchConfig,
    reasons: list[str],
) -> int:
    settlements = [
        inputs.settlement_by_id[r.id] for r in members if r.kind is RecordKind.SETTLEMENT
    ]
    credits = [inputs.bank_by_id[r.id] for r in members if r.kind is RecordKind.BANK_CREDIT]
    loop_b_kinds = (RecordKind.SETTLEMENT, RecordKind.BANK_CREDIT)
    others = [r.id for r in members if r.kind not in loop_b_kinds]
    if others:
        reasons.append(f"Loop B takes settlements and bank credits only, got {sorted(others)}")
    if len(credits) != 1:
        reasons.append(f"Loop B needs exactly one bank credit, got {len(credits)}")
    if not settlements:
        reasons.append("Loop B needs at least one settlement")
    for s in settlements:
        if s.utr is None:
            reasons.append(f"{s.id} is not processed (no UTR), so it can't have been paid out")
        if s.amount <= 0:
            reasons.append(f"{s.id} nets to {s.amount}; only positive settlements are paid out")
    if len(credits) != 1:
        return 0
    credit = credits[0]
    if credit.amount <= 0:
        reasons.append(f"{credit.id} is not a credit")
    for s in settlements:
        problem = lag_problem(credit, s, config)
        if problem:
            reasons.append(problem)
    return sum(s.amount for s in settlements) - credit.amount
