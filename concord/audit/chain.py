"""The hash chain: each event's hash covers the previous event's hash and the event itself.

`hash = sha256(prev_hash + canonical_json(event))`, where the event is its sequence number,
time, run id, actor, action and payload. The first event of a run follows `GENESIS`. Changing,
removing, inserting or reordering any event breaks every hash from that point on, so
`verify` names the first event that no longer fits.
"""

import hashlib
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import JsonValue

from concord.models import Actor, AuditEvent
from concord.store.sqlite import GENESIS, canonical_json

__all__ = ["GENESIS", "Entry", "chain", "event_hash", "structure", "verify"]


@dataclass(frozen=True)
class Entry:
    """An event before it is chained: who did what, with what details."""

    actor: Actor
    action: str
    payload: dict[str, JsonValue]


def event_hash(
    prev_hash: str,
    seq: int,
    ts: datetime,
    run_id: str,
    actor: Actor,
    action: str,
    payload: dict[str, JsonValue],
) -> str:
    body: dict[str, JsonValue] = {
        "seq": seq,
        "ts": ts.isoformat(),
        "run_id": run_id,
        "actor": actor.value,
        "action": action,
        "payload": payload,
    }
    return hashlib.sha256((prev_hash + canonical_json(body)).encode("utf-8")).hexdigest()


def chain(
    run_id: str, entries: Sequence[Entry], ts: datetime, after: AuditEvent | None = None
) -> list[AuditEvent]:
    """Chain `entries` onto the end of a run's log (`after` is its last event, None for a new
    run). Every event gets the same time `ts`: the moment they were recorded, kept in UTC (the
    form it is stored and read back in, so the hash stays the same)."""
    if ts.tzinfo is None:
        raise ValueError("audit timestamps need a time zone")
    ts = ts.astimezone(UTC)
    events: list[AuditEvent] = []
    prev = after.hash if after is not None else GENESIS
    seq = after.seq + 1 if after is not None else 0
    for entry in entries:
        digest = event_hash(prev, seq, ts, run_id, entry.actor, entry.action, entry.payload)
        events.append(
            AuditEvent(
                seq=seq,
                ts=ts,
                run_id=run_id,
                actor=entry.actor,
                action=entry.action,
                payload=entry.payload,
                prev_hash=prev,
                hash=digest,
            )
        )
        prev, seq = digest, seq + 1
    return events


def verify(events: Sequence[AuditEvent]) -> list[str]:
    """Problems with a run's chain, first one first; empty if it is intact."""
    problems: list[str] = []
    prev = GENESIS
    for expected_seq, event in enumerate(events):
        where = f"event {event.seq} ({event.action})"
        if event.seq != expected_seq:
            problems.append(f"{where}: expected sequence number {expected_seq}")
        if event.prev_hash != prev:
            problems.append(f"{where}: doesn't follow the event before it")
        digest = event_hash(
            event.prev_hash,
            event.seq,
            event.ts,
            event.run_id,
            event.actor,
            event.action,
            event.payload,
        )
        if digest != event.hash:
            problems.append(f"{where}: content doesn't match its hash (changed after recording)")
        prev = event.hash
    return problems


def structure(events: Sequence[AuditEvent], exception_ids: Collection[str]) -> list[str]:
    """Problems with the shape of a run's log, which the chain alone can't show: it starts with
    `run_started`, has exactly one `run_finished`, and after that only human review decisions
    on exceptions the run raised (`exception_ids`). A log cut short before `run_finished`, or
    with anything but reviews appended after it, fails here."""
    if not events:
        return ["the log is empty"]
    problems: list[str] = []
    if events[0].action != "run_started":
        problems.append("the log doesn't start with run_started")
    ends = [i for i, e in enumerate(events) if e.action == "run_finished"]
    if not ends:
        return [*problems, "the log has no run_finished event (cut short?)"]
    if len(ends) > 1:
        problems.append(f"the log has {len(ends)} run_finished events")
    for event in events[ends[0] + 1 :]:
        where = f"event {event.seq} ({event.action})"
        if (event.actor, event.action) != (Actor.HUMAN, "review_decision"):
            problems.append(f"{where}: only review decisions may follow run_finished")
            continue
        p = event.payload
        exception_id, reviewer = p.get("exception_id"), p.get("reviewer")
        if not isinstance(exception_id, str) or exception_id not in exception_ids:
            problems.append(f"{where}: reviews an exception the run didn't raise")
        if p.get("decision") not in ("accept", "reject"):
            problems.append(f"{where}: the decision is neither accept nor reject")
        if not isinstance(reviewer, str) or not reviewer.strip():
            problems.append(f"{where}: names no reviewer")
        if not isinstance(p.get("note", ""), str):
            problems.append(f"{where}: the note is not text")
    return problems
