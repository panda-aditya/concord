"""Audit log: the hash chain, the append-only store, recording a run, and replay."""

import hashlib
import itertools
import json
import sqlite3
import threading
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from concord.agent import AgentPolicy, run_agent
from concord.audit import (
    INPUT_FILES,
    NO_MODEL,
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
from concord.llm import LLMClient, LLMRequest, LLMUnavailableError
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


def _append(store: SqliteStore, events: list[AuditEvent]) -> None:
    store.append_events(events[0].run_id, lambda _last: events)


def _raw(path: Path, sql: str, *params: object) -> None:
    """Write to the store file directly, going around the store and its triggers, as someone
    with write access to the file could."""
    with sqlite3.connect(path) as db:
        for trigger in ("no_update", "no_delete", "append_only"):
            db.execute(f"DROP TRIGGER IF EXISTS audit_events_{trigger}")
        db.execute(sql, params)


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
    _append(store, events)
    assert verify(store.events("run_x")) == []
    with sqlite3.connect(tmp_path / "runs.db") as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE audit_events SET action = 'x' WHERE seq = 1")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM audit_events WHERE seq = 2")
    # A chain only grows at its end.
    with pytest.raises(ValueError, match="doesn't follow"):
        _append(store, events[1:2])
    stray = chain("run_x", _entries(1), WHEN, after=events[0])
    with pytest.raises(ValueError, match="doesn't follow"):
        _append(store, stray)
    store.append_events("run_x", lambda last: chain("run_x", _entries(1), WHEN, after=last))
    assert len(store.events("run_x")) == 4


def test_the_table_refuses_writes_that_go_around_the_store(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    store = SqliteStore(path)
    events = chain("run_x", _entries(3), WHEN)
    _append(store, events)
    last = events[-1]
    row = (
        "run_x",
        last.seq,
        last.ts.isoformat(),
        "system",
        "step",
        "{}",
        last.prev_hash,
        last.hash,
    )
    with sqlite3.connect(path) as db:
        # REPLACE deletes the conflicting row without firing the delete trigger.
        with pytest.raises(sqlite3.IntegrityError, match="only be added at the end"):
            db.execute("INSERT OR REPLACE INTO audit_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)", row)
        gap = ("run_x", 5, *row[2:6], last.hash, "f" * 64)
        with pytest.raises(sqlite3.IntegrityError, match="only be added at the end"):
            db.execute("INSERT INTO audit_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)", gap)
        wrong_prev = ("run_x", 3, *row[2:6], "e" * 64, "f" * 64)
        with pytest.raises(sqlite3.IntegrityError, match="only be added at the end"):
            db.execute("INSERT INTO audit_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)", wrong_prev)
    # A fractional sequence number would sort in place and read back as an integer.
    with pytest.raises(sqlite3.Error):
        _raw(path, "UPDATE audit_events SET seq = 1.5 WHERE seq = 1")
    assert verify_run(store, "run_x").events == 3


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
    _append(store, chain("run_x", _entries(1), WHEN))
    assert store.put_blob(b"abc") == store.put_blob(b"abc")
    with sqlite3.connect(path) as db:
        (version,) = db.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert version == "3"
    assert {"audit_events", "blobs", "run_extras"} <= tables


def test_a_schema_version_in_another_form_is_refused_not_looped_on(tmp_path: Path) -> None:
    path = tmp_path / "odd.db"
    with sqlite3.connect(path) as db:
        db.executescript(
            "CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);"
            "INSERT INTO meta VALUES ('schema_version', '01');"
        )
    with pytest.raises(ValueError, match="schema version 01"):
        SqliteStore(path)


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


# -- review findings -----------------------------------------------------------------------


def test_events_after_run_finished_must_be_reviews(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_matcher_run(store)
    accepted = next(e for e in store.events(run_id) if e.action == "match_accepted")
    extra = Entry(Actor.STAGE, "match_accepted", accepted.payload)
    store.append_events(run_id, lambda last: chain(run_id, [extra], WHEN, after=last))
    for report in (verify_run(store, run_id), replay(store, run_id)):
        assert not report.ok
        assert any("only review decisions may follow" in p for p in report.problems)


def test_a_review_of_an_exception_the_run_did_not_raise_is_flagged(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_matcher_run(store)
    review = Entry(Actor.HUMAN, "review_decision", {"exception_id": "x_nope", "decision": "accept"})
    store.append_events(run_id, lambda last: chain(run_id, [review], WHEN, after=last))
    assert any("didn't raise" in p for p in verify_run(store, run_id).problems)


def test_a_log_cut_short_fails_verification(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    store = SqliteStore(path)
    run_id = _record_matcher_run(store)
    last = store.events(run_id)[-1]
    _raw(path, "DELETE FROM audit_events WHERE run_id = ? AND seq = ?", run_id, last.seq)
    report = verify_run(store, run_id)
    assert not report.ok
    assert any("no run_finished" in p for p in report.problems)


def test_verify_checks_the_stored_result_against_run_finished(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    store = SqliteStore(path)
    run_id = _record_matcher_run(store)
    stored = store.result_json(run_id)
    _raw(
        path, "UPDATE runs SET result_json = ? WHERE run_id = ?", stored.replace("S1", "S2"), run_id
    )
    assert any("run_finished" in p for p in verify_run(store, run_id).problems)


def test_a_corrupt_row_is_reported_not_raised(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    store = SqliteStore(path)
    run_id = _record_matcher_run(store)
    _raw(path, "UPDATE audit_events SET ts = 'invalid' WHERE run_id = ? AND seq = 2", run_id)
    for report in (verify_run(store, run_id), replay(store, run_id)):
        assert not report.ok
        assert any("event 2" in p and "can't be read" in p for p in report.problems)
    _raw(path, "UPDATE audit_events SET actor = 'robot' WHERE run_id = ? AND seq = 3", run_id)
    assert not verify_run(store, run_id).ok


def test_rerecording_the_same_run_from_reformatted_inputs_is_refused(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    _record_matcher_run(store)
    texts = _texts()
    texts["recon.json"] = json.dumps(json.loads(texts["recon.json"]), indent=4)
    config = MatchConfig()
    matched = run_matcher(inputs_from_texts(*(texts[n] for n in INPUT_FILES)), config)
    with pytest.raises(ValueError, match="different audit log"):
        record_run(store, texts, config, matched, now=WHEN)


def test_a_failed_recording_leaves_no_result_behind(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    texts = _texts()
    matched = run_matcher(inputs_from_texts(*(texts[n] for n in INPUT_FILES)), MatchConfig())

    def broken(_last: AuditEvent | None) -> list[AuditEvent]:
        raise RuntimeError("crashed while building the log")

    with pytest.raises(RuntimeError):
        store.record(matched, "", broken)
    with pytest.raises(KeyError):
        store.load_run(matched.run_id)


def test_simultaneous_reviews_both_land(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_matcher_run(store)
    ids = [x.id for x in store.load_run(run_id).exceptions[:2]]
    start = threading.Barrier(len(ids))
    errors: list[BaseException] = []

    def review(exception_id: str) -> None:
        start.wait()
        try:
            record_review(SqliteStore(tmp_path / "runs.db"), run_id, exception_id, "accept", "adi")
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=review, args=(i,)) for i in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    reviews = [e for e in store.events(run_id) if e.action == "review_decision"]
    assert sorted(str(e.payload["exception_id"]) for e in reviews) == sorted(ids)
    assert verify_run(store, run_id).ok


def test_a_review_stamped_in_another_time_zone_verifies(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_matcher_run(store)
    exception_id = store.load_run(run_id).exceptions[0].id
    ist = timezone(timedelta(hours=5, minutes=30))
    record_review(store, run_id, exception_id, "reject", "adi", now=WHEN.astimezone(ist))
    assert verify_run(store, run_id).ok


@dataclass
class _SilentOutage:
    """A provider that fails with an empty message."""

    name: str = "silent"
    model: str = "silent"

    @property
    def settings(self) -> dict[str, object]:
        return {}

    def complete(self, request: LLMRequest) -> str:
        raise LLMUnavailableError()


def test_an_outage_with_an_empty_message_replays(
    tmp_path: Path, hard_texts: dict[str, str]
) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_agent_run(store, hard_texts, LLMClient(_SilentOutage()))
    (exchange,) = [e for e in store.events(run_id) if e.action == "llm_exchange"]
    assert exchange.payload["error"] == ""
    report = replay(store, run_id)
    assert report.ok, report.problems


def test_an_agent_run_without_a_model_replays_as_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db = tmp_path / "runs.db"
    monkeypatch.setenv("CONCORD_LLM_PROVIDER", "none")
    assert main(["match", str(FIXTURE), "--db", str(db), "--agent"]) == 0
    store = SqliteStore(db)
    (run_id,) = store.audited_runs()
    started = store.events(run_id)[0]
    agent = started.payload["agent"]
    assert isinstance(agent, dict)
    assert agent["provider"] == NO_MODEL
    assert store.load_run(run_id).base_run_id is not None, "the agent's run, not the matcher's"
    report = replay(store, run_id)
    assert report.ok, report.problems


def test_input_hashes_are_the_files_own(tmp_path: Path) -> None:
    dataset = tmp_path / "crlf"
    dataset.mkdir()
    for name in ("ledger.csv", "recon.json", "bank.csv"):
        data = FIXTURE.joinpath(name).read_bytes()
        if name == "ledger.csv":
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        dataset.joinpath(name).write_bytes(data)
    db = tmp_path / "runs.db"
    assert main(["match", str(dataset), "--db", str(db)]) == 0
    store = SqliteStore(db)
    (run_id,) = store.audited_runs()
    inputs = store.events(run_id)[0].payload["inputs"]
    assert isinstance(inputs, dict)
    for name in INPUT_FILES:
        on_disk = hashlib.sha256(dataset.joinpath(name).read_bytes()).hexdigest()
        assert inputs[name] == on_disk
        assert store.get_blob(on_disk) == dataset.joinpath(name).read_bytes()
    assert replay(store, run_id).ok


# -- second review -------------------------------------------------------------------------


def test_no_write_can_replace_a_row_by_its_rowid(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    store = SqliteStore(path)
    _append(store, chain("run_a", _entries(2), WHEN))
    nxt = chain("run_b", _entries(1), WHEN)[0]
    row = (1, "run_b", 0, nxt.ts.isoformat(), "system", "step", "{}", nxt.prev_hash, nxt.hash)
    with sqlite3.connect(path) as db, pytest.raises(sqlite3.OperationalError, match="rowid"):
        db.execute(
            "INSERT OR REPLACE INTO audit_events "
            "(rowid, run_id, seq, ts, actor, action, payload_json, prev_hash, hash) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            row,
        )
    assert len(store.events("run_a")) == 2


@pytest.mark.parametrize(
    "payload",
    [
        {"exception_id": "<real>"},
        {"exception_id": ["<real>"], "decision": "accept", "reviewer": "adi"},
        {"exception_id": "<real>", "decision": "accept", "reviewer": ""},
    ],
)
def test_a_malformed_review_is_reported(tmp_path: Path, payload: dict[str, object]) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    run_id = _record_matcher_run(store)
    real = store.load_run(run_id).exceptions[0].id
    body = json.loads(json.dumps(payload).replace("<real>", real))
    review = Entry(Actor.HUMAN, "review_decision", body)
    store.append_events(run_id, lambda last: chain(run_id, [review], WHEN, after=last))
    assert not verify_run(store, run_id).ok


@pytest.mark.parametrize("change", ["unreadable", "whitespace"])
def test_a_changed_stored_result_is_reported(tmp_path: Path, change: str) -> None:
    path = tmp_path / "runs.db"
    store = SqliteStore(path)
    run_id = _record_matcher_run(store)
    stored = "{}" if change == "unreadable" else store.result_json(run_id) + " "
    _raw(path, "UPDATE runs SET result_json = ? WHERE run_id = ?", stored, run_id)
    for report in (verify_run(store, run_id), replay(store, run_id)):
        assert not report.ok


def test_an_agent_run_needs_its_settings(tmp_path: Path) -> None:
    texts = _texts()
    recon = inputs_from_texts(*(texts[n] for n in INPUT_FILES))
    matched = run_matcher(recon, MatchConfig())
    agent = run_agent(recon, matched, None)
    with pytest.raises(ValueError, match="AgentSettings"):
        record_run(SqliteStore(tmp_path / "runs.db"), texts, MatchConfig(), matched, agent)


def test_a_refused_recording_stores_nothing(tmp_path: Path) -> None:
    path = tmp_path / "runs.db"
    store = SqliteStore(path)
    _record_matcher_run(store)
    texts = _texts()
    texts["recon.json"] = json.dumps(json.loads(texts["recon.json"]), indent=4)
    config = MatchConfig()
    matched = run_matcher(inputs_from_texts(*(texts[n] for n in INPUT_FILES)), config)
    with sqlite3.connect(path) as db:
        (before,) = db.execute("SELECT COUNT(*) FROM blobs").fetchone()
    with pytest.raises(ValueError, match="different audit log"):
        record_run(store, texts, config, matched, now=WHEN)
    with sqlite3.connect(path) as db:
        (after,) = db.execute("SELECT COUNT(*) FROM blobs").fetchone()
    assert after == before


def test_a_recording_with_no_events_saves_nothing(tmp_path: Path) -> None:
    store = SqliteStore(tmp_path / "runs.db")
    texts = _texts()
    matched = run_matcher(inputs_from_texts(*(texts[n] for n in INPUT_FILES)), MatchConfig())
    with pytest.raises(ValueError, match="at least one event"):
        store.record(matched, "", lambda _last: [])
    with pytest.raises(KeyError):
        store.load_run(matched.run_id)


def test_csv_with_old_mac_line_endings_still_parses(tmp_path: Path) -> None:
    dataset = tmp_path / "cr"
    dataset.mkdir()
    for name in ("ledger.csv", "recon.json", "bank.csv"):
        data = FIXTURE.joinpath(name).read_bytes()
        if name.endswith(".csv"):
            data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r")
        dataset.joinpath(name).write_bytes(data)
    db = tmp_path / "runs.db"
    assert main(["match", str(dataset), "--db", str(db)]) == 0
    assert main(["match", str(FIXTURE), "--json", str(tmp_path / "lf.json")]) == 0
    (run_id,) = SqliteStore(db).audited_runs()
    assert run_id == json.loads((tmp_path / "lf.json").read_text(encoding="utf-8"))["run_id"]
    assert replay(SqliteStore(db), run_id).ok
