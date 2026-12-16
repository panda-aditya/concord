"""Audit log: the hash chain, the append-only store, recording a run, and replay."""

import hashlib
import itertools
import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from concord.agent import AgentPolicy, run_agent
from concord.audit import (
    INPUT_FILES,
    AgentSettings,
    Entry,
    chain,
    event_hash,
    record_review,
    record_run,
    replay,
    verify,
    verify_run,
)
from concord.cli import main
from concord.llm import LLMClient, LLMRequest
from concord.llm.testing import DownProvider, ScriptedProvider
from concord.match import MatchConfig, inputs_from_texts, run_matcher
from concord.models import Actor, AuditEvent
from concord.store import SqliteStore
from concord.store.sqlite import canonical_json
from concord.synth import generate, preset_config
from concord.synth.writer import dataset_texts

FIXTURE = Path(__file__).parent.parent / "fixtures" / "synth" / "hard-s0-n60"
WHEN = datetime(2026, 12, 16, 18, 0, tzinfo=UTC)


def _texts(directory: Path = FIXTURE) -> dict[str, str]:
    return {name: directory.joinpath(name).read_text(encoding="utf-8") for name in INPUT_FILES}


def _entries(n: int) -> list[Entry]:
    return [Entry(Actor.SYSTEM, "step", {"i": i, "amount": 100 * i}) for i in range(n)]


# -- the chain -----------------------------------------------------------------------------


def test_an_intact_chain_verifies() -> None:
    events = chain("run_x", _entries(5), WHEN)
    assert verify(events) == []
    assert [e.seq for e in events] == [0, 1, 2, 3, 4]
    assert events[0].prev_hash == "0" * 64
    assert all(b.prev_hash == a.hash for a, b in itertools.pairwise(events))


def test_the_hash_covers_previous_hash_and_canonical_event() -> None:
    (event,) = chain("run_x", [Entry(Actor.HUMAN, "review_decision", {"b": 1, "a": "é"})], WHEN)
    body = {
        "seq": 0,
        "ts": WHEN.isoformat(),
        "run_id": "run_x",
        "actor": "human",
        "action": "review_decision",
        "payload": {"a": "é", "b": 1},
    }
    expected = hashlib.sha256(("0" * 64 + canonical_json(body)).encode("utf-8")).hexdigest()
    assert event.hash == expected
    assert event_hash("0" * 64, 0, WHEN, "run_x", Actor.HUMAN, "review_decision", event.payload)


def _tampered(event: AuditEvent, how: str) -> AuditEvent:
    if how == "payload":
        return event.model_copy(update={"payload": {**event.payload, "amount": -1}})
    if how == "action":
        return event.model_copy(update={"action": event.action + "!"})
    if how == "actor":
        return event.model_copy(update={"actor": Actor.HUMAN})
    return event.model_copy(update={"ts": event.ts.replace(year=2025)})


@settings(max_examples=60, suppress_health_check=[HealthCheck.too_slow])
@given(
    n=st.integers(min_value=1, max_value=12),
    data=st.data(),
    how=st.sampled_from(["payload", "action", "actor", "ts"]),
)
def test_tampering_with_any_one_event_is_detected(n: int, data: st.DataObject, how: str) -> None:
    events = chain("run_x", _entries(n), WHEN)
    i = data.draw(st.integers(min_value=0, max_value=n - 1))
    events[i] = _tampered(events[i], how)
    problems = verify(events)
    assert problems
    assert problems[0].startswith(f"event {i} ")


def test_removing_inserting_or_reordering_events_is_detected() -> None:
    events = chain("run_x", _entries(4), WHEN)
    assert verify([events[0], events[2], events[3]])
    assert verify([events[0], events[2], events[1], events[3]])
    forged = chain("run_x", [Entry(Actor.SYSTEM, "step", {"i": 99})], WHEN, after=events[1])
    assert verify([events[0], events[1], forged[0], events[2], events[3]])


# -- the store -----------------------------------------------------------------------------


def test_the_store_is_append_only(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    events = chain("run_x", _entries(3), WHEN)
    store.append_events(events)
    assert verify(store.events("run_x")) == []
    with sqlite3.connect(tmp_path / "runs.db") as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE audit_events SET action = 'x' WHERE seq = 1")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM audit_events WHERE seq = 2")
    # A chain only grows at its end.
    with pytest.raises(ValueError, match="doesn't follow"):
        store.append_events(events[1:2])
    stray = chain("run_x", _entries(1), WHEN, after=events[0])
    with pytest.raises(ValueError, match="doesn't follow"):
        store.append_events(stray)
    store.append_events(chain("run_x", _entries(1), WHEN, after=events[-1]))
    assert len(store.events("run_x")) == 4


def test_a_version_1_store_is_upgraded(tmp_path: Path) -> None:
    path = tmp_path / "old.db"
    with sqlite3.connect(path) as db:
        db.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('schema_version', '1');"
            "CREATE TABLE runs (run_id TEXT PRIMARY KEY, matcher_version TEXT NOT NULL, "
            "code_version TEXT NOT NULL, config_hash TEXT NOT NULL, "
            "inputs_fingerprint TEXT NOT NULL, label TEXT NOT NULL, result_json TEXT NOT NULL);"
        )
    store = SqliteStore(path)
    store.append_events(chain("run_x", _entries(1), WHEN))
    assert store.put_blob(b"abc") == store.put_blob(b"abc")
    with sqlite3.connect(path) as db:
        (version,) = db.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
    assert version == "2"


def test_a_blob_that_was_changed_is_refused(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    digest = store.put_blob(b"ledger")
    with sqlite3.connect(tmp_path / "runs.db") as db:
        db.execute("UPDATE blobs SET content = ? WHERE sha256 = ?", (b"forged", digest))
    with pytest.raises(ValueError, match="doesn't match its hash"):
        store.get_blob(digest)


# -- recording and replay ------------------------------------------------------------------


def _record_matcher_run(store: SqliteStore) -> str:
    texts = _texts()
    config = MatchConfig()
    matched = run_matcher(inputs_from_texts(*(texts[n] for n in INPUT_FILES)), config)
    return record_run(store, texts, config, matched, label="fixture", now=WHEN).run_id


def test_a_matcher_run_replays_byte_identical(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_matcher_run(store)
    events = store.events(run_id)
    assert events[0].action == "run_started"
    assert events[-1].action == "run_finished"
    actions = {e.action for e in events}
    assert {"match_accepted", "exception_raised"} <= actions
    report = replay(store, run_id)
    assert report.ok, report.problems
    assert report.compared == len(events)


def test_recording_is_deterministic_and_idempotent(tmp_path: Path) -> None:
    a, b = SqliteStore(tmp_path / "a.db"), SqliteStore(tmp_path / "b.db")
    run_a, run_b = _record_matcher_run(a), _record_matcher_run(b)
    assert run_a == run_b
    assert [e.hash for e in a.events(run_a)] == [e.hash for e in b.events(run_b)]
    _record_matcher_run(a)
    assert len(a.events(run_a)) == len(b.events(run_b))


def _oracle(request: LLMRequest) -> str:
    """Proposes a candidate the case file says is unique; otherwise asks for review."""
    case = json.loads(request.messages[1].content.removeprefix("Case file:\n"))
    for c in case.get("search_candidates", []):
        if c["only_candidate_on_both_sides"] and not c["blocked_from_auto_resolution"]:
            reply = {"action": "propose_match", "members": c["members"], "confidence_bps": 9_500}
            return json.dumps(reply)
    return json.dumps({"action": "needs_review", "diagnosis": "nothing unique"})


@pytest.fixture(scope="module")
def hard_texts() -> dict[str, str]:
    return dataset_texts(generate(preset_config("hard", 200), 0))


def _record_agent_run(store: SqliteStore, texts: dict[str, str], client: LLMClient) -> str:
    config = MatchConfig()
    recon = inputs_from_texts(*(texts[n] for n in INPUT_FILES))
    matched = run_matcher(recon, config)
    policy = AgentPolicy()
    agent = run_agent(recon, matched, client, config, policy)
    provider = client.provider
    settings = AgentSettings(provider.name, provider.model, {}, policy)
    final = record_run(store, texts, config, matched, agent, settings, client.transcript, now=WHEN)
    return final.run_id


def test_an_agent_run_replays_from_the_log_alone(
    tmp_path: Path, hard_texts: dict[str, str]
) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    scripted = ScriptedProvider(_oracle)
    run_id = _record_agent_run(store, hard_texts, LLMClient(scripted))
    events = store.events(run_id)
    exchanges = [e for e in events if e.action == "llm_exchange"]
    assert len(exchanges) == len(scripted.requests) > 0
    assert any(e.actor is Actor.AGENT and e.action == "match_accepted" for e in events)
    calls = len(scripted.requests)
    report = replay(store, run_id)
    assert report.ok, report.problems
    assert len(scripted.requests) == calls, "replay never asks the model"


def test_a_model_down_run_replays(tmp_path: Path, hard_texts: dict[str, str]) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_agent_run(store, hard_texts, LLMClient(DownProvider()))
    (exchange,) = [e for e in store.events(run_id) if e.action == "llm_exchange"]
    assert exchange.payload["reply"] is None
    assert replay(store, run_id).ok


def _rewrite(path: Path, run_id: str, seq: int, payload: dict[str, object]) -> None:
    """Forge one event's payload and recompute the whole chain after it, as someone with
    write access to the file could."""
    store = SqliteStore(path)
    events = store.events(run_id)
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER audit_events_no_update")
        prev = events[seq - 1].hash if seq else "0" * 64
        for e in events[seq:]:
            body = payload if e.seq == seq else e.payload
            digest = event_hash(prev, e.seq, e.ts, run_id, e.actor, e.action, body)  # type: ignore[arg-type]
            db.execute(
                "UPDATE audit_events SET payload_json = ?, prev_hash = ?, hash = ? "
                "WHERE run_id = ? AND seq = ?",
                (canonical_json(body), prev, digest, run_id, e.seq),
            )
            prev = digest


def test_replay_catches_a_forged_reply_even_with_a_recomputed_chain(
    tmp_path: Path, hard_texts: dict[str, str]
) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_agent_run(store, hard_texts, LLMClient(ScriptedProvider(_oracle)))
    events = store.events(run_id)
    first = next(e for e in events if e.action == "llm_exchange")
    review = json.dumps({"action": "needs_review", "diagnosis": "forged"})
    _rewrite(tmp_path / "runs.db", run_id, first.seq, {**first.payload, "reply": review})
    assert verify_run(store, run_id).ok, "the chain itself was recomputed"
    report = replay(store, run_id)
    assert not report.ok
    assert any("differs" in p or "byte-identical" in p for p in report.problems)


def test_a_human_review_extends_the_chain(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_matcher_run(store)
    exception_id = store.load_run(run_id).exceptions[0].id
    record_review(store, run_id, exception_id, "accept", reviewer="adi", note="ok", now=WHEN)
    last = store.events(run_id)[-1]
    assert (last.actor, last.action) == (Actor.HUMAN, "review_decision")
    assert last.payload["exception_id"] == exception_id
    assert verify_run(store, run_id).ok
    assert replay(store, run_id).ok
    with pytest.raises(KeyError):
        record_review(store, run_id, "no-such-exception", "reject", reviewer="adi")
    with pytest.raises(ValueError, match="accept or reject"):
        record_review(store, run_id, exception_id, "approve", reviewer="adi")


def test_cli_match_replay_verify_and_tamper(tmp_path: Path) -> None:
    db = tmp_path / "runs.db"
    assert main(["match", str(FIXTURE), "--db", str(db), "--llm-down"]) == 0
    (run_id,) = SqliteStore(db).audited_runs()
    assert main(["replay", run_id, "--db", str(db)]) == 0
    assert main(["verify", run_id, "--db", str(db)]) == 0
    with sqlite3.connect(db) as conn:
        conn.execute("DROP TRIGGER audit_events_no_update")
        conn.execute(
            "UPDATE audit_events SET payload_json = replace(payload_json, '1', '2') "
            "WHERE run_id = ? AND seq = 3",
            (run_id,),
        )
    assert main(["verify", run_id, "--db", str(db)]) == 1
    assert main(["replay", run_id, "--db", str(db)]) == 1
