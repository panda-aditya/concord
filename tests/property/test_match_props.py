"""For any generated dataset, the matcher's output keeps its invariants (docs/PLAN.md §14).

- no record is used in two accepted matches;
- every accepted match balances, checked here independently of the gate;
- every record ends up in exactly one accepted match or in at least one exception, so totals
  are conserved per source;
- the result is deterministic, and doesn't depend on the order records arrive in;
- on clean and easy data, every accepted match is a true match.
"""

from collections import Counter

from hypothesis import given, settings
from hypothesis import strategies as st

from concord.match import MatchConfig, ReconInputs, inputs_from_texts, run_matcher
from concord.models import Loop, RecordKind, RecordRef, Stage, TxnType
from concord.synth import PRESETS, clean_config, dataset_texts, generate, preset_config
from concord.synth.generator import SynthDataset

presets = st.sampled_from([*sorted(PRESETS), "clean"])
seeds = st.integers(min_value=0, max_value=2**32 - 1)
sizes = st.integers(min_value=1, max_value=120)


def build(preset: str, seed: int, n: int) -> tuple[SynthDataset, ReconInputs]:
    config = clean_config(n) if preset == "clean" else preset_config(preset, n)
    dataset = generate(config, seed)
    texts = dataset_texts(dataset)
    return dataset, inputs_from_texts(texts["ledger.csv"], texts["recon.json"], texts["bank.csv"])


def amount(inputs: ReconInputs, ref: RecordRef) -> int:
    if ref.kind is RecordKind.LEDGER:
        return inputs.ledger_by_id[ref.id].amount_due
    if ref.kind is RecordKind.RAZORPAY_TXN:
        return inputs.txn_by_id[ref.id].net
    if ref.kind is RecordKind.SETTLEMENT:
        return inputs.settlement_by_id[ref.id].amount
    return inputs.bank_by_id[ref.id].amount


@settings(max_examples=40, deadline=None)
@given(preset=presets, seed=seeds, n=sizes)
def test_matcher_invariants(preset: str, seed: int, n: int) -> None:
    _, inputs = build(preset, seed, n)
    result = run_matcher(inputs)

    uses = Counter(m for p in result.accepted for m in p.members)
    assert all(count == 1 for count in uses.values()), "a record was used twice"

    for p in result.accepted:
        assert p.delta == 0
        if p.loop is Loop.A:
            (entry,) = [inputs.ledger_by_id[m.id] for m in p.members if m.kind is RecordKind.LEDGER]
            signed = 0
            for m in p.members:
                if m.kind is RecordKind.RAZORPAY_TXN:
                    txn = inputs.txn_by_id[m.id]
                    if txn.type is TxnType.PAYMENT:
                        signed += txn.amount
                    elif txn.type is TxnType.REFUND:
                        signed -= txn.amount
                    else:
                        signed += txn.net
            assert entry.amount_due == signed, p.id
        else:
            (bank,) = [
                inputs.bank_by_id[m.id] for m in p.members if m.kind is RecordKind.BANK_CREDIT
            ]
            settled = sum(
                inputs.settlement_by_id[m.id].amount
                for m in p.members
                if m.kind is RecordKind.SETTLEMENT
            )
            assert bank.amount == settled, p.id

    matched = set(uses)
    flagged = {r for x in result.exceptions for r in x.records}
    assert not matched & flagged, "a matched record is also an exception"
    everything = inputs.all_refs()
    assert set(everything) == matched | flagged, "a record is neither matched nor flagged"
    for kind in RecordKind:
        refs = [r for r in everything if r.kind is kind]
        total = sum(amount(inputs, r) for r in refs)
        assert total == sum(amount(inputs, r) for r in refs if r in matched) + sum(
            amount(inputs, r) for r in refs if r in flagged
        )

    assert result.gate_rejects == (), [r.reasons for r in result.gate_rejects]


@settings(max_examples=15, deadline=None)
@given(preset=presets, seed=seeds, n=sizes)
def test_matcher_is_deterministic_and_order_independent(preset: str, seed: int, n: int) -> None:
    _, inputs = build(preset, seed, n)
    first = run_matcher(inputs)
    assert run_matcher(inputs) == first
    reversed_inputs = ReconInputs(
        ledger=inputs.ledger[::-1],
        txns=inputs.txns[::-1],
        settlements=inputs.settlements[::-1],
        bank=inputs.bank[::-1],
    )
    again = run_matcher(reversed_inputs)
    assert again.accepted == first.accepted
    assert again.exceptions == first.exceptions


@settings(max_examples=25, deadline=None)
@given(preset=st.sampled_from(["clean", "easy"]), seed=seeds, n=sizes)
def test_clean_and_easy_accepts_are_all_true(preset: str, seed: int, n: int) -> None:
    dataset, inputs = build(preset, seed, n)
    truth = {frozenset(m.members) for m in dataset.truth.matches}
    result = run_matcher(inputs)
    assert all(frozenset(p.members) in truth for p in result.accepted)
    if preset == "clean":
        assert len(result.accepted) == len(truth)
        assert result.exceptions == ()


@settings(max_examples=15, deadline=None)
@given(preset=presets, seed=seeds, n=sizes)
def test_more_stages_never_accept_less(preset: str, seed: int, n: int) -> None:
    _, inputs = build(preset, seed, n)
    counts = [
        len(run_matcher(inputs, MatchConfig(stages=stages)).accepted)
        for stages in ((Stage.S1,), (Stage.S1, Stage.S2), (Stage.S1, Stage.S2, Stage.S3))
    ]
    assert counts == sorted(counts)
