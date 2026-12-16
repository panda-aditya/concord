"""SQLite results store (one file, easy to demo). Postgres would be a second `ResultsStore`.

Runs are immutable: saving a run id that already exists with different content is an error,
and saving the same content again is a no-op. Matches, exceptions and gate rejects are stored as
canonical JSON next to the columns the dashboard filters on.

The audit log lives in the same file (`audit_events`). Triggers refuse UPDATE and DELETE on it,
and each run's events form a hash chain (`concord.audit`), so an edit made by going around the
triggers is still detected. A run's input files are kept as content-addressed blobs, so replay
needs nothing but this file.
"""

import hashlib
import json
import sqlite3
from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Protocol

from concord.match.pipeline import MatchResult
from concord.models import Actor, AuditEvent

SCHEMA_VERSION = 2

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    matcher_version TEXT NOT NULL,
    code_version TEXT NOT NULL,
    config_hash TEXT NOT NULL,
    inputs_fingerprint TEXT NOT NULL,
    label TEXT NOT NULL,
    result_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS matches (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    id TEXT NOT NULL,
    loop TEXT NOT NULL,
    stage TEXT NOT NULL,
    rule TEXT NOT NULL,
    confidence_bps INTEGER NOT NULL,
    proposal_json TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);
CREATE TABLE IF NOT EXISTS match_members (
    run_id TEXT NOT NULL,
    match_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    record_id TEXT NOT NULL,
    PRIMARY KEY (run_id, kind, record_id)
);
CREATE TABLE IF NOT EXISTS exceptions (
    run_id TEXT NOT NULL REFERENCES runs(run_id),
    id TEXT NOT NULL,
    loop TEXT NOT NULL,
    category TEXT NOT NULL,
    status TEXT NOT NULL,
    amount_at_risk INTEGER NOT NULL,
    exception_json TEXT NOT NULL,
    PRIMARY KEY (run_id, id)
);
"""

_AUDIT_SCHEMA = """
CREATE TABLE IF NOT EXISTS audit_events (
    run_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    ts TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL,
    PRIMARY KEY (run_id, seq)
);
CREATE TRIGGER IF NOT EXISTS audit_events_no_update BEFORE UPDATE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_events_no_delete BEFORE DELETE ON audit_events
BEGIN SELECT RAISE(ABORT, 'audit events are append-only'); END;
CREATE TABLE IF NOT EXISTS blobs (
    sha256 TEXT PRIMARY KEY,
    content BLOB NOT NULL
);
"""

_MIGRATIONS = {1: _AUDIT_SCHEMA}
"""Schema version -> the script that upgrades a store from it to the next version."""


class ResultsStore(Protocol):
    def save_run(self, result: MatchResult, label: str = "") -> None: ...

    def load_run(self, run_id: str) -> MatchResult: ...

    def list_runs(self) -> list[tuple[str, str]]:
        """`(run_id, label)` pairs, sorted by run id."""
        ...


class SqliteStore:
    def __init__(self, path: Path | str) -> None:
        self.path = str(path)
        if self.path in ("", ":memory:") or self.path.startswith("file:"):
            # Each operation opens its own connection, so an in-memory database would vanish
            # between calls.
            raise ValueError("SqliteStore needs a file path")
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            row = self._schema_version(db)
            if row is None:
                # A new file: create the schema. executescript manages its own transaction;
                # the statements are idempotent. An existing store at the current version is
                # only read here, so opening one never waits on another process's write.
                db.executescript(_SCHEMA + _AUDIT_SCHEMA)
                db.execute(
                    "INSERT OR IGNORE INTO meta (key, value) VALUES ('schema_version', ?)",
                    (str(SCHEMA_VERSION),),
                )
                row = self._schema_version(db)
            while row is not None and row[0].isdigit() and int(row[0]) in _MIGRATIONS:
                version = int(row[0])
                db.executescript(_MIGRATIONS[version])
                db.execute(
                    "UPDATE meta SET value = ? WHERE key = 'schema_version' AND value = ?",
                    (str(version + 1), str(version)),
                )
                row = self._schema_version(db)
        finally:
            db.close()
        if row is None:
            raise ValueError(f"{self.path}: no schema version")
        if row[0] != str(SCHEMA_VERSION):
            raise ValueError(f"{self.path}: schema version {row[0]}, expected {SCHEMA_VERSION}")

    @staticmethod
    def _schema_version(db: sqlite3.Connection) -> tuple[str] | None:
        try:
            return db.execute("SELECT value FROM meta WHERE key = 'schema_version'").fetchone()
        except sqlite3.OperationalError:  # no meta table yet
            return None

    @contextmanager
    def _connect(self, *, write: bool = False) -> Generator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys = ON")
            if not write:
                yield db
                return
            # BEGIN IMMEDIATE takes the write lock up front, so two writers saving the same run
            # can't both see it absent and then collide on insert.
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                if db.in_transaction:  # SQLite may already have rolled back on its own
                    db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")
        finally:
            db.close()

    def save_run(self, result: MatchResult, label: str = "") -> None:
        payload = result.model_dump_json()
        with self._connect(write=True) as db:
            existing = db.execute(
                "SELECT result_json FROM runs WHERE run_id = ?", (result.run_id,)
            ).fetchone()
            if existing is not None:
                # Compare as parsed results, so a run stored by an older version (without a
                # field added since, at its default) still counts as the same run.
                if MatchResult.model_validate_json(existing[0]).model_dump_json() != payload:
                    raise ValueError(f"run {result.run_id} already stored with different content")
                return
            db.execute(
                "INSERT INTO runs VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    result.run_id,
                    result.matcher_version,
                    result.code_version,
                    result.config_hash,
                    result.inputs_fingerprint,
                    label,
                    payload,
                ),
            )
            db.executemany(
                "INSERT INTO matches VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        result.run_id,
                        p.id,
                        p.loop.value,
                        p.stage.value,
                        p.rule,
                        p.confidence_bps,
                        p.model_dump_json(),
                    )
                    for p in result.accepted
                ],
            )
            db.executemany(
                "INSERT INTO match_members VALUES (?, ?, ?, ?)",
                [
                    (result.run_id, p.id, m.kind.value, m.id)
                    for p in result.accepted
                    for m in p.members
                ],
            )
            db.executemany(
                "INSERT INTO exceptions VALUES (?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        result.run_id,
                        x.id,
                        x.loop.value,
                        x.category.value,
                        x.status.value,
                        x.amount_at_risk,
                        x.model_dump_json(),
                    )
                    for x in result.exceptions
                ],
            )

    def load_run(self, run_id: str) -> MatchResult:
        with self._connect() as db:
            row = db.execute("SELECT result_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return MatchResult.model_validate_json(row[0])

    def list_runs(self) -> list[tuple[str, str]]:
        with self._connect() as db:
            rows = db.execute("SELECT run_id, label FROM runs ORDER BY run_id").fetchall()
        return [(str(r[0]), str(r[1])) for r in rows]

    def match_for(self, run_id: str, kind: str, record_id: str) -> str | None:
        """Id of the accepted match a record belongs to in a run, if any."""
        with self._connect() as db:
            row = db.execute(
                "SELECT match_id FROM match_members WHERE run_id = ? AND kind = ? "
                "AND record_id = ?",
                (run_id, kind, record_id),
            ).fetchone()
        return None if row is None else str(row[0])

    # -- audit log ------------------------------------------------------------------------

    def append_events(self, events: list[AuditEvent]) -> None:
        """Append events to their runs' chains. Each must follow on from the last event stored
        for its run (next `seq`, `prev_hash` equal to that event's `hash`), so a chain can only
        grow at its end. The events are checked and written in one transaction."""
        with self._connect(write=True) as db:
            last: dict[str, tuple[int, str]] = {}
            for event in events:
                if event.run_id not in last:
                    row = db.execute(
                        "SELECT seq, hash FROM audit_events WHERE run_id = ? "
                        "ORDER BY seq DESC LIMIT 1",
                        (event.run_id,),
                    ).fetchone()
                    last[event.run_id] = (-1, "") if row is None else (int(row[0]), str(row[1]))
                seq, head = last[event.run_id]
                if event.seq != seq + 1 or (seq >= 0 and event.prev_hash != head):
                    raise ValueError(
                        f"event {event.seq} of run {event.run_id} doesn't follow event {seq}"
                    )
                db.execute(
                    "INSERT INTO audit_events VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        event.run_id,
                        event.seq,
                        event.ts.isoformat(),
                        event.actor.value,
                        event.action,
                        canonical_json(event.payload),
                        event.prev_hash,
                        event.hash,
                    ),
                )
                last[event.run_id] = (event.seq, event.hash)

    def events(self, run_id: str) -> list[AuditEvent]:
        """A run's audit events, in order. Payloads are read back exactly as stored."""
        with self._connect() as db:
            rows = db.execute(
                "SELECT seq, ts, actor, action, payload_json, prev_hash, hash FROM audit_events "
                "WHERE run_id = ? ORDER BY seq",
                (run_id,),
            ).fetchall()
        return [
            AuditEvent(
                seq=int(r[0]),
                ts=datetime.fromisoformat(str(r[1])),
                run_id=run_id,
                actor=Actor(str(r[2])),
                action=str(r[3]),
                payload=json.loads(str(r[4])),
                prev_hash=str(r[5]),
                hash=str(r[6]),
            )
            for r in rows
        ]

    def audited_runs(self) -> list[str]:
        with self._connect() as db:
            rows = db.execute("SELECT DISTINCT run_id FROM audit_events ORDER BY run_id").fetchall()
        return [str(r[0]) for r in rows]

    def put_blob(self, content: bytes) -> str:
        """Store bytes under their SHA-256 (a no-op if already there); returns the hash."""
        digest = hashlib.sha256(content).hexdigest()
        with self._connect(write=True) as db:
            db.execute("INSERT OR IGNORE INTO blobs VALUES (?, ?)", (digest, content))
        return digest

    def get_blob(self, digest: str) -> bytes:
        with self._connect() as db:
            row = db.execute("SELECT content FROM blobs WHERE sha256 = ?", (digest,)).fetchone()
        if row is None:
            raise KeyError(digest)
        content = bytes(row[0])
        if hashlib.sha256(content).hexdigest() != digest:
            raise ValueError(f"blob {digest[:12]} doesn't match its hash")
        return content

    def result_json(self, run_id: str) -> str:
        """A run's result exactly as stored (for byte comparison)."""
        with self._connect() as db:
            row = db.execute("SELECT result_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        return str(row[0])


def canonical_json(value: object) -> str:
    """The one JSON form used for hashing and storing audit payloads: sorted keys, no spaces,
    UTF-8 kept as is."""
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
