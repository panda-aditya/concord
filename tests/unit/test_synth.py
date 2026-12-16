from collections import Counter
from datetime import timedelta
from pathlib import Path

import pytest

from concord.cli import main
from concord.ingest import IST
from concord.models import ExceptionCategory, Loop
from concord.synth import (
    DATASET_FILES,
    PRESETS,
    SynthConfig,
    SynthDataset,
    clean_config,
    dataset_texts,
    fee_and_tax,
    generate,
    preset_config,
)
from concord.synth.checks import check_dataset

FIXTURE_ROOT = Path(__file__).resolve().parents[1] / "fixtures" / "synth"
FIXTURES = [("easy", 0, 60), ("realistic", 0, 60), ("hard", 0, 60)]


@pytest.mark.parametrize(("preset", "seed", "n"), FIXTURES)
def test_checked_in_fixtures_are_reproduced_byte_for_byte(preset: str, seed: int, n: int) -> None:
    texts = dataset_texts(generate(preset_config(preset, n), seed))
    folder = FIXTURE_ROOT / f"{preset}-s{seed}-n{n}"
    for name in DATASET_FILES:
        expected = (folder / name).read_bytes()
        assert texts[name].encode("utf-8") == expected, (
            f"{folder.name}/{name} changed; run scripts/make_fixtures.py if intentional"
        )


@pytest.mark.parametrize("preset", [*sorted(PRESETS), "clean"])
@pytest.mark.parametrize("n", [1, 7, 300])
def test_presets_are_consistent(preset: str, n: int) -> None:
    config = clean_config(n) if preset == "clean" else preset_config(preset, n)
    assert check_dataset(generate(config, seed=3)) == []


def test_clean_data_has_no_exceptions_or_duplicates() -> None:
    dataset = generate(clean_config(400), seed=11)
    assert dataset.truth.exceptions == ()
    assert dataset.truth.duplicates == ()
    assert all(s.utr is not None for s in dataset.settlements)
    assert check_dataset(dataset) == []


def test_seeds_differ() -> None:
    a = dataset_texts(generate(preset_config("realistic", 100), 1))
    b = dataset_texts(generate(preset_config("realistic", 100), 2))
    assert a["recon.json"] != b["recon.json"]


def test_noise_shows_up_with_difficulty() -> None:
    def exception_share(preset: str) -> float:
        truth = generate(preset_config(preset, 2000), seed=5).truth
        return len(truth.exceptions) / (len(truth.exceptions) + len(truth.matches))

    shares = [exception_share(p) for p in ("easy", "realistic", "hard", "adversarial")]
    assert shares == sorted(shares)


def test_hard_preset_exercises_every_mechanism() -> None:
    dataset = generate(preset_config("hard", 3000), seed=0)
    categories = Counter(e.category for e in dataset.truth.exceptions)
    for category in (
        ExceptionCategory.ORPHAN_LEDGER,
        ExceptionCategory.ORPHAN_PAYMENT,
        ExceptionCategory.PARTIAL_PAYMENT,
        ExceptionCategory.DISPUTE_HOLD,
        ExceptionCategory.ADJUSTMENT,
        ExceptionCategory.UNEXPLAINED_DEDUCTION,
        ExceptionCategory.ORPHAN_BANK_CREDIT,
    ):
        assert categories[category] > 0, category
    batched = [m for m in dataset.truth.matches if m.loop is Loop.B and len(m.members) > 2]
    assert batched
    assert dataset.truth.duplicates
    narrations = [line.narration for line in dataset.bank_lines]
    assert any(n.islower() for n in narrations)  # case churn
    ledger_receipts = {e.receipt for e in dataset.ledger_rows}
    assert any(not r.startswith("INV-") for r in ledger_receipts)  # receipt noise


@pytest.mark.parametrize(
    ("amount", "bps", "expected"),
    [
        (149900, 200, (3538, 540)),  # base 2998, GST 539.64 -> 540
        (79950, 190, (1792, 273)),  # base 1519.05 -> 1519, GST 273.42 -> 273
        (100, 150, (2, 0)),  # base 1.5 -> 2, GST 0.36 -> 0
        (0, 200, (0, 0)),
    ],
)
def test_fee_and_tax(amount: int, bps: int, expected: tuple[int, int]) -> None:
    assert fee_and_tax(amount, bps, 18) == expected


def test_check_detects_tampering() -> None:
    dataset = generate(preset_config("easy", 100), seed=0)
    first = dataset.ledger_rows[0]
    dataset.ledger_rows[0] = first.model_copy(update={"amount_due": first.amount_due + 1})
    assert any("ledger" in p and "!=" in p for p in check_dataset(dataset))


def test_cli_writes_dataset(tmp_path: Path) -> None:
    out = tmp_path / "ds"
    assert main(["make-dataset", "--preset", "easy", "--n", "50", "--out", str(out)]) == 0
    assert sorted(p.name for p in out.iterdir()) == sorted(DATASET_FILES)
    again = tmp_path / "again"
    assert main(["make-dataset", "--preset", "easy", "--n", "50", "--out", str(again)]) == 0
    for name in DATASET_FILES:
        assert (out / name).read_bytes() == (again / name).read_bytes()


def test_one_knob_leaves_unrelated_draws_alone() -> None:
    base = preset_config("realistic", 400)
    no_disputes = base.model_copy(
        update={"noise": base.noise.model_copy(update={"dispute_rate": 0.0})}
    )
    a = generate(base, seed=4)
    b = generate(no_disputes, seed=4)
    assert dataset_texts(a)["ledger.csv"] == dataset_texts(b)["ledger.csv"]

    def payments(ds: object) -> set[tuple[str, int, str]]:
        return {
            (t.entity_id, t.amount, t.created_at.isoformat())
            for t in ds.recon_rows  # type: ignore[attr-defined]
            if t.type.value == "payment"
        }

    assert payments(a) == payments(b)
    assert any(t.dispute_id for t in a.recon_rows)
    assert not any(t.dispute_id for t in b.recon_rows)


def test_method_mix_order_does_not_change_output() -> None:
    base = preset_config("easy", 200)
    reordered = base.model_copy(
        update={"method_mix": dict(reversed(list(base.method_mix.items())))}
    )
    assert (
        dataset_texts(generate(base, 1))["recon.json"]
        == dataset_texts(generate(reordered, 1))["recon.json"]
    )


@pytest.mark.parametrize("n", [0, -1, 1_000_001])
def test_invalid_order_counts_are_rejected(n: int) -> None:
    with pytest.raises(ValueError, match="n_orders"):
        preset_config("easy", n)
    with pytest.raises(SystemExit):
        main(["make-dataset", "--preset", "easy", "--n", str(n)])


def test_snapshot_day_bounds_the_exports() -> None:
    dataset = generate(preset_config("realistic", 600), seed=2)
    as_of = dataset.truth.meta.as_of
    assert as_of is not None
    assert all(line.value_date <= as_of for line in dataset.bank_lines)
    unsettled = [e for e in dataset.truth.exceptions if e.category is ExceptionCategory.UNSETTLED]
    assert unsettled
    assert all(e.amount_at_risk > 0 for e in unsettled)


def test_tiny_payouts_never_go_negative() -> None:
    from concord.synth import NoiseConfig, SynthConfig

    config = SynthConfig(
        n_orders=1,
        price_points_rupees=(1,),
        price_point_rate=1.0,
        snapshot_cutoff=False,
        noise=NoiseConfig(unexplained_delta_rate=1.0),
    )
    for seed in range(20):
        dataset = generate(config, seed)
        assert all(line.credit >= 0 for line in dataset.bank_lines)
        assert check_dataset(dataset) == []


@pytest.mark.parametrize(
    "knob", [("orphan_rate", 0.2), ("date_lag_days", 0), ("batching_rate", 0.0)]
)
def test_bank_duplicates_do_not_depend_on_unrelated_knobs(knob: tuple[str, float]) -> None:
    base = preset_config("hard", 1500)
    name, value = knob
    changed = base.model_copy(update={"noise": base.noise.model_copy(update={name: value})})

    def duplicated_settlement_credits(config: object) -> set[tuple[str, ...]]:
        dataset = generate(config, seed=0)  # type: ignore[arg-type]
        dup_ids = {d.duplicate_of.id for d in dataset.truth.duplicates}
        groups = {
            m.members[-1].id: tuple(r.id for r in m.members[:-1])
            for m in dataset.truth.matches
            if m.loop is Loop.B
        }
        return {groups[i] for i in dup_ids if i in groups}

    base_dups = duplicated_settlement_credits(base)
    assert base_dups
    if name != "batching_rate":  # batching legitimately regroups settlements
        assert duplicated_settlement_credits(changed) == base_dups


def test_follow_up_events_never_pile_onto_the_snapshot_day() -> None:
    dataset = generate(preset_config("adversarial", 3000), seed=0)
    as_of = dataset.truth.meta.as_of
    assert as_of is not None
    on_as_of = [
        t
        for t in dataset.recon_rows
        if t.type.value in ("refund", "adjustment") and t.created_at.date() >= as_of
    ]
    per_day = sum(1 for t in dataset.recon_rows if t.type.value in ("refund", "adjustment"))
    assert len(on_as_of) <= max(3, 3 * per_day // dataset.config.n_days)


def test_config_json_is_canonical() -> None:
    base = preset_config("easy", 50)
    reordered = base.model_copy(
        update={
            "method_mix": dict(reversed(list(base.method_mix.items()))),
            "fee_bps": dict(reversed(list(base.fee_bps.items()))),
        }
    )
    assert dataset_texts(generate(base, 0)) == dataset_texts(generate(reordered, 0))


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"method_mix": {}}, "method_mix is empty"),
        ({"method_mix": {"crypto": 1.0}}, "without a fee rate"),
        ({"amount_buckets_rupees": ((1, 500, 100),)}, "bad amount bucket"),
        ({"amount_buckets_rupees": ((1, 0, 100),)}, "bad amount bucket"),
        ({"price_points_rupees": (0,)}, "price points"),
        ({"noise": {"tie_rate": 1.5}}, "less than or equal to 1"),
    ],
)
def test_config_validation(update: dict[str, object], message: str) -> None:
    from concord.synth import SynthConfig

    with pytest.raises(ValueError, match=message):
        SynthConfig.model_validate({**SynthConfig().model_dump(), **update})


def _snapshots(
    preset: str, seed: int, n: int, early: int, late: int
) -> tuple[SynthDataset, SynthDataset]:
    """The same world exported on two snapshot days."""
    base = preset_config(preset, n)
    first = generate(base.model_copy(update={"snapshot_lag_days": early}), seed)
    second = generate(base.model_copy(update={"snapshot_lag_days": late}), seed)
    return first, second


@pytest.mark.parametrize("preset", ["realistic", "hard", "adversarial"])
@pytest.mark.parametrize("seed", range(6))
def test_a_later_snapshot_only_adds_to_an_earlier_one(preset: str, seed: int) -> None:
    """Exporting a few days later can add events, never change or remove earlier ones."""
    first, second = _snapshots(preset, seed, 400, early=0, late=6)
    as_of = first.truth.meta.as_of
    assert as_of is not None
    statement = [line for line in second.bank_lines if line.value_date <= as_of]
    assert first.bank_lines == statement

    def rows(dataset: SynthDataset) -> set[tuple[str, str, int, str]]:
        return {
            (t.entity_id, t.type.value, t.amount, t.created_at.isoformat())
            for t in dataset.recon_rows
            if t.created_at.astimezone(IST).date() <= as_of
        }

    assert rows(first) == rows(second)
    assert check_dataset(first) == []
    assert check_dataset(second) == []


def test_stray_credits_show_even_when_every_payout_is_in_transit() -> None:
    """Stray credits are dated on their own, not by the payouts around them."""
    from concord.models import RecordKind

    found = False
    for seed in range(120):
        config = preset_config("hard", 12).model_copy(
            update={"snapshot_lag_days": 2},
        )
        config = config.model_copy(
            update={"noise": config.noise.model_copy(update={"date_lag_days": 10})}
        )
        dataset = generate(config, seed)
        matched = [m for m in dataset.truth.matches if m.loop is Loop.B]
        strays = [
            e
            for e in dataset.truth.exceptions
            if e.category is ExceptionCategory.ORPHAN_BANK_CREDIT
            and e.records[0].kind is RecordKind.BANK_CREDIT
        ]
        if not matched and strays:
            found = True
            assert check_dataset(dataset) == []
            break
    assert found


@pytest.mark.parametrize(
    ("update", "message"),
    [
        ({"method_mix": {"upi": float("nan")}}, "positive and finite"),
        ({"method_mix": {"upi": float("inf")}}, "positive and finite"),
        ({"amount_buckets_rupees": ((10**309, 1, 1),)}, "bad amount bucket"),
        ({"amount_buckets_rupees": ((1, 1, 10**12),)}, "bad amount bucket"),
        ({"price_points_rupees": (10**12,)}, "price points"),
    ],
)
def test_config_rejects_values_that_break_sampling(update: dict[str, object], message: str) -> None:
    from concord.synth import SynthConfig

    with pytest.raises(ValueError, match=message):
        SynthConfig.model_validate({**SynthConfig().model_dump(), **update})


def _with_truth(dataset: SynthDataset, **changes: object) -> None:
    dataset.truth = dataset.truth.model_copy(update=changes)


def test_check_detects_a_duplicate_pointing_at_the_wrong_original() -> None:
    from concord.models import RecordKind, RecordRef

    dataset = generate(preset_config("hard", 300), seed=1)
    bank_dups = [d for d in dataset.truth.duplicates if d.record.kind is RecordKind.BANK_CREDIT]
    assert bank_dups
    wrong = bank_dups[0].model_copy(
        update={"duplicate_of": RecordRef(kind=RecordKind.BANK_CREDIT, id="bnk_999999")}
    )
    _with_truth(
        dataset,
        duplicates=tuple(wrong if d is bank_dups[0] else d for d in dataset.truth.duplicates),
    )
    assert any("duplicates dropped" in p for p in check_dataset(dataset))


def test_check_reports_unknown_records_without_crashing() -> None:
    from concord.models import RecordKind, RecordRef

    dataset = generate(preset_config("realistic", 300), seed=1)
    ghost = RecordRef(kind=RecordKind.SETTLEMENT, id="setl_ghost")
    exceptions = tuple(
        e.model_copy(update={"records": (ghost,)})
        if e.category is ExceptionCategory.UNSETTLED
        else e
        for e in dataset.truth.exceptions
    )
    matches = tuple(
        m.model_copy(update={"members": (*m.members, ghost)}) if m.loop is Loop.B else m
        for m in dataset.truth.matches
    )
    _with_truth(dataset, exceptions=exceptions, matches=matches)
    assert any("not present in the files" in p for p in check_dataset(dataset))


def test_check_catches_ledger_rows_and_debits_after_the_snapshot_day() -> None:
    from dataclasses import replace
    from datetime import timedelta

    dataset = generate(preset_config("realistic", 300), seed=1)
    as_of = dataset.truth.meta.as_of
    assert as_of is not None
    first = dataset.ledger_rows[0]
    dataset.ledger_rows[0] = first.model_copy(
        update={"created_at": first.created_at + timedelta(days=60)}
    )
    debit = next(i for i, line in enumerate(dataset.bank_lines) if line.debit)
    later = as_of + timedelta(days=30)
    dataset.bank_lines[debit] = replace(dataset.bank_lines[debit], txn_date=later, value_date=later)
    problems = check_dataset(dataset)
    assert any("ledger rows after the snapshot day" in p for p in problems)
    assert any("statement lines after the snapshot day" in p for p in problems)


def _with_ties(preset: str, n: int, rate: float) -> SynthDataset:
    config = preset_config(preset, n)
    noise = config.noise.model_copy(update={"tie_rate": rate})
    return generate(config.model_copy(update={"noise": noise}), 0)


def test_tie_orders_make_settlement_totals_coincide() -> None:
    """Every tie order is an ordinary paid, matched order, and its settlement's total equals
    an earlier settlement's to the paisa."""
    n = 600
    dataset = _with_ties("realistic", n, 1.0)
    assert check_dataset(dataset) == []
    # Ledger exports can repeat a row (duplicate noise), so count entries by id.
    tie_ledger = list({e.id: e for e in dataset.ledger_rows if int(e.id[2:]) > n}.values())
    assert tie_ledger, "a tie rate of 1 should add tie orders"
    tie_receipts = {e.receipt for e in tie_ledger}
    tie_txns = [t for t in dataset.recon_rows if t.order_receipt in tie_receipts]
    assert len(tie_txns) == len(tie_ledger)
    matched = {r.id for m in dataset.truth.matches for r in m.members}
    assert {e.id for e in tie_ledger} <= matched
    by_id = {s.id: s for s in dataset.settlements}
    for txn in tie_txns:
        assert txn.settlement_id is not None
        tied = by_id[txn.settlement_id]
        day = tied.created_at.astimezone(IST).date()
        assert any(
            s.amount == tied.amount
            and s.id != tied.id
            and day - timedelta(days=7) <= s.created_at.astimezone(IST).date() < day
            for s in dataset.settlements
        )


def test_tie_rate_zero_adds_nothing() -> None:
    n = 300
    dataset = _with_ties("realistic", n, 0.0)
    assert all(int(e.id[2:]) <= n for e in dataset.ledger_rows)


def test_ties_make_some_bank_credits_ambiguous() -> None:
    """With ties on, the eval's own check finds credits more than one set of settlements pays."""
    from concord.eval.ambiguity import Ambiguity, AmbiguityChecker
    from concord.match.inputs import inputs_from_texts

    texts = dataset_texts(generate(preset_config("adversarial", 2000), 0))
    inputs = inputs_from_texts(texts["ledger.csv"], texts["recon.json"], texts["bank.csv"])
    checker = AmbiguityChecker(inputs)
    verdicts = [checker.check(c).verdict for c in inputs.bank]
    assert Ambiguity.AMBIGUOUS in verdicts


@pytest.mark.parametrize("net", [1, 2, 99, 1_000, 48_722, 9_999_999, 1_23_45_678])
@pytest.mark.parametrize("bps", [150, 190, 200, 210])
def test_amount_for_net_is_exact(net: int, bps: int) -> None:
    from concord.fees import amount_for_net

    amount = amount_for_net(net, bps, 18)
    assert amount is not None
    assert amount - fee_and_tax(amount, bps, 18)[0] == net
    assert amount_for_net(0, bps, 18) is None


def _tiny(**update: object) -> SynthConfig:
    """Fixed ₹100 orders, two a day, no noise but ties: small enough to reason about."""
    base = clean_config(3)
    return base.model_copy(
        update={
            "orders_per_day": 2,
            "price_point_rate": 1.0,
            "price_points_rupees": (100,),
            "split_payment_rate": 0.0,
            "noise": base.noise.model_copy(update={"tie_rate": 1.0}),
            **update,
        }
    )


def test_tie_payment_uses_the_method_it_was_sized_for() -> None:
    """A method name the generator would treat as falsy must still be the one used."""
    config = _tiny(
        method_mix={"": 0.5, "upi": 0.5},
        fee_bps={"": 0, "upi": 200},
    )
    for seed in range(10):
        # An empty method name doesn't survive export, so check the generator's own
        # settlements rather than re-ingesting.
        dataset = generate(config, seed)
        totals = [s.amount for s in dataset.settlements]
        for txn in dataset.recon_rows:
            if txn.order_receipt and int(txn.order_receipt[4:]) > 3:
                assert txn.settlement_id is not None
                tied = next(s for s in dataset.settlements if s.id == txn.settlement_id)
                assert totals.count(tied.amount) >= 2


def test_tie_order_can_land_on_a_weekend_order_day() -> None:
    """Friday Nov 13 2026 start: Saturday's order settles on Wednesday with Monday's."""
    from datetime import date

    config = _tiny(
        start_date=date(2026, 11, 13),
        fee_bps=dict.fromkeys(("upi", "card", "netbanking", "wallet"), 0),
    )
    found = False
    for seed in range(20):
        dataset = generate(config, seed)
        assert check_dataset(dataset) == []
        found = found or any(int(e.id[2:]) > 3 for e in dataset.ledger_rows)
    assert found


def test_t_plus_zero_is_rejected() -> None:
    from concord.synth import SynthConfig

    with pytest.raises(ValueError, match="greater than or equal to 1"):
        SynthConfig.model_validate({**SynthConfig().model_dump(), "settlement_days": 0})


@pytest.mark.parametrize(
    ("net", "bps", "gst", "expected"),
    [(1000, 9900, 0, 99_951), (1000, 8000, 25, None), (99_999, 9900, 0, 9_999_851)],
)
def test_amount_for_net_at_extreme_fee_rates(
    net: int, bps: int, gst: int, expected: int | None
) -> None:
    from concord.fees import amount_for_net

    assert amount_for_net(net, bps, gst) == expected
