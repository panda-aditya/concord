"""What a run writes to the audit log, and writing it.

A run's events, in order:

1. `run_started` (system): versions, the match config, the inputs (their SHA-256; the files
   themselves are stored as blobs), and the agent's provider, model, settings and policy.
2. `match_accepted` (stage): each match the deterministic stages accepted.
3. `gate_rejected` (system): each matcher proposal the gate blocked.
4. With the agent:
   - `llm_exchange` (agent): each model request's hash and the reply (or why there was none),
     in the order they were made, cached or not;
   - `agent_decision` (agent): each case and what happened to it, with every step (model
     reply, tool call and result, gate verdict, policy verdict);
   - `match_accepted` (agent): each match the agent auto-resolved;
   - `gate_rejected` (agent): each agent proposal the gate blocked.
5. `exception_raised` (system): each exception left, with its status and diagnosis.
6. `run_finished` (system): the SHA-256 of the result, and its counts.

Human review decisions are appended after `run_finished` (`review_decision`, actor human).
Nothing here reads the wall clock except the one timestamp the events are stamped with, so the
same run always produces the same events, which is what replay checks.
"""

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import JsonValue

from concord.agent import AGENT_VERSION, AgentPolicy, AgentRun
from concord.audit.chain import Entry, chain
from concord.llm import Exchange
from concord.match.config import MatchConfig
from concord.match.pipeline import MatchResult
from concord.models import Actor, AuditEvent
from concord.store.sqlite import SqliteStore, canonical_json

INPUT_FILES = ("ledger.csv", "recon.json", "bank.csv")
"""The dataset files a run reads, in the order `inputs_from_texts` takes them."""


NO_MODEL = "none"
"""The provider name recorded when the agent ran without a model (triage only)."""


@dataclass(frozen=True)
class AgentSettings:
    """How the agent was configured, as replay needs it: the provider's name, model and
    settings (they key the model's replies) and the policy. A provider of `NO_MODEL` means the
    agent ran without a model: every case went to review."""

    provider: str
    model: str
    settings: Mapping[str, object]
    policy: AgentPolicy

    def payload(self) -> dict[str, JsonValue]:
        return {
            "provider": self.provider,
            "model": self.model,
            "settings": {k: _json(v) for k, v in sorted(self.settings.items())},
            "agent_version": AGENT_VERSION,
            "policy": self.policy.model_dump(mode="json"),
            "policy_hash": self.policy.policy_hash(),
        }


def _json(value: object) -> JsonValue:
    if value is None or isinstance(value, str | int | bool):
        return value
    raise TypeError(f"provider setting {value!r} is not a JSON string, integer or boolean")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def result_sha256(result: MatchResult) -> str:
    return sha256_text(result.model_dump_json())


def first_difference(logged: Sequence[AuditEvent], rebuilt: Sequence[Entry]) -> str | None:
    """Where a run's logged events and a rebuilt list of them first differ (actor, action and
    canonical payload; timestamps aren't compared), or None if they are the same."""
    for i, (want, got) in enumerate(zip(logged, rebuilt, strict=False)):
        if (want.actor, want.action) != (got.actor, got.action) or canonical_json(
            want.payload
        ) != canonical_json(got.payload):
            return (
                f"event {i} differs: logged {want.actor.value} {want.action}, "
                f"rebuilt {got.actor.value} {got.action}"
            )
    if len(logged) != len(rebuilt):
        return f"the log has {len(logged)} run events, the rebuilt run has {len(rebuilt)}"
    return None


def run_entries(
    texts: Mapping[str, str],
    config: MatchConfig,
    matched: MatchResult,
    agent: AgentRun | None = None,
    setup: AgentSettings | None = None,
    transcript: Sequence[Exchange] = (),
) -> list[Entry]:
    """The events for one run, before chaining. `matched` is the matcher's result; with the
    agent, `agent.result` is the final one."""
    final = agent.result if agent is not None else matched
    started: dict[str, JsonValue] = {
        "run_id": final.run_id,
        "base_run_id": final.base_run_id,
        "matcher_version": final.matcher_version,
        "code_version": final.code_version,
        "config": config.model_dump(mode="json"),
        "config_hash": config.config_hash(),
        "inputs_fingerprint": final.inputs_fingerprint,
        "inputs": {name: sha256_text(texts[name]) for name in INPUT_FILES},
        "agent": setup.payload() if setup is not None else None,
    }
    entries = [Entry(Actor.SYSTEM, "run_started", started)]
    entries += [
        Entry(Actor.STAGE, "match_accepted", p.model_dump(mode="json")) for p in matched.accepted
    ]
    entries += [
        Entry(Actor.SYSTEM, "gate_rejected", r.model_dump(mode="json"))
        for r in matched.gate_rejects
    ]
    if agent is not None:
        entries += [
            Entry(
                Actor.AGENT,
                "llm_exchange",
                {"request_sha256": x.key, "reply": x.reply, "error": x.error},
            )
            for x in transcript
        ]
        entries += [
            Entry(Actor.AGENT, "agent_decision", d.model_dump(mode="json")) for d in agent.decisions
        ]
        entries += [
            Entry(Actor.AGENT, "match_accepted", p.model_dump(mode="json")) for p in agent.accepted
        ]
        entries += [
            Entry(Actor.AGENT, "gate_rejected", r.model_dump(mode="json"))
            for r in agent.gate_rejects
        ]
    entries += [
        Entry(Actor.SYSTEM, "exception_raised", x.model_dump(mode="json")) for x in final.exceptions
    ]
    entries.append(
        Entry(
            Actor.SYSTEM,
            "run_finished",
            {
                "result_sha256": result_sha256(final),
                "accepted": len(final.accepted),
                "exceptions": len(final.exceptions),
                "gate_rejects": len(final.gate_rejects),
            },
        )
    )
    return entries


def record_run(
    store: SqliteStore,
    texts: Mapping[str, str],
    config: MatchConfig,
    matched: MatchResult,
    agent: AgentRun | None = None,
    setup: AgentSettings | None = None,
    transcript: Sequence[Exchange] = (),
    label: str = "",
    now: datetime | None = None,
) -> MatchResult:
    """Store the run's inputs, its result and its audit log; the result and the log are
    written together. Recording the same run again is a no-op. Raises ValueError if the run is
    already recorded with a different log: the same result from inputs that differ only in
    form (a reformatted file parses to the same records), or from another agent setup."""
    if agent is not None and setup is None:
        raise ValueError("an agent run needs its AgentSettings (NO_MODEL if it had no model)")
    final = agent.result if agent is not None else matched
    entries = run_entries(texts, config, matched, agent, setup, transcript)
    ts = now or datetime.now(UTC)
    difference: list[str] = []

    def same(existing: list[AuditEvent]) -> bool:
        end = next(
            (i for i, e in enumerate(existing) if e.action == "run_finished"), len(existing) - 1
        )
        found = first_difference(existing[: end + 1], entries)
        if found is not None:
            difference.append(found)
        return found is None

    try:
        store.record(
            final,
            label,
            lambda _last: chain(final.run_id, entries, ts),
            blobs=[texts[name].encode("utf-8") for name in INPUT_FILES],
            same=same,
        )
    except ValueError as exc:
        if not difference:
            raise
        raise ValueError(
            f"run {final.run_id} is already recorded with a different audit log "
            f"({difference[0]}); its inputs or agent setup differ from this recording's"
        ) from exc
    return final


def record_review(
    store: SqliteStore,
    run_id: str,
    exception_id: str,
    decision: str,
    reviewer: str,
    note: str = "",
    now: datetime | None = None,
) -> None:
    """Append a human review decision to a recorded run. Writes an event only: nothing moves."""
    if decision not in ("accept", "reject"):
        raise ValueError("decision must be accept or reject")
    if not reviewer.strip():
        raise ValueError("a review needs a reviewer")
    result = store.load_run(run_id)
    if exception_id not in {x.id for x in result.exceptions}:
        raise KeyError(f"run {run_id} has no exception {exception_id}")
    entry = Entry(
        Actor.HUMAN,
        "review_decision",
        {"exception_id": exception_id, "decision": decision, "reviewer": reviewer, "note": note},
    )
    ts = now or datetime.now(UTC)

    def build(last: AuditEvent | None) -> list[AuditEvent]:
        if last is None:
            raise KeyError(f"run {run_id} has no audit log")
        return chain(run_id, [entry], ts, after=last)

    store.append_events(run_id, build)
