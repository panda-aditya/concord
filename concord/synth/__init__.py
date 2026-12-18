"""Synthetic dataset generator: three sources, a noise model and ground truth."""

from concord.synth.config import (
    PRESETS,
    NoiseConfig,
    SynthConfig,
    clean_config,
    preset_config,
)
from concord.synth.generator import (
    GENERATOR_VERSION,
    SynthBank,
    SynthDataset,
    bank_for_settlements,
    fee_and_tax,
    generate,
)
from concord.synth.truth import Truth, TruthDuplicate, TruthException, TruthMatch, TruthMeta
from concord.synth.writer import DATASET_FILES, dataset_texts, write_dataset

__all__ = [
    "DATASET_FILES",
    "GENERATOR_VERSION",
    "PRESETS",
    "NoiseConfig",
    "SynthBank",
    "SynthConfig",
    "SynthDataset",
    "Truth",
    "TruthDuplicate",
    "TruthException",
    "TruthMatch",
    "TruthMeta",
    "bank_for_settlements",
    "clean_config",
    "dataset_texts",
    "fee_and_tax",
    "generate",
    "preset_config",
    "write_dataset",
]
