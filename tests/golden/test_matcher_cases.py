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
from concord.models import (
    ExceptionCategory,
    ExceptionStatus,
    Loop,
    RecordKind,
    RecordRef,
    Stage,
)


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


# -- Cases from the Phase 3 review ---------------------------------------------------------


def test_size_cap_never_makes_a_payout_look_unique() -> None:
    """Seven settlements of ₹100 also fit a ₹700 credit, but the search stops at six members;
    the credit must not be matched to the single ₹700 settlement."""
    data = inputs(
        settlements=(
            settlement("setl_big", 700_00, utr="1793771213AAAAAA", day=0),
            *(
                settlement(f"setl_{i}", 100_00, utr=f"17937712{i:02d}BBBBBB", day=0)
                for i in range(7)
            ),
        ),
        bank=(credit("bnk_000001", 700_00, day=1),),
    )
    result = run(data)
    assert groups(result, Loop.B) == {}
    (exc,) = [x for x in result.exceptions if any(r.id == "bnk_000001" for r in x.records)]
    assert exc.category is ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS
    assert "may be more" in exc.diagnosis


def test_unfinished_search_reserves_its_settlements() -> None:
    """The ₹300 credit's window is too big to search under a cap of 2 candidates, and ₹100 +
    ₹200 would fit it, so the ₹100 credit can't take the ₹100 settlement."""
    data = inputs(
        settlements=(
            settlement("setl_1", 100_00, utr="1793771213AAAAAA", day=0),
            settlement("setl_2", 200_00, utr="1793771214BBBBBB", day=1),
            settlement("setl_3", 999_00, utr="1793771215CCCCCC", day=1),
        ),
        bank=(credit("bnk_000001", 100_00, day=0), credit("bnk_000002", 300_00, day=1)),
    )
    assert groups(run(data, MatchConfig(subset_max_candidates=2)), Loop.B) == {}


def test_credit_naming_an_unpayable_settlement_is_not_matched_by_amount() -> None:
    zero = settlement("setl_zero", 0, utr="1793771213AAAAAA", day=0)
    data = inputs(
        settlements=(zero, settlement("setl_pay", 500_00, utr="1793771214BBBBBB", day=0)),
        bank=(credit("bnk_000001", 500_00, day=1, narration="NEFT-1793771213AAAAAA-RAZORPAY"),),
    )
    result = run(data)
    assert groups(result, Loop.B) == {}
    assert "not payable" in next(
        x.diagnosis for x in result.exceptions if any(r.id == "bnk_000001" for r in x.records)
    )


def test_two_possible_deductions_on_an_anchored_credit_are_not_guessed() -> None:
    data = inputs(
        settlements=(
            settlement("setl_1", 1_000_00, utr="1793771213AAAAAA", day=0),
            settlement("setl_2", 10_00, utr="1793771214BBBBBB", day=0),
        ),
        bank=(credit("bnk_000001", 990_00, day=1, narration="NEFT-1793771213AAAAAA-RAZORPAY"),),
    )
    result = run(data)
    (exc,) = [x for x in result.exceptions if any(r.id == "bnk_000001" for r in x.records)]
    assert exc.category is ExceptionCategory.UNEXPLAINED_DEDUCTION
    assert exc.proposed_resolution is None  # ₹10 short of setl_1, or ₹20 short of both


def test_another_payers_credit_gets_no_bank_charge_proposal() -> None:
    data = inputs(
        settlements=(settlement("setl_1", 1_000_00, utr="1793771213AAAAAA", day=0),),
        bank=(credit("bnk_000001", 995_00, day=1, narration="ACME PAYROLL"),),
    )
    assert categories(run(data)) == {
        frozenset({"bnk_000001"}): ExceptionCategory.ORPHAN_BANK_CREDIT,
        frozenset({"setl_1"}): ExceptionCategory.UNSETTLED,
    }


def test_zero_amount_credit_is_flagged_not_lost() -> None:
    data = inputs(bank=(credit("bnk_000001", 0, day=1),))
    assert categories(run(data)) == {
        frozenset({"bnk_000001"}): ExceptionCategory.ORPHAN_BANK_CREDIT
    }


def test_disabled_stage_is_not_reported_as_a_competing_claim() -> None:
    data = inputs(
        settlements=(settlement("setl_1", 100_00, utr="1793771213AAAAAA", day=0),),
        bank=(credit("bnk_000001", 100_00, day=1),),
    )
    result = run(data, MatchConfig(stages=(Stage.S1,)))
    (exc,) = result.exceptions
    assert exc.category is ExceptionCategory.MISSING_UTR
    assert "not enabled" in exc.diagnosis


def test_receipts_without_letters_or_digits_are_not_keys() -> None:
    pay = payment("pay_1", 500_00, order_id="order_1", receipt="...")
    data = inputs(ledger=(ledger("L-1", "---", 500_00),), txns=(pay,))
    assert groups(run(data), Loop.A) == {}


def test_refund_and_overpayment_residue_categories() -> None:
    pay = payment("pay_1", 100_00, order_id="order_1", receipt="INV-000001")
    rf = refund("rfnd_1", 20_00, pay, when=at(days=2))
    over = payment("pay_2", 100_00, order_id="order_2", receipt="INV-000002")
    data = inputs(
        ledger=(ledger("L-1", "INV-000001", 100_00), ledger("L-2", "INV-000002", 80_00)),
        txns=(pay, rf, over),
    )
    assert categories(run(data)) == {
        frozenset({"L-1", "pay_1", "rfnd_1"}): ExceptionCategory.PARTIAL_REFUND,
        frozenset({"L-2", "pay_2"}): ExceptionCategory.OVERPAYMENT,
    }


def test_refund_of_a_payment_outside_the_export() -> None:
    absent = payment("pay_9", 100_00, order_id="order_9", receipt="INV-000009")
    data = inputs(txns=(refund("rfnd_1", 20_00, absent, when=at(days=2)),))
    (exc,) = run(data).exceptions
    assert exc.category is ExceptionCategory.ORPHAN_PAYMENT
    assert "pay_9" in exc.diagnosis


def test_conflicting_duplicates_are_held_back() -> None:
    pay = payment("pay_1", 100_00, order_id="order_1", receipt="INV-000001", settlement="setl_A")
    data = inputs(
        ledger=(ledger("L-1", "INV-000001", 100_00),),
        txns=(pay,),
        settlements=(settlement("setl_A", 98_00, utr="1793771213AAAAAA", txn_ids=("pay_1",)),),
        bank=(credit("bnk_000001", 98_00, day=1, narration="NEFT-1793771213AAAAAA-RAZORPAY"),),
        conflicts=frozenset({RecordRef(kind=RecordKind.RAZORPAY_TXN, id="pay_1")}),
    )
    result = run(data)
    assert result.accepted == ()
    assert categories(result) == {
        frozenset({"L-1", "pay_1"}): ExceptionCategory.DUPLICATE,
        frozenset({"bnk_000001", "setl_A"}): ExceptionCategory.DUPLICATE,
    }


def test_held_credit_still_owns_the_settlement_it_names() -> None:
    """A held-back credit names setl_1 by UTR. Another credit of the same amount, with no
    UTR, must not take setl_1 just because the held one can't be matched."""
    data = inputs(
        settlements=(settlement("setl_1", 500_00, utr="1793771213AAAAAA", day=0),),
        bank=(
            credit("bnk_000001", 500_00, day=1, narration="NEFT-1793771213AAAAAA-RAZORPAY"),
            credit("bnk_000002", 500_00, day=1),
        ),
        conflicts=frozenset({RecordRef(kind=RecordKind.BANK_CREDIT, id="bnk_000001")}),
    )
    assert run(data).accepted == ()


def test_held_settlement_still_makes_a_tie() -> None:
    pay = payment("pay_1", 300_00, order_id="order_1", receipt="INV-000001")
    data = inputs(
        txns=(pay,),
        settlements=(
            settlement("setl_1", 300_00, utr="1793771213AAAAAA", day=0, txn_ids=("pay_1",)),
            settlement("setl_2", 300_00, utr="1793771214BBBBBB", day=0),
        ),
        bank=(credit("bnk_000001", 300_00, day=1),),
        conflicts=frozenset({RecordRef(kind=RecordKind.RAZORPAY_TXN, id="pay_1")}),
    )
    assert groups(run(data), Loop.B) == {}


def test_held_ledger_entry_still_makes_a_tie() -> None:
    pay = payment("pay_1", 300_00, order_id="order_1", receipt="INV-000001")
    data = inputs(
        ledger=(ledger("L-1", "INV-000001", 300_00), ledger("L-2", "INV-000001", 300_00)),
        txns=(pay,),
        conflicts=frozenset({RecordRef(kind=RecordKind.LEDGER, id="L-1")}),
    )
    assert groups(run(data), Loop.A) == {}


def test_imps_reference_does_not_make_a_credit_a_razorpay_payout() -> None:
    data = inputs(
        settlements=(settlement("setl_1", 500_00, utr="1793771213AAAAAA", day=0),),
        bank=(credit("bnk_000001", 499_90, day=1, narration="IMPS/P2A/612345678901/ACME TRADERS"),),
    )
    result = run(data)
    assert categories(result)[frozenset({"bnk_000001"})] is (ExceptionCategory.ORPHAN_BANK_CREDIT)
    assert all(x.proposed_resolution is None for x in result.exceptions)


def test_held_anchor_still_claims_what_it_could_batch_with() -> None:
    """The credit names held setl_A and fits setl_A + setl_B. An unreferenced credit of
    setl_B's amount must not take setl_B while the first credit could need it."""
    data = inputs(
        settlements=(
            settlement("setl_A", 100_00, utr="1793771213AAAAAA", day=0),
            settlement("setl_B", 50_00, utr="1793771214BBBBBB", day=0),
        ),
        bank=(
            credit("bnk_000001", 150_00, day=1, narration="NEFT-1793771213AAAAAA-RAZORPAY"),
            credit("bnk_000002", 50_00, day=1),
        ),
        conflicts=frozenset({RecordRef(kind=RecordKind.SETTLEMENT, id="setl_A")}),
    )
    result = run(data)
    assert groups(result, Loop.B) == {}
    assert categories(result)[frozenset({"bnk_000001", "setl_A", "setl_B"})] is (
        ExceptionCategory.DUPLICATE
    )


def test_receipts_with_no_letters_or_digits_identify_nothing() -> None:
    data = inputs(
        ledger=(ledger("L-1", "---", 500_00),),
        txns=(payment("pay_1", 500_00, order_id="order_1", receipt="---"),),
    )
    assert groups(run(data), Loop.A) == {}


def test_short_credit_against_a_held_settlement_is_a_duplicate_not_a_charge() -> None:
    data = inputs(
        settlements=(settlement("setl_1", 1_00, utr="1793771213AAAAAA", day=0),),
        bank=(credit("bnk_000001", 99, day=1),),
        conflicts=frozenset({RecordRef(kind=RecordKind.SETTLEMENT, id="setl_1")}),
    )
    result = run(data)
    assert categories(result) == {
        frozenset({"bnk_000001", "setl_1"}): ExceptionCategory.DUPLICATE,
    }
    assert all(x.proposed_resolution is None for x in result.exceptions)


def test_unfinished_shortfall_search_says_so() -> None:
    """The search for a short payout runs out of nodes before trying setl_1: the diagnosis
    must not claim that no amount fits."""
    data = inputs(
        settlements=(settlement("setl_1", 1_00, utr="1793771213AAAAAA", day=0),),
        bank=(credit("bnk_000001", 99, day=1),),
    )
    result = run(data, MatchConfig(subset_max_nodes=1))
    (exc,) = [x for x in result.exceptions if any(r.id == "bnk_000001" for r in x.records)]
    assert "short payout hit its limits" in exc.diagnosis
