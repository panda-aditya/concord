"""The hash chain: each event's hash covers the previous event's hash and the event itself.

`hash = sha256(prev_hash + canonical_json(event))`, where the event is its sequence number,
time, run id, actor, action and payload. The first event of a run follows `GENESIS`. Changing,
removing, inserting or reordering any event breaks every hash from that point on, so
`verify` names the first event that no longer fits.
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from pydantic import JsonValue

from concord.models import Actor, AuditEvent
from concord.store.sqlite import canonical_json

GENESIS = "0" * 64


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
    run). Every event gets the same time `ts`: the moment they were recorded."""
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
