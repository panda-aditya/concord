"""The invariant gate recomputes everything and rejects what doesn't hold."""

from builders import at, credit, inputs, ledger, payment, refund, settlement

from concord.match import MatchConfig, check
from concord.models import (
    ExceptionCategory,
    Loop,
    MatchProposal,
    ProposedJournalEntry,
    RecordKind,
    RecordRef,
    Stage,
)

CFG = MatchConfig()


def ref(kind: RecordKind, id: str) -> RecordRef:
    return RecordRef(kind=kind, id=id)


L, T, S, B = (
    RecordKind.LEDGER,
    RecordKind.RAZORPAY_TXN,
    RecordKind.SETTLEMENT,
    RecordKind.BANK_CREDIT,
)


def proposal(loop: Loop, *members: RecordRef, delta: int = 0, **kw: object) -> MatchProposal:
    return MatchProposal.model_validate(
        {
            "id": "M-test",
            "loop": loop,
            "members": members,
            "stage": Stage.S1,
            "rule": "test",
            "confidence_bps": 10_000,
            "delta": delta,
            **kw,
        }
    )


PAY = payment("pay_1", 100_000, order_id="order_1", receipt="INV-1")
REFUND = refund("rfnd_1", 30_000, PAY, when=at(days=3))
LOOP_A = inputs(
    ledger=(
        ledger("L-1", "INV-1", 70_000),
        ledger("L-2", "INV-2", 100_000),
    ),
    txns=(PAY, REFUND),
)


def test_balanced_loop_a_passes() -> None:
    verdict = check(
        proposal(Loop.A, ref(L, "L-1"), ref(T, "pay_1"), ref(T, "rfnd_1")), LOOP_A, set(), CFG
    )
    assert verdict.ok, verdict.reasons
    assert verdict.delta == 0


def test_unbalanced_loop_a_is_rejected() -> None:
    verdict = check(
        proposal(Loop.A, ref(L, "L-2"), ref(T, "pay_1"), ref(T, "rfnd_1")), LOOP_A, set(), CFG
    )
    assert not verdict.ok
    assert verdict.delta == 30_000
    assert any("claimed delta 0" in r for r in verdict.reasons)


def test_consumed_members_are_rejected() -> None:
    members = (ref(L, "L-1"), ref(T, "pay_1"), ref(T, "rfnd_1"))
    verdict = check(proposal(Loop.A, *members), LOOP_A, {ref(T, "pay_1")}, CFG)
    assert not verdict.ok
    assert any("already matched" in r for r in verdict.reasons)


def test_loop_a_shape_rules() -> None:
    two_ledgers = proposal(Loop.A, ref(L, "L-1"), ref(L, "L-2"), ref(T, "pay_1"))
    assert any("exactly one ledger" in r for r in check(two_ledgers, LOOP_A, set(), CFG).reasons)
    no_payment = proposal(Loop.A, ref(L, "L-1"), ref(T, "rfnd_1"))
    assert any("at least one payment" in r for r in check(no_payment, LOOP_A, set(), CFG).reasons)
    repeated = proposal(Loop.A, ref(L, "L-2"), ref(T, "pay_1"), ref(T, "pay_1"))
    assert any("listed twice" in r for r in check(repeated, LOOP_A, set(), CFG).reasons)
    unknown = proposal(Loop.A, ref(L, "L-1"), ref(T, "pay_404"))
    assert any("unknown records" in r for r in check(unknown, LOOP_A, set(), CFG).reasons)


def test_refund_of_a_payment_outside_the_match_is_rejected() -> None:
    other = payment("pay_2", 30_000, order_id="order_1", receipt="INV-1")
    data = inputs(ledger=(ledger("L-1", "INV-1", 0),), txns=(other, REFUND, PAY))
    verdict = check(
        proposal(Loop.A, ref(L, "L-1"), ref(T, "pay_2"), ref(T, "rfnd_1")), data, set(), CFG
    )
    assert any("refunds pay_1" in r for r in verdict.reasons)


def test_payment_far_from_the_ledger_date_is_rejected() -> None:
    late = payment("pay_9", 100_000, order_id="o9", receipt="INV-9", when=at(days=45))
    data = inputs(ledger=(ledger("L-9", "INV-9", 100_000),), txns=(late,))
    verdict = check(proposal(Loop.A, ref(L, "L-9"), ref(T, "pay_9")), data, set(), CFG)
    assert any("more than 30 days" in r for r in verdict.reasons)


LOOP_B = inputs(
    settlements=(
        settlement("setl_1", 40_000, utr="UTR1111111111AA", day=0),
        settlement("setl_2", 60_000, utr="UTR2222222222BB", day=1),
        settlement("setl_3", 50_000, utr=None, day=1),
    ),
    bank=(
        credit("bnk_000001", 100_000, day=2),
        credit("bnk_000002", 50_000, day=2),
        credit("bnk_000003", 40_000, day=-1),
        credit("bnk_000004", 40_000, day=30),
    ),
)


def test_batched_credit_balances() -> None:
    members = (ref(S, "setl_1"), ref(S, "setl_2"), ref(B, "bnk_000001"))
    assert check(proposal(Loop.B, *members), LOOP_B, set(), CFG).ok


def test_unprocessed_settlement_cannot_be_paid_out() -> None:
    verdict = check(proposal(Loop.B, ref(S, "setl_3"), ref(B, "bnk_000002")), LOOP_B, set(), CFG)
    assert any("not processed" in r for r in verdict.reasons)


def test_bank_dates_must_follow_settlement_within_the_lag() -> None:
    early = check(proposal(Loop.B, ref(S, "setl_1"), ref(B, "bnk_000003")), LOOP_B, set(), CFG)
    assert any("dated before" in r for r in early.reasons)
    late = check(proposal(Loop.B, ref(S, "setl_1"), ref(B, "bnk_000004")), LOOP_B, set(), CFG)
    assert any("days after" in r for r in late.reasons)


def test_loop_b_needs_one_credit() -> None:
    two = proposal(Loop.B, ref(S, "setl_1"), ref(B, "bnk_000002"), ref(B, "bnk_000003"))
    assert any("exactly one bank credit" in r for r in check(two, LOOP_B, set(), CFG).reasons)
    mixed = proposal(Loop.B, ref(S, "setl_1"), ref(L, "L-1"))
    data = inputs(ledger=(ledger("L-1", "INV-1", 1),), settlements=LOOP_B.settlements)
    assert any("Loop B takes" in r for r in check(mixed, data, set(), CFG).reasons)


def test_a_delta_passes_only_when_journal_entries_explain_it() -> None:
    short = inputs(
        settlements=(settlement("setl_1", 40_000, utr="UTR1111111111AA"),),
        bank=(credit("bnk_000001", 39_588, day=1),),
    )
    members = (ref(S, "setl_1"), ref(B, "bnk_000001"))
    assert not check(proposal(Loop.B, *members), short, set(), CFG).ok
    unexplained = proposal(Loop.B, *members, delta=412)
    assert not check(unexplained, short, set(), CFG).ok
    entry = ProposedJournalEntry(
        debit_account="Bank charges",
        credit_account="Razorpay settlements receivable",
        amount=412,
        memo="shortfall",
        category=ExceptionCategory.UNEXPLAINED_DEDUCTION,
    )
    explained = proposal(Loop.B, *members, delta=412, journal_entries=(entry,))
    verdict = check(explained, short, set(), CFG)
    assert verdict.ok, verdict.reasons
    assert verdict.delta == 412
    wrong_amount = proposal(
        Loop.B, *members, delta=412, journal_entries=(entry.model_copy(update={"amount": 400}),)
    )
    assert not check(wrong_amount, short, set(), CFG).ok


def test_a_match_must_take_the_whole_order() -> None:
    """Without its refund, the payment alone balances the ledger entry, but the order as a
    whole nets to 80."""
    data = inputs(ledger=(ledger("L-1", "INV-1", 100_000),), txns=(PAY, REFUND))
    verdict = check(proposal(Loop.A, ref(L, "L-1"), ref(T, "pay_1")), data, set(), CFG)
    assert not verdict.ok
    assert any("left out of the match: ['rfnd_1']" in r for r in verdict.reasons)


def test_journal_entries_must_point_the_right_way() -> None:
    over = inputs(
        settlements=(settlement("setl_1", 40_000, utr="UTR1111111111AA"),),
        bank=(credit("bnk_000001", 40_010, day=1),),
    )
    members = (ref(S, "setl_1"), ref(B, "bnk_000001"))
    shortfall_entry = ProposedJournalEntry(
        debit_account="Bank charges",
        credit_account="Razorpay settlements receivable",
        amount=10,
        memo="books a shortfall",
        category=ExceptionCategory.UNEXPLAINED_DEDUCTION,
    )
    wrong_way = proposal(Loop.B, *members, delta=-10, journal_entries=(shortfall_entry,))
    assert not check(wrong_way, over, set(), CFG).ok
    excess_entry = ProposedJournalEntry(
        debit_account="Razorpay settlements receivable",
        credit_account="Suspense",
        amount=10,
        memo="books an excess",
        category=ExceptionCategory.ADJUSTMENT,
    )
    right_way = proposal(Loop.B, *members, delta=-10, journal_entries=(excess_entry,))
    assert check(right_way, over, set(), CFG).ok
    unrelated = excess_entry.model_copy(update={"debit_account": "Bank charges"})
    elsewhere = proposal(Loop.B, *members, delta=-10, journal_entries=(unrelated,))
    assert any("doesn't move" in r for r in check(elsewhere, over, set(), CFG).reasons)


def test_held_back_records_are_rejected() -> None:
    held = inputs(
        ledger=(ledger("L-1", "INV-1", 100_000),),
        txns=(PAY,),
        conflicts=frozenset({ref(T, "pay_1")}),
    )
    verdict = check(proposal(Loop.A, ref(L, "L-1"), ref(T, "pay_1")), held, set(), CFG)
    assert any("conflicting duplicates" in r for r in verdict.reasons)


def test_a_match_takes_exactly_one_order() -> None:
    """Two unrelated payments without order ids can't add up to one ledger entry."""
    pays = (
        payment("pay_1", 40_000, order_id=None, receipt=None),
        payment("pay_2", 60_000, order_id=None, receipt=None),
    )
    data = inputs(ledger=(ledger("L-1", "INV-1", 100_000),), txns=pays)
    verdict = check(
        proposal(Loop.A, ref(L, "L-1"), ref(T, "pay_1"), ref(T, "pay_2")), data, set(), CFG
    )
    assert not verdict.ok
    assert any("separate orders" in r for r in verdict.reasons)
