"""Hand-written tricky cases with locked expected outcomes (docs/PLAN.md §14, golden files).

Each case is small enough to check by reading: which records end up matched together, by
which stage and rule, and what the rest becomes.
"""

from builders import (
    at,
    credit,
    dispute_row,
    inputs,
    ledger,
    payment,
    refund,
    settlement,
)

from concord.match import MatchConfig, MatchResult, ReconInputs, check, run_matcher
from concord.models import ExceptionCategory, ExceptionStatus, Loop, Stage


def run(data: ReconInputs, config: MatchConfig | None = None) -> MatchResult:
    return run_matcher(data, config)


def groups(result: MatchResult, loop: Loop) -> dict[frozenset[str], tuple[Stage, str]]:
    return {
        frozenset(m.id for m in p.members): (p.stage, p.rule)
        for p in result.accepted
        if p.loop is loop
    }


def categories(result: MatchResult) -> dict[frozenset[str], ExceptionCategory]:
    return {frozenset(r.id for r in x.records): x.category for x in result.exceptions}


# -- Loop B ------------------------------------------------------------------------------------


def test_batched_credit_with_two_valid_subsets_is_not_guessed() -> None:
    data = inputs(
        settlements=(
            settlement("setl_1", 10_000_00, utr="1793771213AAAAAA", day=0),
            settlement("setl_2", 20_000_00, utr="1793771214BBBBBB", day=1),
            settlement("setl_3", 30_000_00, utr="1793771215CCCCCC", day=1),
        ),
        bank=(credit("bnk_000001", 30_000_00, day=2),),
    )
    result = run(data)
    assert groups(result, Loop.B) == {}
    (exc,) = [
        x for x in result.exceptions if x.category is ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS
    ]
    assert {r.id for r in exc.records} == {"bnk_000001", "setl_1", "setl_2", "setl_3"}
    assert "2 sets of settlements fit" in exc.diagnosis


def test_unique_unanchored_batch_is_accepted_in_s3() -> None:
    data = inputs(
        settlements=(
            settlement("setl_1", 10_000_00, utr="1793771213AAAAAA", day=0),
            settlement("setl_2", 20_000_00, utr="1793771214BBBBBB", day=1),
            settlement("setl_3", 30_000_05, utr="1793771215CCCCCC", day=1),
        ),
        bank=(credit("bnk_000001", 40_000_05, day=2),),
    )
    result = run(data)
    assert groups(result, Loop.B) == {
        frozenset({"bnk_000001", "setl_1", "setl_3"}): (Stage.S3, "subset_amount_date")
    }
    assert categories(result) == {frozenset({"setl_2"}): ExceptionCategory.UNSETTLED}


def test_batch_anchored_by_the_first_settlements_utr() -> None:
    data = inputs(
        settlements=(
            settlement("setl_1", 10_000_00, utr="1793771213AAAAAA", day=0),
            settlement("setl_2", 20_000_00, utr="1793771214BBBBBB", day=1),
            settlement("setl_3", 30_000_00, utr="1793771215CCCCCC", day=1),
        ),
        bank=(credit("bnk_000001", 30_000_00, day=2, narration="NEFT-1793771213AAAAAA-RAZORPAY"),),
    )
    result = run(data)
    # Unanchored, {3} and {1,2} would both fit; the UTR rules out {3}.
    assert groups(result, Loop.B) == {
        frozenset({"bnk_000001", "setl_1", "setl_2"}): (Stage.S3, "subset_utr_anchor")
    }


def test_exact_and_garbled_utrs() -> None:
    data = inputs(
        settlements=(
            settlement("setl_1", 12_345_67, utr="1793771213aaaaaa", day=0),
            settlement("setl_2", 23_456_78, utr="1793771214bbbbbb", day=1),
        ),
        bank=(
            credit("bnk_000001", 12_345_67, day=1, narration="NEFT-1793771213AAAAAA-RAZORPAY"),
            # Two adjacent characters swapped.
            credit("bnk_000002", 23_456_78, day=2, narration="NEFT/1793771241BBBBBB/RAZORPAY"),
        ),
    )
    result = run(data)
    assert groups(result, Loop.B) == {
        frozenset({"bnk_000001", "setl_1"}): (Stage.S1, "utr_exact"),
        frozenset({"bnk_000002", "setl_2"}): (Stage.S2, "utr_edit1"),
    }


def test_missing_utr_matches_on_amount_only_when_unique() -> None:
    data = inputs(
        settlements=(
            settlement("setl_1", 5_000_00, utr="1793771213AAAAAA", day=0),
            settlement("setl_2", 7_000_00, utr="1793771214BBBBBB", day=0),
            settlement("setl_3", 7_000_00, utr="1793771215CCCCCC", day=1),
        ),
        bank=(
            credit("bnk_000001", 5_000_00, day=1),
            credit("bnk_000002", 7_000_00, day=2),
        ),
    )
    result = run(data)
    assert groups(result, Loop.B) == {
        frozenset({"bnk_000001", "setl_1"}): (Stage.S2, "amount_date")
    }
    cats = categories(result)
    assert cats[frozenset({"bnk_000002", "setl_2", "setl_3"})] is (
        ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS
    )


def test_short_credit_becomes_a_deduction_with_a_proposed_journal_entry() -> None:
    data = inputs(
        settlements=(settlement("setl_1", 40_000_00, utr="1793771213AAAAAA", day=0),),
        bank=(credit("bnk_000001", 39_995_88, day=1, ref="1793771213AAAAAA"),),
    )
    result = run(data)
    assert result.accepted == ()
    (exc,) = result.exceptions
    assert exc.category is ExceptionCategory.UNEXPLAINED_DEDUCTION
    assert exc.amount_at_risk == 412
    assert exc.status is ExceptionStatus.NEEDS_REVIEW
    proposal = exc.proposed_resolution
    assert proposal is not None
    (entry,) = proposal.journal_entries
    assert (entry.debit_account, entry.amount) == ("Bank charges", 412)
    # The arithmetic passes the gate; policy still keeps it out of auto-accept.
    assert check(proposal, data, set(), MatchConfig()).ok


def test_unprocessed_settlement_and_stray_credit() -> None:
    data = inputs(
        settlements=(settlement("setl_1", 9_000_00, utr=None, day=0),),
        bank=(credit("bnk_000001", 1_234_56, day=1, narration="IMPS/P2A/123456789012/ACME"),),
    )
    assert categories(run(data)) == {
        frozenset({"setl_1"}): ExceptionCategory.UNSETTLED,
        frozenset({"bnk_000001"}): ExceptionCategory.ORPHAN_BANK_CREDIT,
    }


# -- Loop A ------------------------------------------------------------------------------------


def test_partial_refund_after_settlement() -> None:
    pay = payment("pay_1", 2_000_00, order_id="order_1", receipt="INV-000001", settlement="setl_A")
    rf = refund("rfnd_1", 500_00, pay, when=at(days=6), settlement="setl_B")
    data = inputs(ledger=(ledger("L-1", "INV-000001", 1_500_00),), txns=(pay, rf))
    assert groups(run(data), Loop.A) == {
        frozenset({"L-1", "pay_1", "rfnd_1"}): (Stage.S2, "receipt_exact+arithmetic")
    }


def test_split_payments_and_order_id_key() -> None:
    p1 = payment("pay_1", 600_00, order_id="order_1", receipt="INV-000001")
    p2 = payment("pay_2", 400_50, order_id="order_1", receipt="INV-000001", when=at(minutes=9))
    data = inputs(ledger=(ledger("L-1", "X-17", 1_000_50, order_id="order_1"),), txns=(p1, p2))
    assert groups(run(data), Loop.A) == {
        frozenset({"L-1", "pay_1", "pay_2"}): (Stage.S2, "order_id+arithmetic")
    }


def test_dispute_hold_then_release_is_a_match() -> None:
    pay = payment("pay_1", 3_000_00, order_id="order_1", receipt="INV-000001")
    hold = dispute_row("adj_1", pay, "disp_1", hold=True, when=at(days=5))
    release = dispute_row("adj_2", pay, "disp_1", hold=False, when=at(days=15))
    data = inputs(ledger=(ledger("L-1", "INV-000001", 3_000_00),), txns=(pay, hold, release))
    assert groups(run(data), Loop.A) == {
        frozenset({"L-1", "pay_1", "adj_1", "adj_2"}): (Stage.S2, "receipt_exact+arithmetic")
    }


def test_dispute_hold_without_release_is_an_exception() -> None:
    pay = payment("pay_1", 3_000_00, order_id="order_1", receipt="INV-000001")
    hold = dispute_row("adj_1", pay, "disp_1", hold=True, when=at(days=5))
    data = inputs(ledger=(ledger("L-1", "INV-000001", 3_000_00),), txns=(pay, hold))
    result = run(data)
    assert result.accepted == ()
    (exc,) = result.exceptions
    assert exc.category is ExceptionCategory.DISPUTE_HOLD
    assert exc.amount_at_risk == 3_000_00


def test_fee_anomaly_blocks_the_match() -> None:
    pay = payment(
        "pay_1", 1_000_00, order_id="order_1", receipt="INV-000001", fee=(2_400, 300)
    )  # GST on a 2,100 paise fee should be 378, not 300
    data = inputs(ledger=(ledger("L-1", "INV-000001", 1_000_00),), txns=(pay,))
    result = run(data)
    assert result.accepted == ()
    assert categories(result) == {frozenset({"L-1", "pay_1"}): ExceptionCategory.FEE_ANOMALY}


def test_fee_rate_check_when_rates_are_configured() -> None:
    pay = payment("pay_1", 1_000_00, order_id="order_1", receipt="INV-000001", bps=250)
    data = inputs(ledger=(ledger("L-1", "INV-000001", 1_000_00),), txns=(pay,))
    assert len(run(data).accepted) == 1
    strict = MatchConfig(fee_bps={"upi": 200})
    assert categories(run(data, strict)) == {
        frozenset({"L-1", "pay_1"}): ExceptionCategory.FEE_ANOMALY
    }


def test_receipt_typo_onto_another_order_is_untangled() -> None:
    """L-1's receipt was mistyped as L-2's. Neither is guessed from the collision; L-1 finds
    its own order one edit away, which frees order 2 for L-2."""
    p1 = payment("pay_1", 1_234_00, order_id="order_1", receipt="INV-000134")
    p2 = payment("pay_2", 853_00, order_id="order_2", receipt="INV-000136", when=at(minutes=40))
    data = inputs(
        ledger=(
            ledger("L-1", "INV-000136", 1_234_00),
            ledger("L-2", "INV-000136", 853_00, when=at(minutes=30)),
        ),
        txns=(p1, p2),
    )
    assert groups(run(data), Loop.A) == {
        frozenset({"L-1", "pay_1"}): (Stage.S2, "receipt_edit1"),
        frozenset({"L-2", "pay_2"}): (Stage.S1, "receipt_exact"),
    }


def test_near_receipt_with_a_common_amount_is_not_guessed() -> None:
    p1 = payment("pay_1", 199_00, order_id="order_1", receipt="INV-000123")
    p2 = payment("pay_2", 199_00, order_id="order_2", receipt="INV-000555", when=at(minutes=50))
    data = inputs(ledger=(ledger("L-1", "INV-000128", 199_00),), txns=(p1, p2))
    result = run(data)
    assert result.accepted == ()
    assert categories(result)[frozenset({"L-1"})] is ExceptionCategory.ORPHAN_LEDGER


def test_exact_receipt_loses_to_a_closer_unclaimed_near_match() -> None:
    """L-1's receipt was mistyped into an unbooked order's receipt with the same price. Its own
    order, one edit away, was paid right after it was booked; the exact match was days later."""
    own = payment("pay_1", 1_999_00, order_id="order_1", receipt="INV-000237", when=at(minutes=3))
    stranger = payment("pay_2", 1_999_00, order_id="order_2", receipt="INV-000287", when=at(days=4))
    data = inputs(ledger=(ledger("L-1", "INV-000287", 1_999_00),), txns=(own, stranger))
    result = run(data)
    assert groups(result, Loop.A) == {}
    assert categories(result)[frozenset({"L-1", "pay_2"})] is ExceptionCategory.AMBIGUOUS_MATCH


def test_orphans_and_partial_payment() -> None:
    paid = payment("pay_1", 1_000_00, order_id="order_1", receipt="INV-000001")
    stray = payment("pay_2", 777_00, order_id="order_2", receipt="INV-000002")
    data = inputs(
        ledger=(
            ledger("L-1", "INV-000001", 1_500_00),
            ledger("L-3", "INV-000003", 250_00),
        ),
        txns=(paid, stray),
    )
    assert categories(run(data)) == {
        frozenset({"L-1", "pay_1"}): ExceptionCategory.PARTIAL_PAYMENT,
        frozenset({"L-3"}): ExceptionCategory.ORPHAN_LEDGER,
        frozenset({"pay_2"}): ExceptionCategory.ORPHAN_PAYMENT,
    }


def test_order_id_named_by_two_entries_is_ambiguous() -> None:
    pay = payment("pay_1", 1_000_00, order_id="order_1", receipt="INV-000001")
    data = inputs(
        ledger=(
            ledger("L-1", "INV-000001", 1_000_00, order_id="order_1"),
            ledger("L-2", "INV-000002", 1_000_00, order_id="order_1"),
        ),
        txns=(pay,),
    )
    result = run(data)
    assert result.accepted == ()
    cats = categories(result)
    assert cats[frozenset({"L-1"})] is ExceptionCategory.AMBIGUOUS_MATCH
    assert cats[frozenset({"L-2"})] is ExceptionCategory.AMBIGUOUS_MATCH


def test_stage_ablation() -> None:
    pay = payment("pay_1", 1_000_00, order_id="order_1", receipt="INV-000001")
    rf = refund("rfnd_1", 100_00, pay, when=at(days=2))
    single = payment("pay_2", 500_00, order_id="order_2", receipt="INV-000002")
    data = inputs(
        ledger=(ledger("L-1", "INV-000001", 900_00), ledger("L-2", "INV-000002", 500_00)),
        txns=(pay, rf, single),
    )
    s1_only = run(data, MatchConfig(stages=(Stage.S1,)))
    assert [p.stage for p in s1_only.accepted] == [Stage.S1]
    assert {p.stage for p in run(data).accepted} == {Stage.S1, Stage.S2}
