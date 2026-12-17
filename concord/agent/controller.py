"""The controller agent: a bounded loop over the matcher's residue (PLAN.md section 8).

For each cluster of exceptions (exceptions that share a record form one cluster):

1. **Triage.** Clusters with no candidate resolution in the deterministic evidence go straight
   to review with the matcher's diagnosis; the model is not asked about them. The rest go to
   the model with a case file: the records, the matcher's diagnosis, and the candidates
   `search_candidates` finds.
2. **Investigate.** The model may call read-only tools (`concord.agent.tools`), within a turn
   and tool budget, before it answers.
3. **Propose.** The answer is a match (record ids) or a request for review, with a diagnosis
   written for a finance reviewer. Replies are JSON validated by Pydantic: an invalid one gets
   one retry, then the cluster goes to review.
4. **Gate.** A proposed match goes through the same invariant gate as the matcher's. A rejected
   proposal is recorded (a hallucination reject) and the cluster goes to review.
5. **Policy.** `concord.agent.policy.judge` decides between `AUTO_RESOLVED` and `NEEDS_REVIEW`.

If the model can't be reached, the agent stops asking, the run still completes, deterministic
matches are untouched, and every cluster left is `NEEDS_REVIEW (agent unavailable)`.

Everything here is deterministic given the model's replies, and the replies are cached by
request hash, so a rerun from the cache reproduces the run exactly.
"""

import hashlib
import json
from collections import defaultdict
from collections.abc import Iterable, Sequence

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from concord.agent.evidence import Residue
from concord.agent.policy import AgentPolicy, judge
from concord.agent.tools import TOOL_HELP, TOOL_NAMES, Tools, candidate_json, describe
from concord.llm import (
    BudgetExhaustedError,
    LLMClient,
    LLMUnavailableError,
    Message,
    ask_structured,
)
from concord.match import gate
from concord.match.common import sort_refs
from concord.match.config import ALL_STAGES, MatchConfig
from concord.match.inputs import ReconInputs
from concord.match.loop_a import LoopA
from concord.match.loop_b import LoopB
from concord.match.pipeline import GateReject, MatchResult, StageCount
from concord.models import (
    ExceptionCategory,
    ExceptionStatus,
    LedgerStatus,
    Loop,
    MatchProposal,
    ReconException,
    RecordRef,
    Stage,
)

AGENT_VERSION = "2"
"""Bumped whenever the prompt, the tools' output or the policy changes what the agent does."""


class AgentReply(BaseModel):
    """What the model must answer with, every turn."""

    model_config = ConfigDict(extra="forbid")

    action: str = Field(pattern="^(call_tool|propose_match|needs_review)$")
    tool_name: str = Field(default="none", max_length=40)
    tool_arg: str = Field(default="", max_length=400)
    members: list[str] = Field(default_factory=list[str], max_length=12)
    confidence_bps: int = Field(default=0, ge=0, le=10_000)
    diagnosis: str = Field(default="", max_length=1500)


class AgentStep(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: str
    """`model`, `tool`, `gate` or `policy`."""
    detail: dict[str, JsonValue]


class AgentDecision(BaseModel):
    """What the agent did with one cluster."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    trace_id: str
    loop: Loop
    records: tuple[RecordRef, ...]
    categories: tuple[ExceptionCategory, ...]
    status: ExceptionStatus
    diagnosis: str
    proposal: MatchProposal | None = None
    reasons: tuple[str, ...] = ()
    asked_model: bool = False
    turns: int = 0
    tool_calls: int = 0
    gate_rejected: bool = False
    declined_unique: bool = False
    """The deterministic evidence had a unique, paid pairing here, but the model asked for
    review instead. Counted so the cost of the model's veto is visible."""
    pass_no: int = 1
    note: str = ""
    """Set when the model didn't diagnose the cluster: why (for example "agent unavailable").
    Appended to each exception's own diagnosis."""
    steps: tuple[AgentStep, ...] = ()


class LLMUsage(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    model: str
    fresh: int
    cached: int
    invalid: int
    unavailable: int


class AgentRun(BaseModel):
    """The agent's work on one matcher run, and the run as it stands afterwards."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    agent_version: str
    policy_hash: str
    base_run_id: str
    """The matcher run the agent worked on. `result.run_id` is the extended run's own id."""
    result: MatchResult
    """The matcher's result with the agent's matches added, exceptions recomputed from what's
    left, and each exception's status, diagnosis and proposal filled in."""
    decisions: tuple[AgentDecision, ...]
    accepted: tuple[MatchProposal, ...]
    gate_rejects: tuple[GateReject, ...]
    llm: LLMUsage | None
    available: bool
    """False if the model couldn't be reached at some point in the run."""
    budget_exhausted: int
    passes: int


SYSTEM_PROMPT = """You are the controller agent of Concord, a payment reconciliation system for \
an Indian merchant on Razorpay. A deterministic matcher has already matched what it safely \
could; you are shown one cluster of records it left over. You never move money: you only \
propose matches, and a deterministic gate checks every proposal's arithmetic and dates.

Amounts are in paise (100 paise = 1 rupee). Loop A pairs a ledger entry with one whole \
Razorpay order (its payments, refunds and dispute rows). Loop B pairs a bank credit with the \
settlements it paid out.

Propose a match only when one pairing balances to the paise, its receipts or references point \
at each other, the timing fits, and no other leftover record fits either side. A receipt typo \
can make an entry's receipt name another real order, so judge by amount, timing and receipt \
similarity together. If more than one pairing fits, or nothing fits, ask for review.

Propose exactly one match at a time: one ledger entry with one order, or one bank credit with \
its settlements. If the cluster holds several pairings, propose the strongest; the others come \
back to you once it is matched.

Reply with one JSON object, every turn:
- {"action": "call_tool", "tool_name": <tool>, "tool_arg": <one string>} to investigate;
- {"action": "propose_match", "members": [<record ids>], "confidence_bps": 0-10000, \
"diagnosis": <why>};
- {"action": "needs_review", "diagnosis": <one paragraph for a finance reviewer: what is \
wrong, what you checked, what they should do>, "members": [<the pairing you would suggest, \
if any>]}.

Tools (read-only):
""" + "\n".join(f"- {name}: {TOOL_HELP[name]}" for name in TOOL_NAMES)


class _Cluster:
    def __init__(self, exceptions: list[ReconException]) -> None:
        self.exceptions = sorted(exceptions, key=lambda e: e.id)
        self.loop = self.exceptions[0].loop
        self.records = sort_refs(r for e in self.exceptions for r in e.records)
        self.categories = tuple(sorted({e.category for e in self.exceptions}))
        material = "|".join(f"{r.kind.value}:{r.id}" for r in self.records)
        self.id = f"T{self.loop.value}-" + hashlib.sha256(material.encode()).hexdigest()[:16]


def _clusters(exceptions: Iterable[ReconException], residue: Residue) -> list[_Cluster]:
    """Exceptions grouped (union-find) when they share a record, or when a candidate pairing
    in the residue joins their records: an orphan ledger entry and the orphan payment that may
    be its order are one case, not two."""
    items = list(exceptions)
    parent = list(range(len(items)))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    owner: dict[RecordRef, int] = {}
    for i, exc in enumerate(items):
        for ref in exc.records:
            if ref in owner:
                union(i, owner[ref])
            else:
                owner[ref] = i
    for i, exc in enumerate(items):
        if exc.loop is not Loop.A:
            continue
        for candidate in residue.candidates_near(exc.records):
            for ref in candidate.members:
                if ref in owner:
                    union(i, owner[ref])
    groups: dict[int, list[ReconException]] = defaultdict(list)
    for i, exc in enumerate(items):
        groups[find(i)].append(exc)
    clusters = [_Cluster(g) for g in groups.values()]
    clusters.sort(key=lambda c: (c.loop.value, c.records[0].kind.value, c.records[0].id))
    return clusters


def _residue_exceptions(
    inputs: ReconInputs, config: MatchConfig, consumed: set[RecordRef]
) -> list[ReconException]:
    out = [
        *LoopA(inputs, config).exceptions(consumed),
        *LoopB(inputs, config).exceptions(consumed),
    ]
    out.sort(key=lambda x: (x.loop.value, x.category.value, x.id))
    return out


def _with_note(cluster: _Cluster, note: str) -> str:
    diagnosis = "; ".join(e.diagnosis for e in cluster.exceptions if e.diagnosis)
    return f"{diagnosis} ({note})" if diagnosis else note


def _outside_cluster(proposal: MatchProposal, cluster: _Cluster, residue: Residue) -> list[str]:
    """Members of `proposal` that don't belong to this case. A Loop A proposal may only use the
    cluster's records and its candidates' records; a Loop B one only the cluster's records (the
    credit and the settlements the matcher found could fit it). So a decision on one case
    can't accept another case's pairing, override the model's veto on it, or show a reviewer
    a settlement the matcher ruled out."""
    if proposal.loop is not cluster.loop:
        return [f"loop {proposal.loop.value} proposal for a loop {cluster.loop.value} case"]
    if proposal.loop is Loop.A:
        allowed = set(cluster.records)
        for c in residue.candidates_near(cluster.records):
            allowed.update(c.members)
        return sorted(r.id for r in proposal.members if r not in allowed)
    return sorted(r.id for r in proposal.members if r not in set(cluster.records))


def _compact(value: JsonValue) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


class _Budget:
    """Model requests left in this run. Every request counts: retries and cache hits too, so a
    run stops at the same place whether or not its replies were cached."""

    def __init__(self, limit: int) -> None:
        self.left = limit
        self.spent = 0

    def spend(self) -> bool:
        if self.left <= 0:
            return False
        self.left -= 1
        self.spent += 1
        return True


class Controller:
    def __init__(
        self,
        inputs: ReconInputs,
        config: MatchConfig,
        client: LLMClient | None,
        policy: AgentPolicy,
    ) -> None:
        self.inputs = inputs
        self.config = config
        self.client = client
        self.policy = policy
        self.available = client is not None
        self.budget = _Budget(policy.max_llm_calls)
        self.budget_exhausted = 0
        self.gate_rejects: dict[str, GateReject] = {}
        stats = client.stats if client is not None else None
        self.start_stats = (
            (stats.fresh, stats.cached, stats.invalid, stats.unavailable)
            if stats is not None
            else (0, 0, 0, 0)
        )

    # -- one cluster ----------------------------------------------------------------------

    def _case_file(self, cluster: _Cluster, tools: Tools) -> dict[str, JsonValue]:
        candidates = tools.residue.candidates_near(cluster.records)
        records: list[JsonValue] = [describe(r, self.inputs) for r in cluster.records[:16]]
        case: dict[str, JsonValue] = {
            "loop": cluster.loop.value,
            "matcher_said": [f"{e.category.value}: {e.diagnosis}" for e in cluster.exceptions],
            "records": records,
        }
        if cluster.loop is Loop.A:
            case["search_candidates"] = [candidate_json(c, tools.residue) for c in candidates]
        return case

    def _deterministic(
        self, cluster: _Cluster, note: str, status: ExceptionStatus
    ) -> AgentDecision:
        return AgentDecision(
            trace_id=cluster.id,
            loop=cluster.loop,
            records=cluster.records,
            categories=cluster.categories,
            status=status,
            diagnosis=_with_note(cluster, note),
            note=note,
        )

    def _needs_model(self, cluster: _Cluster, residue: Residue) -> bool:
        if cluster.loop is Loop.A:
            return bool(residue.candidates_near(cluster.records))
        return ExceptionCategory.BATCHED_CREDIT_AMBIGUOUS in cluster.categories

    def decide(
        self, cluster: _Cluster, tools: Tools, pass_no: int
    ) -> tuple[AgentDecision, MatchProposal | None]:
        """The decision for one cluster, and the proposal to accept if it was auto-resolved."""
        if self.client is None or not self.available:
            return self._deterministic(
                cluster, "agent unavailable", ExceptionStatus.NEEDS_REVIEW
            ), None
        if not self._needs_model(cluster, tools.residue):
            return self._deterministic(
                cluster, "no candidate resolution found", ExceptionStatus.NEEDS_REVIEW
            ), None
        client: LLMClient = self.client

        steps: list[AgentStep] = []
        spent_before = self.budget.spent
        unique_paid = [
            c
            for c in tools.residue.candidates_near(cluster.records)
            if not c.blockers and tools.residue.unique(c) and c.entry.status is LedgerStatus.PAID
        ]
        messages = [
            Message("system", SYSTEM_PROMPT),
            Message("user", "Case file:\n" + _compact(self._case_file(cluster, tools))),
        ]
        turns = tool_calls = 0

        def made(
            status: ExceptionStatus,
            diagnosis: str,
            *,
            proposal: MatchProposal | None = None,
            reasons: tuple[str, ...] = (),
            gate_rejected: bool = False,
            declined: bool = False,
            note: str = "",
        ) -> AgentDecision:
            return AgentDecision(
                trace_id=cluster.id,
                loop=cluster.loop,
                records=cluster.records,
                categories=cluster.categories,
                status=status,
                diagnosis=diagnosis,
                proposal=proposal,
                reasons=reasons,
                asked_model=self.budget.spent > spent_before,
                turns=turns,
                tool_calls=tool_calls,
                gate_rejected=gate_rejected,
                declined_unique=declined,
                pass_no=pass_no,
                note=note,
                steps=tuple(steps),
            )

        while turns < self.policy.max_turns:
            turns += 1
            spent_at_turn = self.budget.spent
            try:
                answer = ask_structured(
                    client, messages, AgentReply, self.policy.max_reply_tokens, self.budget
                )
            except BudgetExhaustedError:
                if self.budget.spent == spent_at_turn:
                    turns -= 1  # no request went out this turn
                self.budget_exhausted += 1
                note = "the agent's request budget for this run was used up"
                return made(ExceptionStatus.UNRESOLVED, _with_note(cluster, note), note=note), None
            except LLMUnavailableError as exc:
                self.available = False
                steps.append(AgentStep(kind="model", detail={"error": str(exc)[:300]}))
                note = "agent unavailable"
                return made(
                    ExceptionStatus.NEEDS_REVIEW, _with_note(cluster, note), note=note
                ), None
            reply = answer.value
            if reply is None:
                steps.append(AgentStep(kind="model", detail={"invalid": list(answer.errors)}))
                note = _with_note(cluster, "agent reply invalid twice")
                return made(ExceptionStatus.NEEDS_REVIEW, note), None
            steps.append(AgentStep(kind="model", detail=reply.model_dump(mode="json")))
            messages.append(Message("assistant", reply.model_dump_json()))

            if reply.action == "call_tool":
                if tool_calls >= self.policy.max_tool_calls:
                    messages.append(
                        Message("user", "Tool budget used up. Answer now: propose or review.")
                    )
                    continue
                tool_calls += 1
                output = tools.call(reply.tool_name, reply.tool_arg)
                steps.append(
                    AgentStep(
                        kind="tool",
                        detail={"name": reply.tool_name, "arg": reply.tool_arg, "result": output},
                    )
                )
                messages.append(Message("user", "Tool result:\n" + _compact(output)))
                continue

            proposal, problem = self._proposal(reply, cluster, tools)
            declined = bool(unique_paid) and reply.action == "needs_review"
            if proposal is None:
                return made(
                    ExceptionStatus.NEEDS_REVIEW,
                    reply.diagnosis or "the agent asked for review",
                    reasons=(problem,) if problem else (),
                    declined=declined,
                ), None

            # Every proposal is gated, a suggestion for review too: a reviewer is never shown
            # a pairing that breaks an invariant.
            verdict = gate.check(proposal, self.inputs, tools.consumed, self.config)
            steps.append(
                AgentStep(
                    kind="gate",
                    detail={
                        "ok": verdict.ok,
                        "delta": verdict.delta,
                        "reasons": list(verdict.reasons),
                    },
                )
            )
            if not verdict.ok or verdict.delta != 0:
                reasons = verdict.reasons or ("delta must be zero to auto-accept",)
                self.gate_rejects.setdefault(
                    proposal.id, GateReject(proposal=proposal, reasons=reasons)
                )
                return made(
                    ExceptionStatus.NEEDS_REVIEW,
                    reply.diagnosis or "the agent's proposal failed the gate",
                    reasons=("gate rejected the agent's proposal: " + "; ".join(reasons),),
                    gate_rejected=True,
                    declined=declined,
                ), None
            if reply.action == "needs_review":
                return made(
                    ExceptionStatus.NEEDS_REVIEW,
                    reply.diagnosis or "the agent asked for review",
                    proposal=proposal,
                    declined=declined,
                ), None

            outcome = judge(proposal, reply.confidence_bps, tools.residue, self.policy)
            steps.append(
                AgentStep(
                    kind="policy", detail={"auto": outcome.auto, "reasons": list(outcome.reasons)}
                )
            )
            if outcome.auto:
                return made(ExceptionStatus.AUTO_RESOLVED, reply.diagnosis, proposal=proposal), (
                    proposal
                )
            return made(
                ExceptionStatus.NEEDS_REVIEW,
                reply.diagnosis,
                proposal=proposal,
                reasons=outcome.reasons,
            ), None

        self.budget_exhausted += 1
        note = f"no answer within {self.policy.max_turns} turns"
        return made(ExceptionStatus.UNRESOLVED, _with_note(cluster, note), note=note), None

    def _proposal(
        self, reply: AgentReply, cluster: _Cluster, tools: Tools
    ) -> tuple[MatchProposal | None, str | None]:
        if not reply.members:
            return None, "no members given" if reply.action == "propose_match" else None
        refs, unknown = tools.parse_ids(reply.members)
        if unknown:
            return None, f"the agent named records that don't exist: {unknown}"
        made = tools.proposal_for(refs)
        if isinstance(made, str):
            return None, made
        outside = _outside_cluster(made, cluster, tools.residue)
        if outside:
            return None, f"the agent named records outside this case: {outside}"
        evidence: dict[str, JsonValue] = {"diagnosis": reply.diagnosis[:600]}
        return made.model_copy(
            update={
                "rule": "agent_residue_pair" if made.loop is Loop.A else "agent_proposal",
                "confidence_bps": reply.confidence_bps,
                "evidence": evidence,
            }
        ), None

    # -- whole run ------------------------------------------------------------------------

    def run(self, result: MatchResult) -> AgentRun:
        consumed: set[RecordRef] = {r for p in result.accepted for r in p.members}
        accepted: list[MatchProposal] = []
        decided: dict[tuple[RecordRef, ...], AgentDecision] = {}
        last: list[tuple[_Cluster, AgentDecision]] = []
        passes = 0
        for pass_no in range(1, self.policy.max_passes + 1):
            passes = pass_no
            residue = Residue(self.inputs, self.config, consumed, self.policy.rules)
            tools = Tools(self.inputs, self.config, consumed, residue)
            last = []
            fresh = 0
            exceptions = _residue_exceptions(self.inputs, self.config, consumed)
            for cluster in _clusters(exceptions, residue):
                signature = (
                    *cluster.records,
                    *sort_refs(
                        r for c in residue.candidates_near(cluster.records) for r in c.members
                    ),
                )
                prior = decided.get(signature)
                if prior is not None:
                    last.append((cluster, prior))
                    continue
                if any(r in consumed for r in cluster.records):
                    # An earlier cluster in this pass took some of these records; the next
                    # pass sees what's left of it.
                    continue
                decision, proposal = self.decide(cluster, tools, pass_no)
                decided[signature] = decision
                last.append((cluster, decision))
                if proposal is not None:
                    accepted.append(proposal)
                    consumed.update(proposal.members)
                    fresh += 1
            if fresh == 0:
                break
        return self._finish(result, consumed, accepted, last, list(decided.values()), passes)

    def _finish(
        self,
        result: MatchResult,
        consumed: set[RecordRef],
        accepted: list[MatchProposal],
        last: Sequence[tuple[_Cluster, AgentDecision]],
        taken: Sequence[AgentDecision],
        passes: int,
    ) -> AgentRun:
        by_record: dict[RecordRef, AgentDecision] = {}
        for cluster, decision in last:
            if decision.status is ExceptionStatus.AUTO_RESOLVED:
                continue
            if not self.available and not decision.asked_model:
                # The model went down during the run: every case it didn't see is marked, not
                # only those that came after the failure, so the marking doesn't depend on order.
                decision = decision.model_copy(update={"note": "agent unavailable"})
            for ref in cluster.records:
                by_record[ref] = decision
        exceptions: list[ReconException] = []
        for exc in _residue_exceptions(self.inputs, self.config, consumed):
            decision = next((by_record[r] for r in exc.records if r in by_record), None)
            if decision is None:
                exceptions.append(exc.model_copy(update={"status": ExceptionStatus.NEEDS_REVIEW}))
                continue
            update: dict[str, object] = {
                "status": decision.status,
                "agent_trace_id": decision.trace_id,
            }
            if decision.note:
                update["diagnosis"] = (
                    f"{exc.diagnosis} ({decision.note})" if exc.diagnosis else decision.note
                )
            elif decision.asked_model and decision.diagnosis:
                update["diagnosis"] = decision.diagnosis
            if decision.proposal is not None and set(decision.proposal.members) & set(exc.records):
                update["proposed_resolution"] = decision.proposal
            exceptions.append(exc.model_copy(update=update))

        all_accepted = sorted(
            [*result.accepted, *accepted], key=lambda p: (p.loop.value, p.stage.value, p.id)
        )
        stages = (*ALL_STAGES, Stage.AGENT)
        funnel = tuple(
            StageCount(
                loop=loop,
                stage=stage,
                matches=sum(1 for p in all_accepted if p.loop is loop and p.stage is stage),
                records=sum(
                    len(p.members) for p in all_accepted if p.loop is loop and p.stage is stage
                ),
            )
            for loop in (Loop.A, Loop.B)
            for stage in stages
        )
        rejects = {r.proposal.id: r for r in result.gate_rejects}
        rejects.update(self.gate_rejects)
        extended = result.model_copy(
            update={
                "base_run_id": result.run_id,
                "accepted": tuple(all_accepted),
                "exceptions": tuple(exceptions),
                "gate_rejects": tuple(rejects[k] for k in sorted(rejects)),
                "funnel": funnel,
            }
        )
        model = self.client.model if self.client is not None else "none"
        material = "|".join(
            (AGENT_VERSION, self.policy.policy_hash(), model, extended.model_dump_json())
        )
        final = extended.model_copy(
            update={"run_id": "run_" + hashlib.sha256(material.encode("utf-8")).hexdigest()[:16]}
        )
        stats = self.client.stats if self.client is not None else None
        usage = (
            LLMUsage(
                model=self.client.model,
                fresh=stats.fresh - self.start_stats[0],
                cached=stats.cached - self.start_stats[1],
                invalid=stats.invalid - self.start_stats[2],
                unavailable=stats.unavailable - self.start_stats[3],
            )
            if self.client is not None and stats is not None
            else None
        )
        # Every decision the model took part in (in any pass), plus the final pass's triage.
        every = {d.trace_id: d for d in taken if d.asked_model}
        for _, d in last:
            every.setdefault(d.trace_id, d)
        return AgentRun(
            agent_version=AGENT_VERSION,
            policy_hash=self.policy.policy_hash(),
            base_run_id=result.run_id,
            result=final,
            decisions=tuple(every[k] for k in sorted(every)),
            accepted=tuple(sorted(accepted, key=lambda p: p.id)),
            gate_rejects=tuple(self.gate_rejects[k] for k in sorted(self.gate_rejects)),
            llm=usage,
            available=self.available,
            budget_exhausted=self.budget_exhausted,
            passes=passes,
        )


def run_agent(
    inputs: ReconInputs,
    result: MatchResult,
    client: LLMClient | None,
    config: MatchConfig | None = None,
    policy: AgentPolicy | None = None,
) -> AgentRun:
    """Run the controller agent over `result`'s residue. `client=None` runs triage only (no
    model): every cluster goes to review."""
    return Controller(inputs, config or MatchConfig(), client, policy or AgentPolicy()).run(result)
