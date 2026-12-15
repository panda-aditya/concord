"""For any seed, preset and size, the generator is deterministic and its truth is consistent."""

from hypothesis import given, settings
from hypothesis import strategies as st

from concord.synth import PRESETS, clean_config, dataset_texts, generate, preset_config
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
