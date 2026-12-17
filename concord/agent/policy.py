"""The policy that turns a gated agent proposal into an outcome (ADR-022).

`AUTO_RESOLVED` needs all of: the gate passes with zero delta; the pairing is the only one
the deterministic evidence finds for both of its sides; the ledger entry says it was paid; and
the model's own confidence is at least the threshold. The model can veto (ask for review) but
never accept on its own say-so. Loop B proposals are never auto-resolved by the agent: every
credit the matcher left there fits more than one set of settlements, and no amount of reasoning
makes an exact-paise tie unique.
"""

import hashlib
import json
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from concord.agent.evidence import EvidenceRules, LoopACandidate, Residue
from concord.models import LedgerStatus, Loop, MatchProposal


class AgentPolicy(BaseModel):
    """Thresholds and budgets for the agent. Tuned on seeds 0-9 only."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    min_confidence_bps: int = Field(default=8_000, ge=0, le=10_000)
    max_receipt_distance: int = Field(default=2, ge=0)
    min_gap_minutes: int = -5
    max_gap_minutes: int = Field(default=60, ge=0)
    max_turns: int = Field(default=4, ge=1)
    """Model replies per cluster (tool calls plus the final answer; retries not counted)."""
    max_tool_calls: int = Field(default=3, ge=0)
    max_llm_calls: int = Field(default=5_000, ge=0)
    """Requests to the model per run, retries and cache hits included. Past it, the clusters
    left get `UNRESOLVED` (budget)."""
    max_passes: int = Field(default=3, ge=1)
    """Resolving one pair can leave another pair unique (a typo chain), so the agent goes over
    the residue again, up to this many times."""
    max_reply_tokens: int = Field(default=400, ge=64)

    def policy_hash(self) -> str:
        canonical = json.dumps(self.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    @property
    def rules(self) -> EvidenceRules:
        return EvidenceRules(
            max_receipt_distance=self.max_receipt_distance,
            min_gap_minutes=self.min_gap_minutes,
            max_gap_minutes=self.max_gap_minutes,
        )


@dataclass(frozen=True)
class PolicyVerdict:
    auto: bool
    reasons: tuple[str, ...]
    """Why the proposal can't be auto-resolved (empty when `auto`)."""


def judge(
    proposal: MatchProposal,
    confidence_bps: int,
    residue: Residue,
    policy: AgentPolicy,
) -> PolicyVerdict:
    """Whether a proposal that already passed the gate may be auto-resolved."""
    if proposal.loop is Loop.B:
        return PolicyVerdict(False, ("the agent never auto-resolves Loop B; a human picks",))
    reasons: list[str] = []
    candidate = _candidate_for(proposal, residue)
    if candidate is None:
        reasons.append(
            "the deterministic search doesn't find this pairing (receipts too far apart, "
            "or the payment isn't within the hour after the ledger entry)"
        )
    else:
        reasons += candidate.blockers
        if not residue.unique(candidate):
            reasons.append("another leftover record fits one side as well")
        if candidate.entry.status is not LedgerStatus.PAID:
            reasons.append(
                f"the ledger entry is {candidate.entry.status.value}, not marked paid, so "
                "nothing on the merchant's side confirms a payment was expected"
            )
    if confidence_bps < policy.min_confidence_bps:
        reasons.append(f"the model's confidence {confidence_bps} bps is below the threshold")
    return PolicyVerdict(not reasons, tuple(reasons))


def _candidate_for(proposal: MatchProposal, residue: Residue) -> LoopACandidate | None:
    members = set(proposal.members)
    for c in residue.candidates_near(proposal.members):
        if set(c.members) == members:
            return c
    return None
