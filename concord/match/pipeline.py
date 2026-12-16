"""Run S1, S2 and S3 over both loops, accepting only what passes the invariant gate.

Each stage repeats until it accepts nothing new, because consuming records can make another
pairing unique. Stages never change state themselves: they return proposals, the gate checks
each against the records not yet consumed, and the pipeline consumes the members of the ones
that pass. What's left becomes exceptions.
"""

import hashlib

from pydantic import BaseModel, ConfigDict

from concord import __version__
from concord.match import gate
from concord.match.common import exception_id
from concord.match.config import ALL_STAGES, MatchConfig
from concord.match.inputs import ReconInputs
from concord.match.loop_a import LoopA
from concord.match.loop_b import LoopB
from concord.models import (
    ExceptionCategory,
    Loop,
    MatchProposal,
    ReconException,
    RecordKind,
    RecordRef,
    Stage,
)

MATCHER_VERSION = "1"
"""Bumped whenever the matcher's output for the same inputs and config changes."""


class GateReject(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    proposal: MatchProposal
    reasons: tuple[str, ...]


class StageCount(BaseModel):
    """Matches accepted by each stage's rules (a rule can fire in a later pass, once records
    it was waiting on are consumed)."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    loop: Loop
    stage: Stage
    matches: int
    records: int


class MatchResult(BaseModel):
    """Everything one matcher run produced. Deterministic for fixed inputs and config."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_id: str
    matcher_version: str
    code_version: str
    config_hash: str
    inputs_fingerprint: str
    accepted: tuple[MatchProposal, ...]
    exceptions: tuple[ReconException, ...]
    gate_rejects: tuple[GateReject, ...]
    funnel: tuple[StageCount, ...]
    record_counts: dict[str, int]
    """Records per source, after dedupe."""


def run_id_for(inputs: ReconInputs, config: MatchConfig) -> str:
    material = "|".join((inputs.fingerprint(), config.config_hash(), MATCHER_VERSION, __version__))
    return "run_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]


def _amount(inputs: ReconInputs, ref: RecordRef) -> int:
    if ref.kind is RecordKind.LEDGER:
        return inputs.ledger_by_id[ref.id].amount_due
    if ref.kind is RecordKind.RAZORPAY_TXN:
        return inputs.txn_by_id[ref.id].amount
    if ref.kind is RecordKind.SETTLEMENT:
        return inputs.settlement_by_id[ref.id].amount
    return inputs.bank_by_id[ref.id].amount


def quarantine_exceptions(inputs: ReconInputs) -> list[ReconException]:
    """One `duplicate` exception per held-back record: ingest saw its id twice with different
    contents, so nothing built on it is matched automatically."""
    out: list[ReconException] = []
    for ref in sorted(inputs.quarantined, key=lambda r: (r.kind.value, r.id)):
        loop = Loop.A if ref.kind in (RecordKind.LEDGER, RecordKind.RAZORPAY_TXN) else Loop.B
        diagnosis = (
            f"{ref.id} appears more than once with different contents; held back from matching"
            if ref in inputs.conflicts
            else f"{ref.id} includes recon rows that appear twice with different contents; "
            "its total may be wrong"
        )
        out.append(
            ReconException(
                id=exception_id(loop, ExceptionCategory.DUPLICATE, (ref,)),
                loop=loop,
                records=(ref,),
                category=ExceptionCategory.DUPLICATE,
                amount_at_risk=abs(_amount(inputs, ref)),
                diagnosis=diagnosis,
            )
        )
    return out


def run_matcher(inputs: ReconInputs, config: MatchConfig | None = None) -> MatchResult:
    cfg = config or MatchConfig()
    loops = (LoopA(inputs, cfg), LoopB(inputs, cfg))
    # Conflicting duplicates are held back before matching starts (see `quarantine_exceptions`).
    consumed: set[RecordRef] = set(inputs.quarantined)
    accepted: list[MatchProposal] = []
    rejects: dict[str, GateReject] = {}

    for stage in ALL_STAGES:
        if stage not in cfg.stages:
            continue
        for matcher in loops:
            while True:
                fresh = 0
                for proposal in sorted(matcher.propose(stage, consumed), key=lambda p: p.id):
                    verdict = gate.check(proposal, inputs, consumed, cfg)
                    if verdict.ok and verdict.delta == 0:
                        accepted.append(proposal)
                        consumed.update(proposal.members)
                        fresh += 1
                    elif proposal.id not in rejects:
                        reasons = verdict.reasons or ("delta must be zero to auto-accept",)
                        rejects[proposal.id] = GateReject(proposal=proposal, reasons=reasons)
                if fresh == 0:
                    break

    funnel = [
        StageCount(
            loop=loop,
            stage=stage,
            matches=sum(1 for p in accepted if p.loop is loop and p.stage is stage),
            records=sum(len(p.members) for p in accepted if p.loop is loop and p.stage is stage),
        )
        for loop in (Loop.A, Loop.B)
        for stage in ALL_STAGES
    ]
    exceptions = [
        *quarantine_exceptions(inputs),
        *loops[0].exceptions(consumed),
        *loops[1].exceptions(consumed),
    ]
    exceptions.sort(key=lambda x: (x.loop.value, x.category.value, x.id))
    return MatchResult(
        run_id=run_id_for(inputs, cfg),
        matcher_version=MATCHER_VERSION,
        code_version=__version__,
        config_hash=cfg.config_hash(),
        inputs_fingerprint=inputs.fingerprint(),
        accepted=tuple(sorted(accepted, key=lambda p: (p.loop.value, p.stage.value, p.id))),
        exceptions=tuple(exceptions),
        gate_rejects=tuple(rejects[k] for k in sorted(rejects)),
        funnel=tuple(funnel),
        record_counts={
            RecordKind.LEDGER.value: len(inputs.ledger),
            RecordKind.RAZORPAY_TXN.value: len(inputs.txns),
            RecordKind.SETTLEMENT.value: len(inputs.settlements),
            RecordKind.BANK_CREDIT.value: len(inputs.bank),
        },
    )
