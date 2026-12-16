"""For any seed, preset and size, the generator is deterministic and its truth is consistent."""

from hypothesis import given, settings
from hypothesis import strategies as st

from concord.ingest import IST
from concord.synth import (
    PRESETS,
    SynthDataset,
    clean_config,
    dataset_texts,
    generate,
    preset_config,
)
from concord.synth.checks import check_dataset

presets = st.sampled_from([*sorted(PRESETS), "clean"])
seeds = st.integers(min_value=0, max_value=2**32 - 1)
sizes = st.integers(min_value=1, max_value=150)


@settings(max_examples=40, deadline=None)
@given(preset=presets, seed=seeds, n=sizes)
def test_dataset_is_consistent(preset: str, seed: int, n: int) -> None:
    config = clean_config(n) if preset == "clean" else preset_config(preset, n)
    assert check_dataset(generate(config, seed)) == []


@settings(max_examples=15, deadline=None)
@given(preset=presets, seed=seeds, n=sizes)
def test_same_seed_same_bytes(preset: str, seed: int, n: int) -> None:
    config = clean_config(n) if preset == "clean" else preset_config(preset, n)
    assert dataset_texts(generate(config, seed)) == dataset_texts(generate(config, seed))


@settings(max_examples=20, deadline=None)
@given(seed=seeds, n=sizes)
def test_clean_data_balances_with_no_exceptions(seed: int, n: int) -> None:
    dataset = generate(clean_config(n), seed)
    assert dataset.truth.exceptions == ()
    assert check_dataset(dataset) == []


@settings(max_examples=25, deadline=None)
@given(
    preset=st.sampled_from(["realistic", "hard", "adversarial"]),
    seed=seeds,
    n=st.integers(min_value=20, max_value=400),
    early=st.integers(min_value=0, max_value=3),
    extra=st.integers(min_value=1, max_value=8),
)
def test_a_later_snapshot_only_adds_events(
    preset: str, seed: int, n: int, early: int, extra: int
) -> None:
    """Bank lines and recon rows up to the earlier snapshot day are the same in both exports."""
    base = preset_config(preset, n)
    first = generate(base.model_copy(update={"snapshot_lag_days": early}), seed)
    second = generate(base.model_copy(update={"snapshot_lag_days": early + extra}), seed)
    as_of = first.truth.meta.as_of
    assert as_of is not None
    assert first.bank_lines == [line for line in second.bank_lines if line.value_date <= as_of]

    def rows(dataset: SynthDataset) -> set[tuple[str, int, str]]:
        return {
            (t.entity_id, t.amount, t.created_at.isoformat())
            for t in dataset.recon_rows
            if t.created_at.astimezone(IST).date() <= as_of
        }

    assert rows(first) == rows(second)
