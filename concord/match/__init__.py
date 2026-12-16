"""Deterministic matching pipeline: S1 exact keys, S2 rules, S3 many-to-many, and the gate."""

from concord.match.config import ALL_STAGES, MatchConfig
from concord.match.gate import Verdict, check, signed_gross
from concord.match.inputs import ReconInputs, inputs_from_texts, load_inputs
from concord.match.pipeline import MATCHER_VERSION, GateReject, MatchResult, StageCount, run_matcher
from concord.match.subset import SubsetSearch, find_subsets

__all__ = [
    "ALL_STAGES",
    "MATCHER_VERSION",
    "GateReject",
    "MatchConfig",
    "MatchResult",
    "ReconInputs",
    "StageCount",
    "SubsetSearch",
    "Verdict",
    "check",
    "find_subsets",
    "inputs_from_texts",
    "load_inputs",
    "run_matcher",
    "signed_gross",
]
