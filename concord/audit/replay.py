"""Replay: rebuild a recorded run from its log and check it comes out byte-identical.

Replay reads only the results store:

1. It verifies the run's hash chain.
2. It reads the inputs back from their blobs (checked against the hashes in `run_started`), and
   the match config and agent policy from `run_started`.
3. It reruns the matcher and, if the run had one, the agent. The agent's model is a provider
   that answers each request from the `llm_exchange` events: the logged reply, or the logged
   failure. A request the log doesn't have counts as the model being down, so the rebuilt run
   diverges and replay says where.
4. It rebuilds the run's events and compares them with the logged ones, event by event
   (actor, action and canonical payload; the timestamp is when the run was recorded, so it
   isn't compared), and compares the rebuilt result's JSON with the stored result, byte for
   byte.

Human review decisions after `run_finished` are covered by the chain check only: they are not
something a rerun produces.
"""

from collections import defaultdict, deque
from collections.abc import Mapping
from dataclasses import dataclass, field

from concord.agent import AgentPolicy, run_agent
from concord.audit.chain import verify
from concord.audit.record import INPUT_FILES, AgentSettings, run_entries, sha256_text
from concord.llm import Exchange, LLMClient, LLMRequest, LLMUnavailableError
from concord.match import inputs_from_texts, run_matcher
from concord.match.config import MatchConfig
from concord.models import AuditEvent
from concord.store.sqlite import SqliteStore, canonical_json


@dataclass
class LoggedReplies:
    """A provider that answers from a run's logged model exchanges, by request hash. It has the
    recorded provider's name, model and settings, so requests hash the same."""

    name: str
    model: str
    settings: dict[str, object]
    answers: Mapping[str, deque[Exchange]]
    missing: list[str] = field(default_factory=list[str])

    def complete(self, request: LLMRequest) -> str:
        key = request.key(self.name, self.model, self.settings)
        queue = self.answers.get(key)
        if not queue:
            self.missing.append(key)
            raise LLMUnavailableError(f"request {key[:12]} is not in the audit log")
        exchange = queue.popleft()
        if exchange.reply is None:
            raise LLMUnavailableError(exchange.error or "the logged request failed")
        return exchange.reply


@dataclass(frozen=True)
class ReplayReport:
    run_id: str
    ok: bool
    problems: tuple[str, ...]
    events: int
    """Events in the log, review decisions included."""
    compared: int
    """Events rebuilt and compared."""


def _report(
    run_id: str, events: list[AuditEvent], problems: list[str], compared: int = 0
) -> ReplayReport:
    return ReplayReport(run_id, not problems, tuple(problems), len(events), compared)


def verify_run(store: SqliteStore, run_id: str) -> ReplayReport:
    """Check a run's hash chain only."""
    events = store.events(run_id)
    problems = verify(events) if events else [f"run {run_id} has no audit log"]
    return _report(run_id, events, problems)


def replay(store: SqliteStore, run_id: str) -> ReplayReport:
    events = store.events(run_id)
    if not events:
        return _report(run_id, events, [f"run {run_id} has no audit log"])
    problems = verify(events)
    if problems:
        return _report(run_id, events, problems)
    started = events[0]
    if started.action != "run_started":
        return _report(run_id, events, ["the log doesn't start with run_started"])
    ends = [i for i, e in enumerate(events) if e.action == "run_finished"]
    if not ends:
        return _report(run_id, events, ["the log has no run_finished event"])
    logged = events[: ends[0] + 1]
    payload = started.payload

    try:
        texts = _inputs(store, payload)
        config = MatchConfig.model_validate(payload["config"])
    except (KeyError, ValueError, TypeError) as exc:
        return _report(run_id, events, [f"can't read the run's inputs or config: {exc}"])
    if config.config_hash() != payload.get("config_hash"):
        return _report(run_id, events, ["the logged config doesn't match its hash"])

    recon = inputs_from_texts(*(texts[name] for name in INPUT_FILES))
    matched = run_matcher(recon, config)
    agent_payload = payload.get("agent")
    agent = None
    setup = None
    transcript: list[Exchange] = []
    if isinstance(agent_payload, dict):
        settings = agent_payload.get("settings")
        policy = AgentPolicy.model_validate(agent_payload["policy"])
        answers: dict[str, deque[Exchange]] = defaultdict(deque)
        for e in logged:
            if e.action == "llm_exchange":
                p = e.payload
                answers[str(p["request_sha256"])].append(
                    Exchange(
                        str(p["request_sha256"]),
                        p["reply"] if isinstance(p["reply"], str) else None,
                        p["error"] if isinstance(p["error"], str) else None,
                    )
                )
        provider = LoggedReplies(
            name=str(agent_payload["provider"]),
            model=str(agent_payload["model"]),
            settings=dict(settings) if isinstance(settings, dict) else {},
            answers=answers,
        )
        client = LLMClient(provider)
        agent = run_agent(recon, matched, client, config, policy)
        transcript = client.transcript
        setup = AgentSettings(provider.name, provider.model, provider.settings, policy)
        if provider.missing:
            problems.append(
                f"{len(provider.missing)} model request(s) the log has no reply for, "
                f"first {provider.missing[0][:12]}"
            )
    final = agent.result if agent is not None else matched

    if final.code_version != payload.get("code_version"):
        problems.append(
            f"recorded with concord {payload.get('code_version')}, replayed with "
            f"{final.code_version}"
        )
    rebuilt = run_entries(texts, config, matched, agent, setup, transcript)
    for i, (want, got) in enumerate(zip(logged, rebuilt, strict=False)):
        if (want.actor, want.action) != (got.actor, got.action) or canonical_json(
            want.payload
        ) != canonical_json(got.payload):
            problems.append(
                f"event {i} differs: logged {want.actor.value} {want.action}, "
                f"replay produced {got.actor.value} {got.action}"
            )
            break
    if len(rebuilt) != len(logged):
        problems.append(f"the log has {len(logged)} run events, replay produced {len(rebuilt)}")
    try:
        stored = store.result_json(run_id)
    except KeyError:
        problems.append(f"run {run_id} has no stored result")
    else:
        if final.model_dump_json() != stored:
            problems.append("the rebuilt result is not byte-identical to the stored result")
    return _report(run_id, events, problems, len(rebuilt))


def _inputs(store: SqliteStore, payload: Mapping[str, object]) -> dict[str, str]:
    hashes = payload["inputs"]
    if not isinstance(hashes, dict):
        raise ValueError("run_started has no input hashes")
    texts: dict[str, str] = {}
    for name in INPUT_FILES:
        digest = str(hashes[name])  # pyright: ignore[reportUnknownArgumentType]
        text = store.get_blob(digest).decode("utf-8")
        if sha256_text(text) != digest:
            raise ValueError(f"{name} doesn't match its logged hash")
        texts[name] = text
    return texts
