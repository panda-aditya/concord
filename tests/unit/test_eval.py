"""The eval harness: ambiguity, metrics, report and regression gate."""

import json
from datetime import date
from pathlib import Path

import pytest
from builders import credit, inputs, settlement

from concord.cli import _parse_seeds, main
from concord.eval import baseline as gate
from concord.eval.ambiguity import (
    EVAL_WINDOW_DAYS,
    MAX_POOL,
    Ambiguity,
    AmbiguityChecker,
    count_fits,
)
from concord.eval.metrics import evaluate
from concord.eval.report import Report, render_markdown, rupees, write_report
from concord.eval.runner import machine, run_dataset, versions
from concord.match import MatchConfig, MatchResult, ReconInputs, run_matcher
from concord.models import (
    ExceptionCategory,
    Loop,
    ReconException,
    RecordKind,
    RecordRef,
    Settlement,
)
from concord.synth.truth import Truth, TruthException, TruthMatch, TruthMeta

S = RecordKind.SETTLEMENT
C = RecordKind.BANK_CREDIT


def ref(kind: RecordKind, id: str) -> RecordRef:
    return RecordRef(kind=kind, id=id)


def truth(
    matches: tuple[TruthMatch, ...] = (), exceptions: tuple[TruthException, ...] = ()
) -> Truth:
    meta = TruthMeta(
        preset="test", seed=0, n_orders=0, generator_version="x", config_hash="x", as_of=None
    )
    return Truth(meta=meta, matches=matches, exceptions=exceptions, duplicates=())


def b_match(id: str, *members: RecordRef) -> TruthMatch:
    return TruthMatch(id=id, loop=Loop.B, members=members)


def b_exc(id: str, category: ExceptionCategory, *records: RecordRef) -> TruthException:
    return TruthException(id=id, loop=Loop.B, category=category, records=records, amount_at_risk=0)


# Subset counting ---------------------------------------------------------------------------


def test_count_fits_counts_every_subset_up_to_the_limit() -> None:
    assert count_fits([100, 200, 300], 300) == 2
    assert count_fits([100, 200, 300], 600) == 1
    assert count_fits([100, 200, 300], 50) == 0
    assert count_fits([100] * 6, 300, limit=100) == 20
    assert count_fits([100] * 6, 300) == 2


def test_count_fits_matches_brute_force() -> None:
    from itertools import combinations

    amounts = [3, 5, 7, 8, 10, 12, 15]
    for target in range(1, 61):
        brute = sum(
            1
            for size in range(1, len(amounts) + 1)
            for combo in combinations(amounts, size)
            if sum(combo) == target
        )
        assert count_fits(amounts, target, limit=1_000) == brute


# The eval's ambiguity check ------------------------------------------------------------------


def test_two_sets_that_fit_are_ambiguous() -> None:
    inp = inputs(
        settlements=(
            settlement("s1", 100, utr="UTRAAAA00000001"),
            settlement("s2", 200, utr="UTRAAAA00000002"),
            settlement("s3", 300, utr="UTRAAAA00000003"),
        ),
        bank=(credit("c1", 300),),
    )
    verdict = AmbiguityChecker(inp).check(inp.bank_by_id["c1"])
    assert verdict.verdict is Ambiguity.AMBIGUOUS
    assert verdict.candidates == 3


def test_an_exact_utr_pins_the_set() -> None:
    inp = inputs(
        settlements=(
            settlement("s1", 100, utr="UTRAAAA00000001"),
            settlement("s2", 200, utr="UTRAAAA00000002"),
            settlement("s3", 300, utr="UTRAAAA00000003"),
        ),
        bank=(credit("c1", 300, narration="NEFT-UTRAAAA00000003-RAZORPAY"),),
    )
    assert AmbiguityChecker(inp).check(inp.bank_by_id["c1"]).verdict is Ambiguity.UNIQUE


def test_an_anchor_with_two_ways_to_make_up_the_rest_is_ambiguous() -> None:
    inp = inputs(
        settlements=(
            settlement("s1", 100, utr="UTRAAAA00000001"),
            settlement("s2", 100, utr="UTRAAAA00000002"),
            settlement("s3", 300, utr="UTRAAAA00000003"),
        ),
        bank=(credit("c1", 400, narration="NEFT-UTRAAAA00000003-RAZORPAY"),),
    )
    assert AmbiguityChecker(inp).check(inp.bank_by_id["c1"]).verdict is Ambiguity.AMBIGUOUS


def test_a_settlement_another_credit_names_is_not_a_candidate() -> None:
    inp = inputs(
        settlements=(
            settlement("s1", 100, utr="UTRAAAA00000001"),
            settlement("s2", 200, utr="UTRAAAA00000002"),
            settlement("s3", 300, utr="UTRAAAA00000003"),
        ),
        bank=(
            credit("c1", 300),
            credit("c2", 100, narration="NEFT-UTRAAAA00000001-RAZORPAY"),
        ),
    )
    assert AmbiguityChecker(inp).check(inp.bank_by_id["c1"]).verdict is Ambiguity.UNIQUE


def test_window_unprocessed_and_crowded() -> None:
    far = -(EVAL_WINDOW_DAYS + 1)
    inp = inputs(
        settlements=(
            settlement("old", 300, utr="UTRAAAA00000001", day=far),
            settlement("later", 300, utr="UTRAAAA00000002", day=1),
            settlement("pending", 300, utr=None),
        ),
        bank=(credit("c1", 300), credit("c2", 300, narration="NEFT-UTRAAAA00000001-RAZORPAY")),
    )
    checker = AmbiguityChecker(inp)
    assert checker.check(inp.bank_by_id["c1"]).verdict is Ambiguity.NONE
    assert checker.check(inp.bank_by_id["c2"]).verdict is Ambiguity.NONE

    crowd = tuple(
        settlement(f"s{i}", 1_000 + i, utr=f"UTRBBBB{i:08d}") for i in range(MAX_POOL + 1)
    )
    big = inputs(settlements=crowd, bank=(credit("c1", 10**9),))
    verdict = AmbiguityChecker(big).check(big.bank_by_id["c1"])
    assert verdict.verdict is Ambiguity.UNDETERMINED


# Metrics -------------------------------------------------------------------------------------


def test_unsafe_accept_is_counted_even_when_the_pick_is_right() -> None:
    # The matcher looks 10 days back and sees only s1; the eval looks 14 and sees s2 + s3 too.
    inp = inputs(
        settlements=(
            settlement("s1", 300, utr="UTRAAAA00000001"),
            settlement("s2", 100, utr="UTRAAAA00000002", day=-12),
            settlement("s3", 200, utr="UTRAAAA00000003", day=-12),
        ),
        bank=(credit("c1", 300),),
    )
    result = run_matcher(inp)
    assert [set(p.members) for p in result.accepted] == [{ref(S, "s1"), ref(C, "c1")}]
    t = truth(
        matches=(b_match("m1", ref(S, "s1"), ref(C, "c1")),),
        exceptions=(
            b_exc("x1", ExceptionCategory.UNSETTLED, ref(S, "s2")),
            b_exc("x2", ExceptionCategory.UNSETTLED, ref(S, "s3")),
        ),
    )
    metrics = evaluate(inp, result, t)
    assert metrics.loops[1].unsafe_accepts == 1
    assert [(u.credit_id, u.correct) for u in metrics.unsafe_accepts] == [("c1", True)]
    assert metrics.wrong_matches == ()
    assert metrics.precision_bps == 10_000


def test_abstaining_on_an_ambiguous_credit_is_justified() -> None:
    inp = inputs(
        settlements=(
            settlement("s1", 100, utr="UTRAAAA00000001"),
            settlement("s2", 200, utr="UTRAAAA00000002"),
            settlement("s3", 300, utr="UTRAAAA00000003"),
        ),
        bank=(credit("c1", 300),),
    )
    result = run_matcher(inp)
    assert result.accepted == ()
    t = truth(
        matches=(b_match("m1", ref(S, "s3"), ref(C, "c1")),),
        exceptions=(
            b_exc("x1", ExceptionCategory.UNSETTLED, ref(S, "s1")),
            b_exc("x2", ExceptionCategory.UNSETTLED, ref(S, "s2")),
        ),
    )
    loop_b = evaluate(inp, result, t).loops[1]
    assert loop_b.justified_abstentions == 1
    assert loop_b.unsafe_accepts == 0
    assert loop_b.recall_bps == 0


def test_wrong_match_names_where_each_member_belongs() -> None:
    inp = inputs(
        settlements=(settlement("s1", 300, utr="UTRAAAA00000001"),),
        bank=(credit("c1", 300),),
    )
    result = run_matcher(inp)
    t = truth(
        exceptions=(
            b_exc("x1", ExceptionCategory.UNSETTLED, ref(S, "s1")),
            b_exc("x2", ExceptionCategory.ORPHAN_BANK_CREDIT, ref(C, "c1")),
        ),
    )
    metrics = evaluate(inp, result, t)
    [wrong] = metrics.wrong_matches
    assert dict(zip(wrong.members, wrong.truth, strict=True)) == {
        ref(S, "s1"): "unsettled:x1",
        ref(C, "c1"): "orphan_bank_credit:x2",
    }
    loop_b = metrics.loops[1]
    assert (loop_b.precision_bps, loop_b.exception_recall_bps) == (0, 0)
    # Nothing was flagged, so nothing flagged was wrong.
    assert loop_b.exception_precision_bps == 10_000


def _result(inp_records: dict[str, int], exceptions: tuple[ReconException, ...]) -> MatchResult:
    return MatchResult(
        run_id="run_test",
        matcher_version="1",
        code_version="0",
        config_hash="x",
        inputs_fingerprint="x",
        accepted=(),
        exceptions=exceptions,
        gate_rejects=(),
        funnel=(),
        record_counts=inp_records,
    )


def test_a_record_in_two_clusters_with_different_categories_is_not_right() -> None:
    s1, s2, c1 = ref(S, "s1"), ref(S, "s2"), ref(C, "c1")
    inp = inputs(
        settlements=(
            settlement("s1", 100, utr="UTRAAAA00000001"),
            settlement("s2", 100, utr="UTRAAAA00000002"),
        ),
        bank=(credit("c1", 50),),
    )
    unsettled = ExceptionCategory.UNSETTLED
    result = _result(
        {"settlement": 2, "bank_credit": 1},
        (
            ReconException(
                id="e1", loop=Loop.B, records=(s1,), category=unsettled, amount_at_risk=100
            ),
            ReconException(
                id="e2",
                loop=Loop.B,
                records=(s2, c1),
                category=ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS,
                amount_at_risk=50,
            ),
            ReconException(
                id="e3", loop=Loop.B, records=(s2,), category=unsettled, amount_at_risk=100
            ),
        ),
    )
    t = truth(
        exceptions=(
            b_exc("x1", unsettled, s1),
            b_exc("x2", unsettled, s2),
            b_exc("x3", ExceptionCategory.ORPHAN_BANK_CREDIT, c1),
        ),
    )
    metrics = evaluate(inp, result, t)
    loop_b = metrics.loops[1]
    assert (loop_b.flagged_true_exceptions, loop_b.right_category) == (3, 1)
    assert loop_b.value_at_risk == 250
    assert {u.id: u.truth for u in metrics.unresolved} == {
        "e1": "unsettled",
        "e2": "mixed",
        "e3": "unsettled",
    }
    by_category = {c.category: c for c in metrics.categories}
    assert by_category[unsettled].correct_records == 2
    assert by_category[ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS].precision_bps == 0


# A whole dataset, the report and the gate ----------------------------------------------------


def _report(runs: tuple[object, ...], presets: tuple[str, ...], seeds: tuple[int, ...]) -> Report:
    cfg = MatchConfig()
    return Report.model_validate(
        {
            "report_id": "eval_test",
            "generated_at": "2026-12-16 00:00 UTC",
            "versions": versions(),
            "match_config_hash": cfg.config_hash(),
            "match_config": cfg.model_dump(mode="json"),
            "presets": presets,
            "seeds": seeds,
            "n_orders": 120,
            "machine": machine(),
            "runs": runs,
        }
    )


def test_dataset_run_accounts_for_every_record_and_repeats_exactly() -> None:
    run = run_dataset("hard", 0, 120)
    again = run_dataset("hard", 0, 120)
    assert run.metrics == again.metrics
    assert [a.records_matched for a in run.ablation] == [a.records_matched for a in again.ablation]
    for loop in run.metrics.loops:
        assert loop.records_matched + loop.flagged_records == loop.records
        assert loop.flagged_true_exceptions + loop.wrong >= 0
    matched = [a.records_matched for a in run.ablation]
    assert matched == sorted(matched)
    assert run.ablation[-1].records_matched == sum(lp.records_matched for lp in run.metrics.loops)
    assert run.records == sum(lp.records for lp in run.metrics.loops)


def test_report_has_every_section_and_says_what_it_cut(tmp_path: Path) -> None:
    runs = (run_dataset("easy", 0, 120), run_dataset("hard", 0, 120))
    report = _report(runs, ("easy", "hard"), (0,))
    total = sum(len(r.metrics.unresolved) for r in runs)
    assert total > 2
    md = render_markdown(report, max_rows=2)
    for heading in (
        "## Headline",
        "## By loop",
        "## Ablation",
        "## Funnel",
        "## Exception categories",
        "## Per seed",
        "## Unresolved exceptions",
        "## Failures",
    ):
        assert heading in md
    assert f"{total:,} in total" in md
    assert f"the other {total - 2:,} are in `report.json`" in md
    assert "All of them" in render_markdown(report, max_rows=total)

    md_path, json_path = write_report(report, tmp_path / "out", max_rows=2)
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert sum(len(r["metrics"]["unresolved"]) for r in payload["runs"]) == total
    assert set(payload["presets_summary"]) == {"easy", "hard"}
    assert md_path.read_text(encoding="utf-8") == md


@pytest.mark.parametrize(
    ("paise", "text"),
    [
        (0, "₹0.00"),
        (99_999, "₹999.99"),
        (12_345_678, "₹1,23,456.78"),
        (100_000_000, "₹10,00,000.00"),
        (-150, "-₹1.50"),
    ],
)
def test_rupees_use_indian_grouping(paise: int, text: str) -> None:
    assert rupees(paise) == text


def _baseline(
    correct: int = 1_000,
    accepted: int = 1_000,
    matched: int = 9_600,
    records: int = 10_000,
    true_matches: int = 1_100,
) -> gate.Baseline:
    return gate.Baseline(
        preset=gate.PRESET,
        n_orders=gate.N_ORDERS,
        versions={"code": "0"},
        accepted=accepted,
        correct=correct,
        true_matches=true_matches,
        records=records,
        records_matched=matched,
        precision_bps=0,
        recall_bps=0,
        match_rate_bps=0,
        seeds=tuple(
            gate.BaselineSeed(seed=s, precision_bps=0, recall_bps=0, match_rate_bps=0)
            for s in gate.SEEDS
        ),
    )


def test_gate_fails_only_on_a_fall_of_more_than_one_point() -> None:
    committed = _baseline()
    assert gate.compare(_baseline(correct=990, matched=9_500), committed)[0]
    assert gate.compare(_baseline(true_matches=10**6, matched=9_700), committed)[0]
    assert not gate.compare(_baseline(correct=989), committed)[0]
    ok, lines = gate.compare(_baseline(matched=9_499), committed)
    assert not ok
    assert any("match rate" in line and "FAIL" in line for line in lines)
    other_seeds = committed.model_copy(update={"seeds": committed.seeds[:1]})
    assert not gate.compare(_baseline(), other_seeds)[0]


def test_gate_compares_exact_fractions_not_rounded_rates() -> None:
    # 3,152 -> 3,119 of 3,279 is a fall of 1.0064 points; floored rates (96.12% -> 95.12%)
    # would show exactly 1.00 and pass.
    then = _baseline(matched=3_152, records=3_279)
    assert not gate.compare(_baseline(matched=3_119, records=3_279), then)[0]
    assert gate.compare(_baseline(matched=3_120, records=3_279), then)[0]


def test_gate_fails_when_nothing_was_counted() -> None:
    empty = _baseline(correct=0, accepted=0, matched=0, records=0)
    assert not gate.compare(empty, _baseline())[0]


def test_committed_baseline_matches_the_ci_eval_settings() -> None:
    committed = gate.load(Path("eval/baseline.json"))
    assert (committed.preset, committed.n_orders) == (gate.PRESET, gate.N_ORDERS)
    assert tuple(s.seed for s in committed.seeds) == gate.SEEDS


def test_parse_seeds() -> None:
    assert _parse_seeds("100-104") == (100, 101, 102, 103, 104)
    assert _parse_seeds("3, 1,3,0-1") == (3, 1, 0)
    for bad in ("", "5-1", "x", "-2"):
        with pytest.raises(SystemExit):
            _parse_seeds(bad)


def test_eval_command_writes_both_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out = tmp_path / "report"
    assert main(["eval", "--presets", "easy", "--seeds", "0", "--n", "60", "--out", str(out)]) == 0
    assert (out / "report.md").is_file()
    assert (out / "report.json").is_file()
    assert "easy seed 0" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        main(["eval", "--presets", "nope", "--seeds", "0", "--n", "60", "--out", str(out)])


def test_as_of_is_recorded() -> None:
    run = run_dataset("realistic", 1, 60)
    assert run.as_of is None or date.fromisoformat(run.as_of)


# Review findings ------------------------------------------------------------------------------


def test_utr_case_and_reference_column_still_pin_the_set() -> None:
    settlements = (
        settlement("s1", 100, utr="UTRAAAA00000001"),
        settlement("s2", 200, utr="UTRAAAA00000002"),
        settlement("s3", 300, utr="1793945598s2a9tw"),
    )
    upper = inputs(
        settlements=settlements,
        bank=(credit("c1", 300, narration="NEFT-1793945598S2A9TW-RAZORPAY"),),
    )
    assert AmbiguityChecker(upper).check(upper.bank_by_id["c1"]).verdict is Ambiguity.UNIQUE
    # The bank's reference column wins `utr_extracted`, but the narration still names s3.
    elsewhere = inputs(
        settlements=settlements,
        bank=(
            credit("c1", 300, narration="NEFT-1793945598S2A9TW-RAZORPAY", ref="IMPS998877665544"),
        ),
    )
    assert elsewhere.bank_by_id["c1"].utr_extracted == "IMPS998877665544"
    verdict = AmbiguityChecker(elsewhere).check(elsewhere.bank_by_id["c1"]).verdict
    assert verdict is Ambiguity.UNIQUE


def test_a_utr_two_settlements_share_identifies_neither() -> None:
    inp = inputs(
        settlements=(
            settlement("s1", 300, utr="UTRAAAA00000001"),
            settlement("s2", 300, utr="UTRAAAA00000001"),
        ),
        bank=(credit("c1", 300, narration="NEFT-UTRAAAA00000001-RAZORPAY"),),
    )
    assert AmbiguityChecker(inp).check(inp.bank_by_id["c1"]).verdict is Ambiguity.AMBIGUOUS


def test_scoring_refuses_records_that_dont_line_up_with_truth() -> None:
    from concord.eval.metrics import CoverageError

    full = inputs(
        settlements=(settlement("s1", 300, utr="UTRAAAA00000001"),),
        bank=(credit("c1", 300),),
    )
    t = truth(matches=(b_match("m1", ref(S, "s1"), ref(C, "c1")),))
    empty = inputs()
    with pytest.raises(CoverageError, match="no records"):
        evaluate(empty, run_matcher(empty), t)
    dropped = inputs(settlements=full.settlements)
    with pytest.raises(CoverageError, match="not ingested"):
        evaluate(dropped, run_matcher(dropped), t)
    with pytest.raises(CoverageError, match="not in ground truth"):
        evaluate(full, run_matcher(full), truth(matches=(b_match("m1", ref(S, "s1")),)))
    assert evaluate(full, run_matcher(full), t).precision_bps == 10_000


def test_an_accept_too_crowded_to_check_is_reported_as_unchecked() -> None:
    tiny = tuple(
        settlement(f"t{i}", 1, utr=f"UTRCCCC{i:08d}", day=-12) for i in range(MAX_POOL + 1)
    )
    inp = inputs(
        settlements=(settlement("s1", 100, utr="UTRAAAA00000001"), *tiny),
        bank=(credit("c1", 100),),
    )
    result = run_matcher(inp)
    assert [set(p.members) for p in result.accepted] == [{ref(S, "s1"), ref(C, "c1")}]
    t = truth(
        matches=(b_match("m1", ref(S, "s1"), ref(C, "c1")),),
        exceptions=tuple(
            b_exc(f"x{i}", ExceptionCategory.UNSETTLED, ref(S, f"t{i}")) for i in range(len(tiny))
        ),
    )
    loop_b = evaluate(inp, result, t).loops[1]
    assert (loop_b.unsafe_accepts, loop_b.unchecked_accepts) == (0, 1)


def test_run_dataset_refuses_a_stage_restricted_config() -> None:
    from concord.models import Stage

    with pytest.raises(ValueError, match="stages"):
        run_dataset("easy", 0, 60, MatchConfig(stages=(Stage.S1,)))


def test_each_ablation_step_ingests_its_own_inputs(monkeypatch: pytest.MonkeyPatch) -> None:
    import concord.eval.runner as runner

    built: list[int] = []
    real = runner.inputs_from_texts

    def counting(ledger: str, recon: str, bank: str) -> ReconInputs:
        made = real(ledger, recon, bank)
        built.append(id(made))
        return made

    monkeypatch.setattr(runner, "inputs_from_texts", counting)
    run_dataset("easy", 0, 60)
    assert len(set(built)) == len(runner.ABLATION)


def test_report_counts_missed_matches_and_reproduces_exactly() -> None:
    runs = (run_dataset("hard", 0, 120), run_dataset("hard", 2, 120))
    report = _report(runs, ("hard",), (0, 2))
    md = render_markdown(report, max_rows=5)
    missed = sum(lp.true_matches - lp.correct for r in runs for lp in r.metrics.loops)
    assert f"In all, {missed:,} true matches were not accepted" in md
    assert "--seeds 0,2 --n 120 --max-rows 5`" in md
    assert "--max-rows" not in render_markdown(report, max_rows=200).split("## Headline")[0]


def _tie() -> tuple[Settlement, ...]:
    """A 300 settlement today and 100 + 200 twelve days ago: two ways to pay a 300 credit."""
    return (
        settlement("s300", 300, utr="UTRAAAA00000300"),
        settlement("s100", 100, utr="UTRAAAA00000100", day=-12),
        settlement("s200", 200, utr="UTRAAAA00000200", day=-12),
    )


def test_only_narration_and_reference_columns_are_evidence() -> None:
    c = credit("c1", 300)
    stray = c.model_copy(update={"raw": {**c.raw, "customer_ref": "UTRAAAA00000100"}})
    inp = inputs(settlements=_tie(), bank=(stray,))
    assert AmbiguityChecker(inp).check(inp.bank_by_id["c1"]).verdict is Ambiguity.AMBIGUOUS
    # A reference split by a separator still names its settlement as a whole.
    split = inputs(settlements=_tie(), bank=(credit("c1", 300, ref="UTRAAAA0-0000300"),))
    assert AmbiguityChecker(split).check(split.bank_by_id["c1"]).verdict is Ambiguity.UNIQUE


def test_conflicting_and_contested_references_are_not_identity() -> None:
    conflicting = inputs(
        settlements=_tie(),
        bank=(credit("c1", 300, narration="NEFT-UTRAAAA00000100-RAZORPAY", ref="UTRAAAA00000300"),),
    )
    verdict = AmbiguityChecker(conflicting).check(conflicting.bank_by_id["c1"]).verdict
    assert verdict is Ambiguity.AMBIGUOUS
    contested = inputs(
        settlements=(settlement("s300", 300, utr="UTRAAAA00000300"),),
        bank=(
            credit("c1", 300, ref="UTRAAAA00000300"),
            credit("c2", 300, narration="NEFT-UTRAAAA00000300-RAZORPAY"),
        ),
    )
    checker = AmbiguityChecker(contested)
    for cid in ("c1", "c2"):
        assert checker.check(contested.bank_by_id[cid]).verdict is Ambiguity.AMBIGUOUS


def test_coverage_checks_counts_per_kind_and_one_group_per_record() -> None:
    from concord.eval.metrics import CoverageError

    inp = inputs(
        settlements=(settlement("s1", 300, utr="UTRAAAA00000001"),),
        bank=(credit("c1", 300),),
    )
    pair = (ref(S, "s1"), ref(C, "c1"))
    t = truth(matches=(b_match("m1", *pair),))
    result = run_matcher(inp)
    renamed = result.model_copy(
        update={"record_counts": {**result.record_counts, "bank_credit": 0, "bank": 1}}
    )
    with pytest.raises(CoverageError, match="run counted"):
        evaluate(inp, renamed, t)
    with pytest.raises(CoverageError, match="more than one ground-truth group"):
        evaluate(inp, result, truth(matches=(b_match("m1", *pair), b_match("m2", *pair))))
